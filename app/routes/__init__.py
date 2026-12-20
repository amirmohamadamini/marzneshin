from fastapi import APIRouter

from . import (
    admin,
    cleanup,
    node,
    service,
    inbounds,
    subscription,
    subscription_templates,
    system,
    user,
)

api_router = APIRouter()
api_router.include_router(cleanup.router, prefix="/api")

api_router.include_router(admin.router, prefix="/api")
api_router.include_router(node.router, prefix="/api")
api_router.include_router(service.router, prefix="/api")
api_router.include_router(inbounds.router, prefix="/api")
api_router.include_router(subscription.router)
api_router.include_router(subscription_templates.router, prefix="/api")
api_router.include_router(system.router, prefix="/api")
api_router.include_router(user.router, prefix="/api")

__all__ = ["api_router"]
