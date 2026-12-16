# 安全说明 · Security

## 反馈安全问题

如果仓库安全页已开放 **Report a vulnerability**，请通过该入口私下报告。否则只在公开 Issue 中询问私密联系方式。私下提供版本、系统、影响和使用虚构数据的最小复现。请勿附上配对链接、二维码、密钥、数据库、私有源码或未经检查的日志。

## 使用边界

- **配对等于授权。** AgentDeck 供一人控制自己的设备。持有令牌的人可读取历史和文件预览、调用已配置的服务、修改配置、提交任务并批准自己的请求。远程二次确认用于减少误触。它不要求另一人复核。令牌自启动起有效 12 小时，重启立即更换。断开某个浏览器标签页不会撤销其他设备的权限。
- **默认仅本机。** 浏览器读取链接中的令牌后清除地址片段，并用当前标签页的会话存储和认证请求头保持连接。终端、浏览器历史、同步剪贴板、截屏和代理日志都可能泄露信息。请避免录制或转发这些内容。
- **连接手机。** 明文 HTTP 可能暴露或被篡改。只在隔离的可信局域网演示，避免开启真实 CLI 或载入敏感历史。远程录入密钥、拉取模型和调用模型要求 HTTPS。直连请使用设备信任、覆盖目标 IP 的证书。代理要在同一台电脑上，只接受受访问控制的 HTTPS，并保留指定的 Host。代理运营者能接触解密后的内容。不要把原始端口转发到公网。
- **实际写入。** 文件助手在托管目录中按整份文件替换。确认前请核对路径和完整 Diff，不要与其他程序同时写入同一文件。工作区是目录分组，不能限制已获授权的 CLI。启用 `--enable-cli` 后，审批覆盖整个进程，它继承当前用户权限及大部分环境设置。请用低权限账户、可信命令配置和项目副本，并保留工具自身的权限检查。
- **发给模型的数据。** 模型在发送消息时就会联系服务商，可能携带同一对话的近期问答。请先核对地址、权限与计费。更换账号时新建对话。把模型回复、项目文本和命令输出当作未经验证的内容。
- **本机数据。** 加密存储只保护已保存的模型配置。SQLite 历史、日志、补丁、模板、工作区文件及备份可能含明文。脱敏可能遗漏秘密或更改原文。不要在消息、命令参数、地址或报告中输入密钥。将 `~/.agentdeck`、证书私钥和备份限制为仅本人可访问。删除记录不会撤销修改，也无法保证彻底擦除数据。

**疑似泄露时**，停止服务及代理，检查残留进程、排队任务、已写文件和服务商用量。需要留证时请先私下备份。到服务商控制台吊销并更换可能泄露的密钥。排查期间可用本机默认地址和新数据库启动。旧队列可能在再次打开该数据库时继续执行。

## Report a vulnerability

Use **Report a vulnerability** on the repository’s security page if available. Otherwise ask only for a private contact in a public issue. Share the version, operating system, impact and a minimal reproduction with dummy data privately. Omit pairing links, QR codes, keys, databases, private code and unreviewed logs.

## Trust boundaries

- **Pairing grants control.** AgentDeck is for one operator. Token holders can read history and file previews, use configured services, change settings, submit tasks and approve their own requests. Remote confirmation helps prevent accidental actions. It does not require an independent reviewer. Tokens expire 12 hours after launch and rotate on restart. Disconnecting one tab leaves other devices authorized.
- **Local by default.** The browser reads the pairing fragment, removes it from the address bar and uses tab-scoped session storage and a bearer header. Terminal output, browser history, shared clipboards, screenshots and proxy logs can disclose sensitive information.
- **Phone connections.** HTTP traffic may be intercepted or modified. Reserve plain LAN HTTP for non-sensitive demos on isolated, trusted networks. Avoid enabling real CLIs or loading private history there. Remote key entry, model listing and model calls require HTTPS. For direct TLS, provide a trusted certificate covering the target IP. A same-host proxy must restrict access, serve only HTTPS and preserve the exact configured Host. Its operator can see decrypted data. Never forward the raw port to the internet.
- **Local changes.** The file assistant replaces complete files under managed directories. Check paths and diffs before approving. Avoid concurrent writes from other programs. Workspaces group directories. They cannot confine a CLI. With `--enable-cli`, approval authorizes the entire process under the current account with much of its environment. Use a low-privilege account, trusted command definitions and a disposable checkout. Keep the tool’s own permission checks enabled.
- **Provider data.** Sending a model message immediately contacts the provider and may include recent exchanges from that conversation. Check the address, access and billing first. Start a fresh chat after changing accounts. Treat model replies, repository content and command output as untrusted.
- **Local data.** Encryption covers saved model configuration. SQLite history, logs, patches, templates, workspace files and backups can contain plaintext. Redaction may miss secrets or alter input. Keep credentials out of prompts, command arguments, URLs and reports. Restrict access to `~/.agentdeck`, certificate keys and backups. Deleting a record cannot undo changes or guarantee secure erasure.

**If you suspect exposure**, stop the server and proxy. Check for surviving processes, queued work, file changes and unexpected provider usage. Preserve evidence privately if needed. Revoke and rotate potentially exposed credentials at the provider. Investigate with the default loopback binding and a fresh database. Old queued work may resume when you reopen the previous database.
