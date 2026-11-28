"""Admin accounts (platform step 12, docs/platform/12-admin-accounts.md): one account for the app and /admin.

- users.totp_confirmed: the authenticator was set up and confirmed with a code (admins created by the old command
  already have a key: true for them).
- users.must_change_password: a welcome password set by the root admin; changed at the first /admin visit.
- sessions.admin_verified: the 6-digit code was entered in this session; only then is an admin account an admin.

Revision ID: 0011_admin_accounts
Revises: 0010_vin_lookups
Create Date: 2026-11-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0011_admin_accounts"
down_revision = "0010_vin_lookups"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("totp_confirmed", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("must_change_password", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("sessions", sa.Column("admin_verified", sa.Boolean, nullable=False, server_default=sa.false()))
    op.execute("UPDATE users SET totp_confirmed = true WHERE role = 'admin' AND totp_secret IS NOT NULL")


def downgrade() -> None:
    op.drop_column("sessions", "admin_verified")
    op.drop_column("users", "must_change_password")
    op.drop_column("users", "totp_confirmed")
