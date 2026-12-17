# WeiAgentDeck

[简体中文](README.zh-CN.md) · [First run](#first-run) · [Connect a phone](#connect-a-phone) · [Providers](docs/PROVIDERS.md) · [Test report](docs/SELF-CHECK.md) · [Security](SECURITY.md) · [MIT](LICENSE)

Run WeiAgentDeck on your computer and chat with local tools and hosted models from a phone or desktop browser. Try sending “Add an API health check” to the demo assistant. Watch it prepare a patch, read the changed lines, then approve or reject the edit. You can try this without an account, API key or project.

<p align="center">
  <a href="docs/chats.png"><img src="docs/chats.png" width="36%" alt="Conversation list with tabs for chats, assistants and personal settings"></a>
  <a href="docs/approval.png"><img src="docs/approval.png" width="36%" alt="Pending approval in a conversation with approve and reject controls"></a>
</p>

*1.0.0rc1 · Chromium screenshots at a simulated phone size. The approval card shows the README demo.*

## First run

Use **[Python](https://www.python.org/downloads/) 3.10 or newer** with the standard SQLite module. Unzip the entire folder and find `scripts` next to `pyproject.toml`. The demo requires no package installation or frontend build.

| System | Launcher | Terminal alternative from the project root |
| --- | --- | --- |
| Windows | Double-click `scripts\start-windows.bat` | `py -3 -m agentdeck --open` |
| macOS | Double-click `scripts/start-macos.command` | `python3 -m agentdeck --open` |
| Linux | Run `sh scripts/start-linux.sh` | `python3 -m agentdeck --open` |

Keep the terminal open. If a browser fails to open, copy the **full link** from the terminal, including `#token=…`. The default address, `127.0.0.1`, works on this computer only. Windows users can substitute `py -3` for `python3` throughout this guide. Press **Ctrl+C** to stop the server.

1. Follow the three-step guide. The interface starts in Chinese. Switch to English under **我 → 设置**. Open **Chats → Demo** and send “Add an API health check”. Watch its progress appear in the conversation.
2. Select **app.py** on the approval card to open the diff. Check the proposed `/health` route, close the diff, choose **Approve**, then confirm. Inspect the completed patch. This edit happens in memory. Your computer still keeps the task history.
3. Send “Improve contrast in the dark theme”. Choose **Reject** and confirm. This ends the attempt without applying the patch. Unanswered requests expire after 120 seconds by default.

**Keep the pairing link and QR code private.** Anyone with the token can read history, send messages, use configured models and approve their own requests. The token expires 12 hours after launch. Restarting the server replaces it immediately. Keep pairing screens out of public issues and screenshots.

## Choose an assistant

| Assistant | What it does | When approval happens |
| --- | --- | --- |
| Demo | Picks a documentation, theme or API example by keyword | Before simulating an edit |
| File assistant | Creates or replaces one small text file in the selected workspace | After the diff preview, before writing to disk |
| Model provider | Streams text replies and supports follow-up questions | Sending contacts the provider immediately and may incur charges |
| Local CLI | Runs an installed Codex, Claude Code or Gemini CLI | Once per process, before launch |

### Write a real file

Create a test workspace under **Me → Workspace**, then open **Assistants → Files**. Send the following three lines as one message.

```text
notes.md
# Before launch
- Verify the install command
```

The first line is the filename. Everything after it is the **entire new file**. Approve the change and open `notes.md` in the displayed workspace directory. Now send a revised version, inspect the diff and reject it. The file should still contain the original text. If another program changes it after preview, submit a fresh request and review it again.

Files live under `~/.agentdeck/workspaces/<workspace ID>/`. Use a single `.md`, `.txt`, `.csv` or valid `.json` filename. Messages are limited to 4,000 characters. Existing files must be UTF-8 text up to 32 KiB. Paths, hidden files and links are rejected. Keep secrets out of messages.

### Connect a model

On the host computer, open **Assistants → Model providers**. Choose a provider, paste an API key, select **Load models** and choose a chat model. You can also enter its ID manually. Choose **This run only → Use temporarily → Chat** and send a short message. To keep the configuration, reopen the provider, clear that checkbox and select **Save securely**. Saving alone does not test the provider.

- OpenAI, Claude, Gemini, Grok, DeepSeek, Qwen, Kimi, GLM, Doubao and MiniMax use model APIs. Codex uses the local CLI described below.
- Bring your own OpenAI-compatible endpoint or run Ollama at `http://127.0.0.1:11434/v1`. Start Ollama and install a model first. See [protocols, key storage and troubleshooting](docs/PROVIDERS.md).
- A follow-up can include up to five completed exchanges from the same model conversation. Use **… → Start a separate chat** in the chat header to start fresh. A model reply does not change files on your computer.

### Connect a local CLI

Install and sign in to the CLI on the host. Verify its noninteractive mode in a disposable checkout with a low-privilege account. Stop the previous server and [create and activate a Python virtual environment](CONTRIBUTING.md). Install the optional command from the WeiAgentDeck root, then change to your target project.

```sh
python3 -m pip install -e .
cd /path/to/project
agentdeck --enable-cli --concurrency 1 --open
```

Replace the example path with your own. This enables all available CLI adapters. Select the default workspace under **Me → Workspace** to work in the launch directory. Additional workspaces use their own directories. Review the command, directory and prompt before approving. **Approval covers the entire process**, including any file access, network calls or billing initiated by that tool. Keep its own permission checks enabled. Stopping a task cannot undo prior changes. On Windows the stop action targets only the direct child process. Check for other running processes before trying again.

For command overrides, copy [commands.example.json](commands.example.json) to a trusted location outside the checkout. Add `--config /path/to/commands.json` at launch. Omitted entries retain their defaults. Each process gets one prompt on standard input. The diff comes from its output. Inspect the working tree separately.

## Connect a phone

Open **Me → Pair a device** to check the address, detected tools and setup instructions. Stop the previous server before switching modes. Keep your computer awake and WeiAgentDeck running. Once paired, check that you can see your earlier demo on the phone.

**On the same trusted Wi-Fi**, try a session with non-sensitive demo data.

```sh
python3 -m agentdeck --host auto
```

Scan the terminal QR code or open the link on the host and reveal the code in the remote panel. If auto-selection picks the wrong interface, replace `auto` with your computer’s private IPv4 address. Plain HTTP leaves traffic unencrypted. Remote model calls and API key entry require HTTPS. For direct HTTPS, use your own phone-trusted PEM certificate chain covering the exact IP and its matching private key. Replace the example values below. Stop on any certificate warning.

```sh
python3 -m agentdeck --host 192.168.1.20 --cert /path/to/cert.pem --key /path/to/key.pem
```

**Away from home with [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)**, sign the computer and phone into the same tailnet. Enable HTTPS and limit access to your devices. Run `tailscale serve 8765` in one terminal and leave it open. In another, substitute the actual HTTPS hostname printed by Serve in the command below, then scan WeiAgentDeck’s new QR code.

```sh
python3 -m agentdeck --public-url https://computer.example.ts.net
```

**For a named tunnel**, first protect the entire site with [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) or equivalent identity checks restricted to you. Proxy the HTTPS site to `http://127.0.0.1:8765` on the same computer. Preserve the original Host and Authorization headers and disable event-stream buffering. Run the command above with the real hostname. An frp deployment also requires separate HTTPS and access control. [Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) lack the SSE support that WeiAgentDeck uses.

Proxy mode binds to loopback and cannot be combined with `--host auto`, `--cert` or `--key`. WeiAgentDeck leaves tunnel setup and firewall changes to you. Never forward the server port directly to the internet.

## Everyday controls

- In desktop chat, press **Enter** to send and **Shift+Enter** for a new line. In advanced mode, use **Ctrl+Enter** or **⌘Enter** to send.
- Open a conversation and tap **+** beside the composer to pick a template, file assistant or workspace. Save reusable prompts under **Me → Templates → New template**. Edit the text before sending.
- Under **Me**, check usage, enable notifications, change language or reopen the guide. Demo usage is simulated. Model costs use local estimates. A dash means data is missing. Check the provider’s bill for actual charges.
- **Ctrl+K** or **⌘K** opens search and quick actions in chat. In advanced mode it focuses task search. At 1,100 px or wider, choose **Me → Advanced mode** for a task list, live log and review pane side by side. Choose **Chats** in the toolbar to return.

[![Desktop task queue, live log and review pane showing a diff](docs/desktop.png)](docs/desktop.png)

## FAQ

**Port busy or launcher closed?** Run `python3 -m agentdeck --port 0 --open` from the directory containing `pyproject.toml` to select a free port. Check your Python version and SQLite support. If a macOS ZIP extractor dropped execute permissions, run `sh scripts/start-macos.command` from the project root. Only one WeiAgentDeck server can open a given database at a time.

**Phone cannot connect or token expired?** Check Wi-Fi isolation, host firewall rules and whether both devices are on the expected network. The phone cannot reach your computer via `127.0.0.1`. Scan the newest link or paste the entire link or token into the pairing page.

**Provider rejected your API key?** Check the provider and region, then copy a complete key from its console. Try **Load models**. If listing is unsupported, enter an enabled model ID, use temporary storage and send a short test message. The pairing token is separate from your model key.

**No approval notification?** Enable **Me → Notifications** and allow notifications in the browser. Use localhost or HTTPS. Keep the page open. Suspended tabs can delay alerts.

**Missing approval or diff?** Provider chats stream text immediately. A CLI needs launch approval and can finish without emitting a unified patch. Demo and file tasks offer previews before approval.

**Where is history stored?** The default database is `~/.agentdeck/agentdeck.sqlite3`. Before upgrading, handle queued tasks, stop the service and back up `~/.agentdeck`. Queued work may resume after restart. The `--db :memory:` option keeps history temporary. Workspace files and securely saved keys still persist.

**How can I verify this build?** Activate your virtual environment. From the project root run `python3 -m pip install -e ".[test,vault]"`, then `python3 -m pytest -q`. See [Contributing](CONTRIBUTING.md) for browser tests and the [test report](docs/SELF-CHECK.md) for results and outstanding checks.

[Changelog](CHANGELOG.md) · [Scope](docs/V1-STATUS.md) · [Commands and API](CONTRIBUTING.md) · [CI configuration](.github/workflows/ci.yml)
