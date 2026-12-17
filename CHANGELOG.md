# 更新记录 · Changelog

## 未发布 · Unreleased

- 统一品牌名：仓库已改名为 WeiAgentDeck，中英文 README 的标题与正文品牌名同步更新（启动命令 `python3 -m agentdeck` 与数据目录 `~/.agentdeck` 保持不变，旧链接自动跳转）。

## 1.0.0rc1 · 2026-12-16

在 1.0.0 开发构建上继续开发。本版本为候选构建，外部服务和设备的验证范围见[自检报告](docs/SELF-CHECK.md)。

- 默认打开消息列表，聊天气泡逐步显示输出。加入审批卡片、加号菜单、三步引导和快捷命令。宽屏可切换三栏模式。
- 模型服务支持拉取列表、手填 ID、临时使用、加密保存和移除配置。同一对话支持连续追问。Codex 使用本机 CLI。
- 新增文件助手，在托管目录中预览并审批真实文本变更。支持切换工作区和保存自定义模板。
- 启动默认仅本机。局域网扫码需显式开启。支持指定同机 HTTPS 代理入口，远程审批由服务端校验二次确认。
- 启动脚本使用实际绑定的配对地址。浏览器回归脚本可复现双语指南中的界面截图。

This candidate continues the 1.0.0 development build. See the [test report](docs/SELF-CHECK.md) for external service and device coverage.

- Open in chats by default with incremental replies, approval cards, a plus menu, onboarding and quick actions. Switch to the three-pane layout on wide screens.
- Discover models, enter IDs manually, use temporary settings, save encrypted configurations and remove providers. Follow-up messages include recent conversation context. Codex uses the local CLI.
- Preview and approve real text edits in managed workspaces. Switch workspaces and save custom templates.
- Bind to loopback by default. Opt into LAN pairing or an explicit HTTPS proxy on the same host. Validate remote confirmation on the server.
- Launch with the actual bound address. Reproduce the guide screenshots using the browser regression script.

## 0.2.0

桌面三栏、并行监控、搜索与筛选、审批前补丁预览、双语界面。

Added the three-pane desktop layout, parallel monitoring, task filters, patch previews and bilingual controls.

## 0.1.0

局域网二维码、SQLite 队列、实时更新、演示助手和可选的 Codex、Claude Code、Gemini CLI。

Introduced LAN pairing, SQLite queueing, live updates, a demo assistant and optional Codex, Claude Code and Gemini CLI adapters.
