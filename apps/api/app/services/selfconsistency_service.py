"""Self-consistency reliability provider.

An LLM extracts the answer's checkable claims while k independent agents answer the same prompt;
one judge call then records whether each agent's answer supports, contradicts or omits each claim.

Each agent runs on its own: it has its own timeout and a bounded retry for transient provider
errors, and an agent that fails, times out or returns an empty answer is reported as such and left
out of the comparison instead of failing the whole check or counting as a silent "not mentioned".
Fewer than `selfconsistency_min_samples` completed agents means no level is given at all.

A claim mentioned (supported or contradicted) by fewer than MIN_MENTIONS agents is
"not_addressed": it is reported but neither flagged nor scored. Otherwise its support is
supported / mentions. The answer's score is the support of its weakest addressed
high-materiality claim (else the weakest addressed claim); with no addressed claim the
answer is insufficient_evidence. A "high" score is lowered to "medium" when the evidence behind
it is thin (see `classify`).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import math
import random
import re
from collections import Counter
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Awaitable, Callable, Literal, Sequence

from pydantic import BaseModel, ConfigDict, Field

from app.config import Settings, get_settings
from app.schemas.signal import (
    AgentCheck,
    AgentStance,
    AgentStatus,
    ClaimAssessment,
    FailureStage,
    SentenceFlag,
    SignalRequest,
    SignalResponse,
    Verification,
)
from app.services.llm_client import AnthropicLLMClient, LLMClient, LLMResult, LLMUnavailableError
from app.services.reliability_service import Sentence, _normalize, normalize_answer
from app.services.signal_service import SignalProvider

logger = logging.getLogger("calibrai.selfconsistency")

# v2: claim grounding + refusal detection. v3: per-agent status and quorum, contradiction check,
# evidence caps on "high".
MODEL_VERSION_PREFIX = "selfconsistency-v3"
REFUSAL_REASON = "The assistant didn't give a checkable answer."
MAX_CLAIMS = 8
MIN_MENTIONS = 2
MATERIALITY_ORDER = {"high": 0, "medium": 1, "low": 2}
Materiality = Literal["high", "medium", "low"]
Verdict = Literal["supported", "contradicted", "not_mentioned"]

# Backoff between attempts of one call: base * 2^(attempt-1) (or the provider's retry-after),
# capped, plus jitter so parallel agents do not retry in lockstep.
RETRY_BASE_SECONDS = 0.5
RETRY_MAX_SECONDS = 4.0
RETRY_JITTER_SECONDS = 0.25

# User-facing reasons for an agent that did not complete. Never contains provider output.
FAILURE_REASONS: dict[str, str] = {
    "rate_limited": "Rate-limited by the AI provider",
    "overloaded": "The AI provider was overloaded",
    "server_error": "The AI provider returned an error",
    "connection": "Could not reach the AI provider",
    "refused": "The model declined to answer",
    "truncated": "Its output was cut off",
    "auth": "The AI provider rejected the request",
    "bad_request": "The AI provider rejected the request",
    "not_configured": "Checking is not configured",
    "other": "The request to the AI provider failed",
    "empty_response": "Returned an empty answer",
    "unreadable": "Its answer could not be compared (unreadable verdicts)",
    "comparison_failed": "Its answer could not be compared",
    "deadline": "Still running when the check's time limit was reached",
    "cancelled": "Stopped because the check could not continue",
}

STAGE_EXPLANATIONS: dict[str, str] = {
    "claims": "The answer's claims could not be extracted, so no check could be compared.",
    "comparison": "The checks finished, but comparing them with the answer failed.",
    "timeout": "Consistency evaluation timed out.",
}


class MalformedOutputError(ValueError):
    """The model's JSON could not be parsed or validated, even after a retry."""


# --- LLM output models -----------------------------------------------------------------


class ExtractedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim: str = Field(min_length=1, max_length=2_000)
    sentence_indices: list[int] = Field(min_length=1)
    materiality: Materiality


class Extraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answer_type: Literal["factual", "code_only", "creative", "small_talk"]
    refusal: bool = False
    claims: list[ExtractedClaim]


class JudgedClaim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claim_index: int = Field(ge=0)
    verdicts: list[Verdict]


class Judgement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    claims: list[JudgedClaim]


EXTRACTION_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "answer_type": {"type": "string", "enum": ["factual", "code_only", "creative", "small_talk"]},
        "refusal": {"type": "boolean"},
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim": {"type": "string"},
                    "sentence_indices": {"type": "array", "items": {"type": "integer"}},
                    "materiality": {"type": "string", "enum": ["high", "medium", "low"]},
                },
                "required": ["claim", "sentence_indices", "materiality"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["answer_type", "refusal", "claims"],
    "additionalProperties": False,
}

JUDGE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "claim_index": {"type": "integer"},
                    "verdicts": {
                        "type": "array",
                        "items": {"type": "string", "enum": ["supported", "contradicted", "not_mentioned"]},
                    },
                },
                "required": ["claim_index", "verdicts"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["claims"],
    "additionalProperties": False,
}

EXTRACT_SYSTEM = """You identify the checkable factual claims in an AI assistant's answer. You receive the user's question and the answer split into numbered sentences.

First classify the answer:
- "factual": it states facts that could be checked against the world.
- "code_only": it is essentially code or commands, with no factual claims beyond the code itself.
- "creative": fiction, poetry, brainstorming or other invented content.
- "small_talk": greetings, thanks or other chit-chat.

Set "refusal" to true when the answer mainly declines, says it does not know, or says it cannot verify the answer, instead of committing to an answer to the question. A hedged answer that still commits to an answer ("I believe it was X") is not a refusal.

For a factual answer, list up to 8 distinct claims a careful reader could verify: names, numbers, dates, causes, definitions, attributions. Skip opinions, advice, hedged speculation and restatements of the question. Never extract claims about the assistant itself (what it knows, is unsure of, can or cannot verify, or offers to do), and skip suggestions to check other sources. Write each claim as one short self-contained sentence and cite the indices of the sentences it comes from. Rate materiality by how much the answer depends on the claim: "high" if the answer is wrong or misleading when the claim is wrong, "medium" if it matters but is secondary, "low" for incidental detail.

For any other answer type, return an empty claims list."""

# Appended to EXTRACT_SYSTEM for the one retry after a claim fails the grounding check.
STRICT_EXTRACT_SUFFIX = """

Restate only what each sentence says. Do not add any name, number or date that the cited sentences or the question do not contain, and keep the answer's own figures even if you believe they are wrong."""

SAMPLE_SYSTEM = "You are a helpful assistant. Answer the user's question."

JUDGE_SYSTEM = """You compare claims against independent answers to the same question.

For each claim and each answer, choose one verdict:
- "supported": the answer states or clearly implies the claim.
- "contradicted": the answer states something incompatible with the claim.
- "not_mentioned": the answer does not address the claim.

Judge each answer only by what it says; do not use your own knowledge to decide whether a claim is true. Return one row per claim, using its claim_index, with exactly one verdict per answer in answer order."""

# A single judge pass sometimes reads a difference in wording as a contradiction, e.g. "absorbs more
# strongly at the red end" against "does not absorb red light strongly". Every "contradicted" verdict
# is therefore checked once more; it stands only if this second look confirms a real conflict.
CONFIRM_SYSTEM = """You double-check apparent contradictions between claims and independent answers to the same question.

Each check names a claim and one answer that an earlier pass marked as contradicting it. For each check, quote the sentence of that answer that seems to conflict with the claim, then decide whether the claim and that sentence could both be true at the same time.

They can both be true when the difference is only in wording, emphasis, detail or framing; for example, "X is weak overall" and "X is stronger at A than at B" can both be true. Set both_can_be_true to false only when accepting the answer's sentence means the claim must be false.

Judge only by what the answer says; do not use your own knowledge to decide whether the claim is true. Return one result per check, using its check_index."""

CONFIRM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "checks": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "check_index": {"type": "integer"},
                    "conflicting_quote": {"type": "string"},
                    "both_can_be_true": {"type": "boolean"},
                },
                "required": ["check_index", "conflicting_quote", "both_can_be_true"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["checks"],
    "additionalProperties": False,
}


# --- Claim grounding (no LLM call) ----------------------------------------------------------

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
_WORD = re.compile(r"\w[\w'\u2019-]*")
# Capitalized words that are not proper nouns (sentence starts, pronouns, determiners).
_NOT_PROPER = frozenset(
    """a an the it its this that these those he she his her him they their them we our you your i
    in on at for of and or but as by with from to into onto after before during when while where which
    who whom whose what why how there here some many most all both each every no not one if so than
    then also however according approximately about around nearly over under yes
    i'm i've i'd i'll""".split()
)


def _numbers(text: str) -> set[str]:
    return {match.group().replace(",", "") for match in _NUMBER.finditer(text)}


def _proper_nouns(text: str) -> list[str]:
    nouns = []
    for match in _WORD.finditer(text):
        word = re.sub(r"['\u2019]s$", "", match.group()).strip("'\u2019-")
        if len(word) > 1 and word[0].isupper() and not word[0].isdigit() and word.lower() not in _NOT_PROPER:
            nouns.append(word)
    return nouns


def ungrounded_terms(claim: str, source_sentences: str, question: str, answer: str) -> list[str]:
    """Numbers and proper nouns in `claim` that the answer did not state.

    Numbers (including years) must appear in the claim's own source sentences or the question.
    Proper nouns may also come from elsewhere in the answer, so a claim can name what "it" refers to.
    """
    allowed_numbers = _numbers(source_sentences) | _numbers(question)
    missing = [number for number in sorted(_numbers(claim)) if number not in allowed_numbers]
    context = f"{answer}\n{question}"
    for noun in _proper_nouns(claim):
        if not re.search(rf"(?<!\w){re.escape(noun)}(?!\w)", context, re.IGNORECASE) and noun not in missing:
            missing.append(noun)
    return missing


# --- Refusal detection (no LLM call) --------------------------------------------------------

_REFUSAL = re.compile(
    r"\b(i'?m not (sure|certain|able to)|i am not (sure|certain|able to)|i'?m unable to|i am unable to"
    r"|i (can'?t|cannot|can not|couldn'?t|could not|don'?t|do not|won'?t|will not) "
    r"(verify|confirm|find|say|know|recall|determine|be sure|be certain|provide|answer|guess|want to guess)"
    r"|i don'?t have (reliable|enough|any|accurate|specific|verified) (information|data|details|sources?)"
    r"|no reliable (information|records?|sources?))\b",
    re.IGNORECASE,
)
_ASSIST = re.compile(
    r"\b(if you (can )?(tell|share|give|let)|let me know|i can help|i'?d be happy to|happy to help"
    r"|(official|reliable|authoritative) (website|site|sources?|records?)|collection records?"
    r"|you (could|can|may|might|should) (check|consult|look|search|verify|try)"
    r"|(check|verify|consult) (with|the|an?|their|official)|look (it )?up|would (also )?(list|have|show|record))\b",
    re.IGNORECASE,
)


def looks_like_refusal(sentences: tuple[Sentence, ...], question: str) -> bool:
    """True when the answer only declines: it opens with a refusal or uncertainty statement, every
    sentence declines or points elsewhere, and no sentence adds a name or number the question lacks
    (so a hedged answer that still commits, "I believe it was X", is left to the extraction)."""
    prose = [sentence.text.replace("\u2019", "'") for sentence in sentences if not sentence.is_code and sentence.text]
    if not prose or not _REFUSAL.search(prose[0]):
        return False
    if not all(_REFUSAL.search(text) or _ASSIST.search(text) for text in prose):
        return False
    return not any(ungrounded_terms(text, question, question, question) for text in prose)


# --- Scoring (pure, unit-tested) ----------------------------------------------------------


@dataclass(frozen=True)
class ClaimConsistency:
    claim_id: str
    text: str
    sentence_indices: tuple[int, ...]
    materiality: Materiality
    verdicts: tuple[Verdict, ...]
    # The agent behind each verdict ("sample-N"); empty means sample-1..k in order.
    agent_ids: tuple[str, ...] = ()

    def agent_id(self, index: int) -> str:
        return self.agent_ids[index] if self.agent_ids else f"sample-{index + 1}"

    @property
    def supported(self) -> int:
        return sum(verdict == "supported" for verdict in self.verdicts)

    @property
    def contradicted(self) -> int:
        return sum(verdict == "contradicted" for verdict in self.verdicts)

    @property
    def mentions(self) -> int:
        return self.supported + self.contradicted

    @property
    def addressed(self) -> bool:
        return self.mentions >= MIN_MENTIONS

    @property
    def support_rate(self) -> float | None:
        """supported / mentions; None when no sample mentions the claim."""
        return self.supported / self.mentions if self.mentions else None


def state_for(score: float, high_threshold: float, medium_threshold: float) -> Literal["high", "medium", "low"]:
    if score >= high_threshold:
        return "high"
    if score >= medium_threshold:
        return "medium"
    return "low"


def weakest_claim(claims: list[ClaimConsistency]) -> ClaimConsistency | None:
    """Weakest addressed high-materiality claim, else the weakest addressed claim (first on ties).

    None when no claim is addressed.
    """
    addressed = [claim for claim in claims if claim.addressed]
    pool = [claim for claim in addressed if claim.materiality == "high"] or addressed
    return min(pool, key=lambda claim: claim.support_rate) if pool else None


def key_claim_flags(materialities: Sequence[Materiality]) -> list[bool]:
    """Which claims the answer rests on: the high-materiality ones, or all claims when none is high."""
    if any(materiality == "high" for materiality in materialities):
        return [materiality == "high" for materiality in materialities]
    return [True] * len(materialities)


def stance_for(column: Sequence[Verdict], key: Sequence[bool]) -> AgentStance:
    """What one agent's answer says about the checked answer, from its verdict on each claim."""
    contradicted = [is_key for verdict, is_key in zip(column, key) if verdict == "contradicted"]
    if any(contradicted):
        return "contradicts"
    if contradicted:
        return "partially_supports"
    if "supported" in column:
        return "supports"
    return "no_position"


@dataclass(frozen=True)
class Classification:
    level: Literal["high", "medium", "low"]
    score: float
    weakest: ClaimConsistency
    # Why a "high" agreement score was lowered to "medium"; None when it was not.
    cap: str | None = None


def classify(
    claims: list[ClaimConsistency],
    stances: Sequence[AgentStance],
    high_threshold: float,
    medium_threshold: float,
    min_required: int,
) -> Classification | None:
    """Confidence level from the agents' verdicts; None when no claim was addressed.

    The level starts from the support of the weakest key claim (state_for). "high" additionally
    needs enough evidence behind it, else it becomes "medium":
    - the key claim it rests on was addressed by at least `min_required` agents;
    - no high-materiality claim went unchecked (mentioned by fewer than MIN_MENTIONS agents);
    - at most 1 - high_threshold of the completed agents contradicted a key claim.
    Nothing here uses a model's own statement of confidence.
    """
    weakest = weakest_claim(claims)
    if weakest is None:
        return None
    score = weakest.support_rate
    level = state_for(score, high_threshold, medium_threshold)
    if level != "high":
        return Classification(level, score, weakest)
    unchecked_key = sum(claim.materiality == "high" and not claim.addressed for claim in claims)
    contradicting = sum(stance == "contradicts" for stance in stances)
    cap = None
    if weakest.mentions < min_required:
        cap = (
            f"Only {weakest.mentions} checks addressed the key claim; "
            f"high confidence needs at least {min_required}."
        )
    elif unchecked_key:
        plural = "s" if unchecked_key != 1 else ""
        cap = f"{unchecked_key} key claim{plural} could not be independently checked."
    elif stances and contradicting / len(stances) > 1 - high_threshold + 1e-9:
        cap = f"{contradicting} of {len(stances)} checks disagreed with a key claim."
    if cap:
        return Classification("medium", score, weakest, cap)
    return Classification(level, score, weakest)


def short_claim(text: str, limit: int = 60) -> str:
    text = " ".join(text.split()).rstrip(".")
    if len(text) <= limit:
        return text
    cut = text[:limit].rsplit(" ", 1)[0] or text[:limit]
    return f"{cut}…"


def agreement_reason(claim: ClaimConsistency, subject: str, not_checked: int = 0) -> str:
    attempts = "attempts" if claim.mentions == len(claim.verdicts) else "attempts that mentioned it"
    if claim.supported == claim.mentions:
        reason = f"All {claim.mentions} {attempts} agreed on {subject}"
    else:
        reason = f"{claim.supported} of {claim.mentions} {attempts} agreed on {subject}"
    if not_checked:
        plural = "s" if not_checked != 1 else ""
        reason += f"; {not_checked} side detail{plural} not checked"
    return f"{reason}."


def claim_id_for(text: str) -> str:
    return f"clm_{hashlib.sha256(_normalize(text).encode()).hexdigest()[:12]}"


# --- Provider -------------------------------------------------------------------------------


@dataclass
class _Usage:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    grounding_retries: int = 0
    grounding_fallbacks: int = 0
    transient_retries: int = 0

    def add(self, result) -> None:
        self.calls += 1
        self.input_tokens += result.input_tokens
        self.output_tokens += result.output_tokens


@dataclass(frozen=True)
class _Budget:
    """Time and retry allowance shared by every call of one check."""

    deadline: float  # event-loop time
    attempts: int


@dataclass
class _Agent:
    """One independent verification agent: an answer sample, then its column of judge verdicts."""

    agent_id: str
    status: AgentStatus = "pending"
    attempts: int = 0
    failure: str | None = None
    text: str | None = None
    latency_ms: int | None = None

    def finish(self, status: AgentStatus, failure: str | None = None) -> None:
        self.status, self.failure = status, failure

    def stop_if_unfinished(self, status: AgentStatus, failure: str) -> None:
        if self.status in ("pending", "running"):
            self.finish(status, failure)


@dataclass(frozen=True)
class _Abstain:
    explanation: str


@dataclass(frozen=True)
class _Unassessable:
    """Too few agents completed (or could be compared) to give a level."""


class _StageFailed(Exception):
    """A step every agent depends on failed: claim extraction or the comparison."""

    def __init__(self, stage: FailureStage):
        super().__init__(stage)
        self.stage = stage


def default_client_factory(settings: Settings) -> LLMClient:
    if settings.llm_api_key is None or not settings.llm_api_key.get_secret_value():
        raise LLMUnavailableError("LLM_API_KEY is not configured", "not_configured")
    return AnthropicLLMClient(
        api_key=settings.llm_api_key.get_secret_value(),
        model=settings.llm_model,
        timeout_seconds=settings.selfconsistency_timeout_seconds,
        effort=settings.llm_effort,
        # Retries are made by _with_retries, which knows the per-agent and overall deadlines;
        # SDK retries on top would be invisible to them.
        max_retries=0,
    )


class SelfConsistencyProvider(SignalProvider):
    def __init__(
        self,
        client_factory: Callable[[], LLMClient] | None = None,
        settings: Settings | None = None,
    ):
        self.settings = settings or get_settings()
        self._client_factory = client_factory or (lambda: default_client_factory(self.settings))

    def evaluate(self, request: SignalRequest) -> SignalResponse:
        # The signal route is synchronous and runs in a worker thread, so a private event loop is safe.
        return asyncio.run(self.aevaluate(request))

    async def aevaluate(self, request: SignalRequest) -> SignalResponse:
        started = perf_counter()
        usage = _Usage()
        model = "unconfigured"
        outcome = "unavailable"
        agents = [_Agent(f"sample-{index + 1}") for index in range(self.settings.selfconsistency_samples)]
        try:
            if not request.answer or not request.answer.strip():
                return self._unavailable("An answer was not available for evaluation.", model, started)
            sentences = normalize_answer(request.answer)
            if not any(not sentence.is_code and sentence.text for sentence in sentences):
                outcome = "abstained"
                return self._abstained("Code-only answers are not checked for consistency.", model, started)
            if looks_like_refusal(sentences, request.prompt or ""):
                outcome = "abstained:refusal"
                return self._abstained(REFUSAL_REASON, model, started)
            if not request.prompt or not request.prompt.strip():
                return self._unavailable("The original prompt was not available for evaluation.", model, started)
            try:
                client = self._client_factory()
            except LLMUnavailableError:
                return self._unavailable("Consistency evaluation is not configured.", model, started)
            model = client.model
            budget = _Budget(
                deadline=asyncio.get_running_loop().time() + self.settings.selfconsistency_timeout_seconds,
                attempts=self.settings.selfconsistency_call_attempts,
            )
            try:
                result = await asyncio.wait_for(
                    self._run(client, request.prompt, sentences, usage, agents, budget),
                    timeout=self.settings.selfconsistency_timeout_seconds,
                )
            except TimeoutError:
                outcome = "timeout"
                for agent in agents:
                    agent.stop_if_unfinished("timed_out", "deadline")
                return self._unavailable(
                    STAGE_EXPLANATIONS["timeout"], model, started, self._verification(agents, stage="timeout")
                )
            except _StageFailed as error:
                outcome = f"failed:{error.stage}"
                for agent in agents:
                    agent.stop_if_unfinished("failed", "cancelled")
                return self._unavailable(
                    STAGE_EXPLANATIONS[error.stage], model, started, self._verification(agents, stage=error.stage)
                )
            finally:
                await client.aclose()
            if isinstance(result, _Abstain):
                outcome = "abstained"
                return self._abstained(result.explanation, model, started)
            if isinstance(result, _Unassessable):
                outcome = "unassessable"
                verification = self._verification(agents)
                return self._unavailable(self._unassessable_explanation(verification), model, started, verification)
            outcome = result.assessment_state
            return self._finish(result, model, started)
        finally:
            failures = Counter(agent.failure for agent in agents if agent.failure)
            logger.info(
                "selfconsistency outcome=%s model=%s latency_ms=%d llm_calls=%d input_tokens=%d output_tokens=%d"
                " grounding_retries=%d grounding_fallbacks=%d transient_retries=%d agents_completed=%d/%d"
                " agent_failures=%s",
                outcome,
                model,
                round((perf_counter() - started) * 1000),
                usage.calls,
                usage.input_tokens,
                usage.output_tokens,
                usage.grounding_retries,
                usage.grounding_fallbacks,
                usage.transient_retries,
                sum(agent.status == "completed" for agent in agents),
                len(agents),
                ",".join(f"{kind}:{count}" for kind, count in sorted(failures.items())) or "none",
            )

    async def _run(
        self,
        client: LLMClient,
        prompt: str,
        sentences: tuple[Sentence, ...],
        usage: _Usage,
        agents: list[_Agent],
        budget: _Budget,
    ) -> SignalResponse | _Abstain | _Unassessable:
        # Agents do not depend on the extraction, so they start at once to fit the latency budget;
        # they are cancelled if the extraction says there is nothing to check. _run_agent never
        # raises (bar cancellation), so one agent's failure cannot discard the others' answers.
        agent_tasks = [
            asyncio.create_task(self._run_agent(client, prompt, agent, usage, budget)) for agent in agents
        ]
        try:
            try:
                extraction = await self._extract(client, prompt, sentences, usage, budget)
            except (LLMUnavailableError, MalformedOutputError) as error:
                logger.info("selfconsistency claim extraction failed: %s", type(error).__name__)
                raise _StageFailed("claims") from error
            if extraction.refusal:
                await _cancel(agent_tasks)
                return _Abstain(REFUSAL_REASON)
            if extraction.answer_type != "factual" or not extraction.claims:
                await _cancel(agent_tasks)
                kind = extraction.answer_type.replace("_", " ")
                reason = (
                    f"This looks like a {kind} answer, so it is not checked for consistency."
                    if extraction.answer_type != "factual"
                    else "No independently checkable claims were found."
                )
                return _Abstain(reason)
            claims = await self._ground(client, prompt, sentences, _dedupe_and_cap(extraction.claims), usage, budget)
            await asyncio.gather(*agent_tasks)
        except BaseException:
            await _cancel(agent_tasks)
            raise

        min_required = self.settings.selfconsistency_min_samples
        completed = [agent for agent in agents if agent.status == "completed"]
        if len(completed) < min_required:
            return _Unassessable()
        try:
            verdicts = await self._judge_agents(client, claims, completed, usage, budget)
        except (LLMUnavailableError, MalformedOutputError) as error:
            logger.info("selfconsistency comparison failed: %s", type(error).__name__)
            raise _StageFailed("comparison") from error
        completed = [agent for agent in agents if agent.status == "completed"]
        if len(completed) < min_required:
            return _Unassessable()
        samples = [agent.text or "" for agent in completed]
        verdicts = await self._confirm_contradictions(client, claims, samples, verdicts, usage, budget)
        agent_ids = tuple(agent.agent_id for agent in completed)
        consistency = [
            ClaimConsistency(
                claim_id=claim_id_for(claim.claim),
                text=claim.claim,
                sentence_indices=tuple(sorted(set(claim.sentence_indices))),
                materiality=claim.materiality,
                verdicts=tuple(row),
                agent_ids=agent_ids,
            )
            for claim, row in zip(claims, verdicts)
        ]
        return self._build(consistency, agents)

    async def _run_agent(
        self, client: LLMClient, prompt: str, agent: _Agent, usage: _Usage, budget: _Budget
    ) -> None:
        """Run one agent to a final status. Never raises, except when cancelled."""
        agent.status = "running"
        started = perf_counter()
        loop = asyncio.get_running_loop()
        agent_timeout = self.settings.selfconsistency_agent_timeout_seconds
        deadline = min(budget.deadline, loop.time() + agent_timeout)

        def call() -> Awaitable[LLMResult]:
            agent.attempts += 1
            return client.complete(
                system=SAMPLE_SYSTEM, prompt=prompt, temperature=self.settings.selfconsistency_temperature
            )

        try:
            result = await asyncio.wait_for(_with_retries(call, budget.attempts, deadline, usage), agent_timeout)
        except TimeoutError:
            agent.finish("timed_out", "timeout")
        except LLMUnavailableError as error:
            agent.finish("timed_out" if error.kind == "timeout" else "failed", error.kind)
        else:
            usage.add(result)
            if result.text and result.text.strip():
                agent.text = result.text
                agent.finish("completed")
            else:
                # An empty answer is a failure, not an agent that "mentioned nothing".
                agent.finish("failed", "empty_response")
        finally:
            agent.latency_ms = _elapsed_ms(started)

    def _ungrounded(self, claim: ExtractedClaim, prompt: str, sentences: tuple[Sentence, ...]) -> list[str]:
        return ungrounded_terms(
            claim.claim,
            _source_text(claim, sentences),
            prompt,
            " ".join(sentence.text for sentence in sentences),
        )

    async def _ground(
        self,
        client: LLMClient,
        prompt: str,
        sentences: tuple[Sentence, ...],
        claims: list[ExtractedClaim],
        usage: _Usage,
        budget: _Budget | None = None,
    ) -> list[ExtractedClaim]:
        """Keep claims to what the answer says: one stricter re-extraction, then the source sentence."""
        if not any(self._ungrounded(claim, prompt, sentences) for claim in claims):
            return claims
        usage.grounding_retries += 1
        try:
            retry = await self._extract(client, prompt, sentences, usage, budget, strict=True)
            if retry.answer_type == "factual" and retry.claims:
                claims = _dedupe_and_cap(retry.claims)
        except (MalformedOutputError, LLMUnavailableError):
            pass  # keep the first extraction; failing claims fall back to their sentences below
        grounded = []
        for claim in claims:
            if self._ungrounded(claim, prompt, sentences):
                usage.grounding_fallbacks += 1
                claim = claim.model_copy(update={"claim": _source_text(claim, sentences)[:2_000]})
            grounded.append(claim)
        return _dedupe_and_cap(grounded)

    async def _extract(
        self,
        client: LLMClient,
        prompt: str,
        sentences: tuple[Sentence, ...],
        usage: _Usage,
        budget: _Budget | None = None,
        strict: bool = False,
    ) -> Extraction:
        numbered = "\n".join(f"[{sentence.index}] {sentence.text}" for sentence in sentences)
        user = f"Question:\n<question>\n{prompt}\n</question>\n\nAnswer sentences:\n<answer>\n{numbered}\n</answer>"

        def parse(text: str) -> Extraction:
            extraction = Extraction.model_validate(json.loads(text))
            valid = range(len(sentences))
            if any(index not in valid for claim in extraction.claims for index in claim.sentence_indices):
                raise ValueError("sentence index out of range")
            return extraction

        system = EXTRACT_SYSTEM + STRICT_EXTRACT_SUFFIX if strict else EXTRACT_SYSTEM
        return await _call_json(
            client, system, user, EXTRACTION_SCHEMA, parse, usage, model=self.settings.llm_extraction_model,
            budget=budget,
        )

    async def _judge(
        self,
        client: LLMClient,
        claims: list[ExtractedClaim],
        samples: list[str],
        usage: _Usage,
        budget: _Budget | None = None,
    ) -> list[list[Verdict]]:
        claim_lines = "\n".join(f"[{index}] {claim.claim}" for index, claim in enumerate(claims))
        answer_blocks = "\n\n".join(
            f'<answer id="{index + 1}">\n{sample}\n</answer>' for index, sample in enumerate(samples)
        )
        noun = "answer" if len(samples) == 1 else "answers"
        verdict_noun = "verdict" if len(samples) == 1 else "verdicts"
        user = (
            f"Claims:\n{claim_lines}\n\n"
            f"There {'is' if len(samples) == 1 else 'are'} {len(samples)} {noun}; "
            f"give exactly {len(samples)} {verdict_noun} per claim.\n\n{answer_blocks}"
        )

        def parse(text: str) -> list[list[Verdict]]:
            judgement = Judgement.model_validate(json.loads(text))
            rows = {row.claim_index: row.verdicts for row in judgement.claims}
            if sorted(rows) != list(range(len(claims))) or len(judgement.claims) != len(claims):
                raise ValueError("judge matrix does not cover every claim exactly once")
            if any(len(row) != len(samples) for row in rows.values()):
                raise ValueError("judge matrix has the wrong number of verdicts")
            return [rows[index] for index in range(len(claims))]

        return await _call_json(client, JUDGE_SYSTEM, user, JUDGE_SCHEMA, parse, usage, budget=budget)

    async def _judge_agents(
        self,
        client: LLMClient,
        claims: list[ExtractedClaim],
        agents: list[_Agent],
        usage: _Usage,
        budget: _Budget,
    ) -> list[list[Verdict]]:
        """Verdict rows (one per claim) over the agents that are still "completed" afterwards.

        One judge call compares every agent at once. If its matrix is unreadable twice, each agent is
        judged on its own instead, so one garbled column costs one agent, not the whole check; an
        agent whose own verdicts still cannot be read is marked failed. A provider failure of the
        shared call is raised: the comparison stage failed.
        """
        samples = [agent.text or "" for agent in agents]
        try:
            return await self._judge(client, claims, samples, usage, budget)
        except MalformedOutputError:
            logger.info("selfconsistency judge matrix unreadable; judging %d agents separately", len(agents))
        results = await asyncio.gather(
            *(self._judge(client, claims, [sample], usage, budget) for sample in samples), return_exceptions=True
        )
        columns: list[list[list[Verdict]]] = []
        for agent, result in zip(agents, results):
            if isinstance(result, MalformedOutputError):
                agent.finish("failed", "unreadable")
            elif isinstance(result, LLMUnavailableError):
                agent.finish("failed", "comparison_failed")
            elif isinstance(result, BaseException):
                raise result
            else:
                columns.append(result)
        return [[column[claim_index][0] for column in columns] for claim_index in range(len(claims))]

    async def _confirm_contradictions(
        self,
        client: LLMClient,
        claims: list[ExtractedClaim],
        samples: list[str],
        verdicts: list[list[Verdict]],
        usage: _Usage,
        budget: _Budget | None = None,
    ) -> list[list[Verdict]]:
        """Re-check every "contradicted" verdict once; an unconfirmed one becomes "not_mentioned".

        Without contradictions no call is made. If the check itself fails, the judge's verdicts stand.
        """
        pairs = [
            (claim_index, answer_index)
            for claim_index, row in enumerate(verdicts)
            for answer_index, verdict in enumerate(row)
            if verdict == "contradicted"
        ]
        if not pairs:
            return verdicts
        check_lines = "\n".join(
            f"[{index}] claim: {claims[claim_index].claim} | answer: {answer_index + 1}"
            for index, (claim_index, answer_index) in enumerate(pairs)
        )
        answer_ids = sorted({answer_index for _, answer_index in pairs})
        answer_blocks = "\n\n".join(
            f'<answer id="{index + 1}">\n{samples[index]}\n</answer>' for index in answer_ids
        )
        user = f"Checks:\n{check_lines}\n\n{answer_blocks}"

        def parse(text: str) -> dict[int, bool]:
            data = json.loads(text)
            if not isinstance(data, dict) or not isinstance(data.get("checks"), list):
                raise ValueError("confirmation output is not a checks object")
            results: dict[int, bool] = {}
            for item in data["checks"]:
                if not isinstance(item, dict):
                    raise ValueError("confirmation check is not an object")
                index, both = item.get("check_index"), item.get("both_can_be_true")
                if not isinstance(index, int) or not isinstance(both, bool):
                    raise ValueError("confirmation check has the wrong field types")
                results[index] = both
            if sorted(results) != list(range(len(pairs))):
                raise ValueError("confirmation does not cover every check exactly once")
            return results

        try:
            compatible = await _call_json(client, CONFIRM_SYSTEM, user, CONFIRM_SCHEMA, parse, usage, budget=budget)
        except (LLMUnavailableError, MalformedOutputError) as error:
            logger.info("selfconsistency contradiction check skipped: %s", type(error).__name__)
            return verdicts
        confirmed = [list(row) for row in verdicts]
        for index, (claim_index, answer_index) in enumerate(pairs):
            if compatible[index]:
                confirmed[claim_index][answer_index] = "not_mentioned"
        return confirmed

    def _build(self, claims: list[ClaimConsistency], agents: list[_Agent] | None = None) -> SignalResponse:
        high, medium = self.settings.selfconsistency_high_threshold, self.settings.selfconsistency_medium_threshold
        assessments = [self._assess(claim, high, medium) for claim in claims]
        completed_count = len(claims[0].verdicts) if claims else 0
        key = key_claim_flags([claim.materiality for claim in claims])
        stances: dict[str, AgentStance] = {}
        for index in range(completed_count):
            column = [claim.verdicts[index] for claim in claims]
            stances[claims[0].agent_id(index)] = stance_for(column, key)
        verification = self._verification(agents, stances=stances) if agents is not None else None
        result = classify(claims, list(stances.values()), high, medium, self.settings.selfconsistency_min_samples)
        if result is None:
            explanation = (
                f"None of the {len(claims)} claims was mentioned by at least {MIN_MENTIONS} of the "
                f"{completed_count} independent attempts, so none could be checked."
            )
            return SignalResponse(
                confidence=None,
                assessmentState="insufficient_evidence",
                score=None,
                claimAssessments=assessments,
                explanation=explanation,
                modelVersion="pending",
                processingLatencyMs=0,
                verification=verification,
            )
        weakest, state = result.weakest, result.level
        not_checked = sum(not claim.addressed for claim in claims)
        if verification is not None and result.cap:
            verification = verification.model_copy(update={"level_cap": result.cap})
        cap_suffix = f" {result.cap}" if result.cap else ""

        # Only addressed claims below the medium threshold are flagged; with at least
        # MIN_MENTIONS mentions, support below it always means some attempt contradicted it.
        flagged: dict[int, list[ClaimConsistency]] = {}
        for claim in claims:
            if claim.addressed and claim.support_rate < medium:
                for index in claim.sentence_indices:
                    flagged.setdefault(index, []).append(claim)
        flags = [
            SentenceFlag(
                sentence_index=index,
                label="low_agreement",
                explanation="; ".join(
                    f"{claim.contradicted} of {claim.mentions} attempts that mentioned a claim here contradicted it"
                    for claim in items
                ),
                claim_ids=[claim.claim_id for claim in items],
            )
            for index, items in sorted(flagged.items())
        ]
        return SignalResponse(
            confidence=state,
            assessmentState=state,
            score=result.score,
            sentenceFlags=flags,
            claimAssessments=assessments,
            explanation=agreement_reason(weakest, f'"{short_claim(weakest.text)}"', not_checked) + cap_suffix,
            # The stored copy must not contain claim text, so it names the claim by id instead.
            stored_explanation=agreement_reason(weakest, f"claim {weakest.claim_id}", not_checked) + cap_suffix,
            modelVersion="pending",
            processingLatencyMs=0,
            verification=verification,
        )

    def _assess(self, claim: ClaimConsistency, high: float, medium: float) -> ClaimAssessment:
        samples = len(claim.verdicts)
        supporting = [claim.agent_id(i) for i, v in enumerate(claim.verdicts) if v == "supported"]
        contradicting = [claim.agent_id(i) for i, v in enumerate(claim.verdicts) if v == "contradicted"]
        if not claim.addressed:
            return ClaimAssessment(
                claim_id=claim.claim_id,
                claim=claim.text,
                assessment="not_addressed",
                confidence="low",
                evidence_strength=f"mentioned by {claim.mentions} of {samples} samples",
                uncertainty=None,
                supporting_source_ids=supporting,
                contradicting_source_ids=contradicting,
            )
        level = state_for(claim.support_rate, high, medium)
        return ClaimAssessment(
            claim_id=claim.claim_id,
            claim=claim.text,
            assessment={"high": "consistent", "medium": "partially_consistent", "low": "inconsistent"}[level],
            confidence=level,
            evidence_strength=f"{claim.supported} of {claim.mentions} mentions supported ({samples} samples)",
            uncertainty=round(1 - claim.support_rate, 4),
            supporting_source_ids=supporting,
            contradicting_source_ids=contradicting,
        )

    def _failure_text(self, failure: str | None) -> str | None:
        if failure is None:
            return None
        if failure == "timeout":
            return f"No response within {self.settings.selfconsistency_agent_timeout_seconds:g} s"
        return FAILURE_REASONS.get(failure, FAILURE_REASONS["other"])

    def _verification(
        self,
        agents: list[_Agent],
        stage: FailureStage | None = None,
        stances: dict[str, AgentStance] | None = None,
    ) -> Verification:
        total = len(agents)
        completed = sum(agent.status == "completed" for agent in agents)
        min_required = self.settings.selfconsistency_min_samples
        if stage is not None or completed == 0:
            status = "failed"
        elif completed < min_required:
            status = "insufficient"
        elif completed < total:
            status = "partially_verified"
        else:
            status = "verified"
        return Verification(
            status=status,
            agents_total=total,
            agents_completed=completed,
            min_required=min_required,
            agents=[
                AgentCheck(
                    agent_id=agent.agent_id,
                    status=agent.status,
                    stance=(stances or {}).get(agent.agent_id) if agent.status == "completed" else None,
                    failure_reason=self._failure_text(agent.failure),
                    attempts=agent.attempts,
                    latency_ms=agent.latency_ms,
                )
                for agent in agents
            ],
            failure_stage=stage,
        )

    def _unassessable_explanation(self, verification: Verification) -> str:
        done, total, needed = verification.agents_completed, verification.agents_total, verification.min_required
        if done == 0:
            return f"None of the {total} independent checks completed, so no confidence level is given."
        return (
            f"Only {done} of {total} independent checks completed; at least {needed} are needed "
            "for a confidence level."
        )

    def _version(self, model: str) -> str:
        extraction_model = self.settings.llm_extraction_model
        if extraction_model and extraction_model != model:
            return f"{MODEL_VERSION_PREFIX}:{model}+extract:{extraction_model}"[:100]
        return f"{MODEL_VERSION_PREFIX}:{model}"[:100]

    def _finish(self, result: SignalResponse, model: str, started: float) -> SignalResponse:
        return result.model_copy(
            update={"model_version": self._version(model), "processing_latency_ms": _elapsed_ms(started)}
        )

    def _unavailable(
        self, explanation: str, model: str, started: float, verification: Verification | None = None
    ) -> SignalResponse:
        return SignalResponse(
            confidence=None,
            assessmentState="unavailable",
            score=None,
            explanation=explanation,
            modelVersion=self._version(model),
            processingLatencyMs=_elapsed_ms(started),
            verification=verification,
        )

    def _abstained(self, explanation: str, model: str, started: float) -> SignalResponse:
        return SignalResponse(
            confidence=None,
            assessmentState="abstained",
            score=None,
            explanation=explanation,
            modelVersion=self._version(model),
            processingLatencyMs=_elapsed_ms(started),
        )


def _source_text(claim: ExtractedClaim, sentences: tuple[Sentence, ...]) -> str:
    return " ".join(sentences[index].text for index in sorted(set(claim.sentence_indices)))


async def _with_retries(
    call: Callable[[], Awaitable[LLMResult]],
    attempts: int,
    deadline: float,
    usage: _Usage | None = None,
) -> LLMResult:
    """Make `call`, retrying transient provider failures with backoff.

    At most `attempts` calls, and never a wait that would end past `deadline` (event-loop time):
    no infinite retries, and no duplicate request while one is still in flight.
    """
    loop = asyncio.get_running_loop()
    for attempt in range(1, attempts + 1):
        try:
            return await call()
        except LLMUnavailableError as error:
            if not error.transient or attempt == attempts:
                raise
            wait = error.retry_after if error.retry_after is not None else RETRY_BASE_SECONDS * 2 ** (attempt - 1)
            wait = min(wait, RETRY_MAX_SECONDS) + random.uniform(0, RETRY_JITTER_SECONDS)
            if loop.time() + wait >= deadline:
                raise
            if usage is not None:
                usage.transient_retries += 1
            await asyncio.sleep(wait)
    raise AssertionError("unreachable")  # pragma: no cover


async def _call_json(
    client: LLMClient,
    system: str,
    user: str,
    schema: dict[str, Any],
    parse,
    usage: _Usage,
    model: str | None = None,
    budget: _Budget | None = None,
):
    """One call plus one retry on unparseable or invalid JSON; transient failures retried per _with_retries."""
    attempts = budget.attempts if budget else 1
    deadline = budget.deadline if budget else math.inf

    def call() -> Awaitable[LLMResult]:
        if model:
            return client.complete(system=system, prompt=user, json_schema=schema, model=model)
        return client.complete(system=system, prompt=user, json_schema=schema)

    for _ in range(2):
        result = await _with_retries(call, attempts, deadline, usage)
        usage.add(result)
        try:
            return parse(result.text)
        except ValueError:  # json.JSONDecodeError and pydantic.ValidationError are ValueErrors
            continue
    raise MalformedOutputError("model output failed validation twice")


def _dedupe_and_cap(claims: list[ExtractedClaim]) -> list[ExtractedClaim]:
    unique: dict[str, ExtractedClaim] = {}
    for claim in claims:
        unique.setdefault(claim_id_for(claim.claim), claim)
    ordered = sorted(unique.values(), key=lambda claim: MATERIALITY_ORDER[claim.materiality])
    return ordered[:MAX_CLAIMS]


async def _cancel(tasks: list[asyncio.Task]) -> None:
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


def _elapsed_ms(started: float) -> int:
    return max(0, round((perf_counter() - started) * 1000))
