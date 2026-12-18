"""Family wealth (家庭理财) plugin registration."""

from app.plugins.registry import registry
from app.plugins.wealth import models as _models  # noqa: F401  registers tables
from app.plugins.wealth.manifest import MANIFEST
from app.plugins.wealth.routes import router
from app.plugins.wealth.service import preview_hook

registry.register(manifest=MANIFEST, router=router, preview=preview_hook)
