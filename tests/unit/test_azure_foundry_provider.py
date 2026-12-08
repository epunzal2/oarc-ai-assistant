"""Azure Foundry provider tests; no network calls."""

from unittest.mock import MagicMock, patch

import pytest

from src.rag import config
from src.rag.llm_provider import AzureFoundryProvider, VLLMProvider, get_llm_provider


def _provider(**overrides):
    kwargs = dict(
        base_url="https://example-res.openai.azure.com/openai/",
        model="gpt-5.6-luna",
        api_key="test-key",
        max_context_tokens=32768,
        max_output_tokens=2048,
        temperature=0.0,
        top_p=0.95,
        health_url="https://should-not-be-sent",
    )
    kwargs.update(overrides)
    return AzureFoundryProvider(**kwargs)


def test_payload_uses_reasoning_model_parameters():
    provider = _provider(reasoning_effort="low")
    payload = provider._payload("hello", stream=True)

    assert payload["model"] == "gpt-5.6-luna"
    assert payload["max_completion_tokens"] == 2048
    assert payload["reasoning_effort"] == "low"
    assert payload["stream"] is True
    for forbidden in ("max_tokens", "temperature", "top_p", "health_url"):
        assert forbidden not in payload


def test_max_tokens_generation_kwarg_is_renamed():
    provider = _provider(max_output_tokens=None, max_tokens=900)
    payload = provider._payload("hello", stream=False)
    assert payload["max_completion_tokens"] == 900
    assert "max_tokens" not in payload


def test_reasoning_effort_from_env(monkeypatch):
    monkeypatch.setenv("FOUNDRY_REASONING_EFFORT", "minimal")
    assert _provider()._payload("hi", stream=False)["reasoning_effort"] == "minimal"


def test_headers_use_api_key_not_bearer(monkeypatch):
    monkeypatch.delenv("FOUNDRY_AUTH_MODE", raising=False)
    headers = _provider()._headers()
    assert headers["api-key"] == "test-key"
    assert "Authorization" not in headers


def test_bearer_auth_mode_for_entra_tokens(monkeypatch):
    monkeypatch.setenv("FOUNDRY_AUTH_MODE", "bearer")
    headers = _provider(api_key="entra-token")._headers()
    assert headers["Authorization"] == "Bearer entra-token"
    assert "api-key" not in headers


def test_completions_url_targets_v1_route():
    assert _provider()._completions_url == (
        "https://example-res.openai.azure.com/openai/v1/chat/completions"
    )


def test_missing_base_url_fails_clearly(monkeypatch):
    monkeypatch.delenv("FOUNDRY_BASE_URL", raising=False)
    with pytest.raises(ValueError, match="FOUNDRY_BASE_URL"):
        AzureFoundryProvider(model="gpt-5.6-luna")


def test_factory_returns_foundry_provider():
    provider = get_llm_provider("azure_foundry", base_url="https://x.openai.azure.com/openai")
    assert isinstance(provider, AzureFoundryProvider)


def test_foundry_settings_registered_without_default_health_url():
    assert "azure_foundry" in config.HTTP_PROVIDER_CONFIGS
    assert config.FOUNDRY_SETTINGS.health_url is None


def test_non_streaming_generate_reads_content():
    provider = _provider()
    response = MagicMock(status_code=200)
    response.json.return_value = {
        "choices": [{"message": {"content": "Use sbatch."}}],
        "usage": {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
    }
    with patch("src.rag.llm_provider.requests.post", return_value=response) as post:
        result = provider.generate("How do I submit a job?")
    assert result.text == "Use sbatch."
    sent = post.call_args.kwargs
    assert sent["headers"]["api-key"] == "test-key"
    assert "temperature" not in sent["json"]


def test_vllm_payload_no_longer_carries_health_url():
    provider = VLLMProvider(
        base_url="http://localhost:8000", model="m", max_output_tokens=16,
        health_url="http://localhost:8000/health", temperature=0.0,
    )
    payload = provider._payload("hi", stream=False)
    assert "health_url" not in payload
    assert payload["temperature"] == 0.0
