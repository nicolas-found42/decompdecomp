"""Mistral Vibe's browser sign-in and streaming, MCP-only CLI sessions."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

from . import SAID_CHARS, Agent
from .stdio_catalog import StdioCatalog

TOKEN_ENV = "DECOMP_VIBE_MCP_TOKEN"
PRIVATE_CONFIG = ('enable_connectors = false\nenable_auto_update = false\ndisabled_skills = ["*"]\n'
                  'experimental_enable_remote_plugins = false\nexperimental_enable_registry_skills = false\n')


def login_home() -> Path:
    return Path(os.environ.get("VIBE_HOME") or Path.home() / ".vibe").expanduser()


class MistralVibe(Agent):
    id = "vibe"
    name = "Mistral Vibe"
    vendor = "Mistral AI"
    command = "vibe"
    docs = "https://docs.mistral.ai/vibe/code/cli"
    install = "curl -fsSL https://mistral.ai/vibe/install.sh | bash"
    windows_install = "uv tool install --python 3.14 mistral-vibe"
    signin = "Run `vibe --setup` in Terminal, choose Launch browser, and sign in with your Mistral account."
    takes_effort = True
    efforts = ("off", "low", "medium", "high", "xhigh", "max")

    def fallback_models(self):
        return [{"id": "mistral-large-4-0", "name": "Mistral Large 4", "note": "Mistral Vibe",
                 "efforts": ["low", "medium", "high"]}]

    def discover_models(self, path):
        # The package installs its app server alongside the CLI. Use the same profile isolation as a helper.
        executable = Path(path)
        server = shutil.which("vibe-app-server", path=str(executable.parent))
        if not server:
            server = shutil.which("vibe-app-server", path=str(executable.resolve().parent))
        if not server:
            raise FileNotFoundError("vibe-app-server")
        with TemporaryDirectory(prefix="decomp-vibe-catalog-") as directory:
            work = Path(directory)
            home = work / "vibe"
            home.mkdir(mode=0o700)
            (home / "config.toml").write_text(PRIVATE_CONFIG, encoding="utf-8")
            env = self.session_environment({}, dict(os.environ, VIBE_HOME=str(home)))
            with StdioCatalog([server, "--cli-plugins"], cwd=work, env=env) as catalog:
                catalog.call("initialize", {"clientInfo": {"name": "decompdecomp", "version": "1", "entrypoint": "cli"}})
                catalog.notify("initialized", {})
                result = catalog.call("config/read", {"cwd": directory, "refreshModelCatalog": True})
        return self.read_catalog(result)

    @staticmethod
    def read_catalog(result):
        config = result.get("config") or {}
        rows = config.get("models") or []
        return [
            {"id": row["alias"], "name": row.get("displayName") or row["alias"], "note": "Mistral Vibe",
             "efforts": [level for level in row.get("thinkingLevels") or [] if isinstance(level, str) and level],
             "is_default": row["alias"] == config.get("defaultModelAlias")}
            for row in rows
            if (isinstance(row, dict) and row.get("alias")
                and row.get("requires") is None and row.get("missingApiKey") is None)
        ]

    def session_command(self, exe, workdir, mcp_url, token, model):
        home = workdir / "vibe-home"
        home.mkdir(mode=0o700, exist_ok=True)
        # Vibe only reads this helper's MCP configuration. The project bearer travels in the environment.
        config = (PRIVATE_CONFIG + '[[mcp_servers]]\nname = "decomp"\ntransport = "streamable-http"\n'
                  f'url = {json.dumps(mcp_url)}\n[mcp_servers.auth]\ntype = "static"\napi_key_env = "{TOKEN_ENV}"\n')
        (home / "config.toml").write_text(config, encoding="utf-8")
        cmd = [exe, "--output", "streaming", "--enabled-tools", "decomp_*", "--auto-approve",
               "--max-turns", "100"]
        selected, _, effort = (model or "").partition("#")
        if selected:
            cmd.extend(("--model", selected))
        if effort:
            cmd.extend(("--thinking", effort))
        return [*cmd, "-p"], {"VIBE_HOME": str(home), TOKEN_ENV: token}

    def session_environment(self, options, env):
        source = login_home()
        home = env["VIBE_HOME"]
        # Keep native keyring access. Personal config, plugins, shell-injected model credentials and backend
        # overrides must not change the helper's account, tools, or the destination of its requests.
        clean = {k: v for k, v in env.items() if not k.upper().startswith(("MISTRAL_", "VIBE_"))}
        clean["VIBE_HOME"] = home
        # Vibe's supported browser setup stores its credential here when no OS keyring is available.
        # Import just the entry written by Vibe's dotenv writer, without sourcing the user's environment file.
        try:
            lines = (source / ".env").read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            lines = []
        for line in lines:
            key, sep, value = line.partition("=")
            if sep and key.strip() == "MISTRAL_API_KEY" and value.strip():
                clean["MISTRAL_API_KEY"] = value.strip().strip("\"'")
        return clean

    def clean_stderr(self, line):
        if "missing mistral_api_key" in line.lower():
            return "Authentication required. " + self.signin
        return super().clean_stderr(line)

    def parse(self, event, state):
        if event.get("type") == "effect":
            detail = event.get("detail") or {}
            name = detail.get("toolName") or event.get("title") or ""
            if name.startswith("mcp_decomp."):
                return [("tool", name.removeprefix("mcp_decomp.") + "()")]
        if event.get("type") == "message" and event.get("role") == "assistant":
            return [("text", block["text"][:SAID_CHARS]) for block in event.get("content", [])
                    if block.get("type") == "text" and block.get("text")]
        return []


VIBE = MistralVibe()
