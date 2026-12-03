# Agent models and effort levels

The launcher reads each installed agent's model catalog. Selecting one model shows its supported effort levels. Selecting several shows the levels they share. Leaving the effort at its default lets the agent choose. The Refresh button in **Agent apps on this computer** reads the catalogs again.

## Installed agents

On December 3, 2026, the launcher rendered all 447 model entries returned by the nine installed apps in the verification environment. Counts include selectable aliases and variants where the native app offers them. They can change with the account, plan or installed version.

| Agent and version | Entries | Source of the choices |
| --- | ---: | --- |
| Claude Code 2.1.319 | 17 | The SDK initialization response supplies models, aliases and supported effort levels for the selected account. Haiku 4.5 had no effort setting. [Claude Agent SDK model information](https://platform.claude.com/docs/en/agent-sdk/typescript#modelinfo) |
| Codex CLI 0.169.0 | 8 | `codex debug models` reports each visible model and its supported reasoning levels. Six offered `ultra`. [Codex model and effort discovery](https://developers.openai.com/codex/app-server#model-and-effort-discovery) |
| Cursor Agent 2026.11.17-f532c45 | 350 | `agent models` lists the exact variant IDs. Selecting an effort keeps the other settings encoded in the chosen variant. [Cursor CLI parameters](https://cursor.com/docs/cli/reference/parameters) |
| Kimi Code 2.6.3 | 6 | The native catalog exposed five models with low, high and max. K2.7 Highspeed has fixed thinking. [Kimi server API](https://kimi.com/code/docs/en/kimi-code-cli/reference/server-api.html) |
| Antigravity CLI 1.5.23 | 20 | `agy models` lists effort-specific model IDs. Headless startup accepted the three Orchestrator presets with their own settings. Their individual planner and executor settings live in the interactive `/model` menu. [Antigravity Orchestrator](https://antigravity.google/docs/models.md#orchestrator) |
| opencode 2.1.4 | 31 | Only the `opencode-go` provider is eligible. Of its 31 models, 26 advertised selectable variants. New launches check the provider, model and variant against the catalog. [OpenCode models and variants](https://opencode.ai/v2/docs/models) |
| ZCode CLI 3.18.2-47 | 7 | Session creation reports enabled models and their `optionSpecs.reasoningLevel` values. GLM 5.2 exposed disabled, high and max. GLM 5-Turbo exposed disabled and enabled. [ZCode headless model selection](https://github.com/kingsword09/zcode-cli#headless-prompt-model-selection) |
| Muse Code 1.4.25 | 4 | The native `model/list` response supplies variants per model. Spark 1.2 topped out at xhigh, while Spark 1.3 offered max. [Muse Code changelog](https://dev.meta.ai/docs/muse-code/changelog) |
| Mistral Vibe 3.2.1 | 4 | Vibe's app server returns the signed-in account's catalog, including hosted models, with each model's `thinkingLevels` and access requirements. [Vibe catalog refresh](https://github.com/mistralai/mistral-vibe/blob/0634fdb8368ad71b1f52597c2ad82339f5163d87/vibe/app_server/_host.py#L528-L550) · [Catalog fields](https://github.com/mistralai/mistral-vibe/blob/0634fdb8368ad71b1f52597c2ad82339f5163d87/vibe/app_server/config.py#L33-L62) |

### Mistral Vibe

| Model | Selectable effort levels |
| --- | --- |
| Mistral Large 4 | low, medium, high |
| GLM 5.3 (Mistral Hosted) | low, high, max |
| GLM 5.3 Flash (Mistral Hosted) | low, high, max |
| DeepSeek V4.1 Flash (Mistral Hosted) | off, low, high, max |

Fresh Vibe sessions reported GLM 5.3 at max, GLM 5.3 Flash at low and DeepSeek V4.1 Flash at off when started with those settings.

## API endpoints

The direct API helper uses model entries compatible with its chat and tool calls. The eight configured endpoints returned 503 such entries in this check. Ollama Cloud returned 25, Groq 5, Mistral 37, OpenRouter 384, OpenCode Go 19, Console 18, Z.ai 13 and local Ollama 2. The OpenCode CLI and direct API have different capabilities, so their counts can differ. The API picker uses published model capabilities or documented controls for recognized models. Other models use their provider's default. [Anthropic model listing](https://platform.claude.com/docs/en/api/models/list) · [OpenRouter models](https://openrouter.ai/docs/api_reference/models) · [Groq reasoning](https://console.groq.com/docs/reasoning.md) · [Ollama thinking](https://docs.ollama.com/capabilities/thinking)

## Verification

Five research assignments completed, with zero failures and zero outstanding. Each installed app's normalized model IDs and effort arrays were compared with the rendered launcher. Additional checks covered saved OpenCode defaults and recent choices, multi-model launches, and representative native session settings. This verifies discovery, picker behavior and selected launch paths. Inference on every model and effort combination was outside the verification run.
