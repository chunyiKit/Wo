"""本人对本家庭下一条家历通知的一次性授权，以及与家历事务同提交的发送队列。"""

from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import Column, Date, DateTime, Index
from sqlmodel import Field, SQLModel

from app.core.ids import new_uuid7


class WeChatCalendarSubscription(SQLModel, table=True):
    __tablename__ = "wechat_calendar_subscriptions"
    __table_args__ = (Index("ix_wechat_calendar_owner", "user_id", "family_id", "created_at"),)

    id: UUID = Field(primary_key=True)
    user_id: UUID = Field(foreign_key="users.id", ondelete="CASCADE")
    family_id: UUID = Field(foreign_key="families.id", ondelete="CASCADE")
    app_id: str = Field(max_length=64)
    openid: str = Field(max_length=128)
    template_id: str = Field(max_length=128)
    status: str = Field(default="armed", max_length=32)
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )


class WeChatCalendarDelivery(SQLModel, table=True):
    __tablename__ = "wechat_calendar_deliveries"
    __table_args__ = (Index("ix_wechat_calendar_delivery_status", "status", "created_at"),)

    id: UUID = Field(default_factory=new_uuid7, primary_key=True)
    subscription_id: UUID = Field(
        foreign_key="wechat_calendar_subscriptions.id", ondelete="CASCADE"
    )
    item_id: UUID = Field(foreign_key="calendar_items.id", ondelete="CASCADE")
    notification_type: str = Field(max_length=32)
    planned_date: date | None = Field(default=None, sa_column=Column(Date, nullable=True))
    context_hash: str = Field(max_length=64)
    status: str = Field(default="pending", max_length=32)
    attempts: int = Field(default=0)
    error_code: int | None = None
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
    claimed_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    sent_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
