import types

import pytest
from langchain_core.messages import AIMessage

import agent.llm
from agent.config import FALLBACK_MODEL, MODEL_NAME, ConfigError
from agent.llm import call_llm, call_llm_structured, invoke_with_retry, models_used, start_tracking_models
from agent.schemas import Review
from tests.conftest import REAL_GET_LLM


class Flaky:
    def __init__(self, message, failures):
        self.message = message
        self.failures = failures
        self.calls = 0

    def invoke(self, prompt):
        self.calls += 1
        if self.calls <= self.failures:
            raise RuntimeError(self.message)
        return "ok"


@pytest.mark.parametrize("message", [
    "429 RESOURCE_EXHAUSTED",
    "503 UNAVAILABLE",
    "504 DEADLINE_EXCEEDED",
    "500 INTERNAL",
])
def test_temporary_errors_are_retried(message):
    model = Flaky(message, failures=2)

    assert invoke_with_retry(model, "prompt") == "ok"
    assert model.calls == 3


def test_gives_up_after_three_attempts_and_keeps_real_error():
    model = Flaky("503 UNAVAILABLE", failures=9)

    with pytest.raises(RuntimeError, match="503"):
        invoke_with_retry(model, "prompt")

    assert model.calls == 3


@pytest.mark.parametrize("message", [
    "400 INVALID_ARGUMENT",
    "429 RESOURCE_EXHAUSTED quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier",
])
def test_permanent_errors_are_not_retried(message):
    model = Flaky(message, failures=9)

    with pytest.raises(RuntimeError):
        invoke_with_retry(model, "prompt")

    assert model.calls == 1


@pytest.mark.parametrize("content", ["text", [{"type": "text", "text": "text"}]])
def test_call_llm_handles_both_reply_formats(monkeypatch, content):
    model = types.SimpleNamespace(invoke=lambda prompt: AIMessage(content=content))
    monkeypatch.setattr(agent.llm, "get_llm", lambda *args: model)

    assert call_llm("prompt") == "text"


def test_unreadable_structured_reply_fails_closed(monkeypatch):
    structured = types.SimpleNamespace(invoke=lambda prompt: None)
    model = types.SimpleNamespace(with_structured_output=lambda schema: structured)
    monkeypatch.setattr(agent.llm, "get_llm", lambda *args: model)

    with pytest.raises(ValueError):
        call_llm_structured(Review, "prompt")


class Answers:
    def __init__(self, text):
        self.text = text
        self.calls = 0

    def invoke(self, prompt):
        self.calls += 1
        return AIMessage(content=self.text)


def use_models(monkeypatch, main, fallback):
    monkeypatch.setattr(agent.llm, "get_llm", lambda model=MODEL_NAME: main if model == MODEL_NAME else fallback)


@pytest.mark.parametrize("message", [
    "503 UNAVAILABLE",
    "429 RESOURCE_EXHAUSTED quotaId: GenerateRequestsPerDayPerProjectPerModel-FreeTier",
])
def test_fallback_model_answers_when_main_model_is_unavailable(monkeypatch, message):
    main, fallback = Flaky(message, failures=9), Answers("from fallback")
    use_models(monkeypatch, main, fallback)
    start_tracking_models()

    assert call_llm("prompt") == "from fallback"
    assert fallback.calls == 1
    assert models_used() == [FALLBACK_MODEL]


def test_main_model_is_used_when_it_works(monkeypatch):
    main, fallback = Answers("from main"), Answers("from fallback")
    use_models(monkeypatch, main, fallback)
    start_tracking_models()

    assert call_llm("prompt") == "from main"
    assert fallback.calls == 0
    assert models_used() == [MODEL_NAME]


def test_other_errors_do_not_switch_models(monkeypatch):
    main, fallback = Flaky("400 INVALID_ARGUMENT", failures=9), Answers("from fallback")
    use_models(monkeypatch, main, fallback)

    with pytest.raises(RuntimeError, match="400"):
        call_llm("prompt")
    assert fallback.calls == 0


def test_fallback_can_be_turned_off(monkeypatch):
    monkeypatch.setenv("LUMINA_FALLBACK_MODEL", "")
    main, fallback = Flaky("503 UNAVAILABLE", failures=9), Answers("from fallback")
    use_models(monkeypatch, main, fallback)

    with pytest.raises(RuntimeError, match="503"):
        call_llm("prompt")
    assert fallback.calls == 0


def test_missing_api_key_raises_config_error(monkeypatch):
    REAL_GET_LLM.cache_clear()
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)

    with pytest.raises(ConfigError):
        REAL_GET_LLM()
