from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.core.auth import AuthenticatedSession, require_session
from app.core.security import validate_participant_id
from app.database.connection import get_db
from app.database.models import LiveSignal, Participant, SignalEvent
from app.schemas.consent import (
    ConsentRequest,
    ConsentResponse,
    ResearchConsentRequest,
    ResearchConsentResponse,
)
from app.services.consent_service import get_participant

router = APIRouter(prefix="/v1")


def _same_participant(session: AuthenticatedSession, participant_id: UUID) -> None:
    if session.participant_id != participant_id:
        raise HTTPException(status_code=403, detail="Participant does not match authenticated session")


@router.post("/consent", response_model=ConsentResponse)
def record_consent(
    request: ConsentRequest,
    session: AuthenticatedSession = Depends(require_session),
    db: Session = Depends(get_db),
) -> ConsentResponse:
    _same_participant(session, request.participant_id)
    participant_id = validate_participant_id(request.participant_id)
    participant = db.get(Participant, participant_id)
    if participant is None:
        participant = Participant(id=participant_id)
        db.add(participant)
    participant.consent_version = request.consent_version
    participant.consent_status = request.status
    db.commit()
    return ConsentResponse(
        participant_id=participant.id,
        consent_version=request.consent_version,
        status=participant.consent_status,
    )


def _research_response(participant: Participant, deleted: int = 0) -> ResearchConsentResponse:
    return ResearchConsentResponse(
        participant_id=participant.id,
        status=participant.research_consent_status,
        consent_version=participant.research_consent_version,
        updated_at=participant.research_consent_updated_at,
        deleted_records=deleted,
    )


@router.get("/research-consent/{participant_id}", response_model=ResearchConsentResponse)
def read_research_consent(
    participant_id: UUID,
    session: AuthenticatedSession = Depends(require_session),
    db: Session = Depends(get_db),
) -> ResearchConsentResponse:
    _same_participant(session, participant_id)
    return _research_response(get_participant(db, participant_id))


@router.post("/research-consent", response_model=ResearchConsentResponse)
def record_research_consent(
    request: ResearchConsentRequest,
    session: AuthenticatedSession = Depends(require_session),
    db: Session = Depends(get_db),
) -> ResearchConsentResponse:
    """Opt in to or withdraw from research participation. Takes effect for every later request."""
    _same_participant(session, request.participant_id)
    participant = get_participant(db, request.participant_id)
    participant.research_consent_status = request.status
    participant.research_consent_version = request.consent_version
    participant.research_consent_updated_at = datetime.now(timezone.utc)
    deleted = 0
    if request.status == "withdrawn" and request.delete_collected:
        # Research records only: the participant, their sessions and their capture consent stay.
        for model in (LiveSignal, SignalEvent):
            deleted += db.execute(delete(model).where(model.participant_id == participant.id)).rowcount or 0
    db.commit()
    return _research_response(participant, deleted)
