"""ORM-модели. Физическая схема — `docs/implementation/02-data-model.md`.

Связи объявлены только от дочерней строки к родительской: они задают порядок INSERT/DELETE внутри одного
flush. Ленивая загрузка запрещена (`lazy="raise"`) — данные читаются явными запросами из `app.queries`.
Каскадное удаление выполняет сама БД (`ON DELETE CASCADE`).
"""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.db_types import UTCDateTime

NAMING_CONVENTION = {
    "pk": "pk_%(table_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
}

# `none_as_null`: Python None становится SQL NULL (а не JSON-строкой `null`), поэтому NOT NULL работает.
_JSON = JSON(none_as_null=True)


def _flag() -> Mapped[bool]:
    return mapped_column(Boolean, default=False, server_default=text("0"))


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class Meta(Base):
    __tablename__ = "meta"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text)


class Offer(Base):
    """Кэш каталога офферов."""

    __tablename__ = "offers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(Text)
    name_lc: Mapped[str] = mapped_column(Text, index=True)
    countries: Mapped[list[str]] = mapped_column(_JSON, default=list, server_default=text("'[]'"))
    state: Mapped[str] = mapped_column(Text)
    synced_at: Mapped[datetime] = mapped_column(UTCDateTime)


class Campaign(Base):
    __tablename__ = "campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    name: Mapped[str] = mapped_column(Text)
    alias: Mapped[str] = mapped_column(Text)
    domain_url: Mapped[str | None] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    domain_id: Mapped[int | None] = mapped_column(Integer)
    group_id: Mapped[int | None] = mapped_column(Integer)
    traffic_source_id: Mapped[int | None] = mapped_column(Integer)
    state: Mapped[str | None] = mapped_column(Text)
    created_via_wrapper: Mapped[bool] = _flag()
    geo: Mapped[list[str] | None] = mapped_column(_JSON)
    synced: Mapped[bool] = _flag()
    fetched_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    listed_at: Mapped[datetime] = mapped_column(UTCDateTime)
    deleted_in_keitaro: Mapped[bool] = _flag()


class Stream(Base):
    __tablename__ = "streams"
    __table_args__ = (Index("ix_streams_campaign_id_position", "campaign_id", "position"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("campaigns.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer)
    schema: Mapped[str] = mapped_column(Text)
    type: Mapped[str] = mapped_column(Text)
    keitaro_state: Mapped[str] = mapped_column(Text)
    has_duplicates: Mapped[bool] = _flag()
    invalid_remote_state: Mapped[bool] = _flag()
    normalize_pending: Mapped[bool] = _flag()
    deleted_in_keitaro: Mapped[bool] = _flag()
    fetched_at: Mapped[datetime] = mapped_column(UTCDateTime)
    last_pushed_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    campaign: Mapped[Campaign] = relationship(lazy="raise")


class StreamOffer(Base):
    """Привязка оффера к потоку: черновик (`status`, `share`, `pinned`) и база последнего синка."""

    __tablename__ = "stream_offers"
    __table_args__ = (
        UniqueConstraint("stream_id", "offer_id"),
        UniqueConstraint("stream_id", "sort_order"),
        CheckConstraint("status IN ('active', 'removed', 'disabled')", name="ck_stream_offers_status"),
        CheckConstraint(
            "base_status IN ('active', 'removed', 'disabled', 'none')",
            name="ck_stream_offers_base_status",
        ),
        CheckConstraint("share BETWEEN 0 AND 100", name="ck_stream_offers_share_range"),
        CheckConstraint("base_share BETWEEN 0 AND 100", name="ck_stream_offers_base_share_range"),
        CheckConstraint(
            "NOT (status IN ('removed', 'disabled') AND pinned)",
            name="ck_stream_offers_inactive_not_pinned",
        ),
        CheckConstraint(
            "NOT (base_status IN ('removed', 'disabled') AND base_pinned)",
            name="ck_stream_offers_base_inactive_not_pinned",
        ),
        CheckConstraint("status != 'removed' OR share = 0", name="ck_stream_offers_removed_zero_share"),
        CheckConstraint(
            "base_status NOT IN ('removed', 'none') OR base_share = 0",
            name="ck_stream_offers_base_absent_zero_share",
        ),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stream_id: Mapped[int] = mapped_column(ForeignKey("streams.id", ondelete="CASCADE"))
    # Без FK на offers: архивная привязка живёт, даже если оффер пропал из каталога.
    offer_id: Mapped[int] = mapped_column(Integer)
    offer_name: Mapped[str] = mapped_column(Text)
    sort_order: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text)
    share: Mapped[int] = mapped_column(Integer)
    pinned: Mapped[bool] = _flag()
    base_status: Mapped[str] = mapped_column(Text)
    base_share: Mapped[int] = mapped_column(Integer)
    base_pinned: Mapped[bool] = _flag()
    keitaro_binding_id: Mapped[int | None] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime)

    stream: Mapped[Stream] = relationship(lazy="raise")


class StreamPush(Base):
    """Попытка публикации потока."""

    __tablename__ = "stream_pushes"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'failed', 'conflict')", name="ck_stream_pushes_status"
        ),
        # Не больше одной незавершённой публикации на поток.
        Index("ux_pushes_pending", "stream_id", unique=True, sqlite_where=text("status = 'pending'")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stream_id: Mapped[int] = mapped_column(ForeignKey("streams.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(Text)
    snapshot: Mapped[dict[str, Any]] = mapped_column(_JSON)
    outcome_unknown: Mapped[bool] = _flag()
    ambiguous_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    put_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    error_code: Mapped[str | None] = mapped_column(Text)
    error_detail: Mapped[str | None] = mapped_column(Text)
    error_context: Mapped[dict[str, Any] | None] = mapped_column(_JSON)
    request_id: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime)

    stream: Mapped[Stream] = relationship(lazy="raise")


class StreamEvent(Base):
    """История изменений потока."""

    __tablename__ = "stream_events"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('add', 'remove', 'restore', 'pin', 'unpin', 'normalize', 'cancel', 'push', "
            "'external_change')",
            name="ck_stream_events_kind",
        ),
        CheckConstraint("scope IN ('draft', 'published')", name="ck_stream_events_scope"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    stream_id: Mapped[int] = mapped_column(ForeignKey("streams.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    scope: Mapped[str] = mapped_column(Text)
    offer_id: Mapped[int | None] = mapped_column(Integer)
    # Ключи — ID офферов; после чтения из JSON они строки.
    shares_before: Mapped[dict[str, int] | None] = mapped_column(_JSON)
    shares_after: Mapped[dict[str, int] | None] = mapped_column(_JSON)
    details: Mapped[dict[str, Any] | None] = mapped_column(_JSON)
    request_id: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime)

    stream: Mapped[Stream] = relationship(lazy="raise")


Index("ix_stream_events_stream_id_id", StreamEvent.stream_id, StreamEvent.id.desc())


class OperationLog(Base):
    __tablename__ = "operation_log"
    __table_args__ = (
        CheckConstraint(
            "kind IN ('create', 'rollback', 'push', 'push_recovery', 'conflict')",
            name="ck_operation_log_kind",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    kind: Mapped[str] = mapped_column(Text)
    campaign_id: Mapped[int | None] = mapped_column(Integer)
    stream_id: Mapped[int | None] = mapped_column(Integer)
    ok: Mapped[bool] = _flag()
    request_id: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any] | None] = mapped_column(_JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)


class ErrorEvent(Base):
    """Одно вхождение ошибки бэкенда или фронта."""

    __tablename__ = "error_events"
    __table_args__ = (
        CheckConstraint("source IN ('backend', 'frontend')", name="ck_error_events_source"),
        # Лимит 4 КБ — в байтах: length() от TEXT считал бы символы.
        CheckConstraint("length(CAST(message AS BLOB)) <= 4096", name="ck_error_events_message_len"),
        CheckConstraint(
            "stack IS NULL OR length(CAST(stack AS BLOB)) <= 4096", name="ck_error_events_stack_len"
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(Text)
    level: Mapped[str] = mapped_column(Text)
    message: Mapped[str] = mapped_column(Text)
    stack: Mapped[str | None] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(Text, index=True)
    count: Mapped[int] = mapped_column(Integer, default=1, server_default=text("1"))
    request_id: Mapped[str | None] = mapped_column(Text, index=True)
    path: Mapped[str | None] = mapped_column(Text)
    user_agent: Mapped[str | None] = mapped_column(Text)
    context: Mapped[dict[str, Any] | None] = mapped_column(_JSON)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, index=True)
