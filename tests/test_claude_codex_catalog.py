import json
import subprocess
from pathlib import Path

from decompnet.agents.claude import CLAUDE
from decompnet.agents.codex import CODEX


def test_claude_catalog_preserves_model_specific_efforts_and_pins():
    response = {"type": "control_response", "response": {
        "request_id": "decomp-models", "response": {"models": [
            {"value": "default", "resolvedModel": "claude-opus-5-5", "supportedEffortLevels": ["low", "max"]},
            {"value": "opus", "resolvedModel": "claude-opus-5-5", "displayName": "Opus 5.5",
             "supportedEffortLevels": ["low", "max"]},
            {"value": "claude-opus-4-6", "displayName": "Opus 4.6", "supportedEffortLevels": ["low", "medium"]},
            {"value": "claude-haiku-4-5-20251001", "displayName": "Haiku 4.5"},
        ]},
    }}
    offered = {row["id"]: row for row in CLAUDE.read_models(["unrelated", json.dumps(response)])}
    assert set(offered) == {"opus", "claude-opus-5-5", "claude-opus-4-6", "claude-haiku-4-5-20251001"}
    assert offered["claude-opus-5-5"]["is_default"]
    assert offered["claude-opus-5-5"]["efforts"] == offered["opus"]["efforts"] == ["low", "max"]
    assert offered["claude-opus-4-6"]["efforts"] == ["low", "medium"]
    assert offered["claude-haiku-4-5-20251001"]["efforts"] == []


def test_claude_named_discovery_uses_only_the_selected_signin_and_control_request(monkeypatch, tmp_path):
    for key in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
                "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "other-account"))

    def run(cmd, **options):
        assert options["env"]["CLAUDE_CONFIG_DIR"] == str(tmp_path)
        assert Path(options["cwd"]) != tmp_path
        assert "--strict-mcp-config" in cmd
        assert json.loads(cmd[cmd.index("--settings") + 1]) == {"disableAllHooks": True}
        assert json.loads(options["input"])["request"] == {"subtype": "initialize"}
        return subprocess.CompletedProcess(cmd, 0, stdout="")

    monkeypatch.setattr("decompnet.agents.claude.subprocess.run", run)
    assert not CLAUDE.discover_account_models("claude", str(tmp_path))


def test_codex_catalog_offers_all_visible_models_and_passes_the_exact_effort(tmp_path):
    raw = {"models": [
        {"slug": "new-model", "display_name": "New Model", "visibility": "list",
         "supported_reasoning_levels": [{"effort": "low"}, {"effort": "ultra"}]},
        {"slug": "plain-model", "visibility": "list"},
        {"slug": "internal-model", "visibility": "hide", "supported_reasoning_levels": [{"effort": "max"}]},
    ]}
    offered = {row["id"]: row for row in CODEX.read_models([json.dumps(raw)])}
    assert set(offered) == {"new-model", "plain-model"}
    assert offered["new-model"]["is_default"] and offered["new-model"]["efforts"] == ["low", "ultra"]
    assert offered["plain-model"]["efforts"] == []
    command, _ = CODEX.session_command("codex", tmp_path, "http://127.0.0.1:7700/mcp", "token", "new-model#ultra")
    assert 'model_reasoning_effort="ultra"' in command
