# Termux Agent Sessions

Run Antigravity, Codex and Claude Code independently on an Android phone. Each agent gets its own tmux session, starting in the Termux home folder. Use your provider's mobile app to control the local host, or attach to the terminal directly. This independent project includes a Python session manager, a Codex stdio adapter and integration tests.

<p align="center">
  <img src="docs/screens/cover.webp" width="720" alt="Termux Agent Sessions terminal preview showing agent status at rest and 15 passing isolated tests">
</p>

These on-device captures show the session manager at rest and a run of its isolated tests using simulated provider CLIs. Click any screenshot to view it full size.

<table>
  <tr>
    <td align="center">
      <a href="docs/screens/sessions.webp"><img src="docs/screens/sessions.webp" width="510" alt="Termux terminal showing ./agents.py status with agy, codex, and claude off, wake lock false, and 15 unit tests passing"></a>
      <br>
      <sub>Agent status at rest (<code>./agents.py status</code>) and test summary</sub>
    </td>
    <td align="center">
      <a href="docs/screens/sessions-tests.webp"><img src="docs/screens/sessions-tests.webp" width="270" alt="Termux terminal output from python -m unittest -v showing all 15 isolated session, pairing, and resilience tests passing"></a>
      <br>
      <sub>Verbose run of all 15 isolated tests (simulated CLIs)</sub>
    </td>
  </tr>
</table>

[View Termux Agent Sessions in the portfolio ↗](https://rohit-singh-dev.vercel.app/#project/termux-agent-sessions)

## Start

Use a standard Termux install. Install and sign in to the CLIs you want to use separately. Check that their remote-control features are available on your account. The scripts do not install or update provider tools.

```sh
pkg install python tmux git
git clone https://github.com/rohitsinghcoder/termux-agent-sessions.git
cd termux-agent-sessions
./agents.py start agy
./agents.py start codex
./agents.py status
```

- **Antigravity** runs `agy --remote-control`. Choose the named phone host in the [mobile app](https://antigravity.google/docs/remote-control/?tab=mobile). An isolated remote agent runs elsewhere.
- **Codex** uses the experimental stdio protocol in place of a managed daemon. If the status says `pair`, run `./agents.py pair codex` and enter the temporary code in ChatGPT Remote. Prefer the same-device link below if manual entry fails. Choose the phone host and verify the Termux path. A paired state means the host reports at least one client.
- **Claude Code** uses [Remote Control](https://code.claude.com/docs/en/remote-control). Run `claude auth login` first, then `./agents.py start claude`. A supported subscription is required.

### Same-device Codex pairing

Run this from the repo folder. It sends the pairing link directly to the ChatGPT Android app. App support may vary by version. Keep the temporary token private.

```sh
python pair_chatgpt.py
```

To add or re-pair a device when a client is already paired, run `python pair_chatgpt.py --force`. This requests a fresh link and leaves existing clients registered.

### Session controls

| Command | Effect |
| --- | --- |
| `./agents.py start codex` | Start or reuse the named session |
| `./agents.py attach agy` | View the terminal. Detach with Ctrl+B then D |
| `./agents.py stop claude` | End one managed session |
| `./agents.py stop all` | End all managed sessions, interrupting active work |
| `python -m unittest -v` | Run isolated tests with fake provider CLIs |

## Boundaries

The scripts request the shared Termux wake lock while sessions are running. Stopping the last agent releases that lock even if another tool also requested it. Android may still limit background processes. After a reboot, start your agents again. Avoid editing the same files concurrently.

Commands run with your Termux permissions. Review provider access and approvals carefully. Remote-control services and model requests use the provider network. This does not offer offline inference. No HTTP server or inbound port is required. The Codex adapter accepts local pairing requests over a private Unix socket. Do not share its output, token links, terminal captures or runtime files.

Tested with Python 3, tmux, Antigravity CLI 1.6.1 and Codex CLI 0.177.1 on Android. Claude sign-in handling was tested with a signed-out CLI and simulated sessions. Protocols and deep links can change. Use `./agents.py attach` with an agent name to check for prompts.

MIT licensed. Provider apps and CLI binaries are not included.
