import json
import sys

from decompnet.agents import zcode


def test_zcode_uses_the_available_models_and_effort_levels_from_its_app_server(tmp_path, monkeypatch):
    script = tmp_path / "zcode_stub.py"
    script.write_text(
        """import json, os, sys
with open(os.environ["ZCODE_CLI_SETTINGS_FILE"]) as file:
    settings = json.load(file)
assert not settings["features"]["mcp"]
assert all(not settings[name]["enabled"] for name in ("plugins", "hooks", "skills"))
request = json.loads(input())
assert request["method"] == "session/create"
assert "jsonrpc" not in request
assert request["params"]["persistence"] == "deferred"
print(json.dumps({"id": "server-1", "method": "session/requestRuntimePreferences"}), flush=True)
assert json.loads(input()) == {"id": "server-1", "result": {"nativeSearchEnhancementsEnabled": False}}
models = [
    {"ref": {"providerId": "plan", "modelId": "turbo"}, "label": "Turbo", "providerLabel": "Coding Plan",
     "reasoning": {"levels": [{"value": "disabled"}, {"value": "enabled"}]}},
    {"ref": {"providerId": "plan", "modelId": "plain"}},
    {"ref": {"providerId": "other-plan", "modelId": "locked"}, "disabledReason": "Subscribe"},
]
print(json.dumps({"id": request["id"], "result": {"settings": {"model": {"available": models}}}}), flush=True)
""",
        encoding="utf-8",
    )
    server = zcode.StdioCatalog
    monkeypatch.setattr(zcode, "StdioCatalog", lambda cmd, **kw: server([sys.executable, str(script)], **kw))

    assert zcode.ZCODE.discover_models("zcode") == [
        {"id": "plan/turbo", "name": "Turbo", "note": "Coding Plan", "efforts": ["disabled", "enabled"]},
        {"id": "plan/plain", "name": "plain", "note": "plan", "efforts": []},
    ]
    command, _ = zcode.ZCODE.session_command("zcode", tmp_path, "http://127.0.0.1:1/mcp", "token", "plan/turbo#disabled")
    assert command[command.index("--model") + 1] == "plan/turbo"
    assert command[command.index("--effort") + 1] == "disabled"


def test_zcode_reads_the_default_model_selection_from_its_native_provider_file(tmp_path, monkeypatch):
    config = tmp_path / "providers.json"
    config.write_text(json.dumps({"config": {"defaultModelSelection": {"providerId": "plan", "modelId": "turbo"}}}))
    monkeypatch.setenv("ZCODE_PERSONAL_PROVIDER_CONFIG_FILE", str(config))
    assert zcode.ZCODE.config_model() == "plan/turbo"
