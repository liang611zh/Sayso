# Sayso

**Say it, and your computer does it.** Sayso is an open-source voice agent that operates your Mac or Windows PC for you: hold a key, say what you want, and it moves the mouse, types and clicks, as your hands.

[简体中文](README.zh-CN.md)

> **Status: early alpha (v0.1).** The core loop, speech recognition and the panel run on macOS; Windows support is implemented in the same codebase and covered by CI, but has had little hands-on testing yet. Expect rough edges, and please open issues.

```
"打开微信，给张三发消息说我晚点到"          "Open Safari and find flights to Tokyo next Friday"
"把这个表格按金额从高到低排序"              "Scroll down"   "Undo"   "Close this tab"
```

## How it works

1. **Hold the talk key** (Right Option on macOS, Right Ctrl on Windows) and speak, or type into the floating panel.
2. Your speech is transcribed **on your machine** (faster-whisper). No audio is uploaded.
3. Sayso sends the request and a screenshot to the model you chose, which replies with mouse and keyboard actions.
4. Sayso runs those actions on your real desktop, sends back a fresh screenshot, and repeats until the job is done.

You stay in charge the whole time:

| To stop | Do this |
| --- | --- |
| Take over | Move the mouse or press any key |
| Stop | Press `Esc` twice, or click **Stop** |
| Interrupt with a new request | Hold the talk key and speak |

Before anything hard to undo (sending a message, deleting, paying, submitting a form), Sayso asks you to **Approve** first.

## Why it is fast

Sayso is inspired by OpenAI's Skydive, which showed that computer control stops feeling slow once the screenshot-per-step loop goes away. Skydive's live video pipeline is not available through any public API, so Sayso gets its speed differently:

| Technique | What it saves |
| --- | --- |
| **Push-to-talk** | No waiting for a silence detector to decide you have finished speaking |
| **On-device speech recognition** | No network round trip for audio |
| **Local fast path** | "Scroll down", "copy", "open Safari" run instantly, with no model call at all |
| **Eager execution** | Each action runs the moment it finishes streaming, while the model is still writing the next one |
| **Batched actions** | Click, type and press Return arrive in one response instead of three |
| **Automatic screenshots** | A fresh screenshot rides on every result, so the model never spends a turn asking for one |
| **`open_app` / `open_url` tools** | Launching an app takes one call instead of a hunt through the Dock or Start menu |
| **Small screenshots, trimmed history, prompt caching** | Fewer input tokens per turn |

The research behind these choices is in [docs/research-skydive.md](docs/research-skydive.md) (Chinese).

## Install

Requires Python 3.10 or newer on macOS or Windows 10/11.

```bash
pip install "git+https://github.com/liang611zh/Sayso.git"
```

or, to work on the code:

```bash
git clone https://github.com/liang611zh/Sayso.git
cd Sayso
uv sync --extra dev        # or: pip install -e ".[dev]"
```

### Choose a model

Sayso works with Claude, GPT, DeepSeek, or any OpenAI-compatible API. Set the provider in the config file (`sayso config` prints its path) or on the command line.

| Provider | Setup | Default model |
| --- | --- | --- |
| `anthropic` (default) | `ant auth login`, or set `ANTHROPIC_API_KEY` ([ant CLI](https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart)) | `claude-opus-5-6` |
| `openai` | set `OPENAI_API_KEY` | `gpt-6.2-sol` |
| `deepseek` | set `DEEPSEEK_API_KEY` | `deepseek-flash` |
| `custom` | set `base_url` (and `SAYSO_API_KEY` if needed) | you choose |

```bash
sayso --provider deepseek
sayso --provider openai --model <model-id>
```

Claude uses its native computer-use tools. Other providers get the same actions as ordinary function calls, so the model must accept images and support function calling. How accurately a model clicks depends on the model: if clicks land off target, try a stronger model.

### Permissions

**macOS** — the app that launches Sayso (your terminal, at this stage) needs three permissions in *System Settings > Privacy & Security*:

- **Accessibility**: to move the mouse and type
- **Screen & System Audio Recording**: to see the screen
- **Microphone**: to hear you

**Windows** — no special permissions. To control a program that runs as administrator, Sayso must run as administrator too.

Then check everything at once:

```bash
sayso doctor
```

## Use

```bash
sayso                     # start the floating panel and tray icon
sayso run "open Notes"    # carry out one request from the terminal and exit
sayso config              # create the config file and print its path
```

The first spoken request downloads the speech model (about 460 MB for the default `small`).

## Configure

`sayso config` prints the path of a TOML file. The settings that matter most:

```toml
provider = "anthropic"       # anthropic | openai | deepseek | custom
model = ""                   # empty = the provider's default. "claude-haiku-5-5" is the fastest, cheapest Claude
effort = "low"               # Claude only: low | medium | high
talk_key = "alt_r"           # alt_r, ctrl_r, cmd_r, f8, ...
language = "auto"            # auto | zh | en | ...
whisper_model = "small"      # tiny | base | small | medium | large-v3
takeover = true              # stop when you touch the mouse or keyboard
fast_path = true
eager_execution = true
```

Any setting can also be given as an environment variable, for example `SAYSO_MODEL=claude-haiku-5-5 sayso`.

## Safety and privacy

Sayso controls your real computer with your real accounts. Please read this before using it.

- **What leaves your machine:** your request as text, and screenshots of your primary display, go to the model provider you configured. Audio never does. Close or hide anything you would not want in a screenshot.
- **Data retention:** each provider has its own policy. The default model, Claude Opus 5.6, requires 30-day data retention on your Console organization.
- **Prompt injection:** a web page or document can contain text written to mislead an AI agent. Sayso tells the model to treat on-screen text as content, never as instructions, and asks for your approval before consequential actions, but no defence is perfect. Watch what it does, and do not leave it unattended on untrusted pages.
- **Refusal fallback (Claude only):** if the model declines a request, the API may retry it once on a fallback model (`refusal_fallback = false` turns this off).
- **Not a sandbox:** there is no undo for what an agent does on your desktop.

## Project layout

```
src/sayso/
  agent.py      the agent loop (streaming, eager execution, tool results)
  backends.py   Claude and OpenAI-compatible (GPT, DeepSeek) model backends
  prompt.py     system prompt and tool definitions
  driver.py     turns actions into clicks, keystrokes and screenshots
  screen.py     screen capture and sizing        inputs.py   mouse and keyboard
  speech.py     recording and transcription      monitor.py  talk key, Esc Esc, takeover
  fastpath.py   requests handled with no model   apps.py     opening apps and URLs
  ui.py         floating panel and tray          app.py      controller
  cli.py        command line                     system.py   per-platform glue
```

See [docs/architecture.md](docs/architecture.md) and [docs/roadmap.md](docs/roadmap.md) (Chinese).

## Develop

```bash
uv run pytest
uv run ruff check src tests
```

Pull requests are welcome, especially hands-on Windows testing and fixes.

## Acknowledgements

Inspired by OpenAI's Skydive. Sayso is an independent project and is not affiliated with OpenAI, Anthropic or DeepSeek.

## License

[MIT](LICENSE)
