"""Per-user OpenRouter chat model for GPT enhance/rewrite.

Revision ID: 0012_user_gpt_chat_model
Revises: 0011_user_gpt_chat_settings
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = "0012_user_gpt_chat_model"
down_revision = "0011_user_gpt_chat_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" not in set(inspector.get_table_names()):
        return
    cols = {c["name"] for c in inspector.get_columns("users")}
    if "gpt_chat_model" not in cols:
        op.add_column("users", sa.Column("gpt_chat_model", sa.String(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" not in set(inspector.get_table_names()):
        return
    cols = {c["name"] for c in inspector.get_columns("users")}
    if "gpt_chat_model" in cols:
        op.drop_column("users", "gpt_chat_model")
