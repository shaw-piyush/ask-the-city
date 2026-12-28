import json
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, Protocol

import anthropic
from pydantic import BaseModel, ValidationError, field_validator, model_validator

if TYPE_CHECKING:
    from app.config import Settings


class LLMOutputError(Exception):
    """The model's answer could not be parsed or is internally inconsistent.

    `usage` holds the tokens the failed call was billed for, when the response arrived.
    """

    def __init__(self, message: str, usage: "TokenUsage | None" = None):
        super().__init__(message)
        self.usage = usage


class LLMUnavailable(Exception):
    """The model provider could not be reached, timed out or returned an error."""


class LLMAnswer(BaseModel):
    sql: str | None
    # chart_type, title and explanation stay required keys but may be null, so a
    # refusal (cannot_answer set) doesn't fail on fields that are never shown.
    chart_type: Literal["line", "bar", "grouped_bar", "table", "number"] | None
    x: str | None
    y: str | None
    series: str | None
    title: str | None
    explanation: str | None
    cannot_answer: str | None

    @field_validator("sql")
    @classmethod
    def _drop_stray_trailing_chars(cls, v: str | None) -> str | None:
        # The model sometimes ends the SQL with a stray quote or a semicolon.
        # A lone trailing double quote (odd count) is a typo, not a quoted identifier.
        if v is None:
            return v
        s = v.strip().rstrip(";").rstrip()
        if s.endswith('"') and s.count('"') % 2 == 1:
            s = s[:-1].rstrip().rstrip(";").rstrip()
        return s

    @model_validator(mode="after")
    def _exactly_one_of_sql_or_cannot_answer(self) -> "LLMAnswer":
        if self.sql is not None and not self.sql.strip():
            raise ValueError("sql must not be an empty string")
        if self.cannot_answer is not None and not self.cannot_answer.strip():
            raise ValueError("cannot_answer must not be an empty string")
        if self.sql is not None and self.cannot_answer is not None:
            raise ValueError("set exactly one of sql and cannot_answer, not both")
        if self.sql is None and self.cannot_answer is None:
            raise ValueError("set exactly one of sql and cannot_answer, got neither")
        if self.sql is not None:
            missing = [
                name
                for name in ("chart_type", "title", "explanation")
                if getattr(self, name) is None
            ]
            if missing:
                raise ValueError(f"an answer with sql needs {', '.join(missing)}")
        else:
            if self.chart_type is None:
                self.chart_type = "table"
            if self.title is None:
                self.title = ""
            if self.explanation is None:
                self.explanation = ""
        return self


def parse_answer(raw: str | dict) -> LLMAnswer:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as e:
            raise LLMOutputError(f"invalid JSON: {e}") from e
    if not isinstance(raw, dict):
        raise LLMOutputError("invalid answer: expected a JSON object")
    try:
        return LLMAnswer.model_validate(raw)
    except ValidationError as e:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'answer'}: {err['msg']}"
            for err in e.errors()
        )
        raise LLMOutputError(f"invalid answer: {problems}") from e


@dataclass(frozen=True)
class TokenUsage:
    input_tokens: int
    output_tokens: int
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0


@dataclass(frozen=True)
class RepairContext:
    previous_sql: str
    error: str


@dataclass(frozen=True)
class LLMResult:
    answer: LLMAnswer
    usage: TokenUsage


class LLM(Protocol):
    def answer(
        self,
        question: str,
        schema_card: str,
        repair_context: RepairContext | None = None,
    ) -> LLMResult: ...


class FakeLLM:
    """Returns or raises scripted items in order and records every call."""

    def __init__(self, script: list[LLMAnswer | Exception]):
        self._script = list(script)
        self.calls: list[tuple[str, str, RepairContext | None]] = []

    def answer(
        self,
        question: str,
        schema_card: str,
        repair_context: RepairContext | None = None,
    ) -> LLMResult:
        self.calls.append((question, schema_card, repair_context))
        if len(self.calls) > len(self._script):
            raise AssertionError(
                f"FakeLLM called {len(self.calls)} times but only "
                f"{len(self._script)} answers were scripted"
            )
        item = self._script[len(self.calls) - 1]
        if isinstance(item, Exception):
            raise item
        return LLMResult(
            answer=item,
            usage=TokenUsage(
                input_tokens=0,
                output_tokens=0,
                cache_read_input_tokens=0,
                cache_creation_input_tokens=0,
            ),
        )


ANSWER_TOOL_NAME = "answer"


class AnthropicLLM:
    """Answers questions with the Anthropic Messages API, forcing a single tool call.

    The client is injected so the caller controls credentials and transport settings.
    This class makes exactly one request per call and never retries.
    """

    def __init__(
        self,
        client: anthropic.Anthropic,
        model: str,
        max_tokens: int = 1500,
        timeout_s: float = 20.0,
    ):
        self._client = client
        self.model = model
        self.max_tokens = max_tokens
        self.timeout_s = timeout_s

    def _tool(self) -> dict[str, Any]:
        return {
            "name": ANSWER_TOOL_NAME,
            "description": "Return the answer to the question in the required structure.",
            "input_schema": LLMAnswer.model_json_schema(),
        }

    def answer(
        self,
        question: str,
        schema_card: str,
        repair_context: RepairContext | None = None,
    ) -> LLMResult:
        # Imported here because app.prompt imports RepairContext from this module.
        from app.prompt import build_system_prompt, build_user_message

        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=self.max_tokens,
                timeout=self.timeout_s,
                system=[
                    {
                        "type": "text",
                        "text": build_system_prompt(schema_card),
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[
                    {
                        "role": "user",
                        "content": build_user_message(question, repair_context),
                    }
                ],
                tools=[self._tool()],
                tool_choice={"type": "tool", "name": ANSWER_TOOL_NAME},
            )
        except anthropic.APITimeoutError as e:
            raise LLMUnavailable(
                f"the model did not respond within {self.timeout_s:g} seconds"
            ) from e
        except anthropic.APIError as e:
            raise LLMUnavailable(f"the model provider returned an error: {e}") from e

        usage = _usage(response)
        if getattr(response, "stop_reason", None) == "max_tokens":
            raise LLMOutputError(
                f"the answer was cut off at the {self.max_tokens}-token output limit",
                usage=usage,
            )

        tool_input = None
        for block in getattr(response, "content", None) or []:
            if (
                getattr(block, "type", None) == "tool_use"
                and getattr(block, "name", None) == ANSWER_TOOL_NAME
            ):
                tool_input = block.input
                break
        if tool_input is None:
            raise LLMOutputError("the model response has no answer tool call", usage=usage)

        try:
            answer = parse_answer(tool_input)
        except LLMOutputError as e:
            raise LLMOutputError(str(e), usage=usage) from e
        return LLMResult(answer=answer, usage=usage)


def _usage(response: object) -> TokenUsage:
    """The billed token counts of a response; zeros when the response has no usage."""
    usage = getattr(response, "usage", None)
    return TokenUsage(
        input_tokens=_count(usage, "input_tokens"),
        output_tokens=_count(usage, "output_tokens"),
        cache_read_input_tokens=_count(usage, "cache_read_input_tokens"),
        cache_creation_input_tokens=_count(usage, "cache_creation_input_tokens"),
    )


def _count(usage: object, name: str) -> int:
    """Read an optional token count from the response usage; missing or None is 0."""
    value = getattr(usage, name, None)
    return value if value is not None else 0


def make_llm(settings: "Settings") -> AnthropicLLM | None:
    """Build the real LLM from settings, or return None when no API key is configured.

    The client is created with `max_retries=0`, so each LLM call is exactly one
    request. Constructing it makes no network call.
    """
    if not settings.anthropic_api_key:
        return None
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key, max_retries=0)
    return AnthropicLLM(
        client,
        settings.llm_model,
        max_tokens=settings.max_output_tokens,
        timeout_s=settings.llm_timeout_s,
    )
