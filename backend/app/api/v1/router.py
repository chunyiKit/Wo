"""v1 API aggregator.

Order of operations:
1. Import all platform route modules.
2. Import `app.plugins` — its `__init__.py` imports every plugin sub-package,
   which in turn registers manifests, routes, and preview hooks on the global
   `registry` singleton. This must happen *before* the loop at the bottom.
3. Mount platform routers, then walk the registry to mount each plugin's
   own router (e.g. anniversary's `/families/{id}/plugins/anniversary/...`).
"""

from fastapi import APIRouter

import app.plugins  # noqa: F401  triggers every plugin's registration side effect
from app.api.v1.routes import (
    ai_config,
    app_release,
    auth,
    calendar_wechat,
    chore_wechat,
    devices,
    expiry_wechat,
    families,
    health,
    invitations,
    me,
    media_url,
    members,
    notifications,
    pet_wechat,
    pets,
    plant_wechat,
    plugins,
    wechat,
    wechat_subscriptions,
)
from app.plugins.plant.uploads import router as plant_upload_router
from app.plugins.registry import registry

api_router = APIRouter(prefix="/api/v1")

# Platform routes.
api_router.include_router(health.router)
api_router.include_router(auth.router)
api_router.include_router(me.router)
api_router.include_router(media_url.router)
api_router.include_router(families.router)
api_router.include_router(members.router)
api_router.include_router(pets.router)
api_router.include_router(invitations.families_router)
api_router.include_router(invitations.public_router)
api_router.include_router(plugins.marketplace_router)
api_router.include_router(plugins.installed_router)
api_router.include_router(notifications.router)
api_router.include_router(devices.router)
api_router.include_router(app_release.router)
api_router.include_router(ai_config.router)
api_router.include_router(wechat.router)
api_router.include_router(wechat_subscriptions.router)
api_router.include_router(chore_wechat.router)
api_router.include_router(calendar_wechat.router)
api_router.include_router(expiry_wechat.router)
api_router.include_router(pet_wechat.router)
api_router.include_router(plant_wechat.router)
api_router.include_router(plant_upload_router)

# Per-plugin routes (each registered via its own __init__.py).
for _reg in registry.list_registrations():
    if _reg.router is not None:
        api_router.include_router(_reg.router)
