"""Talk to DeepSeek (official API or OpenRouter) using only the standard library.

Both use the OpenAI chat format, so only the URL, key and model name differ.
"""
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

PROVIDERS = {
    "deepseek": {"url": "https://api.deepseek.com/chat/completions", "model": "deepseek-v4-pro"},
    "openrouter": {"url": "https://openrouter.ai/api/v1/chat/completions", "model": "deepseek/deepseek-v4-pro"},
    # free DeepSeek Flash through OpenCode Zen, only for development testing
    "zen": {"url": "https://opencode.ai/zen/v1/chat/completions", "model": "deepseek-v4.1-flash-free"},
    # DeepSeek V4.1 Flash through freemodel.in, for cheap testing; prices from its /v1/models (USD per 1M)
    "freemodel": {"url": "https://freemodel.in/v1/chat/completions", "model": "deepseek-v4.1-flash-1017",
                  "price": {"input": 0.5, "output": 1.5}},
}

# deepseek-v4-pro peak prices, USD per 1M tokens (api-docs.deepseek.com, checked 7 Dec 2026).
# Off-peak is half price, but the budget always counts the peak price: the count may be too high, never too
# low, so the cost limit holds even if the off-peak hours change. OpenRouter reports the exact cost itself.
PRICE = {"cache_hit": 0.044, "cache_miss": 1.32, "output": 3.96}
PEAK_HOURS_UTC = [(1, 4), (6, 10)]  # Mon-Fri only

RETRY_CODES = {429, 500, 502, 503, 504}
RETRIES = 3
TIMEOUT = 600  # seconds; thinking replies can be slow
# a request that timed out may still have been billed, so it is never sent again on a paid provider
PAID = {"deepseek", "openrouter", "freemodel"}
MAX_TOKENS = 32_000  # per reply (thinking + answer); without it OpenRouter reserves credit for 131K


class LLMError(Exception):
    pass


def is_peak(now=None):
    now = now or datetime.now(timezone.utc)
    return now.weekday() < 5 and any(a <= now.hour < b for a, b in PEAK_HOURS_UTC)


def cached_tokens(usage):
    """Prompt tokens the provider served from its cache (DeepSeek and OpenAI-style names)."""
    details = usage.get("prompt_tokens_details") or {}
    return usage.get("prompt_cache_hit_tokens") or details.get("cached_tokens") or 0


def deepseek_cost(usage):
    """Dollar cost of one call from DeepSeek's usage numbers, at the peak price (an upper bound)."""
    prompt = usage.get("prompt_tokens", 0)
    hit = usage.get("prompt_cache_hit_tokens", 0)
    miss = usage.get("prompt_cache_miss_tokens", prompt - hit)
    out = usage.get("completion_tokens", 0)  # includes thinking tokens
    cost = (hit * PRICE["cache_hit"] + miss * PRICE["cache_miss"] + out * PRICE["output"]) / 1_000_000
    return cost


class LLM:
    def __init__(self, api_key, provider="deepseek", model=None, thinking=True):
        if provider not in PROVIDERS:
            raise ValueError(f"unknown provider {provider}")
        self.api_key = api_key
        self.provider = provider
        self.url = PROVIDERS[provider]["url"]
        self.model = model or PROVIDERS[provider]["model"]
        self.thinking = thinking

    def chat(self, messages, tools=None):
        """One call. Returns (assistant_message_dict, usage_dict, cost_usd)."""
        body = {"model": self.model, "messages": messages, "max_tokens": MAX_TOKENS}
        if tools:
            body["tools"] = tools
        if self.provider == "deepseek":
            body["thinking"] = {"type": "enabled" if self.thinking else "disabled"}
        elif self.provider == "openrouter":
            body["reasoning"] = {"enabled": self.thinking}

        data = self._post(body)
        try:
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError):
            raise LLMError(f"unexpected reply: {str(data)[:500]}")
        usage = data.get("usage", {})
        if "cost" in usage:
            cost = usage["cost"]
        elif self.provider == "zen" and self.model.endswith("-free"):
            cost = 0.0
        elif "price" in PROVIDERS[self.provider]:
            price = PROVIDERS[self.provider]["price"]
            cost = (usage.get("prompt_tokens", 0) * price["input"]
                    + usage.get("completion_tokens", 0) * price["output"]) / 1_000_000
        else:
            cost = deepseek_cost(usage)
        # keep the whole message: DeepSeek needs reasoning_content sent back when tools are used
        message = {k: v for k, v in message.items() if v is not None and k != "refusal"}
        return message, usage, cost

    def _post(self, body):
        payload = json.dumps(body).encode("utf-8")
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json",
                   "User-Agent": "mini-code-agent/0.1"}  # some gateways block the default Python-urllib agent
        for attempt in range(RETRIES + 1):
            req = urllib.request.Request(self.url, data=payload, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                    return json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", errors="replace")[:500]
                if e.code == 401:
                    raise LLMError("API key was rejected (401). Check the key.")
                if e.code == 429 and any(w in detail.lower() for w in ("usagelimit", "quota", "per-day", "per_day")):
                    raise LLMError(f"Usage limit reached, waiting will not help (429): {detail}")
                if e.code == 403 and "FreeTier" in detail:
                    raise LLMError(f"This free model only works inside the opencode app (403): {detail}")
                if e.code == 402:
                    hint = " On OpenRouter, pick a model ending in ':free'." if self.provider == "openrouter" else ""
                    raise LLMError(f"Not enough balance on the API account (402).{hint} {detail}")
                if e.code not in RETRY_CODES or attempt == RETRIES:
                    raise LLMError(f"HTTP {e.code}: {detail}")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                timed_out = isinstance(e, TimeoutError) or isinstance(getattr(e, "reason", None), TimeoutError)
                if timed_out and self.provider in PAID:
                    raise LLMError(f"no reply after {TIMEOUT}s; not sent again, since the provider may have billed "
                                   "it already. The chat is saved: send 'continue' to go on.")
                if attempt == RETRIES:
                    raise LLMError(f"network error: {e}")
            time.sleep(2 ** (attempt + 1))  # 2, 4, 8 seconds


FREE_AUTO = "openrouter/free"  # OpenRouter picks any free model that is available right now


def list_models(provider, api_key=""):
    """Models the provider offers that can call tools: list of {"id", "free"}, free ones first."""
    if provider == "zen":
        return [{"id": PROVIDERS["zen"]["model"], "free": True}]
    url = {"openrouter": "https://openrouter.ai/api/v1/models", "deepseek": "https://api.deepseek.com/models",
           "freemodel": "https://freemodel.in/v1/models"}[provider]
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}", "User-Agent": "mini-code-agent/0.1"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8"))["data"]
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as e:
        raise LLMError(f"could not load the model list: {e}")
    if provider == "deepseek":
        return [{"id": m["id"], "free": False} for m in data]
    if provider == "freemodel":
        return [{"id": m["id"], "free": False} for m in data if "tools" in m.get("capabilities", [])]
    models = [{"id": m["id"], "free": all(v in ("0", 0) for v in m.get("pricing", {}).values())}
              for m in data if "tools" in m.get("supported_parameters", []) and m["id"] != FREE_AUTO]
    models.sort(key=lambda m: (not m["free"], m["id"]))
    return [{"id": FREE_AUTO, "free": True}] + models


def load_env(path=".env"):
    """Read KEY=value lines into os.environ (dev helper; the app takes the key from the GUI)."""
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.strip().split("=", 1)
                os.environ.setdefault(k, v)


if __name__ == "__main__":
    # quick live check: one tool call, then send the result back
    from mini_agent.tools import TOOL_SPECS

    load_env()
    # first key found wins: DEEPSEEK_API_KEY, OPENCODE_API_KEY, OPENROUTER_API_KEY
    for provider, var in [("deepseek", "DEEPSEEK_API_KEY"), ("zen", "OPENCODE_API_KEY"),
                          ("openrouter", "OPENROUTER_API_KEY")]:
        if os.environ.get(var):
            break
    llm = LLM(os.environ[var], provider)
    messages = [{"role": "user", "content": "List the files in the current folder using a tool, then say how many there are."}]
    total = 0.0
    for turn in range(3):
        msg, usage, cost = llm.chat(messages, TOOL_SPECS)
        total += cost
        messages.append(msg)
        print(f"turn {turn + 1}: keys={sorted(msg)} tokens in/out={usage.get('prompt_tokens')}/"
              f"{usage.get('completion_tokens')} cost=${cost:.6f}")
        if not msg.get("tool_calls"):
            print("answer:", msg.get("content"))
            break
        for call in msg["tool_calls"]:
            print("  tool call:", call["function"]["name"], call["function"]["arguments"])
            messages.append({"role": "tool", "tool_call_id": call["id"], "content": "README.md\nspec.json\ngame.py"})
    print(f"provider={provider} model={llm.model} total=${total:.6f}")
