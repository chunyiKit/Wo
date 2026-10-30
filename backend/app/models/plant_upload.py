"""植物多图上传的个人暂存批次，完成后关联一条共享养护记录。"""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import JSON, Column, DateTime, Index
from sqlmodel import Field, SQLModel

MAX_NOTE_LEN = 500


class PlantUploadBatch(SQLModel, table=True):
    __tablename__ = "plant_upload_batches"
    __table_args__ = (Index("ix_plant_upload_expiry", "finalized_at", "created_at"),)
    id: UUID = Field(primary_key=True)
    family_id: UUID = Field(foreign_key="families.id", ondelete="CASCADE")
    plant_id: UUID = Field(foreign_key="plant_plants.id", ondelete="CASCADE")
    user_id: UUID = Field(foreign_key="users.id", ondelete="CASCADE")
    count: int
    note: str | None = Field(default=None, max_length=MAX_NOTE_LEN)
    photos: dict = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    finalized_log_id: UUID | None = Field(
        default=None, foreign_key="plant_logs.id", ondelete="SET NULL"
    )
    finalized_at: datetime | None = Field(default=None, sa_column=Column(DateTime(timezone=True)))
    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
