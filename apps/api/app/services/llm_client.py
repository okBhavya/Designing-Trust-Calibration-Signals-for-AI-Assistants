"""Small LLM client interface so reliability providers can swap vendors or use fakes in tests."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

FailureKind = Literal[
    "rate_limited",
    "overloaded",
    "server_error",
    "connection",
    "timeout",
    "refused",
    "truncated",
    "auth",
    "bad_request",
    "not_configured",
    "other",
]

# Failures worth one more attempt after a short wait; the rest fail the same way every time.
TRANSIENT_KINDS: frozenset[str] = frozenset({"rate_limited", "overloaded", "server_error", "connection", "timeout"})

# SDK error class name -> failure kind. The class name stays the error's message (str(error)), which
# scripts/validate.py relies on.
_KIND_BY_ERROR = {
    "RateLimitError": "rate_limited",
    "OverloadedError": "overloaded",
    "InternalServerError": "server_error",
    "ServiceUnavailableError": "server_error",
    "DeadlineExceededError": "timeout",
    "APITimeoutError": "timeout",
    "APIConnectionError": "connection",
    "AuthenticationError": "auth",
    "PermissionDeniedError": "auth",
    "BadRequestError": "bad_request",
    "NotFoundError": "bad_request",
    "UnprocessableEntityError": "bad_request",
}


class LLMUnavailableError(RuntimeError):
    """The LLM call failed, was refused, or could not be made.

    `kind` says why, so callers can retry transient failures and report the rest;
    `retry_after` is the provider's suggested wait in seconds, when it sent one.
    """

    def __init__(self, message: str, kind: FailureKind = "other", retry_after: float | None = None):
        super().__init__(message)
        self.kind: FailureKind = kind
        self.retry_after = retry_after

    @property
    def transient(self) -> bool:
        return self.kind in TRANSIENT_KINDS


@dataclass(frozen=True)
class LLMResult:
    text: str
    input_tokens: int = 0
    output_tokens: int = 0


class LLMClient(Protocol):
    model: str

    async def complete(
        self,
        *,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None = None,
        temperature: float | None = None,
        model: str | None = None,
    ) -> LLMResult:
        """Return the model's text. With json_schema, the text must be JSON matching it.

        `model` overrides the client's default model for this call.
        """
        ...

    async def aclose(self) -> None:
        ...


Effort = Literal["low", "medium", "high", "max"]


def _kind_for(error: Exception) -> FailureKind:
    for cls in type(error).__mro__:
        kind = _KIND_BY_ERROR.get(cls.__name__)
        if kind:
            return kind  # type: ignore[return-value]
    status = getattr(error, "status_code", None)
    if isinstance(status, int) and status >= 500:
        return "server_error"
    return "other"


def _retry_after(error: Exception) -> float | None:
    response = getattr(error, "response", None)
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    try:
        value = float(headers.get("retry-after", ""))
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


class AnthropicLLMClient:
    """LLMClient backed by the Anthropic Messages API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float,
        effort: Effort = "low",
        max_tokens: int = 16_000,
        max_retries: int = 1,
    ):
        import anthropic

        self._anthropic = anthropic
        self._client = anthropic.AsyncAnthropic(api_key=api_key, timeout=timeout_seconds, max_retries=max_retries)
        self.model = model
        self._effort = effort
        self._max_tokens = max_tokens

    async def complete(
        self,
        *,
        system: str,
        prompt: str,
        json_schema: dict[str, Any] | None = None,
        temperature: float | None = None,
        model: str | None = None,
    ) -> LLMResult:
        # `temperature` is deliberately not sent: current Claude models (Opus 4.7 and later)
        # reject sampling parameters with a 400 and always sample at the default, which
        # already varies between calls. Other LLMClient implementations may honour it.
        output_config: dict[str, Any] = {"effort": self._effort}
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        try:
            response = await self._client.messages.create(
                model=model or self.model,
                max_tokens=self._max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config=output_config,
            )
        except self._anthropic.APIError as error:
            # The class name is kept as the message for logs; `kind` lets the caller decide
            # whether another attempt can help.
            raise LLMUnavailableError(type(error).__name__, _kind_for(error), _retry_after(error)) from error
        if response.stop_reason == "refusal":
            raise LLMUnavailableError("stop_reason=refusal", "refused")
        if json_schema is not None and response.stop_reason == "max_tokens":
            raise LLMUnavailableError("stop_reason=max_tokens", "truncated")
        text = "".join(block.text for block in response.content if block.type == "text")
        return LLMResult(text, response.usage.input_tokens, response.usage.output_tokens)

    async def aclose(self) -> None:
        await self._client.close()
