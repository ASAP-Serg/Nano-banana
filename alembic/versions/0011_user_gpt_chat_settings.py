"""Per-user GPT chat temperature / max_tokens.

Revision ID: 0011_user_gpt_chat_settings
Revises: 0010_user_gpt_prompts
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = "0011_user_gpt_chat_settings"
down_revision = "0010_user_gpt_prompts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" not in set(inspector.get_table_names()):
        return
    cols = {c["name"] for c in inspector.get_columns("users")}
    if "gpt_enhance_temperature" not in cols:
        op.add_column("users", sa.Column("gpt_enhance_temperature", sa.Float(), nullable=True))
    if "gpt_rewrite_temperature" not in cols:
        op.add_column("users", sa.Column("gpt_rewrite_temperature", sa.Float(), nullable=True))
    if "gpt_enhance_max_tokens" not in cols:
        op.add_column("users", sa.Column("gpt_enhance_max_tokens", sa.Integer(), nullable=True))
    if "gpt_rewrite_max_tokens" not in cols:
        op.add_column("users", sa.Column("gpt_rewrite_max_tokens", sa.Integer(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" not in set(inspector.get_table_names()):
        return
    cols = {c["name"] for c in inspector.get_columns("users")}
    for name in (
        "gpt_rewrite_max_tokens",
        "gpt_enhance_max_tokens",
        "gpt_rewrite_temperature",
        "gpt_enhance_temperature",
    ):
        if name in cols:
            op.drop_column("users", name)
