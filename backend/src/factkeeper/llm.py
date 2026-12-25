"""Ask a language model on OpenRouter, and write down what every call cost.

Text only goes to endpoints that keep nothing, unless the caller knows that all of it is public.
Every call becomes a row in model_calls, also when it fails, so a cost shown anywhere can be traced
back to its calls.
"""

import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any, Literal

import httpx2 as httpx
import structlog
from pydantic import BaseModel, ValidationError
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from factkeeper.config import Settings
from factkeeper.db.models import ModelCall

log = structlog.get_logger(__name__)

URL = "https://openrouter.ai/api/v1"
# How many seconds to wait before each further attempt.
WAITS = (5, 10, 20, 40)
# A request that was turned away may count against the day too. So when a provider says that it is
# busy, the same few attempts are spread over a quarter of an hour.
WAITS_WHEN_BUSY = (30, 120, 300, 600)
# The free models allow twenty requests a minute.
SECONDS_BETWEEN_CALLS = 3.1
# A reasoning model may think for minutes before the first word.
TIMEOUT_S = 600

Message = dict[str, Any]


class QuotaUsedUp(Exception):
    """The free requests of this day are gone. They come back at midnight UTC."""

    def __init__(self) -> None:
        tomorrow = datetime.now(UTC).date() + timedelta(days=1)
        self.until = datetime(tomorrow.year, tomorrow.month, tomorrow.day, tzinfo=UTC)
        super().__init__(f"No free requests left until {self.until:%Y-%m-%d %H:%M} UTC.")


class ModelFailed(Exception):
    """The model gave nothing usable, even after several attempts."""


class ProviderBusy(ModelFailed):
    """The free endpoint is shared by everybody. The next question would fail as well."""


@dataclass(frozen=True)
class Price:
    """Dollars for a million tokens."""

    input: Decimal
    cached: Decimal
    output: Decimal


# What a paid endpoint of the same model charges. A free one costs nothing, and only a price makes
# two methods comparable. From OpenRouter's list of endpoints on 24 and 25 December 2026: the maker
# of GLM, and the middle of the nine that offer the open model of NVIDIA.
LIST_PRICES = {
    "z-ai/glm-5.3": Price(Decimal("1.40"), Decimal("0.26"), Decimal("4.40")),
    "nvidia/nemotron-3.5-super-vl": Price(Decimal("0.15"), Decimal("0.02"), Decimal("0.50")),
}


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0  # cached ones included
    cached_tokens: int = 0
    output_tokens: int = 0  # reasoning included
    billed_usd: Decimal = Decimal(0)
    list_price_usd: Decimal = Decimal(0)

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.cached_tokens + other.cached_tokens,
            self.output_tokens + other.output_tokens,
            self.billed_usd + other.billed_usd,
            self.list_price_usd + other.list_price_usd,
        )


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: str  # JSON, as the model wrote it


@dataclass(frozen=True)
class Reply:
    text: str
    message: Message  # goes back to the model unchanged when a conversation continues
    usage: Usage
    truncated: bool = False  # it reached the limit, so it is not complete
    tool_calls: list[ToolCall] = field(default_factory=list)
    seconds: float = 0.0  # what the model took, without waiting for a turn


class OpenRouter:
    def __init__(
        self,
        settings: Settings,
        engine: Engine,
        run_id: str,
        workspace_id: int | None = None,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        public: bool = False,
    ) -> None:
        """public=True also allows endpoints that keep what they get, or train on it."""
        if (
            settings.openrouter_api_key is None
            or not settings.openrouter_api_key.get_secret_value()
        ):
            raise ModelFailed(
                "There is no OpenRouter key. Create one at https://openrouter.ai/settings/keys and"
                " set FACTKEEPER_OPENROUTER_API_KEY in the file .env."
            )
        self.model = settings.model
        price = LIST_PRICES.get(self.model.removesuffix(":free"))
        if price is None:
            raise ModelFailed(f"No list price is known for {self.model}. Add it to LIST_PRICES.")
        self._price = price
        self._engine = engine
        self.run_id = run_id  # may change between two calls, so that each answer finds its calls
        self._workspace_id = workspace_id
        # Only endpoints that honour every option of a request, and that store and train on nothing.
        self._provider: dict[str, Any] = {"require_parameters": True}
        if not public:
            self._provider |= {"zdr": True, "data_collection": "deny"}
        self._sleep = sleep
        self._http = httpx.Client(
            base_url=URL,
            headers={"Authorization": f"Bearer {settings.openrouter_api_key.get_secret_value()}"},
            timeout=httpx.Timeout(TIMEOUT_S, connect=10),
            # Whatever could not connect was not counted, so it may be tried again at once.
            transport=transport or httpx.HTTPTransport(retries=3),
        )
        self._turn = threading.Lock()
        self._next_call = 0.0

    def left_today(self) -> int:
        """Ask OpenRouter how many free requests remain. This question itself is free."""
        try:
            response = self._http.get("/key")
            if response.status_code == httpx.codes.UNAUTHORIZED:
                raise ModelFailed("OpenRouter does not accept the key. Create a new one.")
            response.raise_for_status()
        except httpx.HTTPError as error:
            name = type(error).__name__
            raise ModelFailed(f"OpenRouter does not say how much is left today: {name}") from error
        left: int = response.json()["data"]["free_model_daily_requests"]["remaining"]
        return left

    def ask[T: BaseModel](
        self,
        role: str,
        messages: Sequence[Message],
        *,
        schema: type[T] | None = None,
        tools: Sequence[dict[str, Any]] = (),
        may_use_tools: bool = True,
        effort: Literal["none", "low", "high", "max"] = "low",
        most_tokens: int = 16_000,
        wrong: Callable[[str], str] | None = None,
    ) -> Reply:
        """Send one conversation. role names the purpose of the call, for the log.

        wrong looks at the text and says what is wrong with it, or nothing. Such an answer is asked
        for again, like one that does not fit the schema.

        To make a conversation with tools end in an answer, pass the same tools again and
        may_use_tools=False. Leaving them out would not fit the tool calls it already contains.
        """
        body: dict[str, Any] = {
            "model": self.model,
            "messages": list(messages),
            "temperature": 0,
            "max_tokens": most_tokens,
            "reasoning": {"effort": effort},
            "provider": self._provider,
        }
        if tools:
            body["tools"] = list(tools)
            body["tool_choice"] = "auto" if may_use_tools else "none"
        if schema:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": schema.__name__,
                    "strict": True,
                    "schema": schema.model_json_schema(),
                },
            }
        problem, wait = "", 0.0
        for attempt in range(len(WAITS) + 1):
            if attempt:
                self._sleep(max(wait, WAITS[attempt - 1]))
            wait = 0.0
            self._wait_for_turn()
            started = time.perf_counter()
            try:
                response = self._http.post("/chat/completions", json=body)
            except httpx.TransportError as error:
                problem = type(error).__name__
                self._write_down(role, started, None, "error")
                continue
            answer = _json(response)
            choice = (answer.get("choices") or [{}])[0]
            failed = answer.get("error") or choice.get("error") or {}
            if response.is_success and not failed and "message" in choice:
                reply = self._read(answer, time.perf_counter() - started)
                problem = "" if reply.truncated else _wrong_shape(reply, schema)
                if wrong and not problem and not reply.truncated:
                    problem = wrong(reply.text)
                outcome = "truncated" if reply.truncated else "error" if problem else "ok"
                self._write_down(role, started, answer, outcome, reply.usage)
                # Asking again for an answer that was cut off would cut it off again.
                if not problem:
                    return reply
                continue
            # An endpoint that fails late does so inside of an answer that began well.
            status = failed.get("code", 0) if response.is_success else response.status_code
            problem = f"{status or 'no answer'} {failed.get('message', '')}".strip()
            self._write_down(role, started, answer, "error")
            if status == httpx.codes.TOO_MANY_REQUESTS:
                # The count that left_today reads runs up to a minute behind.
                if "per-day" in problem or self.left_today() <= 0:
                    raise QuotaUsedUp
                if attempt == len(WAITS):
                    raise ProviderBusy(f"The provider of {self.model} is busy.")
                wait = max(_retry_after(response), WAITS_WHEN_BUSY[attempt])
            elif response.is_client_error and status not in _WORTH_RETRYING:
                break
        raise ModelFailed(f"{self.model} gave nothing usable for {role}: {problem}")

    def _wait_for_turn(self) -> None:
        with self._turn:
            wait = self._next_call - time.monotonic()
            if wait > 0:
                self._sleep(wait)
            self._next_call = time.monotonic() + SECONDS_BETWEEN_CALLS

    def _read(self, answer: dict[str, Any], seconds: float) -> Reply:
        choice, used = answer["choices"][0], answer.get("usage", {})
        cached = (used.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
        tokens_in, tokens_out = used.get("prompt_tokens", 0), used.get("completion_tokens", 0)
        list_price = (
            (tokens_in - cached) * self._price.input
            + cached * self._price.cached
            + tokens_out * self._price.output
        ) / 1_000_000
        message = {name: value for name, value in choice["message"].items() if value is not None}
        return Reply(
            text=(message.get("content") or "").strip(),
            message=message,
            usage=Usage(
                tokens_in, cached, tokens_out, Decimal(str(used.get("cost") or 0)), list_price
            ),
            truncated=choice.get("finish_reason") == "length",
            tool_calls=[
                ToolCall(call["id"], call["function"]["name"], call["function"]["arguments"])
                for call in message.get("tool_calls", [])
            ],
            seconds=round(seconds, 1),
        )

    def _write_down(
        self,
        role: str,
        started: float,
        answer: dict[str, Any] | None,
        outcome: str,
        usage: Usage | None = None,
    ) -> None:
        usage = usage or Usage()
        row = ModelCall(
            workspace_id=self._workspace_id,
            run_id=self.run_id,
            role=role,
            provider=(answer or {}).get("provider") or "openrouter",
            model=(answer or {}).get("model") or self.model,
            input_tokens=usage.input_tokens,
            cached_tokens=usage.cached_tokens,
            output_tokens=usage.output_tokens,
            billed_usd=usage.billed_usd,
            list_price_usd=usage.list_price_usd,
            latency_ms=round((time.perf_counter() - started) * 1000),
            outcome=outcome,
        )
        with Session(self._engine) as session, session.begin():
            session.add(row)
        log.info("model call", role=role, outcome=outcome, output_tokens=usage.output_tokens)


_WORTH_RETRYING = {httpx.codes.REQUEST_TIMEOUT, httpx.codes.CONFLICT}


def _retry_after(response: httpx.Response) -> float:
    """What the endpoint asks for, in seconds. It may also name a date, which none has done yet."""
    try:
        return float(response.headers.get("retry-after", 0))
    except ValueError:
        return 0.0


def _json(response: httpx.Response) -> dict[str, Any]:
    try:
        answer = response.json()
    except ValueError:
        return {}
    return answer if isinstance(answer, dict) else {}


def _wrong_shape(reply: Reply, schema: type[BaseModel] | None) -> str:
    if not reply.text and not reply.tool_calls:
        return "the answer was empty"
    if schema:
        try:
            schema.model_validate_json(reply.text)
        except ValidationError as error:
            return f"the answer does not have the agreed form ({error.error_count()} problems)"
    return ""
