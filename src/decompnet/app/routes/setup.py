"""Compilers and tools (Setup), agents: installing them, finding which are installed, starting, stopping and
restarting helpers, and the settings.
"""

from __future__ import annotations

import shutil
import subprocess

import httpx
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from decompnet.hostenv import NO_WINDOW

from ... import agents as kinds
from ... import hostenv, linuxvm, toolchains
from ...agents.api_catalog import endpoint_effort, endpoint_models
from ...network import NetworkError
from .. import agents
from ..support import session_options, spread_sessions
from . import App


def register(app: App) -> None:
    net, mcp, manager, jobs = app.net, app.mcp, app.manager, app.jobs
    settings, guard, body, call, fail = app.settings, app.guard, app.body, app.call, app.fail

    @mcp.custom_route("/api/linux-vm", methods=["POST"])
    async def api_linux_vm(request: Request) -> Response:
        if (bad := guard(request, write=True)):
            return bad
        return JSONResponse({'job': jobs.start('linux-vm', lambda log: linuxvm.setup(log=log))})

    @mcp.custom_route("/api/toolchain", methods=["POST"])
    async def api_toolchain(request: Request) -> Response:
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        tid, accept = str(data.get("id", "")), bool(data.get("accept_license"))
        folder = str(data.get("folder") or "").strip() or None  # a local toolchain: a copy of the user's own (added to the ones set up)
        if folder:  # as the user wrote it: a Windows path becomes /mnt/c/... in WSL
            folder = hostenv.local_path(folder)
        return JSONResponse({"job": jobs.start("toolchain", lambda log: (toolchains.install(tid, accept_license=accept, log=log,
                                                                                            folder=folder)
                                                                         and {"id": tid}))})

    @mcp.custom_route("/api/toolchain/remove", methods=["POST"])
    async def api_toolchain_remove(request: Request) -> Response:
        """Forget one of the user's own copies of a kit (its files stay where they are)."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        try:
            toolchains.remove_local(str(data.get("id", "")), str(data.get("folder", "")))
        except (toolchains.ToolchainError, KeyError) as e:
            return fail(e)
        return JSONResponse({"ok": True})

    @mcp.custom_route("/api/toolchain/all", methods=["POST"])
    async def api_toolchain_all(request: Request) -> Response:
        """Every compiler of a project's console, then its compiler test again (Engine.install_compilers)."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        slug, accept = str(data.get("slug", "")), bool(data.get("accept_license"))
        return JSONResponse({"job": jobs.start("toolchain", lambda log: net.install_compilers(slug, accept, log=log))})

    @mcp.custom_route("/api/agents/install", methods=["POST"])
    async def api_agent_install(request: Request) -> Response:
        if (bad := guard(request, write=True)):
            return bad
        try:
            kind = kinds.get(str((await body(request)).get("kind", "")))
        except ValueError:
            kind = None
        if kind is None or not kind.install_text():
            return fail(ValueError("nothing to install"))
        if kind.install_text().startswith("npm ") and not shutil.which("npm"):
            return fail(ValueError(f"{kind.name} is installed with npm: install Node.js from https://nodejs.org "
                                   "first (the LTS version), then try again"))

        def work(log):
            log(f"$ {kind.install_text()}")
            proc = subprocess.Popen(kind.install_command(), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                                    creationflags=NO_WINDOW)
            for line in proc.stdout:
                log(line.rstrip())
            if proc.wait() != 0:
                raise RuntimeError(f"the installer exited with code {proc.returncode}")
            kinds.known_versions.pop(kind.id, None)
            kinds.refresh_model_catalogs()
            manager.refresh_detected(wait=True)  # the launcher shows it, with its models, when the job is done
            return {"kind": kind.id}
        return JSONResponse({"job": jobs.start("agent-install", work)})

    @mcp.custom_route("/api/agents/detect", methods=["POST"])
    async def api_agents_detect(request: Request) -> Response:
        """Look again which agents are installed and their models (a sign-in since): in the background."""
        if (bad := guard(request, write=True)):
            return bad
        kinds.refresh_model_catalogs()
        manager.refresh_detected()
        return JSONResponse({"detecting": True})

    @mcp.custom_route("/api/agent-accounts/models", methods=["GET"])
    async def api_account_models(request: Request) -> Response:
        if (bad := guard(request)):
            return bad
        try:
            kind = kinds.get(request.query_params.get("kind", ""))
            options = settings.account_options(kind.id, request.query_params.get("id", ""))
            models = await call(kind.account_models, agents._which(kind.command), options["account_dir"])
            return JSONResponse({"models": models, "default_model": kind.default_model(options)})
        except ValueError as error:
            return fail(error)

    @mcp.custom_route("/api/endpoints/models", methods=["GET"])
    async def api_endpoint_models(request: Request) -> Response:
        """List models from one saved endpoint, using its own key and never returning connection details."""
        if (bad := guard(request)):
            return bad
        entry = settings.endpoint(request.query_params.get("id", ""))
        if entry is None:
            return fail(ValueError("that API endpoint is no longer saved; choose it again"))
        try:
            return JSONResponse({"models": await call(endpoint_models, entry)})
        except (httpx.HTTPError, httpx.InvalidURL, ValueError, TypeError):
            return JSONResponse({"models": [], "unavailable": True})

    @mcp.custom_route("/api/agents/start", methods=["POST"])
    async def api_agents_start(request: Request) -> Response:
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        kind, slug = str(data.get("kind", "")), str(data.get("slug", ""))
        given = data.get("options") or {}
        requested_models = given.get("models", [])
        if not isinstance(requested_models, list) or any(
                not isinstance(model, (str, dict)) or
                (not model if isinstance(model, str) else
                 set(model) != {"endpoint", "model"} or
                 any(not isinstance(model.get(key), str) or not model[key] for key in ("endpoint", "model")))
                for model in requested_models):
            return fail(ValueError("models must be a list of model names"))
        seen_models = set()
        unique_models = []
        for model in requested_models:
            key = (model["endpoint"], model["model"]) if isinstance(model, dict) else model
            if key not in seen_models:
                seen_models.add(key)
                unique_models.append(model)
        requested_models = unique_models
        if given.get("multiple_models") and not requested_models:
            return fail(ValueError("choose at least one model"))
        options = {k: v for k, v in given.items() if k in ("model", "per_session", "task", "endpoints")}  # task: "readable" polishes
        options.setdefault("per_session", settings.data.get("per_session", agents.PER_SESSION))
        count = max(1, min(int(data.get("count", 1)), agents.MAX_AT_ONCE))
        total = (len(requested_models) if requested_models else 1) * count
        if total > agents.MAX_PER_START:
            return fail(ValueError(
                f"that's {total} helpers at once; one start can begin at most {agents.MAX_PER_START}: "
                "pick fewer models or fewer of each"))
        if requested_models and options.get("model"):
            return fail(ValueError("choose specific models or one model, not both"))
        picked: list[str] = []
        try:
            if given.get("account_id"):
                options.update(settings.account_options(kind, str(given["account_id"])))
            net.project_row(slug)
            net.warm_briefs_soon(slug)  # ready before the helpers' first claims
            adapter = kinds.get(kind)
            effort = given.get("effort")
            if effort is not None and not isinstance(effort, str):
                raise ValueError("Choose a reasoning effort from the model's picker.")
            if adapter.uses_endpoints:
                if requested_models:
                    if any(not isinstance(model, dict) or not model.get("endpoint") for model in requested_models):
                        raise ValueError("choose API models from a saved endpoint")
                    choices = [(str(model["endpoint"]), str(model["model"])) for model in requested_models]
                    entries = {eid: settings.endpoint(eid) for eid, _ in choices}
                    if any(entry is None for entry in entries.values()):
                        raise ValueError("an endpoint you picked isn't saved any more: pick again")
                    per_endpoint = {eid: sum(1 for chosen, _ in choices if chosen == eid) * count for eid in entries}
                    for eid, needed in per_endpoint.items():
                        entry = entries[eid]
                        active = sum(1 for sess in manager.sessions.values() if sess.options.get("endpoint") == eid
                                     and sess.state in agents.LIVE and not sess.stop.is_set())
                        if entry.get("max_sessions") and active + needed > int(entry["max_sessions"]):
                            raise ValueError(f"{entry['name']} allows {entry['max_sessions']} sessions at once; reduce the selected models or stop a session")
                    plan = [(entries[eid], model, count) for eid, model in choices]
                    picked = list(dict.fromkeys(eid for eid, _ in choices))
                else:
                    picked = [str(e) for e in (given.get("endpoints") or ([given["endpoint"]] if given.get("endpoint") else []))]
                    spread = spread_sessions(settings, manager, picked, count, given)
                    plan = [(entry, given.get("model") or entry["model"], n) for entry, n in spread]
                starts = []
                for entry, model, n in plan:
                    selected = endpoint_effort(entry, model, effort)
                    params = session_options(entry | {"model": model}, effort=selected, use_saved_effort=False)
                    if requested_models or given.get("model"):
                        params["picked_model"] = model
                    starts.append((n, options | params))
            else:
                if any(not isinstance(model, str) for model in requested_models):
                    raise ValueError("API endpoint/model selections are only valid for API agents")
                found = next((row for row in manager.detected() if row["id"] == adapter.id), {})
                rows = found.get("models", [])
                if options.get("account_id"):
                    rows = await call(adapter.account_models, agents._which(adapter.command), options["account_dir"])
                available = {row["id"]: row for row in rows if adapter.picker_model_allowed(row["id"])}
                default = adapter.default_model(options) if options.get("account_id") else found.get("default_model")
                starts = []
                for selection in requested_models or [options.get("model", "")]:
                    if not isinstance(selection, str):
                        raise ValueError("Choose a model name.")
                    base, _, suffix = selection.partition("#")
                    if not base and adapter.catalog_only:
                        base = default if default in available else next(iter(available), "")
                    if (adapter.catalog_only or (requested_models and available)) and base not in available:
                        raise ValueError("Some selected models are no longer available; refresh the agent's models and choose again.")
                    level = effort or suffix
                    params = options.copy()
                    if level:
                        if level not in available.get(base, {}).get("efforts", []):
                            raise ValueError(f"{base or 'The default model'} does not offer {level} effort.")
                        params["effort"] = level
                    if base:
                        params["model"] = f"{base}#{level}" if level else base
                    starts.append((count, params))
            ids = [sid for n, params in starts for sid in manager.start(kind, slug, n, params)]
        except (NetworkError, ValueError) as e:
            return fail(e)
        # remembered, so the next start is one click; models typed in come back as suggestions
        model = str(options.get("model") or "")
        if not adapter.uses_endpoints:
            model, _, suffix = model.partition("#")
            effort = effort or suffix
        settings.data["launcher"] = {"kind": kind, "model": model, "models": requested_models,
                                     "multiple": bool(given.get("multiple_models")), "count": count, "effort": effort or "",
                                     "account_id": options.get("account_id") or ""} | (
                                         {"endpoints": picked} if picked else {})
        if kinds.get(kind).uses_endpoints and model and picked:
            settings.data["launcher"]["api_model"] = {"endpoint": picked[0], "model": model}
        if not requested_models and model and not kinds.get(kind).uses_endpoints:
            recent = settings.data.setdefault("recent_models", {}).setdefault(kind, [])
            settings.data["recent_models"][kind] = [model] + [m for m in recent if m != model][:7]
        settings.save()
        return JSONResponse({"started": ids})

    @mcp.custom_route("/api/agents/stop", methods=["POST"])
    async def api_agents_stop(request: Request) -> Response:
        """Stop a helper, remove it, remove paused helpers on a project, or stop every helper there."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        if data.get("remove"):
            await call(manager.remove, str(data.get("id")))
        elif data.get("remove_paused") and data.get("slug"):
            removed = await call(manager.remove_paused, str(data["slug"]))
            return JSONResponse({"ok": True, "removed": removed})
        elif data.get("slug"):
            await call(manager.stop_project, str(data["slug"]))
        elif data.get("id"):
            await call(manager.stop, str(data["id"]))
        return JSONResponse({"ok": True})

    @mcp.custom_route("/api/agents/restart", methods=["POST"])
    async def api_agents_restart(request: Request) -> Response:
        """Start a stopped or paused helper again."""
        if (bad := guard(request, write=True)):
            return bad
        try:
            await call(manager.restart, str((await body(request)).get("id", "")))
        except ValueError as e:
            return fail(e)
        return JSONResponse({"ok": True})

    @mcp.custom_route("/api/agent-accounts", methods=["POST"])
    async def api_agent_accounts(request: Request) -> Response:
        """Save or forget a sign-in reference; authentication remains in the agent's own CLI."""
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        try:
            if data.get("remove"):
                aid = str(data["remove"])
                settings.remove_account(aid)
                for sid, sess in list(manager.sessions.items()):
                    if sess.options.get("account_id") == aid and sess.state in agents.LIVE:
                        await call(manager.stop, sid)
            else:
                account = await call(settings.save_account, data)
                await call(manager.rename_account, account["id"], account["name"])
            await call(settings.save)
        except (ValueError, OSError) as e:
            return fail(ValueError(str(e)) if isinstance(e, ValueError) else
                        ValueError("The account could not be saved. Check that its directory is accessible."))
        return JSONResponse(settings.public())

    @mcp.custom_route("/api/settings", methods=["POST"])
    async def api_settings(request: Request) -> Response:
        if (bad := guard(request, write=True)):
            return bad
        data = await body(request)
        if isinstance(data.get("api"), dict):  # (before 0.10.1: the one endpoint there was) the first one
            first = settings.endpoints()[0]["id"] if settings.endpoints() else ""
            settings.save_endpoint(data["api"] | {"id": first})
        if isinstance(data.get("endpoint"), dict):
            settings.save_endpoint(data["endpoint"])
        if data.get("remove_endpoint"):
            settings.remove_endpoint(str(data["remove_endpoint"]))
            for sid, sess in list(manager.sessions.items()):  # its sessions stop with it
                if sess.options.get("endpoint") == str(data["remove_endpoint"]) and sess.state in agents.LIVE:
                    manager.stop(sid)
        if "per_session" in data:
            settings.data["per_session"] = max(1, min(int(data["per_session"]), 20))
        if "autopilot" in data:
            settings.data["autopilot"] = bool(data["autopilot"])
        if "budget_usd" in data:
            settings.data["budget_usd"] = max(0.0, float(data["budget_usd"] or 0))
        if "auto_update" in data:
            settings.data["auto_update"] = bool(data["auto_update"])
        if "check_updates" in data:
            settings.data["check_updates"] = bool(data["check_updates"])
        if "auto_compiler" in data:
            settings.data["auto_compiler"] = net.auto_compiler = bool(data["auto_compiler"])
        if "notes_cleared_to" in data:  # the notification centre's Clear all: events up to this id stay hidden
            settings.data["notes_cleared_to"] = max(0, int(data["notes_cleared_to"] or 0))
        if "bridges_removed_seen" in data:  # the notice of what the cleanup removed (cleanup.report), seen
            settings.data["bridges_removed_seen"] = bool(data["bridges_removed_seen"])
        if "rom_library" in data:
            settings.data["rom_library"] = str(data["rom_library"] or "").strip()
        settings.save()
        return JSONResponse(settings.public())
