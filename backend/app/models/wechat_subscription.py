"""个人对单次纪念日提醒的微信授权记录，同时作为持久发送队列。

id 由客户端每次调用微信授权面板前生成，重试登记同一个 id 不重新激活已消费授权。
客户端 accept 仅是授权意向，实际下发权限最终由微信校验，不对外承诺剩余额度。
"""

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import Column, DateTime, Index
from sqlmodel import Field, SQLModel


class WeChatSubscription(SQLModel, table=True):
    __tablename__ = "wechat_anniversary_subscriptions"
    __table_args__ = (
        Index("ix_wechat_subscription_status_occurrence", "status", "occurrence_date"),
        Index("ix_wechat_subscription_owner_event", "user_id", "anniversary_id"),
    )

    id: UUID = Field(primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", ondelete="CASCADE")
    family_id: UUID = Field(foreign_key="families.id", ondelete="CASCADE")
    anniversary_id: UUID = Field(foreign_key="anniv_dates.id", ondelete="CASCADE")
    occurrence_date: date
    # 凭据只在服务端使用；换 AppID、模板或解绑后不能继续发送旧队列。
    app_id: str = Field(max_length=64)
    openid: str = Field(max_length=128)
    template_id: str = Field(max_length=128)
    status: str = Field(default="armed", max_length=32)
    attempts: int = Field(default=0)
    error_code: int | None = None
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    claimed_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    sent_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
