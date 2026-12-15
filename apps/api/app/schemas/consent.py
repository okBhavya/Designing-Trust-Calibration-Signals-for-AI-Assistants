from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participant_id: UUID
    consent_version: str = Field(min_length=1, max_length=100)
    status: Literal["granted", "withdrawn"]


class ConsentResponse(BaseModel):
    participant_id: UUID
    consent_version: str
    status: str


ResearchConsentStatus = Literal["not_granted", "granted", "withdrawn"]


class ResearchConsentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participant_id: UUID
    # Version of the research consent text the participant was shown.
    consent_version: str = Field(min_length=1, max_length=100)
    status: Literal["granted", "withdrawn"]
    # With "withdrawn": also delete the research records already kept for this participant.
    delete_collected: bool = False


class ResearchConsentResponse(BaseModel):
    participant_id: UUID
    status: ResearchConsentStatus
    consent_version: str | None
    updated_at: datetime | None
    # Research records deleted by this request (withdrawal with delete_collected only).
    deleted_records: int = 0
