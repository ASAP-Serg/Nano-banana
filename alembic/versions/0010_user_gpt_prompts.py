"""Per-user GPT enhance / rewrite system prompts.

Revision ID: 0010_user_gpt_prompts
Revises: 0009_discord_username_tags
Create Date: 2026-11-30
"""
from alembic import op
import sqlalchemy as sa

revision = "0010_user_gpt_prompts"
down_revision = "0009_discord_username_tags"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" not in set(inspector.get_table_names()):
        return
    cols = {c["name"] for c in inspector.get_columns("users")}
    if "gpt_enhance_system" not in cols:
        op.add_column("users", sa.Column("gpt_enhance_system", sa.Text(), nullable=True))
    if "gpt_rewrite_system" not in cols:
        op.add_column("users", sa.Column("gpt_rewrite_system", sa.Text(), nullable=True))


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "users" not in set(inspector.get_table_names()):
        return
    cols = {c["name"] for c in inspector.get_columns("users")}
    if "gpt_rewrite_system" in cols:
        op.drop_column("users", "gpt_rewrite_system")
    if "gpt_enhance_system" in cols:
        op.drop_column("users", "gpt_enhance_system")
