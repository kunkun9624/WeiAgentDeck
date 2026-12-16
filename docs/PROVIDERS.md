# 模型接入 · Model providers

[中文入门](../README.zh-CN.md) · [English quick start](../README.md) · [配置源码 / Catalog](../agentdeck/models.py) · [测试范围 / Test scope](SELF-CHECK.md)

## 先试一条消息

1. 在运行 AgentDeck 的电脑上，以默认方式启动。打开 **助手 → 模型服务**，找到服务商。核对账号所属区域及 API 根地址，再填入该服务商签发的 API Key。请勿把密钥粘贴到对话框。
2. 点 **拉取模型**。此操作会请求该地址的 `/models`，不会保存密钥。选择支持文本对话和流式输出的模型。没有列表权限或接口不提供列表时，可手填服务商控制台中的模型 ID。豆包也可使用已开通的接入点 ID。
3. 勾选 **仅本次运行**，点 **临时使用 → 对话**，发一句「只回复一个数字，二加三等于几？」。看到回复后再决定是否长期保存。取消勾选 **仅本次运行** 并点 **加密保存** 即可。只要服务地址未变，密钥栏留空会沿用当前值。
4. 如果要换自定义地址，先确认目标服务器可信。地址只允许在本机直连模式修改。启动时使用了 `--host auto` 或 `--public-url`，请先停止服务并用默认方式重启。换地址时需要重填密钥，或先移除旧配置。

## Try one message

1. Start AgentDeck in its default local mode. Open **Assistants → Model providers**, choose a provider and confirm the API base URL for your region. Enter the API key only in the dedicated key field.
2. **Load models** requests `/models` without saving the key. Choose a model that supports streaming text chat. If listing is unavailable, enter a model ID from the provider console. Doubao users may need an Ark endpoint ID.
3. Choose **This run only → Use temporarily → Chat**, then send “What is two plus three? Reply with one digit.” To keep this setup, reopen the provider, uncheck **This run only** and choose **Save securely**. A blank key field keeps the current key for the same address.
4. You can change base URLs only in direct local mode. Restart with the default settings if you used `--host auto` or `--public-url`. Verify the new address before supplying a key again. Remove the old configuration first if the new service needs no key.

## 内置地址 · Configured defaults

这些地址来自随包代码。账号权限、地区、计费和可用模型以自己的服务商控制台为准。接入的是文本流接口，不会自动执行模型建议的命令。

These are the defaults in this build. Confirm region, access, prices and model IDs in your own provider account. The integration streams text. It does not execute commands suggested by a model.

| 服务 · Service | ID | 默认 API 根地址 · Default base | 协议 · Protocol |
| --- | --- | --- | --- |
| OpenAI | `openai` | `https://api.openai.com/v1` | Chat Completions |
| Codex | `codex` | 本机命令 / Local CLI | [CLI](../commands.example.json) |
| Anthropic Claude | `claude` | `https://api.anthropic.com/v1` | Messages |
| Google Gemini | `gemini` | `https://generativelanguage.googleapis.com/v1beta` | streamGenerateContent |
| xAI Grok | `grok` | `https://api.x.ai/v1` | Chat Completions |
| DeepSeek | `deepseek` | `https://api.deepseek.com` | Chat Completions |
| 通义千问 / Qwen | `qwen` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | Chat Completions |
| Kimi | `kimi` | `https://api.moonshot.cn/v1` | Chat Completions |
| 智谱 / GLM | `glm` | `https://open.bigmodel.cn/api/paas/v4` | Chat Completions |
| 豆包 / Doubao | `doubao` | `https://ark.cn-beijing.volces.com/api/v3` | Chat Completions |
| MiniMax | `minimax` | `https://api.minimaxi.com/v1` | Chat Completions |
| Ollama | `ollama` | `http://127.0.0.1:11434/v1` | Chat Completions |
| 自定义 / Custom | `custom` | 用户填写 / Your base URL | Chat Completions |

**Ollama 与自定义接口** 可留空密钥。Ollama 运行在电脑上，先确认已有本地模型，并使用完整的名称和标签。兼容服务请填 API 根地址，例如 `https://example.org/v1`，客户端会追加 `/chat/completions`。地址不要带账号、参数或密钥。服务端仅允许回环地址使用 HTTP。Codex、Claude Code 和 Gemini CLI 复用本机各自的登录状态。

**Ollama and custom endpoints** accept an empty key. Start Ollama on the host and choose an installed model with its exact tag. Enter the API base, such as `https://example.org/v1`. The client appends `/chat/completions`. Omit credentials and query strings. Plain HTTP is limited to loopback addresses. Codex, Claude Code and Gemini CLI use their own local authentication.

## 密钥与历史 · Credentials and history

| 方式 · Mode | 保存位置及注意事项 · Storage and requirements |
| --- | --- |
| 仅本次运行 / This run only | 只在服务进程中保留，重启后恢复此前加密配置。 / In memory for this server process. A previous saved configuration returns on restart. |
| Windows | DPAPI 保护本机账户下的密钥。 / DPAPI protection under the host account. |
| macOS | 允许访问已解锁的钥匙串。 / Allow access to an unlocked Keychain. |
| Linux | 安装 `secret-tool`，启动并解锁 Secret Service 密钥环。 / Install `secret-tool` and unlock a running Secret Service keyring. |

**Linux 无桌面密钥环** 时，可在首次保存前选用主密码。以下命令适用于 Bash。从源码根目录、已激活的 Python 虚拟环境运行。第一次安装依赖即可。以后启动时每次输入同一个强密码，至少 12 位。不要把密码写进脚本或提交到仓库。此方式不会迁移已有系统凭据。

**Linux without a desktop keyring** can use a master password before the first save. Run this in Bash from the source root in an activated virtual environment. Install the optional dependency once, then use the same strong password of at least 12 characters each time. Keep it out of scripts and repositories. Existing system credentials are not automatically migrated.

```bash
python3 -m pip install ".[vault]"
(
  read -r -s -p "AgentDeck master password: " AGENTDECK_MASTER_PASSWORD
  printf '\n'
  export AGENTDECK_MASTER_PASSWORD
  python3 -m agentdeck
)
```

凭据文件为 `~/.agentdeck/credentials.bin`，具体内容随存储方式而异。更改数据库路径不会切换凭据。**移除配置** 会移除该服务商的临时与持久配置。聊天历史仍保留在本机 SQLite 中。需要吊销泄露的密钥时，请直接在服务商控制台操作。

The contents of `~/.agentdeck/credentials.bin` depend on the storage backend. Selecting a different database leaves provider settings unchanged. **Remove configuration** clears temporary and saved settings for that provider. Local SQLite history remains. Revoke an exposed key at the provider.

同一助手、工作区、对话、服务地址和模型 ID 下，最多附带此前五轮已完成的问答，总计不超过 16,000 字符。切换到同一服务商的其他账号时，请新建对话。API 提供的 token 数优先，缺失时按 UTF-8 字节数粗估。[本地费率表](../agentdeck/workspace.py) 仅覆盖部分模型。自定义接口、Ollama 及缺少费率的模型不会显示美元报价。

A follow-up can include up to five completed exchanges, capped at 16,000 characters, from the same assistant, workspace, chat, endpoint and model ID. Start a new chat when changing accounts. Usage prefers API token counts and falls back to a rough UTF-8 byte estimate. The [local price table](../agentdeck/workspace.py) covers selected models. Custom endpoints, Ollama and unpriced models have no USD estimate.

## 排错 · Troubleshooting

| 现象 · Symptom | 下一步 · Next step |
| --- | --- |
| 服务商 / Provider 401 | 确认服务商及区域，重新复制完整 API Key。 / Check provider and region, then paste a fresh complete API key. |
| 403 | 检查模型权限与地区。远程请确认使用 HTTPS。 / Check model access, region and HTTPS for remote use. |
| 404 | 核对 API 根地址和模型 ID。列表不可用时可手填。 / Check the base URL and model ID. Enter the ID manually if listing is unavailable. |
| 402 / 429 | 检查余额、配额和请求频率。 / Check balance, quota and request rate. |
| 保存失败 / Save failed | 解锁凭据服务，或先选择临时使用。 / Unlock the credential service or use a temporary configuration. |
| 输出中断 / Partial response | 检查网络和代理的 SSE 支持。重试可能再次计费。 / Check connectivity and proxy support for SSE. A retry may incur a separate charge. |
