from uuid import UUID

from sqlalchemy.orm import Session

from app.config import get_settings
from app.core.exceptions import ApiError
from app.database.models import Participant

# Two separate consents:
# - capture consent (consent_status): the participant agreed that answers may be sent to this server
#   and its LLM provider to compute the trust signal. Required for /v1/signal.
# - research consent (research_consent_status): the participant opted in to having answers' check
#   results and overlay interactions kept for research. Optional and off by default; without it
#   nothing is stored for research, and checking works exactly the same.


def get_participant(db: Session, participant_id: UUID) -> Participant:
    participant = db.get(Participant, participant_id)
    if participant is None:
        raise ApiError(404, "Participant not found")
    return participant


def require_capture_consent(db: Session, participant_id: UUID) -> Participant:
    participant = get_participant(db, participant_id)
    settings = get_settings()
    if participant.consent_status != "granted" or participant.consent_version != settings.consent_version:
        raise ApiError(403, "Current consent is required before capturing conversation data")
    return participant


def has_research_consent(participant: Participant) -> bool:
    return participant.research_consent_status == "granted"


def require_research_consent(participant: Participant) -> Participant:
    if not has_research_consent(participant):
        raise ApiError(403, "Research participation consent is required to record research data")
    return participant
