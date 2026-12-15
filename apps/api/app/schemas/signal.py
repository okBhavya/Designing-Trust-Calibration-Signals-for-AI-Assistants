from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Platform = Literal["chatgpt", "claude", "gemini"]
Confidence = Literal["high", "medium", "low"]
AssessmentState = Literal[
    "high", "medium", "low", "insufficient_evidence", "unavailable", "abstained"
]
AnswerHash = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class SignalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    participant_id: UUID
    platform: Platform
    answer_hash: AnswerHash
    prompt: str | None = Field(default=None, max_length=50_000)
    answer: str | None = Field(default=None, max_length=200_000)
    session_id: UUID | None = None
    metadata: dict[str, str] = Field(default_factory=dict, max_length=20)
    # The extension's local research-participation setting. The result is kept for research only
    # when this is true AND the participant's research consent is recorded on the server.
    research: bool = False

    @field_validator("metadata")
    @classmethod
    def validate_metadata(cls, value: dict[str, str]) -> dict[str, str]:
        forbidden = {"prompt", "answer", "conversation", "response", "token", "secret"}
        if any(key.lower() in forbidden for key in value):
            raise ValueError("Raw conversation and credential metadata are not accepted")
        if any(len(key) > 64 or len(item) > 256 for key, item in value.items()):
            raise ValueError("Metadata keys and values are too long")
        return value


class SentenceFlag(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    sentence_index: int = Field(ge=0, alias="sentenceIndex")
    label: str = Field(min_length=1, max_length=100)
    explanation: str | None = Field(default=None, max_length=500)
    claim_ids: list[str] = Field(default_factory=list, alias="claimIds")


class ClaimAssessment(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    claim_id: str | None = Field(default=None, alias="claimId")
    claim: str = Field(min_length=1, max_length=2_000)
    assessment: str = Field(min_length=1, max_length=100)
    confidence: Confidence
    evidence_strength: str | None = Field(default=None, alias="evidenceStrength")
    uncertainty: float | None = Field(default=None, ge=0, le=1)
    supporting_source_ids: list[str] = Field(default_factory=list, alias="supportingSourceIds")
    contradicting_source_ids: list[str] = Field(default_factory=list, alias="contradictingSourceIds")


AgentStatus = Literal["pending", "running", "completed", "failed", "timed_out"]
# What one agent's independent answer says about the checked answer, from the judge's verdicts:
# contradicts = disagrees with a key (high-materiality) claim; partially_supports = disagrees only
# with secondary claims; supports = agrees with at least one claim and disagrees with none;
# no_position = mentions none of the claims.
AgentStance = Literal["supports", "partially_supports", "contradicts", "no_position"]
VerificationStatus = Literal["verified", "partially_verified", "insufficient", "failed"]
FailureStage = Literal["claims", "comparison", "timeout"]


class AgentCheck(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    agent_id: str = Field(alias="agentId", min_length=1, max_length=40)
    status: AgentStatus
    stance: AgentStance | None = None
    # Short, user-facing reason for a failed or timed-out agent; never provider output.
    failure_reason: str | None = Field(default=None, alias="failureReason", max_length=200)
    attempts: int = Field(default=0, ge=0)
    latency_ms: int | None = Field(default=None, alias="latencyMs", ge=0)


class Verification(BaseModel):
    """How the independent agents fared. Contains no claim or answer text."""

    model_config = ConfigDict(populate_by_name=True)

    status: VerificationStatus
    agents_total: int = Field(alias="agentsTotal", ge=0)
    agents_completed: int = Field(alias="agentsCompleted", ge=0)
    min_required: int = Field(alias="minRequired", ge=0)
    agents: list[AgentCheck] = Field(default_factory=list)
    # Set when a shared step failed (claim extraction, comparison) or the deadline passed.
    failure_stage: FailureStage | None = Field(default=None, alias="failureStage")
    # Why the level is lower than the agreement score alone would give, e.g. a key claim nobody checked.
    level_cap: str | None = Field(default=None, alias="levelCap", max_length=300)


class SignalResponse(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    status: Literal["signal"] = "signal"
    confidence: Confidence | None = None
    assessment_state: AssessmentState = Field(default="abstained", alias="assessmentState")
    # None when no score is meaningful (insufficient_evidence, unavailable, abstained).
    score: float | None = Field(default=None, ge=0, le=1)
    sentence_flags: list[SentenceFlag] = Field(default_factory=list, alias="sentenceFlags")
    claim_assessments: list[ClaimAssessment] = Field(default_factory=list, alias="claimAssessments")
    explanation: str = Field(max_length=1_000)
    # Explanation for the stored copy when `explanation` quotes claim text. Never serialized.
    stored_explanation: str | None = Field(default=None, max_length=1_000, exclude=True)
    model_version: str = Field(alias="modelVersion", min_length=1, max_length=100)
    processing_latency_ms: int = Field(alias="processingLatencyMs", ge=0)
    # Per-agent outcome for agent-based providers; omitted by the others.
    verification: Verification | None = None
