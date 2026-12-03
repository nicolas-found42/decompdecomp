import tomllib

from decompnet import agents
from decompnet.agents.vibe import TOKEN_ENV, VIBE
from decompnet.app import agents as helpers


def test_vibe_uses_its_login_and_only_the_projects_mcp_tools(tmp_path, monkeypatch):
    login = tmp_path / "login"
    login.mkdir()
    (login / ".env").write_text("MISTRAL_API_KEY='from-browser'\nUNRELATED=private\n")
    (login / "config.toml").write_text('[[mcp_servers]]\nname = "personal"\n')
    monkeypatch.setenv("VIBE_HOME", str(login))
    work = tmp_path / "helper"
    work.mkdir()
    cmd, more = VIBE.session_command("vibe", work, "http://localhost:6464/mcp", "project-token", "some-model")
    env = VIBE.session_environment({}, {"MISTRAL_API_KEY": "shell-key", "VIBE_APP_SERVER_CMD": "custom"} | more)
    assert env[TOKEN_ENV] == "project-token" and env["MISTRAL_API_KEY"] == "from-browser"
    assert "VIBE_APP_SERVER_CMD" not in env and "UNRELATED" not in env
    assert cmd[-1] == "-p" and cmd[cmd.index("--enabled-tools") + 1] == "decomp_*"
    assert "project-token" not in cmd
    cfg = tomllib.loads((work / "vibe-home/config.toml").read_text())
    assert not cfg["enable_connectors"]
    assert cfg["mcp_servers"] == [{"name": "decomp", "transport": "streamable-http", "url": "http://localhost:6464/mcp",
                                  "auth": {"type": "static", "api_key_env": TOKEN_ENV}}]
    (login / ".env").unlink()
    env = VIBE.session_environment({}, {"HOME": "/real-home", "MISTRAL_API_KEY": "shell-key"} | more)
    assert env["HOME"] == "/real-home" and "MISTRAL_API_KEY" not in env


def test_vibe_stream_and_signin_prompt():
    assert agents.get("vibe") is VIBE
    assert VIBE.parse({"type": "effect", "detail": {"toolName": "mcp_decomp.list_functions"}}, {}) == [
        ("tool", "list_functions()")]
    assert not VIBE.parse({"type": "effect", "detail": {"toolName": "search_tool_functions"}}, {})
    assert VIBE.parse({"type": "message", "role": "assistant", "content": [{"type": "text", "text": "func_0"}]}, {}) == [
        ("text", "func_0")]
    error = VIBE.clean_stderr("Error: Missing MISTRAL_API_KEY environment variable for mistral provider")
    assert helpers._SIGNED_OUT.search(error) and "vibe --setup" in error


def test_vibe_catalog_uses_cli_aliases_and_thinking_levels(tmp_path):
    rows = VIBE.read_catalog({"config": {"defaultModelAlias": "zai-glm-5-3", "models": [
        {"alias": "zai-glm-5-3", "displayName": "GLM 5.3", "thinkingLevels": ["low", "high", "max"]},
        {"alias": "deepseek-v4-1-flash-1017", "displayName": "DeepSeek V4.1 Flash",
         "thinkingLevels": ["off", "low", "high", "max"]},
        {"alias": "locked", "requires": {"type": "upgrade"}},
        {"alias": "unsigned", "missingApiKey": {"name": "token"}},
    ]}})
    assert {row["id"]: row["efforts"] for row in rows} == {
        "zai-glm-5-3": ["low", "high", "max"],
        "deepseek-v4-1-flash-1017": ["off", "low", "high", "max"],
    }
    assert [row["id"] for row in rows if row["is_default"]] == ["zai-glm-5-3"]
    cmd, _ = VIBE.session_command("vibe", tmp_path, "http://127.0.0.1:1/mcp", "token",
                                  "deepseek-v4-1-flash-1017#off")
    assert cmd[cmd.index("--model") + 1] == "deepseek-v4-1-flash-1017"
    assert cmd[cmd.index("--thinking") + 1] == "off"
