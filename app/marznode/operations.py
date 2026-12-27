import asyncio
import logging
from collections import defaultdict
from typing import TYPE_CHECKING

from app import marznode
from .grpcio import MarzNodeGRPCIO
from .grpclib import MarzNodeGRPCLIB
from ..models.node import NodeConnectionBackend
from ..models.user import User
from ..utils.system import is_loopback

if TYPE_CHECKING:
    from app.db import User as DBUser

logger = logging.getLogger(__name__)


def update_user(
    user: "DBUser", old_inbounds: set | None = None, remove: bool = False
):
    """updates a user on all related nodes"""
    if old_inbounds is None:
        old_inbounds = set()

    node_inbounds = defaultdict(list)
    if remove or not user.is_active:
        for inb in user.inbounds:
            node_inbounds[inb.node_id]
    else:
        for inb in user.inbounds:
            node_inbounds[inb.node_id].append(inb.tag)

    for inb in old_inbounds:
        node_inbounds[inb[0]]

    for node_id, tags in node_inbounds.items():
        node = marznode.nodes.get(node_id)
        # A node that is not connected gets the full list when it returns.
        if node and node.accepts_updates:
            asyncio.ensure_future(
                node.update_user(user=User.model_validate(user), inbounds=tags)
            )


CLEANUP_SYNC_TIMEOUT = 5


async def resync_nodes(node_ids: set[int]) -> int:
    """Send each node its full user list, after the change is committed.

    Return the number of nodes still awaiting that snapshot."""

    async def sync(node_id):
        node = marznode.nodes.get(node_id)
        if node is None:
            return False
        return await asyncio.wait_for(
            node.sync_after_cleanup(), timeout=CLEANUP_SYNC_TIMEOUT
        )

    results = await asyncio.gather(
        *(sync(node_id) for node_id in node_ids), return_exceptions=True
    )
    return sum(result is not True for result in results)


async def remove_node(node_id: int, clear_users: bool = False) -> bool:
    """Disconnect from a node.

    Set `clear_users` when the panel stops managing the node for good, and
    not for a reconnect or shutdown. Return False if its users remain."""
    node = marznode.nodes.get(node_id)
    if node is None:
        return True
    cleared = await node.stop(clear_users=clear_users)
    # Another request can have reconnected the node while this one waited.
    if marznode.nodes.get(node_id) is node:
        del marznode.nodes[node_id]
    return cleared


async def add_node(db_node, certificate):
    await remove_node(db_node.id)
    if db_node.connection_backend == NodeConnectionBackend.grpcio:
        if not is_loopback(db_node.address):
            logger.warning(
                "Node %i uses grpcio without encryption on a network address. "
                "Switch it to grpclib.",
                db_node.id,
            )
        node = MarzNodeGRPCIO(
            db_node.id,
            db_node.address,
            db_node.port,
            usage_coefficient=db_node.usage_coefficient,
        )
    else:
        node = MarzNodeGRPCLIB(
            db_node.id,
            db_node.address,
            db_node.port,
            certificate.key,
            certificate.certificate,
            usage_coefficient=db_node.usage_coefficient,
            proxy_url=db_node.proxy_url,
        )
    marznode.nodes[db_node.id] = node


__all__ = ["resync_nodes", "update_user", "add_node", "remove_node"]
