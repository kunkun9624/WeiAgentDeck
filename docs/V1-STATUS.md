# 1.0.0rc1 · 验证范围与升级

[自检报告 / Test report](SELF-CHECK.md) · [中文说明](../README.zh-CN.md) · [English guide](../README.md)

## 使用前核对

本版本延续 1.0.0 开发构建。[CI 工作流](../.github/workflows/ci.yml) 列出预定运行的环境。实际执行过的检查及证据见自检报告。

| 本机可复现 | 仍需在目标环境核实 |
| --- | --- |
| Chromium 中的列表、消息、审批、Diff 和三栏布局 | 实体手机的软键盘、扫码、浏览器通知与系统权限 |
| 模拟模型端点的列表、密钥错误、流式回复和追问 | 自己的 API Key、模型权限、地区、速率限制与实际账单 |
| 临时目录中的文件创建、拒绝和更新 | 真实工作区的权限、备份、并发编辑和磁盘空间 |
| 测试用可执行程序的审批与停止 | 本机 CLI 版本、登录状态、项目权限及输出格式 |
| 入口地址、来源和二次确认检查 | 实际网络、防火墙、域名、证书、隧道和访问策略 |

升级旧版本前，先处理队列并停止服务。备份 `~/.agentdeck`，也备份单独指定的数据库。新版本首次打开旧库时添加对话和工作区字段。旧任务进入默认工作区。曾用可编辑安装的用户需要在新目录重装。重新配对后先测试演示，再启用真实命令。回退时使用升级前的备份。

## Scope and upgrades

This candidate continues the 1.0.0 development build. The [CI workflow](../.github/workflows/ci.yml) describes the intended matrix. The test report records executed checks and evidence.

| Reproducible locally | Check on the target setup |
| --- | --- |
| Chromium chat list, messages, approvals, diffs and desktop layout | Physical phone keyboard, QR scanning, browser notifications and permissions |
| Fixture model listing, bad key, streaming and follow-up context | Real API access, region, quotas and provider billing |
| File creation, rejection and update in a disposable folder | File permissions, backups, concurrent edits and free space |
| Approval and cancellation using fixture programs | Installed CLI version, authentication, project access and output format |
| Origin validation and remote confirmation rules | Actual network, firewall, DNS, certificates, tunnel and access policy |

Before upgrading, resolve queued work and stop the old service. Back up `~/.agentdeck` and any custom database. Opening an older database adds conversation and workspace fields. Earlier tasks appear under the default workspace. Repeat any editable installation from the new directory. Pair again and run a demo before enabling real commands. To roll back, restore the original backup.
