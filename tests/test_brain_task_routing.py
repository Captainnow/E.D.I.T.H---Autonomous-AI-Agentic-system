"""Task- and intensity-based routing across configured providers (OpenRouter free-only)."""

from __future__ import annotations

import json

import httpx
import pytest

from edith.server import edith_brain as b


@pytest.fixture(autouse=True)
def clean_brain_state(monkeypatch, tmp_path):
    b._BRAIN_HEALTH.clear()
    b._MODEL_HEALTH.clear()
    b._BRAIN_ACTIVE.update(
        provider="", model="", ms=0, task="", intensity="", score=0.0, reason=""
    )
    monkeypatch.setattr(b, "_brain_prefs_file", lambda: tmp_path / "brain-prefs.json")
    monkeypatch.setattr(
        "edith.server.cloud_router._load_keys",
        lambda: {
            "OPENROUTER_API_KEY": "or-test",
            "NVIDIA_API_KEY": "nv-test",
            "GEMINI_API_KEY": "gm-test",
        },
    )
    monkeypatch.delenv("EDITH_PROVIDER", raising=False)
    monkeypatch.delenv("EDITH_FALLBACK_PROVIDER", raising=False)


def test_all_openrouter_routing_models_are_free_only():
    for model in b.PROVIDER_META["openrouter"]["models"]:
        assert b._is_free_openrouter_model(model), f"Non-free model in catalog: {model}"
    for key, pairs in b._TASK_MODEL_PREFS.items():
        for prov, model in pairs:
            if prov == "openrouter":
                assert b._is_free_openrouter_model(model), (
                    f"Non-free OpenRouter model in {key}: {model}"
                )
    assert "openrouter/auto" not in b.PROVIDER_META["openrouter"]["models"]
    assert "openrouter/free" in b.PROVIDER_META["openrouter"]["models"]


def test_classify_task_and_intensity():
    hi = b.classify_task("hi edith")
    assert hi.task == "chat" and hi.intensity == "low"

    pc = b.classify_task("open chrome and click the first result")
    assert pc.task == "pc" and pc.intensity in ("low", "medium")

    code_med = b.classify_task("debug this python function that opens a file")
    assert code_med.task == "code" and code_med.intensity in ("medium", "high")

    code_hard = b.classify_task(
        "Write a comprehensive, step-by-step architecture and Python implementation "
        "to debug race conditions in an async FastAPI queue with trade-offs"
    )
    assert code_hard.task == "code" and code_hard.intensity == "high"
    assert code_hard.max_tokens >= 3200

    deep_reason = b.classify_task(
        "Prove why this algorithm converges and compare trade-offs in detail"
    )
    assert deep_reason.task == "reasoning" and deep_reason.intensity == "high"

    # Multi-round tool escalation raises intensity
    r0 = b.classify_task("open settings", rounds=0)
    r3 = b.classify_task("open settings", rounds=3)
    assert r3.score > r0.score
    assert r3.intensity == "high"


def test_candidate_providers_switches_by_task_and_intensity():
    chat_low = b.classify_task("hello")
    cands_chat = b._candidate_providers(task_profile=chat_low)
    assert cands_chat[0][0] == "nvidia"
    assert "lightning" in cands_chat[0][1]

    code_high = b.classify_task(
        "Architect and implement a thorough Python microservice with SQL transactions, "
        "pytest tests, and explain trade-offs step by step"
    )
    cands_code = b._candidate_providers(task_profile=code_high)
    assert cands_code[0][1].startswith("nvidia/nemotron-3-ultra-550b-a55b")
    assert any(p == "openrouter" and m.endswith(":free") for p, m in cands_code)
    assert ("openrouter", "openrouter/free") in cands_code

    # Code medium should prefer OpenRouter Nemotron 550B free directly
    code_med = b.classify_task("fix this python bug")
    cands_code_med = b._candidate_providers(task_profile=code_med)
    assert cands_code_med[0] == ("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free")


def test_openrouter_per_model_cooldown_rotates_to_next_free_model(monkeypatch):
    profile = b.classify_task("fix this python bug")
    b._note_brain_err(
        "openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free", "HTTP 429 rate limit"
    )
    cands = b._candidate_providers(task_profile=profile)
    # First OpenRouter model cooled down, so next healthy candidate moves ahead
    assert cands[0] != ("openrouter", "nvidia/nemotron-3-ultra-550b-a55b:free")
    # Other OpenRouter free models are NOT cooled down
    or_healthy = [m for p, m in cands[:6] if p == "openrouter"]
    assert or_healthy and "nvidia/nemotron-3-ultra-550b-a55b:free" not in or_healthy


def test_openrouter_headers_and_effort_quirk():
    body = {
        "model": "nvidia/nemotron-3.5-lightning:free",
        "messages": [{"role": "user", "content": "hi"}],
        "reasoning_effort": "none",
    }
    b._apply_provider_quirks(
        body,
        "openrouter",
        "https://openrouter.ai/api/v1/chat/completions",
        body["messages"],
        effort=None,
    )
    assert "reasoning_effort" not in body

    body2 = {
        "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
        "messages": [{"role": "user", "content": "prove it"}],
    }
    b._apply_provider_quirks(
        body2,
        "openrouter",
        "https://openrouter.ai/api/v1/chat/completions",
        body2["messages"],
        effort="high",
    )
    assert body2["reasoning_effort"] == "high"


def test_chat_sends_openrouter_headers_and_records_route(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(
            200,
            json={
                "model": "nvidia/nemotron-3-ultra-550b-a55b:free",
                "choices": [{"message": {"role": "assistant", "content": "fixed"}}],
            },
        )

    monkeypatch.setattr(
        b, "_HTTP", httpx.Client(transport=httpx.MockTransport(handler))
    )
    msg = b._chat([{"role": "user", "content": "fix this python bug"}], tools=False)
    assert msg["content"] == "fixed"
    assert seen
    assert "openrouter.ai" in str(seen[0].url)
    assert seen[0].headers.get("X-Title") == "E.D.I.T.H"
    sent = json.loads(seen[0].content)
    assert sent["model"] == "nvidia/nemotron-3-ultra-550b-a55b:free"

    st = b.brain_status()
    assert st["openrouter_free_only"] is True
    assert st["active"]["task"] == "code"
    assert st["active"]["provider"] == "openrouter"
    assert "code" in st["task_routes"]
    assert "task_map" in st and len(st["task_map"]) == 6


def test_task_map_is_complete_and_openrouter_free_only():
    task_map = b.build_task_model_map({"openrouter", "groq", "github"})
    ids = {t["id"] for t in task_map}
    assert ids == {"chat", "pc", "research", "creative", "code", "reasoning"}
    for entry in task_map:
        for tier in ("low", "medium", "high"):
            tinfo = entry["tiers"][tier]
            assert tinfo["ready_count"] >= 1
            assert tinfo["best"]
            for m in tinfo["models"]:
                if m["provider"] == "openrouter":
                    assert b._is_free_openrouter_model(m["model"])


def test_cloudflare_requires_account_id(monkeypatch):
    monkeypatch.setattr(
        "edith.server.cloud_router._load_keys",
        lambda: {"CLOUDFLARE_API_TOKEN": "cf-tok"},
    )
    assert "cloudflare" not in b._configured_providers()
    monkeypatch.setattr(
        "edith.server.cloud_router._load_keys",
        lambda: {
            "CLOUDFLARE_API_TOKEN": "cf-tok",
            "CLOUDFLARE_ACCOUNT_ID": "acct-123",
        },
    )
    assert "cloudflare" in b._configured_providers()
    url, headers, _ = b._endpoint(b.CLOUD_MODEL, "cloudflare")
    assert "accounts/acct-123/ai/v1/chat/completions" in url
    assert headers == {"Authorization": "Bearer cf-tok"}


def test_race_chat_stream_fastest_provider_wins(monkeypatch):
    import threading
    import time

    slow_started = threading.Event()

    def handler(req: httpx.Request) -> httpx.Response:
        if "openrouter.ai" in str(req.url):
            slow_started.set()
            time.sleep(0.5)
            body = b'data: {"model":"slow","choices":[{"delta":{"content":"slow"}}]}\n\ndata: [DONE]\n\n'
            return httpx.Response(200, content=body)
        body = b'data: {"model":"fast-win","choices":[{"delta":{"content":"fast"}}]}\n\ndata: [DONE]\n\n'
        return httpx.Response(200, content=body)

    b._save_brain_prefs(mode="auto", race_mode="race")
    monkeypatch.setattr(
        b, "_HTTP", httpx.Client(transport=httpx.MockTransport(handler))
    )
    t0 = time.monotonic()
    gen = b._chat_stream(
        [{"role": "user", "content": "fix this python bug"}],
        model=b.BRAIN_MODEL,
    )
    chunks = []
    msg = None
    while True:
        try:
            chunks.append(next(gen))
        except StopIteration as stop:
            msg = stop.value
            break
    elapsed = time.monotonic() - t0
    assert slow_started.is_set()
    assert "".join(chunks) == "fast"
    assert msg["content"] == "fast"
    assert elapsed < 0.45


def test_race_chat_returns_immediately_on_fast_winner(monkeypatch):
    import time

    def handler(req: httpx.Request) -> httpx.Response:
        if "openrouter.ai" in str(req.url):
            time.sleep(0.5)
            return httpx.Response(
                200,
                json={
                    "model": "slow",
                    "choices": [{"message": {"role": "assistant", "content": "slow"}}],
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "fast-win",
                "choices": [{"message": {"role": "assistant", "content": "fast"}}],
            },
        )

    b._save_brain_prefs(mode="auto", race_mode="race")
    monkeypatch.setattr(
        b, "_HTTP", httpx.Client(transport=httpx.MockTransport(handler))
    )
    t0 = time.monotonic()
    msg = b._chat([{"role": "user", "content": "fix this python bug"}], tools=False)
    elapsed = time.monotonic() - t0
    assert msg["content"] == "fast"
    assert elapsed < 0.45


def test_warm_brain_uses_zero_token_models_get(monkeypatch):
    seen_methods: list[tuple[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_methods.append((req.method, str(req.url)))
        if "generativelanguage.googleapis.com" in str(req.url):
            return httpx.Response(401, text="bad key")
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr(
        b, "_HTTP", httpx.Client(transport=httpx.MockTransport(handler))
    )
    b.warm_brain(background=False, force=True)
    assert seen_methods
    assert all(m == "GET" and url.endswith("/models") for m, url in seen_methods)
    assert b._BRAIN_HEALTH["gemini"]["cooldown_until"] > 0
    assert b._BRAIN_HEALTH["nvidia"]["ok"] is True


def test_brain_status_includes_race_and_connect_timeout():
    b._save_brain_prefs(mode="auto", race_mode="hedge")
    st = b.brain_status()
    assert st["race_mode"] == "hedge"
    assert st["race_top_n"] >= 2
    assert st["connect_timeout_s"] <= 10.0
    assert b._HTTP.timeout.connect == b.CONNECT_TIMEOUT_S


def test_select_race_wave_prefers_distinct_providers():
    cands = [
        ("openrouter", "m1:free"),
        ("openrouter", "m2:free"),
        ("openrouter", "m3:free"),
        ("gemini", "gemini-3.5-flash"),
        ("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b"),
    ]
    wave, rest = b._select_race_wave(cands, 3)
    assert [p for p, _ in wave] == ["openrouter", "gemini", "nvidia"]
    assert rest == [("openrouter", "m2:free"), ("openrouter", "m3:free")]
