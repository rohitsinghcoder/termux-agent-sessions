<div align="center">

# Termux Agent Sessions

**Run Antigravity, Codex CLI, and Claude Code side by side on Android in isolated Termux `tmux` sessions — zero external dependencies.**

<p>
  <img src="https://img.shields.io/badge/platform-Termux%20%C2%B7%20Android-2ea44f?style=flat-square" alt="Platform: Termux Android">
  <img src="https://img.shields.io/badge/python-3%20(stdlib%20only)-3776ab?style=flat-square" alt="Python 3 stdlib only">
  <img src="https://img.shields.io/badge/tmux-isolated%20server-1bb91f?style=flat-square" alt="Isolated tmux server">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue?style=flat-square" alt="MIT License"></a>
  <a href="https://rohit-singh-dev.vercel.app/#project/termux-agent-sessions"><img src="https://img.shields.io/badge/portfolio-showcase%20%E2%86%97-111827?style=flat-square" alt="Portfolio showcase"></a>
</p>

<p>
  <a href="#highlights">Highlights</a> ·
  <a href="#preview">Preview</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#getting-started">Getting Started</a> ·
  <a href="#cli-reference">CLI Reference</a> ·
  <a href="#testing">Testing</a> ·
  <a href="#boundaries--security">Boundaries</a> ·
  <a href="#related-projects">Related</a>
</p>

<br>

<a href="docs/screens/cover.webp">
  <img src="docs/screens/cover.webp" width="800" alt="Termux Agent Sessions terminal preview showing ./agents.py status output and 15 passing isolated tests">
</a>

</div>

---

## Overview

Running multiple remote-controlled coding agents on a single Android phone quickly gets fragile when sessions share a `tmux` server, wake locks leak across starts and stops, nested shell variables like `NO_COLOR` break TUI colors, or Codex's experimental stdio server disconnects without a daemon.

**Termux Agent Sessions** is an independent, pure-Python session manager (`agents.py`), Codex stdio adapter (`host.py`), and same-device ChatGPT pairing helper (`pair_chatgpt.py`). Each agent gets its own managed `tmux` session rooted in your Termux home folder (`~`), controllable from its provider's mobile app or directly inside Termux.

## Highlights

- **Isolated `tmux` server** — Uses a dedicated socket (`tmux -L termux-agent-sessions`) with `118×38` panes starting in `$HOME`, keeping managed agent hosts separate from your personal `tmux` sessions.
- **Shared wake-lock lifecycle tracking** — Acquires `termux-wake-lock` only when transitioning from `0` to `≥1` active agents, releases `termux-wake-unlock` only when the last managed agent stops, and cleans up stale markers automatically.
- **Private Unix-socket Codex adapter** — Drives `codex app-server --stdio` over JSON-RPC with no HTTP server or inbound port. Local `check`, `pair`, and `link` queries communicate over a user-private Unix socket (`run/pair.sock` inside a `0700` directory), redacting pairing codes on error paths.
- **Same-device ChatGPT pairing** — `pair_chatgpt.py` requests a temporary link token and hands it straight to the installed ChatGPT Android app via `am start`, with `--force` support to add or re-pair a device.
- **Antigravity hostname caching & safe chat sync** — Caches `Hostname` per worker PID so `status` stays accurate after scrollback advances, surfaces trust/sign-in prompts, and safely resumes the latest active conversation (`/resume <uuid>`) on `attach` only when the pane is idle at an empty prompt (preserving drafts and confirmation prompts).
- **Concurrency-safe state & clean TUI colors** — Serializes lifecycle operations with `fcntl.flock`, writes state atomically via PID-guarded files, isolates Claude auth checks so broken installs never hide running agents, and strips `NO_COLOR` / `CODEX_*` variables while setting `COLORTERM=truecolor`.
- **Machine-readable JSON output** — Every management command returns structured JSON (`{"agents": {...}, "wake": ...}`) ready for `jq`, shell automation, or Android launchers.

## Preview

On-device Termux capture of `./agents.py status | jq` at rest followed by the isolated test suite (click to view full size):

<p align="center">
  <a href="docs/screens/sessions.webp">
    <img src="docs/screens/sessions.webp" width="760" alt="Termux terminal showing ./agents.py status piped to jq with agy, codex, and claude off, wake false, followed by python -m unittest passing 15 tests in 5.123s">
  </a>
  <br>
  <sub><b>Status at rest &amp; quick test run</b> — JSON status output piped through <code>jq</code> alongside <code>python -m unittest</code></sub>
</p>

## Architecture

```mermaid
flowchart TB
    User["Termux Shell / Scripts"] -->|"start / status / attach / stop"| Manager["agents.py (flock + atomic run/ state)"]
    Pair["pair_chatgpt.py"] -->|"request pairing link"| Manager
    Pair -->|"Android VIEW intent"| ChatGPT["ChatGPT Android App"]
    Manager -->|"0 to N transition"| Wake["termux-wake-lock / termux-wake-unlock"]

    subgraph Server["Isolated tmux Server (-L termux-agent-sessions)"]
        direction LR
        Agy["agy: agy --remote-control"]
        Codex["codex: host.py + codex app-server --stdio"]
        Claude["claude: claude remote-control"]
    end

    Manager -->|"cache hostname / sync active chat"| Agy
    Manager <-->|"AF_UNIX run/pair.sock"| Codex
    Manager -->|"pre-start claude auth status"| Claude
```

<details>
<summary><strong>Status values reported by <code>./agents.py status</code></strong></summary>

| State | Agents | Meaning |
| --- | --- | --- |
| `off` | All | No managed `tmux` session is running |
| `connecting` | All | Session started; waiting for provider readiness |
| `running` | `agy`, `claude` | Managed process is active in `tmux` |
| `host <name>` | `agy` | Antigravity is up and its remote hostname was captured (cached per PID) |
| `prompt` | `agy` | Startup pane is waiting on a folder trust or Google sign-in prompt |
| `pair` | `codex` | Codex host is connected to the relay with no paired client yet |
| `connected` | `codex` | Codex host is online and reports at least one paired client |
| `unverified` | `codex` | Codex session is alive, but status/client verification timed out or failed |
| `disabled` / `errored` | `codex` | Codex emitted a remote-control `disabled` or `errored` state event |
| `login` | `claude` | `claude auth status` reported `loggedIn: false` |
| `missing` | `claude` | `claude` executable was not found in `PATH` |
| `auth-unavailable` | `claude` | `claude auth status` timed out or returned non-JSON output |
| `exited` / `failed` | All | Worker exited cleanly without `stop` (`exited`) or crashed / closed unexpectedly (`failed`) |

</details>

## Getting Started

### Prerequisites

- A standard Termux installation on Android (`com.termux`) with `python`, `tmux`, and `git` (`jq` is optional for pretty-printing JSON status).
- Provider CLIs (`agy`, `codex`, and/or `claude`) installed and signed in separately, with remote-control access enabled on your account. The scripts do not install or update provider tools.

### Install & launch

```sh
pkg install python tmux git
git clone https://github.com/rohitsinghcoder/termux-agent-sessions.git
cd termux-agent-sessions

./agents.py start agy
./agents.py start codex
./agents.py status
```

### Provider notes

- **Antigravity (`agy`)** — Runs `agy --remote-control`. Pick the reported phone host name in the [Antigravity mobile app](https://antigravity.google/docs/remote-control/?tab=mobile) (an isolated remote agent runs elsewhere). Running `./agents.py attach agy` automatically resumes the latest active conversation if the terminal is sitting idle at an empty prompt.
- **Codex (`codex`)** — Uses the experimental stdio app-server protocol (`codex app-server --stdio`) instead of a managed daemon. If `status` reports `pair`, run `./agents.py pair codex` and enter the temporary code in ChatGPT Remote, or use same-device pairing below if manual entry fails. Pick the phone host and verify the Termux path. A `connected` state means the host reports at least one paired client.
- **Claude Code (`claude`)** — Uses [Claude Code Remote Control](https://code.claude.com/docs/en/remote-control) (`claude remote-control`). Sign in first with `./agents.py login claude` (or `claude auth login`), then run `./agents.py start claude`. A supported subscription is required.

### Same-device Codex pairing

Run from the repository folder to send a temporary pairing deep link straight to the ChatGPT Android app (`com.openai.chatgpt`):

```sh
python pair_chatgpt.py
```

App deep-link support may vary by ChatGPT version. Keep the temporary pairing token private.

To add another device or re-pair when a client is already connected, pass `--force`:

```sh
python pair_chatgpt.py --force
```

This requests a fresh link while leaving existing paired clients registered.

## CLI Reference

### Session manager (`./agents.py`)

| Command | Effect |
| --- | --- |
| `./agents.py status` | Inspect all three agents, verify Codex health over `run/pair.sock`, refresh Claude auth errors if stopped, and print JSON status (also default with no args) |
| `./agents.py start <agy\|codex\|claude>` | Start or reuse the named agent session in `tmux` and acquire the Termux wake lock |
| `./agents.py attach <agy\|codex\|claude>` | Attach directly to the agent's `tmux` terminal (`Ctrl+B` then `D` to detach); safely syncs the active Antigravity chat first |
| `./agents.py stop <agy\|codex\|claude>` | Gracefully stop one managed session (`Ctrl+C`, then kill if needed) and release the wake lock if it was the last active agent |
| `./agents.py stop all` | Stop all managed sessions (interrupting active work) and release the wake lock |
| `./agents.py pair codex` | Ensure Codex is running and return a temporary manual pairing code in JSON (`"pair"`) |
| `./agents.py link codex` | Ensure Codex is running and return a temporary deep-link pairing token in JSON (`"link"`) |
| `./agents.py login claude` | Run `claude auth login` in `$HOME` |

### Pairing helper (`pair_chatgpt.py`)

| Command | Effect |
| --- | --- |
| `python pair_chatgpt.py` | Open the ChatGPT Android app with a temporary Codex pairing link (skips if already `connected`) |
| `python pair_chatgpt.py --force` | Request and open a fresh pairing link even when a client is already paired |

## Testing

All 15 tests run in complete isolation using a temporary `HOME`, a dedicated `tmux -S` socket, and stubbed provider/wake-lock executables — no live accounts, network access, or active Termux sessions are touched:

```sh
python -m unittest -v
```

| Test module | Cases | What it verifies |
| --- | :---: | --- |
| [`test_agents.py`](test_agents.py) | 5 | Parallel starts & deduplication, wake-lock `on`/`off` balance, Claude login gating, Codex stdout noise & pairing error handling, unexpected stdout EOF teardown, and `NO_COLOR`/`CODEX_CI` stripping inside `tmux` |
| [`test_pair.py`](test_pair.py) | 2 | Skipping intent launch when already paired, `--force` re-pairing, and clean stderr reporting without tracebacks |
| [`test_resilience.py`](test_resilience.py) | 8 | Auth failure isolation across agents, stale wake-lock cleanup, stale worker PID protection, pairing state guards, instant repeated starts, `clean_env`, Antigravity hostname caching across scrollback/restarts, and active-chat sync draft protection |

<p align="center">
  <a href="docs/screens/sessions-tests.webp">
    <img src="docs/screens/sessions-tests.webp" width="460" alt="Termux terminal output from python -m unittest -v showing all 15 isolated session, pairing, and resilience tests passing in 5.113s">
  </a>
  <br>
  <sub><b>Verbose isolated test run</b> — all 15 tests passing on-device with simulated provider CLIs (click for full size)</sub>
</p>

## Project Structure

```text
termux-agent-sessions/
├── agents.py           # CLI entry point, isolated tmux lifecycle, flock state, wake-lock & agy sync
├── host.py             # Codex app-server --stdio JSON-RPC adapter & private AF_UNIX pairing socket
├── pair_chatgpt.py     # Same-device Android VIEW intent launcher for ChatGPT Codex pairing
├── test_agents.py      # End-to-end isolated tmux + fake CLI integration tests
├── test_pair.py        # Unit tests for pair_chatgpt.py CLI behavior
├── test_resilience.py  # Lifecycle, PID ownership, env sanitization, caching & chat-sync tests
├── docs/screens/       # On-device terminal captures
└── run/                # Runtime state, PID files, host cache & pair.sock (0700, gitignored)
```

## Boundaries & Security

- **Wake lock & background limits** — Termux exposes one shared wake lock. Starting the first managed agent acquires it, and stopping the last managed agent releases it even if another Termux tool also requested it. Android power management can still restrict background processes; after a device reboot, start your agents again. Avoid editing the same repository files concurrently from multiple agents.
- **Permissions & network model** — Agents execute with your Termux user permissions; review provider tool approvals carefully. Remote-control relays and model requests travel over each provider's network (this tool does not perform offline inference).
- **Local-only IPC & secrets** — No HTTP server or inbound network port is opened. The Codex adapter listens only on a private Unix domain socket (`run/pair.sock`, `umask 0077`). Do not share adapter output, pairing codes, deep links, terminal captures, or anything inside `run/`.
- **Tested versions & caveats** — Tested on Android with Python 3, `tmux`, Antigravity CLI `1.6.1`, and Codex CLI `0.177.1`. Claude sign-in handling was tested with a signed-out CLI and simulated sessions. Provider protocols and mobile deep links can change; run `./agents.py attach <agent>` whenever you need to inspect interactive prompts.

## Related Projects

- [**phone-agents**](https://github.com/rohitsinghcoder/phone-agents) — Lightweight Android launcher with home-screen shortcuts, Quick Settings tiles, live agent cards, and Termux tab switching for running Antigravity, Codex, and Claude Code on one phone.
- [**termux-agent-alerts**](https://github.com/rohitsinghcoder/termux-agent-alerts) — Android turn-completion notifications with reply previews, elapsed time, vibration, and per-chat muting for Antigravity, Codex CLI, and Claude Code in Termux.

## License

[MIT](LICENSE) © 2026 rohitsinghcoder. Provider mobile apps and CLI binaries are not included.
