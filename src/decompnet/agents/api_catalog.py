"""Models and reasoning controls that a saved endpoint can offer to API helpers."""

from __future__ import annotations

import re
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256

import httpx

from . import api_anthropic
from .api import endpoint_key

TIMEOUT = 10
OPENROUTER_EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
# These APIs list models without exact effort metadata. These levels are documented for the named models.
GROQ_EFFORTS = {
    "openai/gpt-oss-20b": ("low", "medium", "high"),
    "openai/gpt-oss-120b": ("low", "medium", "high"),
    "qwen/qwen3.8-27b": ("none", "low", "medium", "high"),
    "meta-models/muse-spark-open": ("low", "medium", "high", "xhigh"),
}
GLM_EFFORTS = ("low", "high", "max")
MISTRAL_LARGE_EFFORTS = ("low", "medium", "high")
MISTRAL_SMALL_MEDIUM_EFFORTS = ("none", "high")

# Displayed catalogs also validate new launches. The key's digest keeps results tied to the same sign-in
# without holding the credential itself. The picker can refresh a catalog at any time.
_catalogs: dict[str, tuple[tuple[str, str, bytes], dict[str, list[str]]]] = {}


def _record(value) -> dict:
    return value if isinstance(value, dict) else {}


def _levels(value) -> list[str]:
    if not isinstance(value, (list, tuple)):
        return []
    return list(dict.fromkeys(level for level in value if isinstance(level, str) and level and level != "default"))


def _identity(entry: dict, key: str) -> tuple[str, str, bytes]:
    return entry.get("provider", ""), entry["base_url"].rstrip("/"), sha256(key.encode()).digest()


def _documented_efforts(host: str, model: str) -> list[str]:
    model = model.lower()
    if host == "api.groq.com":
        return list(GROQ_EFFORTS.get(model, ()))
    if host == "api.z.ai":
        if re.fullmatch(r"glm-(?:5\.[34](?:-flashx?(?:-legal)?)?)", model):
            return list(GLM_EFFORTS)
        if model == "glm-5.2":
            return ["none", "high", "max"]
        if re.fullmatch(r"glm-(?:4\.[567](?:-air)?|5(?:-turbo|\.1)?)", model):
            return ["off", "on"]
    if host == "api.mistral.ai":
        if model in {"mistral-large-4", "mistral-large-4-0", "mistral-large-latest"}:
            return list(MISTRAL_LARGE_EFFORTS)
        if re.fullmatch(r"mistral-(?:small-(?:latest|2603)|medium(?:-latest|-3(?:[-.]5)?|-2604)?)", model):
            return list(MISTRAL_SMALL_MEDIUM_EFFORTS)
        if model in {"zai-glm-5-3", "zai-glm-5-3-flash"}:
            return list(GLM_EFFORTS)
    if host == "api.openai.com" and re.fullmatch(r"gpt-5\.6(?:-sol)?(?:-\d{4}-\d\d-\d\d)?", model):
        return ["none", "low", "medium", "high", "xhigh", "max"]
    return []


def _model_efforts(host: str, row: dict) -> list[str]:
    capabilities = _record(row.get("capabilities"))
    effort = _record(capabilities.get("effort"))
    if effort:
        return [level for level in api_anthropic.EFFORTS if _record(effort.get(level)).get("supported") is True]
    reasoning = _record(row.get("reasoning"))
    if "supported_efforts" in reasoning:
        values = reasoning["supported_efforts"]
        levels = list(OPENROUTER_EFFORTS if values is None and host == "openrouter.ai" else _levels(values))
        return [level for level in levels if level != "none" or not reasoning.get("mandatory")]
    supported = _record(row.get("effort")).get("supported_levels")
    if isinstance(supported, list):
        return (["none"] if host == "api.deepseek.com" else []) + _levels(supported)
    if isinstance(row.get("supported_reasoning_efforts"), list):
        return _levels([level.get("reasoning_effort") if isinstance(level, dict) else level
                        for level in row["supported_reasoning_efforts"]])
    thinking = _record(capabilities.get("reasoning"))
    if "effort" in thinking:
        return _levels(thinking["effort"])
    levels = _documented_efforts(host, str(row["id"]))
    # Mistral returns each alias as a model ID and includes the canonical family name.
    if not levels and host == "api.mistral.ai" and isinstance(row.get("name"), str):
        return _documented_efforts(host, row["name"])
    return levels


def _chat_model(host: str, row: dict) -> bool:
    """Exclude explicit non-chat entries and models advertised without tool calling."""
    caps = _record(row.get("capabilities"))
    if (row.get("active") is False or caps.get("completion_chat") is False or caps.get("function_calling") is False
            or _record(caps.get("tools")).get("supported") is False):
        return False
    if host == "opencode.ai" and isinstance(row.get("api"), dict) and "chat-completions" not in row["api"]:
        return False
    if host == "openrouter.ai" and isinstance(row.get("supported_parameters"), list):
        return "tools" in row["supported_parameters"]
    if host == "api.groq.com" and isinstance(row.get("supported_features"), list):
        return "tools" in row["supported_features"]
    outputs = row.get("output_modalities") or _record(row.get("architecture")).get("output_modalities")
    return not outputs or "text" in outputs


def _ollama_details(base: str, headers: dict, model: str) -> dict:
    try:
        response = httpx.post(base.removesuffix("/v1") + "/api/show", headers=headers, json={"model": model}, timeout=TIMEOUT)
        response.raise_for_status()
        return _record(response.json())
    except (httpx.HTTPError, ValueError):
        return {}


def _ollama_efforts(row: dict) -> list[str]:
    values = _record(row.get("thinking")).get("values")
    if not isinstance(values, list):
        return []
    # OpenAI compatibility maps none to false and any named effort to true on a Boolean-only model.
    # Present one representative on/off pair for that model, while preserving exact native named levels.
    named = _levels(values)
    if named:
        return (["none"] if False in values else []) + named
    return (["off"] if False in values else []) + (["on"] if True in values else [])


def _model_rows(url: str, headers: dict, *, anthropic: bool) -> list[dict]:
    cursor = ""
    seen = set()
    rows = []
    while True:
        page_url = f"{url}&{httpx.QueryParams({'after_id': cursor})}" if cursor else url
        response = httpx.get(page_url, headers=headers, timeout=TIMEOUT)
        response.raise_for_status()
        payload = _record(response.json())
        data = payload.get("data")
        if isinstance(data, list):
            rows.extend(row for row in data if isinstance(row, dict) and row.get("id"))
        if not anthropic or not payload.get("has_more"):
            return rows
        cursor = payload.get("last_id")
        if not isinstance(cursor, str) or not cursor or cursor in seen:
            raise ValueError("the endpoint returned an invalid model-page cursor")
        seen.add(cursor)


def endpoint_models(entry: dict) -> list[dict]:
    base = entry["base_url"].rstrip("/")
    host = httpx.URL(base).host
    native = api_anthropic.is_native(entry)
    key = endpoint_key(entry)
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    url = base + ("/models/user" if host == "openrouter.ai" and key else "/models")
    if native:
        url, headers = api_anthropic.models_request(entry)
    rows = _model_rows(url, headers, anthropic=native)
    rows = [row for row in rows if _chat_model(host, row)]
    models: dict[str, dict] = {}
    ollama = entry.get("provider") in {"ollama", "ollama-cloud"}
    if ollama:
        # /v1/models has only IDs. The documented read-only details call supplies each model's tools and thinking.
        with ThreadPoolExecutor(max_workers=8) as pool:
            for row, details in zip(rows, pool.map(lambda row: _ollama_details(base, headers, str(row["id"])), rows)):
                capabilities = details.get("capabilities")
                if isinstance(capabilities, list) and "tools" not in capabilities:
                    continue
                model = str(row["id"])
                models[model] = {"id": model, "name": model, "efforts": _ollama_efforts(details)}
    else:
        for row in rows:
            model = str(row["id"])
            models[model] = {"id": model, "name": str(row.get("name") or row.get("display_name") or model),
                             "efforts": _model_efforts(host, row)}
    if eid := entry.get("id"):
        _catalogs[eid] = (_identity(entry, key), {m: row["efforts"] for m, row in models.items()})
    return list(models.values())


def endpoint_effort(entry: dict, model: str, requested: str | None) -> str | None:
    """Keep an endpoint's saved effort bound to its own model, and validate explicit picker choices."""
    saved = entry.get("reasoning_effort") if model == entry["model"] else None
    effort = requested or saved
    if not effort:
        return None
    known = _catalogs.get(entry.get("id", ""))
    if known and known[0] == _identity(entry, endpoint_key(entry)):
        levels = known[1].get(model)
    else:
        levels = None
    if levels is None:
        levels = _documented_efforts(httpx.URL(entry["base_url"]).host, model)
    if effort in levels:
        return effort
    if requested:
        raise ValueError(f"{model} does not offer effort {requested} on {entry['name']}. Choose the model's default or refresh its catalog.")
    return None
