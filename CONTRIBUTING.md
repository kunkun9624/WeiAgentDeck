# 参与贡献 · Contributing

欢迎用中文或英文反馈问题。请写明系统、Python 与浏览器版本、操作步骤、预期和实际结果。尽量用演示数据复现。安全问题请走[私密渠道](SECURITY.md)。

Issues and focused pull requests are welcome in Chinese or English. Include the OS, Python and browser versions, reproduction steps, expected behavior and actual result. Use demo data. Report vulnerabilities [privately](SECURITY.md).

## 本机开发 · Local setup

在含 `pyproject.toml` 的项目根目录运行。以下使用 Python 3.10+ 和 POSIX 终端。Windows 可用 `py -3 -m venv .venv`，PowerShell 中以 `.\.venv\Scripts\Activate.ps1` 激活。

Run from the project root with Python 3.10+ and SQLite. These commands assume a POSIX shell. On Windows, create the environment with `py -3 -m venv .venv` and activate with `.\.venv\Scripts\Activate.ps1` in PowerShell.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e ".[test,vault]"
python -m pytest -q
python -m agentdeck --db .venv/demo.sqlite3 --port 0 --open
```

`--db` 只切换 SQLite。手工试用请勿混入真实工作区、密钥或私人历史。无需登录外部服务即可运行本地回归。

The database option changes only SQLite storage. Keep manual tests away from private workspaces, credentials and history. Local regression tests require no provider accounts.

## 浏览器验收 · Browser checks

```sh
python -m pip install playwright
python -m playwright install --only-shell chromium
python tools/browser_check.py
```

已有 Chromium 可跳过下载，传 `--browser /path/to/chromium`。加 `--output docs` 会重写截图，日常检查可改用 `--output .venv/captures`。截图前请安装中文字体。脚本在本机回环地址启动真实 AgentDeck 和模拟模型接口，在临时目录里审批文件变更。

With an existing Chromium binary, skip the download and pass `--browser /path/to/chromium`. Use `--output .venv/captures` for inspection. Passing `--output docs` replaces the guide screenshots. Install CJK fonts before recording. The script launches AgentDeck and a model fixture on loopback and exercises real file edits in a temporary directory.

## 启动参数 · Launch options

`python -m agentdeck --help` 显示完整帮助。 / Run `python -m agentdeck --help` to see the full CLI.

| 参数 · Flag | 默认 · Default | 作用 · Purpose |
| --- | --- | --- |
| `--host` | `127.0.0.1` | 指定私网 IPv4 或用 `auto` 自动选择 / Bind to one private IPv4 address or use `auto` |
| `--port` | `8765` | `0` 让系统分配 / Use `0` for a free port |
| `--open` / `--no-open` | 命令关闭，脚本开启 / Off in CLI, on in scripts | 在电脑浏览器打开配对链接 / Open the pairing link |
| `--no-qr` | 关闭 / Off | 隐藏终端二维码，仍显示私密链接 / Suppress terminal QR, still print private link |
| `--cert`, `--key` | 未设置 / Unset | PEM 证书链与对应私钥 / PEM certificate chain and matching private key |
| `--public-url` | 未设置 / Unset | 同机代理的 HTTPS 入口，不带路径 / HTTPS origin of a same-host proxy, no path |
| `--db` | `~/.agentdeck/agentdeck.sqlite3` | SQLite 路径或 `:memory:` / SQLite path or `:memory:` |
| `--concurrency` | `2` | 1–32 个并行任务，含审批等待 / Worker count including approval waits |
| `--approval-timeout` | `120` | 审批时限，秒 / Approval deadline in seconds |
| `--task-timeout` | `900` | CLI 运行上限，秒 / CLI runtime limit in seconds |
| `--enable-cli` | 关闭 / Off | 允许审批后启动本机命令 / Enable local CLI launches after approval |
| `--config` | 未设置 / Unset | [可信命令配置 / Trusted command configuration](commands.example.json) |

## 代码入口 · Code map

| 功能 · Area | 源文件 · Start here |
| --- | --- |
| 启动与配对 / Launch and pairing | [__main__.py](agentdeck/__main__.py), [config.py](agentdeck/config.py), [remote.py](agentdeck/remote.py), [qr.py](agentdeck/qr.py) |
| 路由、事件、脱敏 / HTTP, events, redaction | [server.py](agentdeck/server.py), [security.py](agentdeck/security.py) |
| 任务与审批 / Tasks and approvals | [store.py](agentdeck/store.py), [scheduler.py](agentdeck/scheduler.py), [adapters.py](agentdeck/adapters.py) |
| 模型和凭据 / Providers and keys | [provider_api.py](agentdeck/provider_api.py), [models.py](agentdeck/models.py), [vault.py](agentdeck/vault.py) |
| 文件、模板、工作区 / Files, templates and workspaces | [files.py](agentdeck/files.py), [workspace.py](agentdeck/workspace.py) |
| 聊天与面板 / Chats and panels | [chat.js](agentdeck/static/chat.js), [chat.css](agentdeck/static/chat.css), [panels.js](agentdeck/static/panels.js), [connections.js](agentdeck/static/connections.js) |
| 共享状态与三栏 / Shared state and three panes | [app.js](agentdeck/static/app.js), [sidebar.js](agentdeck/static/sidebar.js), [review.js](agentdeck/static/review.js) |
| 静态资源 / Static assets | [index.html](agentdeck/static/index.html), [sw.js](agentdeck/static/sw.js) |

## 本地接口 · Local API

使用启动时显示的来源，每次请求都要提供 `Authorization: Bearer <token>`，包括 SSE。请求体为 UTF-8 JSON 对象，指定 `Content-Type: application/json`。不要把令牌放在查询参数、命令历史或日志里。

Use the printed origin and send `Authorization: Bearer <token>` on every API request, including SSE. Encode bodies as UTF-8 JSON objects with `Content-Type: application/json`. Keep tokens out of query strings, shell history and logs.

| 路径 · Endpoint | 行为 · Behavior |
| --- | --- |
| `GET /api/state` | 任务、助手、审批、用量、工作区 / Tasks, assistants, approvals, usage and workspaces |
| `GET /api/events` | SSE 的 `revision` 变化时刷新状态 / Fetch new state when the SSE revision changes |
| `GET /api/tasks` | 可选 `q`、`status` 筛选 / Optional filters |
| `GET /api/tasks/{id}` | 日志、审批、`preview_diff` 和 `diff` / Task details, previews and final diff |
| `GET /api/tasks/{id}/conversation` | 关联对话的最近记录 / Recent turns in that conversation |
| `POST /api/tasks` | `{"assistant_id":"demo","prompt":"API"}` → 201. 可选 / Optional `workspace_id`, `chat_id`, `profile_id`, `profile_id` |
| `POST /api/tasks/{id}/cancel` | `{}` 取消 / Cancel |
| `POST /api/tasks/{id}/retry` | `{}` → 201，新任务 ID / New attempt ID |
| `DELETE /api/tasks/{id}` | 删除已结束任务及关联记录 / Delete a finished task and related records |
| `GET /api/providers` | 服务商目录与可见配置 / Provider catalog and non-secret settings |
| `POST /api/models` | `{"provider":"ollama"}`，请求模型列表 / Request available model IDs |
| `GET /api/credentials` | 仅返回配置状态 / Configuration status only |
| `POST /api/credentials` | `{"provider":"ollama","model":"qwen3","temporary":true}`，按需提供 `api_key` 或 `base_url` / Supply key or base when required |
| `DELETE /api/credentials` | `{"provider":"ollama"}` 移除配置 / Remove configuration |
| `POST /api/chat` | `provider`, `model`, `messages` → SSE 文本流，绕过任务队列 / Direct text stream outside the task queue |
| `GET` / `POST /api/workspaces` | 列出、按 `name` 创建或按 `id` 选择 / List, create by name or select by ID |
| `GET` / `POST /api/templates` | 列出，按 `name`、`prompt` 保存，传 `id` 更新 / List, create or update by ID |
| `DELETE /api/templates/{id}` | 删除自定义模板 / Remove custom template |
| `GET /api/remote` | 远程状态，响应可能含私密二维码 / Remote setup, may include a private QR image |
| `GET /api/audit` | 最近审计事件 / Recent audit events |

远程审批请用**审批 ID**。先向 `POST /api/approvals/{id}/confirm` 提交 `{"decision":"approve"}` 或 `{"decision":"reject"}`。让操作者核对并确认后，用相同决定、`"confirm":true` 和返回的 `challenge` 调用 `POST /api/approvals/{id}`。确认凭据限用一次，最长有效 60 秒，且审批本身必须有效。若状态已变化或请求没有回应，请先刷新再操作。

For remote decisions use the **approval ID**. Send `{"decision":"approve"}` or `{"decision":"reject"}` to `POST /api/approvals/{id}/confirm`. After the operator reviews and confirms, submit the same decision, `"confirm":true` and returned `challenge` to `POST /api/approvals/{id}`. This one-use challenge lasts at most 60 seconds and requires a pending approval. Refresh before acting again if the state changed or a response went missing.

## 提交前 · Before a pull request

给修复补上回归测试。验证成功、拒绝、过期、取消和重启。界面变更请检查两种语言、窄屏、键盘、断线重连和长文本。静态资源有变化时同步检查缓存版本及资源清单。附上测试命令、实际结果和未覆盖部分。

Add a regression test for a fix. Cover approval, rejection, expiry, cancellation and restart as applicable. For UI work, check both languages, narrow screens, keyboard navigation, reconnection and long text. Review the cache version and asset list on static changes. Include test commands, results and remaining gaps.
