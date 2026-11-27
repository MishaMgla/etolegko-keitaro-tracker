"""Начальная схема: все таблицы из docs/implementation/02-data-model.md.

Revision ID: 0001_initial
Revises:
Create Date: 2026-11-27

"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0001_initial"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Миграция не импортирует код приложения: она должна остаться такой же, когда модели изменятся.
def _text(name: str, *, nullable: bool = False) -> sa.Column[str]:
    return sa.Column(name, sa.Text(), nullable=nullable)


def _integer(name: str, *, nullable: bool = False) -> sa.Column[int]:
    return sa.Column(name, sa.Integer(), nullable=nullable)


def _flag(name: str) -> sa.Column[bool]:
    return sa.Column(name, sa.Boolean(), nullable=False, server_default=sa.text("0"))


def _moment(name: str, *, nullable: bool = False) -> sa.Column[str]:
    # app.db_types.UTCDateTime: ISO-строка фиксированной длины.
    return sa.Column(name, sa.String(length=27), nullable=nullable)


def _json(name: str, *, nullable: bool = False) -> sa.Column[object]:
    return sa.Column(name, sa.JSON(), nullable=nullable)


def _stream_fk(table: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["stream_id"], ["streams.id"], name=f"fk_{table}_stream_id_streams", ondelete="CASCADE"
    )


def upgrade() -> None:
    op.create_table(
        "meta",
        _text("key"),
        _text("value"),
        sa.PrimaryKeyConstraint("key", name="pk_meta"),
    )

    op.create_table(
        "offers",
        _integer("id"),
        _text("name"),
        _text("name_lc"),
        sa.Column("countries", sa.JSON(), nullable=False, server_default=sa.text("'[]'")),
        _text("state"),
        _moment("synced_at"),
        sa.PrimaryKeyConstraint("id", name="pk_offers"),
    )
    op.create_index("ix_offers_name_lc", "offers", ["name_lc"])

    op.create_table(
        "campaigns",
        _integer("id"),
        _text("name"),
        _text("alias"),
        _text("domain_url", nullable=True),
        _text("url", nullable=True),
        _integer("domain_id", nullable=True),
        _integer("group_id", nullable=True),
        _integer("traffic_source_id", nullable=True),
        _text("state", nullable=True),
        _flag("created_via_wrapper"),
        _json("geo", nullable=True),
        _flag("synced"),
        _moment("fetched_at", nullable=True),
        _moment("listed_at"),
        _flag("deleted_in_keitaro"),
        sa.PrimaryKeyConstraint("id", name="pk_campaigns"),
    )

    op.create_table(
        "streams",
        _integer("id"),
        _integer("campaign_id"),
        _text("name"),
        _integer("position"),
        _text("schema"),
        _text("type"),
        _text("keitaro_state"),
        _flag("has_duplicates"),
        _flag("invalid_remote_state"),
        _flag("normalize_pending"),
        _flag("deleted_in_keitaro"),
        _moment("fetched_at"),
        _moment("last_pushed_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_streams"),
        sa.ForeignKeyConstraint(
            ["campaign_id"],
            ["campaigns.id"],
            name="fk_streams_campaign_id_campaigns",
            ondelete="CASCADE",
        ),
    )
    op.create_index("ix_streams_campaign_id_position", "streams", ["campaign_id", "position"])

    op.create_table(
        "stream_offers",
        _integer("id"),
        _integer("stream_id"),
        _integer("offer_id"),
        _text("offer_name"),
        _integer("sort_order"),
        _text("status"),
        _integer("share"),
        _flag("pinned"),
        _text("base_status"),
        _integer("base_share"),
        _flag("base_pinned"),
        _integer("keitaro_binding_id", nullable=True),
        _moment("updated_at"),
        sa.PrimaryKeyConstraint("id", name="pk_stream_offers"),
        _stream_fk("stream_offers"),
        sa.UniqueConstraint("stream_id", "offer_id", name="uq_stream_offers_stream_id_offer_id"),
        sa.UniqueConstraint("stream_id", "sort_order", name="uq_stream_offers_stream_id_sort_order"),
        sa.CheckConstraint("status IN ('active', 'removed', 'disabled')", name="ck_stream_offers_status"),
        sa.CheckConstraint(
            "base_status IN ('active', 'removed', 'disabled', 'none')",
            name="ck_stream_offers_base_status",
        ),
        sa.CheckConstraint("share BETWEEN 0 AND 100", name="ck_stream_offers_share_range"),
        sa.CheckConstraint("base_share BETWEEN 0 AND 100", name="ck_stream_offers_base_share_range"),
        sa.CheckConstraint(
            "NOT (status IN ('removed', 'disabled') AND pinned)",
            name="ck_stream_offers_inactive_not_pinned",
        ),
        sa.CheckConstraint(
            "NOT (base_status IN ('removed', 'disabled') AND base_pinned)",
            name="ck_stream_offers_base_inactive_not_pinned",
        ),
        sa.CheckConstraint("status != 'removed' OR share = 0", name="ck_stream_offers_removed_zero_share"),
        sa.CheckConstraint(
            "base_status NOT IN ('removed', 'none') OR base_share = 0",
            name="ck_stream_offers_base_absent_zero_share",
        ),
        sqlite_autoincrement=True,
    )

    op.create_table(
        "stream_pushes",
        _integer("id"),
        _integer("stream_id"),
        _text("status"),
        _json("snapshot"),
        _flag("outcome_unknown"),
        _moment("ambiguous_at", nullable=True),
        sa.Column("put_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        _text("error_code", nullable=True),
        _text("error_detail", nullable=True),
        _json("error_context", nullable=True),
        _text("request_id"),
        _moment("created_at"),
        _moment("finished_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_stream_pushes"),
        _stream_fk("stream_pushes"),
        sa.CheckConstraint(
            "status IN ('pending', 'confirmed', 'failed', 'conflict')", name="ck_stream_pushes_status"
        ),
    )
    op.create_index(
        "ux_pushes_pending",
        "stream_pushes",
        ["stream_id"],
        unique=True,
        sqlite_where=sa.text("status = 'pending'"),
    )

    op.create_table(
        "stream_events",
        _integer("id"),
        _integer("stream_id"),
        _text("kind"),
        _text("scope"),
        _integer("offer_id", nullable=True),
        _json("shares_before", nullable=True),
        _json("shares_after", nullable=True),
        _json("details", nullable=True),
        _text("request_id", nullable=True),
        _moment("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_stream_events"),
        _stream_fk("stream_events"),
        sa.CheckConstraint(
            "kind IN ('add', 'remove', 'restore', 'pin', 'unpin', 'normalize', 'cancel', 'push', "
            "'external_change')",
            name="ck_stream_events_kind",
        ),
        sa.CheckConstraint("scope IN ('draft', 'published')", name="ck_stream_events_scope"),
    )
    op.create_index("ix_stream_events_stream_id_id", "stream_events", ["stream_id", sa.text("id DESC")])

    op.create_table(
        "operation_log",
        _integer("id"),
        _text("kind"),
        _integer("campaign_id", nullable=True),
        _integer("stream_id", nullable=True),
        _flag("ok"),
        _text("request_id", nullable=True),
        _json("details", nullable=True),
        _moment("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_operation_log"),
        sa.CheckConstraint(
            "kind IN ('create', 'rollback', 'push', 'push_recovery', 'conflict')",
            name="ck_operation_log_kind",
        ),
    )
    op.create_index("ix_operation_log_created_at", "operation_log", ["created_at"])

    op.create_table(
        "error_events",
        _integer("id"),
        _text("source"),
        _text("level"),
        _text("message"),
        _text("stack", nullable=True),
        _text("fingerprint"),
        sa.Column("count", sa.Integer(), nullable=False, server_default=sa.text("1")),
        _text("request_id", nullable=True),
        _text("path", nullable=True),
        _text("user_agent", nullable=True),
        _json("context", nullable=True),
        _moment("created_at"),
        sa.PrimaryKeyConstraint("id", name="pk_error_events"),
        sa.CheckConstraint("source IN ('backend', 'frontend')", name="ck_error_events_source"),
        sa.CheckConstraint("length(CAST(message AS BLOB)) <= 4096", name="ck_error_events_message_len"),
        sa.CheckConstraint(
            "stack IS NULL OR length(CAST(stack AS BLOB)) <= 4096", name="ck_error_events_stack_len"
        ),
    )
    op.create_index("ix_error_events_fingerprint", "error_events", ["fingerprint"])
    op.create_index("ix_error_events_request_id", "error_events", ["request_id"])
    op.create_index("ix_error_events_created_at", "error_events", ["created_at"])


def downgrade() -> None:
    # Дочерние таблицы раньше родительских; индексы удаляются вместе с таблицами.
    for table in (
        "error_events",
        "operation_log",
        "stream_events",
        "stream_pushes",
        "stream_offers",
        "streams",
        "campaigns",
        "offers",
        "meta",
    ):
        op.drop_table(table)
