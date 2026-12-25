import sqlalchemy
from fastapi import APIRouter, Query
from fastapi import HTTPException
from fastapi_pagination.ext.sqlalchemy import paginate
from fastapi_pagination.links import Page
from starlette.concurrency import run_in_threadpool

from app import marznode
from app.db import crud
from app.db.models import Service, User, inbounds_services, users_services
from app.dependencies import DBDep, AdminDep, SudoAdminDep, ServiceDep
from app.models.proxy import Inbound
from app.models.service import ServiceCreate, ServiceModify, ServiceResponse
from app.models.user import UserResponse

router = APIRouter(prefix="/services", tags=["Service"])


def _visible_services(db, admin):
    query = db.query(Service)
    if not admin.is_sudo and not admin.all_services_access:
        query = query.filter(Service.id.in_(admin.service_ids))
    return query


def _service_page(db, services, admin):
    # Fetch only IDs for this page, without materializing full users or configs.
    items = {
        service.id: ServiceResponse(
            id=service.id, name=service.name, inbound_ids=[], user_ids=[]
        )
        for service in services
    }
    if not items:
        return []

    links = users_services.c
    visible_users = (
        db.query(links.service_id, links.user_id)
        .join(User, User.id == links.user_id)
        .filter(links.service_id.in_(items.keys()), User.removed.is_(False))
    )
    if not admin.is_sudo:
        visible_users = visible_users.filter(User.admin_id == admin.id)
    for service_id, user_id in visible_users:
        items[service_id].user_ids.append(user_id)

    links = inbounds_services.c
    for service_id, inbound_id in db.query(
        links.service_id, links.inbound_id
    ).filter(links.service_id.in_(items.keys())):
        items[service_id].inbound_ids.append(inbound_id)

    return list(items.values())


@router.get("", response_model=Page[ServiceResponse])
def get_services(db: DBDep, admin: AdminDep, name: str = Query(None)):
    query = _visible_services(db, admin)
    if name:
        query = query.filter(Service.name.ilike(f"%{name}%"))

    return paginate(
        query, transformer=lambda rows: _service_page(db, rows, admin)
    )


@router.get("/available")
def services_available(db: DBDep, admin: AdminDep) -> bool:
    return db.query(_visible_services(db, admin).exists()).scalar()


@router.post("", response_model=ServiceResponse)
def add_service(new_service: ServiceCreate, db: DBDep, admin: SudoAdminDep):
    """
    Add a new service

    - **name** service name
    - **inbounds** list of inbound ids
    """
    try:
        return crud.create_service(db, new_service)
    except sqlalchemy.exc.IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="Service by this name already exists"
        )


@router.get("/{id}", response_model=ServiceResponse)
def get_service(service: ServiceDep, db: DBDep, admin: AdminDep):
    """
    Get Service information with id
    """
    if not (
        admin.is_sudo
        or admin.all_services_access
        or service.id in admin.service_ids
    ):
        raise HTTPException(status_code=403, detail="You're not allowed")

    return _service_page(db, [service], admin)[0]


@router.get("/{id}/users", response_model=Page[UserResponse])
def get_service_users(service: ServiceDep, db: DBDep, admin: SudoAdminDep):
    """
    Get service users
    """
    query = (
        db.query(User)
        .join(User.services)
        .where(Service.id == service.id)
        .filter(User.removed != True)
    )

    return paginate(query)


@router.get("/{id}/inbounds", response_model=Page[Inbound])
def get_service_inbounds(service: ServiceDep, db: DBDep, admin: SudoAdminDep):
    """
    Get service inbounds
    """
    query = (
        db.query(Inbound)
        .join(Inbound.services)
        .where(Service.id == service.id)
    )

    return paginate(query)


@router.put("/{id}", response_model=ServiceResponse)
async def modify_service(
    service: ServiceDep,
    modification: ServiceModify,
    db: DBDep,
    admin: SudoAdminDep,
):
    """
    Modify Service

    - **name** can be up to 64 characters
    - **inbounds** list of inbound ids. if not specified no change will be applied;
    in case of an empty list all inbounds would be removed.
    """
    old_inbounds = {(i.id, i.node_id) for i in service.inbounds}
    try:
        response = crud.update_service(db, service, modification)
    except sqlalchemy.exc.IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409, detail="problem updating the service"
        )
    new_inbounds = {(i.id, i.node_id) for i in response.inbounds}
    # Only nodes that lost or gained an inbound need a new user list.
    await marznode.operations.resync_nodes(
        {node_id for _, node_id in old_inbounds ^ new_inbounds}
    )
    return response


def _remove(db, service):
    node_ids = {inbound.node_id for inbound in service.inbounds}
    crud.remove_service(db, service)
    return node_ids


@router.delete("/{id}")
async def remove_service(service: ServiceDep, db: DBDep, admin: SudoAdminDep):
    node_ids = await run_in_threadpool(_remove, db, service)
    await marznode.operations.resync_nodes(node_ids)
    return dict()
