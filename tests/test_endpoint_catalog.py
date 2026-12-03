import httpx
import pytest

from decompnet.agents import api_catalog
from decompnet.agents.api import effort_parameters, endpoint_entry, message_text
from decompnet.app.support import session_options


def response(url, data):
    return httpx.Response(200, request=httpx.Request("GET", url), json=data)


def test_openrouter_reads_account_catalog_and_keeps_model_efforts(monkeypatch):
    entry = endpoint_entry({"id": "router", "provider": "openrouter", "api_key": "test", "model": "vendor/variable",
                            "reasoning_effort": "max"})

    def get(url, headers, timeout):
        assert url == "https://openrouter.ai/api/v1/models/user"
        assert headers["Authorization"] == "Bearer test"
        return response(url, {"data": [
            {"id": "vendor/variable", "supported_parameters": ["tools"],
             "reasoning": {"supported_efforts": ["none", "max", "low"], "mandatory": True}},
            {"id": "vendor/ordinary", "supported_parameters": ["tools"]},
            {"id": "vendor/image", "supported_parameters": ["width"]},
        ]})

    monkeypatch.setattr(api_catalog.httpx, "get", get)
    assert api_catalog.endpoint_models(entry) == [
        {"id": "vendor/variable", "name": "vendor/variable", "efforts": ["max", "low"]},
        {"id": "vendor/ordinary", "name": "vendor/ordinary", "efforts": []},
    ]
    assert api_catalog.endpoint_effort(entry, "vendor/variable", None) == "max"
    assert api_catalog.endpoint_effort(entry, "vendor/variable", "low") == "low"
    assert api_catalog.endpoint_effort(entry, "vendor/ordinary", None) is None
    assert "effort" not in session_options(entry | {"model": "vendor/ordinary"}, use_saved_effort=False)
    with pytest.raises(ValueError, match="does not offer effort max"):
        api_catalog.endpoint_effort(entry, "vendor/ordinary", "max")


def test_anthropic_catalog_follows_cursor_and_reads_supported_efforts(monkeypatch):
    entry = endpoint_entry({"provider": "anthropic", "api_key": "test"})
    asked = []

    def get(url, headers, timeout):
        assert headers["x-api-key"] == "test"
        asked.append(url)
        if len(asked) == 1:
            return response(url, {"has_more": True, "last_id": "some/id", "data": [
                {"id": "first", "display_name": "First", "capabilities": {
                    "effort": {"low": {"supported": True}, "xhigh": {"supported": True}, "high": {"supported": False}}
                }}
            ]})
        return response(url, {"has_more": False, "data": [{"id": "second"}]})

    monkeypatch.setattr(api_catalog.httpx, "get", get)
    assert api_catalog.endpoint_models(entry) == [
        {"id": "first", "name": "First", "efforts": ["low", "xhigh"]},
        {"id": "second", "name": "second", "efforts": []},
    ]
    assert asked == ["https://api.anthropic.com/v1/models?limit=1000",
                     "https://api.anthropic.com/v1/models?limit=1000&after_id=some%2Fid"]


def test_ollama_picker_reads_tool_support_and_native_thinking_values(monkeypatch):
    entry = endpoint_entry({"provider": "ollama"})
    url = entry["base_url"] + "/models"
    monkeypatch.setattr(api_catalog.httpx, "get", lambda *args, **kwargs: response(url, {"data": [
        {"id": "coder"}, {"id": "toggles"}, {"id": "embedding"}
    ]}))

    def post(url, headers, json, timeout):
        assert url == "http://127.0.0.1:11434/api/show"
        capabilities, values = {
            "coder": (["completion", "tools"], [False, "low", "high", "max"]),
            "toggles": (["completion", "tools"], [False, True]),
            "embedding": (["embedding"], []),
        }[json["model"]]
        return response(url, {"capabilities": capabilities, "thinking": {"values": values}})

    monkeypatch.setattr(api_catalog.httpx, "post", post)
    assert api_catalog.endpoint_models(entry) == [
        {"id": "coder", "name": "coder", "efforts": ["none", "low", "high", "max"]},
        {"id": "toggles", "name": "toggles", "efforts": ["off", "on"]},
    ]


def test_provider_effort_wire_fields_and_mistral_message_chunks():
    assert effort_parameters("openrouter.ai", "xhigh") == {"reasoning": {"effort": "xhigh"}}
    assert effort_parameters("api.z.ai", "off") == {"thinking": {"type": "disabled"}}
    assert effort_parameters("api.z.ai", "max") == {"thinking": {"type": "enabled"}, "reasoning_effort": "max"}
    assert effort_parameters("ollama.com", "on") == {"reasoning_effort": "high"}
    assert message_text({"content": [{"type": "thinking", "thinking": [{"type": "text", "text": "planning"}]},
                                     {"type": "text", "text": "answer"}]}) == ("answer", "planning")
