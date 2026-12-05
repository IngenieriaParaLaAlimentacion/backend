"""merge measurement assessment and block revocation heads

Revision ID: 7ca00a88600e
Revises: 52d8a6cb37a1, b7f2e4c9a613
Create Date: 2026-12-05 09:41:16.956137

"""

from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = "7ca00a88600e"
down_revision: Union[str, Sequence[str], None] = ("52d8a6cb37a1", "b7f2e4c9a613")
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
