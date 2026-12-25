"""The model client: what it sends, what it does after a failure, and what it writes down."""

from collections.abc import Callable, Iterator
from decimal import Decimal

import httpx2 as httpx
import pytest
from pydantic import BaseModel, ConfigDict
from sqlalchemy import Engine, delete, select
from sqlalchemy.orm import Session

from factkeeper.config import Settings
from factkeeper.db.models import ModelCall
from factkeeper.llm import (
    WAITS,
    WAITS_WHEN_BUSY,
    ModelFailed,
    OpenRouter,
    ProviderBusy,
    QuotaUsedUp,
    Usage,
)
from helpers import Endpoint, answer

ASKED = [{"role": "user", "content": "Hello"}]


class Colour(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str


Connect = Callable[..., OpenRouter]


@pytest.fixture
def connect(engine: Engine) -> Iterator[Connect]:
    yield lambda endpoint, **options: endpoint.connect(engine, **options)
    with Session(engine) as session, session.begin():
        session.execute(delete(ModelCall))


def written_down(engine: Engine) -> list[ModelCall]:
    with Session(engine) as session:
        return list(session.scalars(select(ModelCall).order_by(ModelCall.id)))


def test_text_only_goes_where_nothing_is_kept(connect: Connect) -> None:
    endpoint = Endpoint(answer())
    connect(endpoint).ask("test", ASKED)
    assert endpoint.bodies[0]["provider"] == {
        "zdr": True,
        "data_collection": "deny",
        "require_parameters": True,
    }


def test_only_public_text_may_go_elsewhere(connect: Connect) -> None:
    endpoint = Endpoint(answer())
    connect(endpoint, public=True).ask("test", ASKED)
    assert endpoint.bodies[0]["provider"] == {"require_parameters": True}


def test_a_call_is_priced_as_if_it_were_not_free(connect: Connect, engine: Engine) -> None:
    reply = connect(Endpoint(answer())).ask("answer", ASKED)
    # 600 new tokens at $1.40, 400 cached at $0.26 and 100 written at $4.40 for a million.
    assert reply.usage == Usage(1000, 400, 100, Decimal(0), Decimal("0.001384"))
    (row,) = written_down(engine)
    assert (row.role, row.provider, row.outcome) == ("answer", "Decart", "ok")
    assert (row.billed_usd, row.list_price_usd) == (Decimal(0), Decimal("0.001384"))


def test_a_failing_endpoint_is_asked_again(connect: Connect, engine: Engine) -> None:
    broken = httpx.Response(200, json={"choices": [{"error": {"message": "overloaded"}}]})
    endpoint = Endpoint(httpx.Response(503), httpx.ReadTimeout("slow"), broken, answer())
    assert connect(endpoint).ask("test", ASKED).text == "Hi"
    assert [row.outcome for row in written_down(engine)] == ["error", "error", "error", "ok"]
    assert [round(s) for s in endpoint.slept if s > 4] == [5, 10, 20]


def test_it_gives_up_and_says_why(connect: Connect) -> None:
    endpoint = Endpoint(*[httpx.Response(500) for _ in range(len(WAITS) + 1)])
    with pytest.raises(ModelFailed, match=r"for test: 500"):
        connect(endpoint).ask("test", ASKED)
    refused = Endpoint(httpx.Response(400, json={"error": {"message": "bad request"}}))
    with pytest.raises(ModelFailed, match="400 bad request"):
        connect(refused).ask("test", ASKED)
    assert len(refused.bodies) == 1


def test_the_end_of_the_daily_quota_is_not_an_error_of_the_model(connect: Connect) -> None:
    with pytest.raises(QuotaUsedUp, match="UTC"):
        connect(Endpoint(httpx.Response(429), left=0)).ask("test", ASKED)
    # The count can run behind, so the words of the refusal count as well.
    late = httpx.Response(429, json={"error": {"message": "limit: free-models-per-day"}})
    with pytest.raises(QuotaUsedUp):
        connect(Endpoint(late, left=2)).ask("test", ASKED)


def test_a_busy_provider_gets_time_because_failed_requests_count(connect: Connect) -> None:
    def refused(**headers: str) -> httpx.Response:
        return httpx.Response(429, headers=headers, json={"error": {"message": "busy"}})

    endpoint = Endpoint(refused(), refused(**{"retry-after": "900"}), answer())
    assert connect(endpoint).ask("test", ASKED).text == "Hi"
    assert [round(s) for s in endpoint.slept if s > 4] == [WAITS_WHEN_BUSY[0], 900]
    # Some endpoints begin an answer and fail inside of it.
    late = httpx.Response(200, json={"error": {"code": 429, "message": "busy"}})
    endpoint = Endpoint(*[late] * (len(WAITS) + 1))
    with pytest.raises(ProviderBusy, match="busy"):
        connect(endpoint).ask("test", ASKED)
    assert [round(s) for s in endpoint.slept if s > 4] == list(WAITS_WHEN_BUSY)


def test_an_answer_without_content_is_a_failure_and_no_crash(connect: Connect) -> None:
    for nothing in ("{}", '{"choices": []}', '{"choices": [{"finish_reason": "x"}]}', "<html>"):
        endpoint = Endpoint(httpx.Response(200, text=nothing), answer())
        assert connect(endpoint).ask("test", ASKED).text == "Hi"


def test_a_lost_connection_while_asking_for_the_quota_is_explained(connect: Connect) -> None:
    endpoint = Endpoint()
    model = connect(endpoint)

    def unreachable(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectTimeout("no network", request=request)

    model._http = httpx.Client(base_url="http://x", transport=httpx.MockTransport(unreachable))
    with pytest.raises(ModelFailed, match="ConnectTimeout"):
        model.left_today()


def test_an_answer_in_the_wrong_form_is_asked_for_again(connect: Connect) -> None:
    endpoint = Endpoint(answer("green"), answer('{"name": "green"}'))
    reply = connect(endpoint).ask("test", ASKED, schema=Colour)
    assert Colour.model_validate_json(reply.text).name == "green"
    assert endpoint.bodies[0]["response_format"]["json_schema"]["schema"]["required"] == ["name"]


def test_an_answer_that_was_cut_off_comes_back_marked(connect: Connect, engine: Engine) -> None:
    reply = connect(Endpoint(answer('{"na', finish="length"))).ask("test", ASKED, schema=Colour)
    assert reply.truncated
    assert written_down(engine)[0].outcome == "truncated"


def test_tool_calls_and_the_reasoning_behind_them_are_kept(connect: Connect) -> None:
    call = {"id": "1", "type": "function", "function": {"name": "search", "arguments": "{}"}}
    reply = connect(Endpoint(answer(None, tool_calls=[call], reasoning="Hm"))).ask("test", ASKED)
    assert [(c.name, c.arguments) for c in reply.tool_calls] == [("search", "{}")]
    assert reply.message == {"role": "assistant", "tool_calls": [call], "reasoning": "Hm"}


def test_without_a_key_it_says_how_to_get_one(engine: Engine) -> None:
    with pytest.raises(ModelFailed, match=r"openrouter\.ai/settings/keys"):
        OpenRouter(Settings(openrouter_api_key=""), engine, "r")  # type: ignore[arg-type]
