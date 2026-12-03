import json
import sys

from decompnet.agents import antigravity, cursor, opencode


def test_cursor_reads_large_catalog_from_regular_file(tmp_path):
    launcher = tmp_path / "model_catalog.py"
    launcher.write_text("import os, stat\n"
                        "assert stat.S_ISREG(os.fstat(1).st_mode)\n"
                        "for i in range(351): print(f'model-{i} - Name {i}')\n", encoding="utf-8")

    class PythonCatalog(cursor.Cursor):
        models_args = (str(launcher),)

    rows = PythonCatalog().discover_models(sys.executable)
    assert len(rows) == 351 and rows[-1]["id"] == "model-350"


def test_cursor_launches_the_variant_with_the_same_speed(tmp_path, monkeypatch):
    monkeypatch.setenv("CURSOR_API_KEY", "mock-key")
    cmd, _ = cursor.CURSOR.session_command(
        "cursor-agent", tmp_path, "http://localhost", "test-token", "gpt-5.3-codex-high-fast#xhigh",
    )
    assert cmd[cmd.index("--model") + 1] == "gpt-5.3-codex-xhigh-fast"


def test_antigravity_only_offers_levels_published_for_each_model(tmp_path):
    rows = antigravity.ANTIGRAVITY.read_models([
        "gemini-4-carbon-low\tGemini 4 Carbon (Low)", "gemini-4-carbon-high\tGemini 4 Carbon (High)",
        "gemini-4-neon-medium\tGemini 4 Neon (Medium)", "gemini-4-neon-xhigh\tGemini 4 Neon (XHigh)",
        "gemini-pro-orchestrator\tOrchestrator (Carbon)",
    ])
    assert [row["efforts"] for row in rows] == [["low", "high"], ["low", "high"], ["medium", "xhigh"],
                                                ["medium", "xhigh"], []]
    cmd, _ = antigravity.ANTIGRAVITY.session_command(
        "agy", tmp_path, "http://localhost", "test-token", "gemini-4-carbon-low#high",
    )
    assert cmd[cmd.index("--model") + 1] == "gemini-4-carbon-high"
    assert "--effort" not in cmd


def test_opencode_projects_go_model_ids_and_variants_without_credentials():
    rows = opencode.OPENCODE.read_models([json.dumps({"data": [
        {"providerID": "opencode-go", "id": "custom@date", "modelID": "native-id", "name": "Go Model",
         "settings": {"apiKey": "test-sensitive"}, "variants": [{"id": "none"}, {"id": "high"}]},
        {"providerID": "other", "id": "never-listed", "variants": [{"id": "max"}]},
    ]})])
    assert rows == [{"id": "opencode-go/custom@date", "name": "Go Model", "note": "OpenCode Go",
                     "efforts": ["none", "high"]}]


def test_opencode_records_legacy_catalog_variants_and_uses_the_native_flag(tmp_path, monkeypatch):
    rows = opencode.OPENCODE.read_models([
        "opencode-go/model", "{", '  "name": "Go Model", "variants": {"low": {}, "max": {}}', "}",
        "opencode-go/no-efforts",
    ])
    assert [row["efforts"] for row in rows] == [["low", "max"], []]
    model = "opencode-go/model#max"
    monkeypatch.setattr(opencode.OPENCODE, "standalone", lambda exe: False)
    cmd, _ = opencode.OPENCODE.session_command("opencode", tmp_path, "http://localhost", "test-token", model)
    assert cmd[cmd.index("-m") + 1] == "opencode-go/model" and cmd[cmd.index("--variant") + 1] == "max"
    monkeypatch.setattr(opencode.OPENCODE, "standalone", lambda exe: True)
    cmd, _ = opencode.OPENCODE.session_command("opencode", tmp_path, "http://localhost", "test-token", model)
    assert cmd[cmd.index("-m") + 1] == model and "--variant" not in cmd
