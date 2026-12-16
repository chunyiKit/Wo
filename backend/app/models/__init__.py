"""Re-export platform SQLModel tables so a single `import app.models` registers
them with SQLModel.metadata. Alembic's env.py also imports `app.plugins`
separately to register per-plugin tables.
"""

from app.models.ai_model import FamilyAiModel
from app.models.auth_session import AuthSession
from app.models.device_token import DeviceToken
from app.models.family import Family
from app.models.invitation import Invitation
from app.models.membership import Membership
from app.models.notification import Notification
from app.models.pet import Pet
from app.models.plant_upload import PlantUploadBatch
from app.models.plugin import InstalledPlugin, Plugin
from app.models.push_outbox import PushOutbox
from app.models.user import User
from app.models.wechat_calendar import WeChatCalendarDelivery, WeChatCalendarSubscription
from app.models.wechat_chore import WeChatChoreDelivery, WeChatChoreSubscription
from app.models.wechat_expiry import WeChatExpiryDelivery, WeChatExpirySubscription
from app.models.wechat_pet import WeChatPetDelivery, WeChatPetSubscription
from app.models.wechat_plant import WeChatPlantDelivery, WeChatPlantSubscription
from app.models.wechat_subscription import WeChatSubscription

__all__ = [
    "AuthSession",
    "DeviceToken",
    "Family",
    "FamilyAiModel",
    "InstalledPlugin",
    "Invitation",
    "Membership",
    "Notification",
    "Pet",
    "Plugin",
    "PlantUploadBatch",
    "PushOutbox",
    "User",
    "WeChatExpirySubscription",
    "WeChatExpiryDelivery",
    "WeChatPetSubscription",
    "WeChatPetDelivery",
    "WeChatPlantSubscription",
    "WeChatPlantDelivery",
    "WeChatSubscription",
    "WeChatChoreSubscription",
    "WeChatChoreDelivery",
    "WeChatCalendarSubscription",
    "WeChatCalendarDelivery",
]
