"""Research participation consent, separate from the consent to have answers checked.

Adds participants.research_consent_status (not_granted | granted | withdrawn, default not_granted),
research_consent_version and research_consent_updated_at.

Backfill: participants who enrolled through the study harness (condition baseline, A or C) with
their consent currently granted agreed to the study's research consent form, so they start as
"granted" with that form's version. Everyone else, including every extension participant, starts as
"not_granted": research participation is never switched on for them by this migration.
"""

from collections.abc import Sequence
from typing import Union

from alembic import op
import sqlalchemy as sa

revision: str = "0003_research_consent"
down_revision: Union[str, Sequence[str], None] = "0002_study_trials"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

STUDY_CONDITIONS = ("baseline", "A", "C")


def upgrade() -> None:
    with op.batch_alter_table("participants") as batch:
        batch.add_column(
            sa.Column("research_consent_status", sa.String(20), nullable=False, server_default="not_granted")
        )
        batch.add_column(sa.Column("research_consent_version", sa.String(100), nullable=True))
        batch.add_column(sa.Column("research_consent_updated_at", sa.DateTime(timezone=True), nullable=True))
    op.execute(
        sa.text(
            "UPDATE participants SET research_consent_status = 'granted', "
            "research_consent_version = consent_version, research_consent_updated_at = CURRENT_TIMESTAMP "
            "WHERE consent_status = 'granted' AND condition IN ('baseline', 'A', 'C')"
        )
    )


def downgrade() -> None:
    with op.batch_alter_table("participants") as batch:
        batch.drop_column("research_consent_updated_at")
        batch.drop_column("research_consent_version")
        batch.drop_column("research_consent_status")
