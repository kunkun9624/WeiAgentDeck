# WeiAgentDeck

[English](README.md) · [第一次运行](#第一次运行) · [换到手机](#换到手机) · [模型接入](docs/PROVIDERS.md) · [自检报告](docs/SELF-CHECK.md) · [安全说明](SECURITY.md) · [MIT](LICENSE)

在电脑上启动，用手机或电脑浏览器和助手聊天。发一句「添加 API 健康检查」，等演示助手给出代码改动，逐行看过再决定是否批准。第一次试用不需要账号、密钥或真实项目。

<p align="center">
  <a href="docs/chats.png"><img src="docs/chats.png" width="36%" alt="消息列表和底部的消息、助手、我三个入口"></a>
  <a href="docs/approval.png"><img src="docs/approval.png" width="36%" alt="聊天中的待审批卡片及批准和拒绝按钮"></a>
</p>

*1.0.0rc1 · Chromium 模拟手机尺寸下的实际界面。右图是演示助手的 README 审批卡片。*

## 第一次运行

电脑需有 **[Python](https://www.python.org/downloads/) 3.10 或更高版本**，包含标准库的 SQLite 模块。解压完整目录，找到与 `pyproject.toml` 同级的 `scripts` 文件夹。演示无需安装 Python 包，也无需 Node.js。

| 系统 | 使用启动脚本 | 在项目根目录用终端启动 |
| --- | --- | --- |
| Windows | 双击 `scripts\start-windows.bat` | `py -3 -m agentdeck --open` |
| macOS | 双击 `scripts/start-macos.command` | `python3 -m agentdeck --open` |
| Linux | 运行 `sh scripts/start-linux.sh` | `python3 -m agentdeck --open` |

启动后保留终端窗口。浏览器没有自动打开时，复制终端里带 `#token=…` 的**完整链接**。默认地址 `127.0.0.1` 仅本机可用。后文命令中的 `python3` 在 Windows 可换成 `py -3`。按 **Ctrl+C** 停止服务。

1. 跟随三步引导，打开 **消息 → 演示助手**。发送「添加 API 健康检查」，看输出逐步出现在气泡里。
2. 在审批卡片上点 **app.py** 查看 Diff，检查是否加入了 `/health`。关闭预览，选择 **批准** 并确认，再看完成后的变更。演示仅在内存中模拟修改，任务历史仍保存在电脑上。
3. 再发「调整深色主题配色」。这次选择 **拒绝** 并确认。该次任务终止，不应用变更。无人处理的审批默认在 120 秒后失效。

**请把二维码和链接当作密码。** 持有者能读取历史、发消息、使用已配置的模型，也能批准自己的请求。令牌在服务启动 12 小时后过期，重启即更换。请勿把配对画面发到群聊或公开仓库。

## 选对助手

| 入口 | 能做什么 | 什么时候需要审批 |
| --- | --- | --- |
| 演示助手 | 根据关键词选择文档、主题或 API 示例，不调用模型 | 模拟应用补丁前 |
| 文件助手 | 在当前工作区新建或替换一份小文本文件 | 真实写入前，可先看 Diff |
| 模型服务 | 逐段显示文本回复，支持同一话题连续追问 | 发送即请求服务商，可能计费 |
| 本机 CLI | 调用已安装的 Codex、Claude Code 或 Gemini CLI | 每次启动整个进程前 |

### 试一次真实文件写入

先在 **我 → 工作区** 新建一个测试工作区，从 **助手** 打开 **文件助手**。把下面三行作为一条消息发送。

```text
notes.md
# 上线前
- 核对安装命令
```

第一行是文件名，其余是**保存后的全文**。批准后，去工作区显示的目录打开 `notes.md`。再发一次，改动最后一行，检查 Diff 后拒绝，磁盘上的文件应保持原样。如果预览后文件被其他程序改过，请重新提交并核对。

文件放在 `~/.agentdeck/workspaces/<工作区 ID>/`，只接受单个 `.md`、`.txt`、`.csv` 或有效的 `.json` 文件。消息总长上限 4,000 字符，已有文件须为 32 KiB 以内的 UTF-8 文本。路径、隐藏文件和链接均不可用。请勿在消息里放密钥。

### 接入模型

在电脑本机打开 **助手 → 模型服务**。选一家服务商，填入 API Key，点 **拉取模型**，选中可用的对话模型。也可以直接填写模型 ID。勾选 **仅本次运行**，点 **临时使用 → 对话**，试发一条短消息。确认回复正常后，可重新打开配置页，取消勾选并点 **加密保存**。保存成功只表示配置已写入。

- OpenAI、Claude、Gemini、Grok、DeepSeek、通义千问、Kimi、智谱 GLM、豆包和 MiniMax 走模型 API。Codex 走下节的本机 CLI。
- 也可接入自定义 OpenAI 兼容接口或本机 Ollama。Ollama 预设地址为 `http://127.0.0.1:11434/v1`，请先启动服务并安装模型。详见[协议、密钥存储和排错](docs/PROVIDERS.md)。
- 同一模型对话会附带最近最多五轮已完成的问答。换话题可点聊天右上角 **… → 新建独立对话**。模型回复不会自动写入本机文件。

### 接入本机 CLI

先在电脑上安装、登录并测试相应 CLI 的非交互模式。建议用低权限账户和临时项目副本。先停止原服务，按[本机开发说明](CONTRIBUTING.md)建好并激活 Python 虚拟环境。在 WeiAgentDeck 根目录安装可选命令，再切换到目标项目目录运行。

```sh
python3 -m pip install -e .
cd /path/to/project
agentdeck --enable-cli --concurrency 1 --open
```

请把示例路径替换为自己的项目目录。启用后所有可用的 CLI 都能接收任务。要操作启动目录中的项目，请在 **我 → 工作区** 选回默认工作区。另建的工作区使用各自目录。核对命令、目录和任务内容再批准。**一次批准允许整个进程执行**，包括工具自行发起的文件访问、联网或计费操作。请保留 CLI 自带的权限检查。停止任务无法撤销已发生的修改。Windows 下停止操作只针对直接子进程，重试前请检查是否还有程序在运行。

需要覆盖启动参数时，把 [commands.example.json](commands.example.json) 复制到仓库外的可信位置，启动时追加 `--config /path/to/commands.json`。未列出的助手仍使用默认命令。每个进程只从标准输入接收一条任务。Diff 取自程序输出，结束后请另行检查工作目录。

## 换到手机

进入 **我 → 远程连接** 查看当前地址、工具检测和配置提示。切换连接方式前先停止旧服务。电脑必须保持唤醒并运行 WeiAgentDeck。连接成功后，先确认手机能看到刚才的演示记录。

**同一可信 Wi-Fi** 下，可先用非敏感演示记录试连。

```sh
python3 -m agentdeck --host auto
```

扫描终端二维码，或在电脑上打开终端链接并查看远程连接页面的配对码。选错网卡时，把 `auto` 换成电脑的局域网 IPv4。HTTP 明文传输，远程模型调用和密钥录入要求 HTTPS。若已有手机信任、覆盖该 IP 的证书链和私钥，把以下示例换成实际的地址和文件路径，运行后扫码。遇到证书警告请停止连接并核对证书。

```sh
python3 -m agentdeck --host 192.168.1.20 --cert /path/to/cert.pem --key /path/to/key.pem
```

**异地用 [Tailscale Serve](https://tailscale.com/docs/features/tailscale-serve)** 时，让电脑和手机登录同一私有网络，开启 HTTPS，将访问权限限制到自己的设备。电脑在第一个终端运行 `tailscale serve 8765`，保持窗口开启。在第二个终端把下例域名替换为 Serve 实际显示的 HTTPS 域名，然后扫描 WeiAgentDeck 打印的新二维码。

```sh
python3 -m agentdeck --public-url https://computer.example.ts.net
```

**已有命名隧道** 时，先配置 [Cloudflare Access](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/) 或等效身份验证，仅允许本人访问。让同机代理将整个 HTTPS 站点转发到 `http://127.0.0.1:8765`，保留原始 Host 和 Authorization，关闭事件流缓冲。用上面的 `--public-url` 命令指定实际域名。frp 也需单独配置 HTTPS 和访问控制。[Quick Tunnels](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/) 不支持本应用使用的 SSE。

代理模式使用回环地址，不能与 `--host auto`、`--cert` 或 `--key` 同用。WeiAgentDeck 不会代开隧道或修改防火墙。切勿将服务端口直接映射到公网。

## 常用操作

- 电脑聊天界面按 **Enter** 发送，按 **Shift+Enter** 换行。高级模式用 **Ctrl+Enter** 或 **⌘Enter** 发送。
- **消息** 中打开聊天，点输入框旁的 **＋** 可选模板、文件助手或工作区。常用提示词可以从 **我 → 任务模板 → 新建模板** 保存，使用时可先编辑再发送。
- **我** 中可查看用量统计、设置通知、切换语言或重新打开使用指南。演示用量是模拟值，模型费用按本地费率估算，缺失值显示为横线。以服务商账单为准。
- 聊天模式按 **Ctrl+K** 或 **⌘K** 打开搜索和快捷命令，高级模式下用于搜索任务。窗口宽度达到 1,100 px 后，在 **我 → 高级模式** 切换到三栏，左侧选任务，中间看日志，右侧审查变更。点顶部 **消息模式** 返回。

[![桌面高级模式中并排显示的任务队列、运行日志与审批 Diff](docs/desktop.png)](docs/desktop.png)

## 常见问题

**端口被占用或启动后立即退出？** 在含 `pyproject.toml` 的目录运行 `python3 -m agentdeck --port 0 --open`，让系统选择端口。确认 Python 版本和 SQLite 支持。若 macOS 解压后丢失执行权限，可在项目根目录运行 `sh scripts/start-macos.command`。同一数据库同一时间只能由一个 WeiAgentDeck 服务打开。

**手机打不开或提示令牌失效？** 检查手机与电脑是否同网、访客网络是否隔离、主机防火墙是否允许可信设备访问。不要在手机上打开 `127.0.0.1`。重新扫描最新的完整链接。若浏览器只显示连接页面，可粘贴完整链接或令牌。

**提示 API Key 无效？** 重新核对服务商与区域，从服务商控制台复制完整密钥。点 **拉取模型** 检查。若该服务没有模型列表接口，手填已开通的模型 ID，选 **临时使用** 后发送一条短消息。配对令牌与模型密钥用途不同。

**没有收到审批提醒？** 在 **我 → 通知** 中开启提醒，并允许浏览器显示通知。需要本机地址或 HTTPS。请保持页面打开，浏览器暂停页面时可能延迟提醒。

**为什么没有审批或没有 Diff？** 模型对话发送后直接生成文字。CLI 在运行前审批，只有输出含完整统一格式补丁时才会出现 Diff。文件助手与演示助手可在审批前预览改动。

**历史放在哪里？** 默认数据库为 `~/.agentdeck/agentdeck.sqlite3`。升级前先处理排队任务、停止服务并备份整个 `~/.agentdeck`。重启后排队任务可能继续运行。可用 `--db :memory:` 临时保存历史，文件和已加密保存的凭据仍会保留。

**怎样复查这个版本？** 激活虚拟环境后，在项目根目录运行 `python3 -m pip install -e ".[test,vault]"` 和 `python3 -m pytest -q`。浏览器验收见[贡献说明](CONTRIBUTING.md)，已执行的项目与尚待实测的环境见[自检报告](docs/SELF-CHECK.md)。

[更新记录](CHANGELOG.md) · [版本范围](docs/V1-STATUS.md) · [命令行和接口](CONTRIBUTING.md) · [CI 配置](.github/workflows/ci.yml)
