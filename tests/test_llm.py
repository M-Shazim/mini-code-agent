import io
import json
import urllib.error
from datetime import datetime, timezone

import pytest

from mini_agent import llm
from mini_agent.llm import LLM, LLMError, deepseek_cost, is_peak

PEAK = datetime(2026, 12, 7, 7, 0, tzinfo=timezone.utc)      # Monday 07:00 UTC
OFF_PEAK = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)  # Monday 12:00 UTC
WEEKEND = datetime(2026, 12, 6, 7, 0, tzinfo=timezone.utc)    # Sunday


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


def fake_server(monkeypatch, replies, error_body=b'{"error":"x"}'):
    """replies: list of dicts (JSON reply) or ints (HTTP error code), used in order."""
    sent = []

    def urlopen(req, timeout):
        sent.append(json.loads(req.data))
        r = replies.pop(0)
        if isinstance(r, int):
            raise urllib.error.HTTPError(req.full_url, r, "err", {}, io.BytesIO(error_body))
        return FakeResponse(json.dumps(r).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    return sent


def reply(message, usage):
    return {"choices": [{"message": message}], "usage": usage}


def test_peak_hours():
    assert is_peak(PEAK) and not is_peak(OFF_PEAK) and not is_peak(WEEKEND)


def test_deepseek_cost():
    usage = {"prompt_tokens": 1_000_000, "prompt_cache_hit_tokens": 0, "completion_tokens": 1_000_000}
    assert deepseek_cost(usage) == pytest.approx(1.32 + 3.96)  # always the peak price: never too low
    cached = {"prompt_tokens": 1_000_000, "prompt_cache_hit_tokens": 1_000_000, "completion_tokens": 0}
    assert deepseek_cost(cached) == pytest.approx(0.044)


def test_chat_keeps_reasoning_and_uses_openrouter_cost(monkeypatch):
    msg = {"role": "assistant", "content": None, "reasoning_content": "thinking...", "refusal": None,
           "tool_calls": [{"id": "1", "type": "function", "function": {"name": "list_files", "arguments": "{}"}}]}
    sent = fake_server(monkeypatch, [reply(msg, {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001})])
    message, usage, cost = LLM("k", "openrouter").chat([{"role": "user", "content": "hi"}], tools=[{"x": 1}])
    assert message["reasoning_content"] == "thinking..."  # must go back to the API next turn
    assert "content" not in message and "refusal" not in message
    assert cost == 0.001
    assert sent[0]["model"] == "deepseek/deepseek-v4-pro" and sent[0]["tools"] == [{"x": 1}]
    assert sent[0]["reasoning"] == {"enabled": True} and sent[0]["max_tokens"] > 0


def test_deepseek_thinking_switch(monkeypatch):
    sent = fake_server(monkeypatch, [reply({"role": "assistant", "content": "ok"}, {})])
    LLM("k", "deepseek", thinking=False).chat([])
    assert sent[0]["thinking"] == {"type": "disabled"} and sent[0]["model"] == "deepseek-v4-pro"


def test_retries_then_succeeds(monkeypatch):
    sent = fake_server(monkeypatch, [503, 429, reply({"role": "assistant", "content": "ok"}, {})])
    message, _, _ = LLM("k").chat([])
    assert message["content"] == "ok" and len(sent) == 3


def test_bad_key_is_not_retried(monkeypatch):
    sent = fake_server(monkeypatch, [401])
    with pytest.raises(LLMError, match="401"):
        LLM("k").chat([])
    assert len(sent) == 1


def test_gives_up_after_retries(monkeypatch):
    fake_server(monkeypatch, [500, 500, 500, 500])
    with pytest.raises(LLMError, match="HTTP 500"):
        LLM("k").chat([])


def test_zen_free_model_costs_nothing(monkeypatch):
    sent = fake_server(monkeypatch, [reply({"role": "assistant", "content": "ok"}, {"completion_tokens": 9})])
    _, _, cost = LLM("k", "zen").chat([])
    assert cost == 0.0 and sent[0]["model"] == "deepseek-v4.1-flash-free"
    assert "thinking" not in sent[0] and "reasoning" not in sent[0]


def test_usage_limit_is_not_retried(monkeypatch):
    sent = fake_server(monkeypatch, [429], error_body=b'{"error":{"type":"FreeUsageLimitError"}}')
    with pytest.raises(LLMError, match="limit"):
        LLM("k", "zen").chat([])
    assert len(sent) == 1


def test_list_models_free_first_and_tools_only(monkeypatch):
    data = {"data": [
        {"id": "paid/a", "pricing": {"prompt": "0.1", "completion": "0.2"}, "supported_parameters": ["tools"]},
        {"id": "no/tools:free", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": []},
        {"id": "z/free:free", "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": ["tools"]},
    ]}
    monkeypatch.setattr(llm.urllib.request, "urlopen", lambda req, timeout: FakeResponse(json.dumps(data).encode()))
    models = llm.list_models("openrouter")
    assert [m["id"] for m in models] == ["openrouter/free", "z/free:free", "paid/a"]
    assert [m["free"] for m in models] == [True, True, False]


def test_daily_limit_is_not_retried(monkeypatch):
    body = b'{"error":{"message":"Rate limit exceeded: free-models-per-day"}}'
    sent = fake_server(monkeypatch, [429, 429], error_body=body)
    with pytest.raises(llm.LLMError, match="waiting will not help"):
        llm.LLM("k", "openrouter").chat([{"role": "user", "content": "hi"}])
    assert len(sent) == 1


def test_price_table_cost(monkeypatch):
    fake_server(monkeypatch, [reply({"role": "assistant", "content": "hi"},
                                    {"prompt_tokens": 1_000_000, "completion_tokens": 1_000_000})])
    _, _, cost = llm.LLM("k", "freemodel").chat([{"role": "user", "content": "hi"}])
    assert cost == pytest.approx(0.5 + 1.5)


def test_cached_tokens_from_either_provider_style():
    assert llm.cached_tokens({"prompt_cache_hit_tokens": 7}) == 7
    assert llm.cached_tokens({"prompt_tokens_details": {"cached_tokens": 5}}) == 5
    assert llm.cached_tokens({"prompt_tokens": 9}) == 0


def test_timed_out_paid_request_is_not_sent_again(monkeypatch):
    calls = []

    def slow(req, timeout):
        calls.append(1)
        raise TimeoutError("timed out")

    monkeypatch.setattr(llm.urllib.request, "urlopen", slow)
    with pytest.raises(LLMError, match="not sent again"):
        LLM("k", "deepseek").chat([{"role": "user", "content": "hi"}])
    assert len(calls) == 1
