import asyncio
import logging
from typing import Annotated

import sqlalchemy
from fastapi import APIRouter, Body, Query
from fastapi import HTTPException, WebSocket
from fastapi_pagination.ext.sqlalchemy import paginate
from fastapi_pagination.links import Page
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketDisconnect
from grpclib.exceptions import StreamTerminatedError, GRPCError

from app import marznode
from app.db import GetDB, crud, get_tls_certificate
from app.db.models import Node
from app.dependencies import (
    DBDep,
    SudoAdminDep,
    EndDateDep,
    StartDateDep,
    get_admin,
)
from app.models.node import (
    NodeCertificate,
    NodeCreate,
    NodeModify,
    NodeResponse,
    NodeSettings,
    NodeStatus,
    NodeConnectionBackend,
    BackendConfig,
    BackendStats,
)
from app.models.system import TrafficUsageSeries
from app.utils.proxy import proxy_update
from app.utils.system import is_loopback

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/nodes", tags=["Node"])

# How long an open log can outlive the access of its reader, in seconds.
LOG_ACCESS_INTERVAL = 5
USERS_REMAIN = (
    "The node at {} port {} could not be told to disconnect its users. "
    "Stop Marznode on that server to end their access."
)


def _check_encryption(address, connection_backend):
    if connection_backend == NodeConnectionBackend.grpcio and not is_loopback(
        address
    ):
        raise HTTPException(
            status_code=422,
            detail="grpcio is not encrypted, so it works only for a node on "
            "this host. Use grpclib.",
        )


@router.get("", response_model=Page[NodeResponse])
def get_nodes(
    db: DBDep,
    admin: SudoAdminDep,
    status: list[NodeStatus] = Query(None),
    name: str = Query(None),
):
    query = db.query(Node)

    if name:
        query = query.filter(Node.name.ilike(f"%{name}%"))

    if status:
        query = query.filter(Node.status.in_(status))

    return paginate(db, query)


@router.post("", response_model=NodeResponse)
async def add_node(new_node: NodeCreate, db: DBDep, admin: SudoAdminDep):
    _check_encryption(new_node.address, new_node.connection_backend)
    try:
        db_node = crud.create_node(db, new_node)
    except sqlalchemy.exc.IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail=f'Node "{new_node.name}" already exists'
        )
    certificate = get_tls_certificate(db)

    await marznode.operations.add_node(db_node, certificate)

    logger.info("New node `%s` added", db_node.name)
    return db_node


@router.get("/settings", response_model=NodeSettings)
def get_node_settings(db: DBDep, admin: SudoAdminDep):
    tls = crud.get_tls_certificate(db)

    return NodeSettings(certificate=tls.certificate)


@router.get("/{node_id}", response_model=NodeResponse)
def get_node(node_id: int, db: DBDep, admin: SudoAdminDep):
    db_node = crud.get_node_by_id(db, node_id)
    if not db_node:
        raise HTTPException(status_code=404, detail="Node not found")

    return db_node


def _may_read_logs(token: str) -> bool:
    # A new session, so that later changes to the account are seen. It also
    # keeps an open socket from holding a database connection.
    with GetDB() as db:
        admin = get_admin(db, token)
    return bool(admin and admin.is_sudo)


async def _until_denied(token: str):
    while True:
        await asyncio.sleep(LOG_ACCESS_INTERVAL)
        try:
            if not await run_in_threadpool(_may_read_logs, token):
                return
        except sqlalchemy.exc.SQLAlchemyError as error:
            logger.warning(
                "Log access check failed (%s)", type(error).__name__
            )


async def _until_closed(websocket: WebSocket):
    while (await websocket.receive())["type"] != "websocket.disconnect":
        pass


@router.websocket("/{node_id}/{backend}/logs")
async def node_logs(
    node_id: int,
    backend: str,
    websocket: WebSocket,
    include_buffer: bool = True,
):
    token = websocket.query_params.get("token", "") or websocket.headers.get(
        "Authorization", ""
    ).removeprefix("Bearer ")

    if not await run_in_threadpool(_may_read_logs, token):
        return await websocket.close(reason="You're not allowed", code=4403)

    node = marznode.nodes.get(node_id)
    if not node:
        return await websocket.close(reason="Node not found", code=4404)

    async def send_lines():
        async for line in node.get_logs(
            name=backend, include_buffer=include_buffer
        ):
            await websocket.send_text(line)

    await websocket.accept()
    # A quiet node sends nothing for hours, so access is checked on its own.
    lines, denied, closed = tasks = [
        asyncio.create_task(send_lines()),
        asyncio.create_task(_until_denied(token)),
        asyncio.create_task(_until_closed(websocket)),
    ]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if denied.done():
            await websocket.close(reason="You're not allowed", code=4403)
        elif not closed.done():
            lines.result()
            await websocket.close()
    except WebSocketDisconnect:
        logger.debug("websocket disconnected")
    except (StreamTerminatedError, GRPCError):
        logger.info("node %i detached", node_id)
        await websocket.close()
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


@router.put("/{node_id}", response_model=NodeResponse)
async def modify_node(
    node_id: int, modified_node: NodeModify, db: DBDep, admin: SudoAdminDep
):
    db_node = crud.get_node_by_id(db, node_id)
    if not db_node:
        raise HTTPException(status_code=404, detail="Node not found")

    proxy_url = db_node.proxy_url
    if "proxy_url" in modified_node.model_fields_set:
        try:
            proxy_url = proxy_update(proxy_url, modified_node.proxy_url)
        except ValueError as error:
            raise HTTPException(status_code=422, detail=str(error))
    if (
        proxy_url
        and (modified_node.connection_backend or db_node.connection_backend)
        == NodeConnectionBackend.grpcio
    ):
        raise HTTPException(
            status_code=422,
            detail="A proxy needs the grpclib connection backend",
        )

    connection = db_node.address, db_node.connection_backend
    changed = (
        modified_node.address or connection[0],
        modified_node.connection_backend or connection[1],
    )
    # Nodes saved that way before keep working until they are changed.
    if changed != connection:
        _check_encryption(*changed)

    server = db_node.address, db_node.port
    db_node = crud.update_node(db, db_node, modified_node)

    # A server that the panel leaves must not keep serving users.
    moved = server != (db_node.address, db_node.port)
    cleared = await marznode.operations.remove_node(
        db_node.id,
        clear_users=moved or db_node.status == NodeStatus.disabled,
    )
    if not cleared:
        db_node.message = USERS_REMAIN.format(*server)
        db.commit()
    if db_node.status != NodeStatus.disabled:
        certificate = get_tls_certificate(db)
        await marznode.operations.add_node(db_node, certificate)

    logger.info("Node `%s` modified", db_node.name)
    return db_node


@router.post("/{node_id}/accept-certificate", response_model=NodeResponse)
async def accept_certificate(
    node_id: int, certificate: NodeCertificate, db: DBDep, admin: SudoAdminDep
):
    """
    Trust the certificate in **refused_fingerprint** from now on

    Compare it with the certificate on the node's server first.
    """
    db_node = crud.get_node_by_id(db, node_id)
    if not db_node:
        raise HTTPException(status_code=404, detail="Node not found")
    if not crud.accept_node_certificate(db, db_node, certificate.fingerprint):
        raise HTTPException(
            status_code=409, detail="The node does not show this certificate"
        )
    logger.info(
        "Certificate of node `%s` accepted by `%s`",
        db_node.name,
        admin.username,
    )
    if db_node.status != NodeStatus.disabled:
        await marznode.operations.add_node(db_node, get_tls_certificate(db))
    return db_node


@router.delete("/{node_id}")
async def remove_node(node_id: int, db: DBDep, admin: SudoAdminDep):
    db_node = crud.get_node_by_id(db, node_id)
    if not db_node:
        raise HTTPException(status_code=404, detail="Node not found")

    name = db_node.name
    server = db_node.address, db_node.port
    crud.remove_node(db, db_node)
    cleared = await marznode.operations.remove_node(node_id, clear_users=True)

    logger.info("Node `%s` deleted", name)
    return {"message": None if cleared else USERS_REMAIN.format(*server)}


@router.get("/{node_id}/usage", response_model=TrafficUsageSeries)
def get_usage(
    node_id: int,
    db: DBDep,
    admin: SudoAdminDep,
    start_date: StartDateDep,
    end_date: EndDateDep,
):
    """
    Get nodes usage
    """
    node = crud.get_node_by_id(db, node_id)
    if not node:
        raise HTTPException(status_code=404, detail="Node not found")

    return crud.get_node_usage(db, start_date, end_date, node)


@router.get("/{node_id}/{backend}/stats", response_model=BackendStats)
async def get_backend_stats(
    node_id: int, backend: str, db: DBDep, admin: SudoAdminDep
):
    if not (node := marznode.nodes.get(node_id)):
        raise HTTPException(status_code=404, detail="Node not found")

    try:
        stats = await node.get_backend_stats(backend)
    except Exception:
        raise HTTPException(502)
    else:
        return BackendStats(running=stats.running)


@router.get("/{node_id}/{backend}/config", response_model=BackendConfig)
async def get_node_xray_config(
    node_id: int, backend: str, admin: SudoAdminDep
):
    if not (node := marznode.nodes.get(node_id)):
        raise HTTPException(status_code=404, detail="Node not found")

    try:
        config, config_format = await node.get_backend_config(name=backend)
    except Exception:
        raise HTTPException(status_code=502, detail="Node isn't responsive")
    else:
        return {"config": config, "format": config_format}


@router.put("/{node_id}/{backend}/config")
async def alter_node_xray_config(
    node_id: int,
    backend: str,
    admin: SudoAdminDep,
    config: Annotated[BackendConfig, Body()],
):
    if not (node := marznode.nodes.get(node_id)):
        raise HTTPException(status_code=404, detail="Node not found")

    try:
        await asyncio.wait_for(
            node.restart_backend(
                name=backend,
                config=config.config,
                config_format=config.format.value,
            ),
            5,
        )
    except Exception:
        raise HTTPException(
            status_code=502, detail="No response from the node."
        )
    return {}
