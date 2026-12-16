# AgentDeck 1.0.0rc1 自检报告

2026 年 12 月 16 日 · [快速开始](../README.zh-CN.md) · [English](../README.md) · [逐条测试记录](evidence/test-cases.txt) · [浏览器记录](evidence/browser.txt)

**本地验收通过，保留候选版本标记。** 新用户可以直接在安装了 Python 3.10+ 和 SQLite 的电脑上运行演示。Linux 上五个 Python 版本各通过 238 项测试。同一套测试重复执行，按 238 个用例统计。云端账号、物理设备和公网连通性没有计入通过项。

English summary — 238 tests passed on each of five Linux Python runtimes. Chromium exercised the bilingual first run, approval and rejection, real file changes in temporary storage, and desktop sync. Hosted providers and Ollama used local fixtures. Native Windows and macOS, mobile hardware, provider accounts, OS key stores, notification delivery and external tunnels remain unverified.

## 交接文件与升级

外包 `agentdeck-handoff-bundle.zip` 共 2,135,922 字节。SHA-256 为 `61816919e3d759d7dcc61bc6c5bcfbefd0350dcad24bcc772099c1b43e0211c1`。四个 ZIP 均通过 CRC 检查，逐项与解压结果对比。可查[全部路径、大小与 SHA-256](evidence/handoff.json)。

| 文件 | 解压结果 | 复核 |
| --- | --- | --- |
| 外包 | 3 个工程 ZIP 与 1 份 2,142 字节的咨询摘要 | 未附逐字聊天记录。摘要提及的 0.9 无工程包 |
| 0.1.0 | 40 个文件 | [83 项通过](evidence/original-v0.1.0.txt) |
| 0.2.0 | 52 个文件 | [100 项通过](evidence/original-v0.2.0.txt) |
| 1.0.0 开发构建 | 63 个文件与 9 个目录条目 | [127 项通过](evidence/original-v1.0.0-dev.txt)，本次从这份源码继续开发 |

三份旧工程分别生成测试数据库。新版本连续打开两次，保留日志、补丁、用量、已批准决定和排队状态，中断任务转为取消。SQLite 完整性和外键检查均通过。[迁移记录](evidence/upgrade.txt) · [升级与回退](V1-STATUS.md)

## 从第一次启动到审批

| 检查 | 观察结果 | 证据 |
| --- | --- | --- |
| 中英文 README | 两次独立的新用户目录，源代码环境均为零第三方包。启动命令生成的链接与自动打开请求一致。测试程序接手链接并在 Chromium 走完引导、示例和退出 | [启动记录](evidence/readme.txt) |
| 消息与输入 | 消息列表打开对话，演示输出分段出现。独立对话和草稿互不串用。4000 字符长输入在 6 种尺寸下仍能看到发送按钮 | [消息页](chats.png) · [补充检查](evidence/extra.txt) |
| 审批与 Diff | 点文件看预览，取消确认后仍待审批。批准后显示变更，拒绝后不应用。列表更新晚于审批卡片也可操作 | [审批卡](approval.png) · [浏览器记录](evidence/browser.txt) |
| 真实文件 | 在一次性工作区批准新建、拒绝覆盖、再批准修改，读取磁盘内容逐字节核对。文件已变动、越界路径和链接替换另有测试 | [文件测试](../tests/test_workspace.py) · [运行记录](evidence/test-cases.txt) |
| 底栏、加号与快捷键 | 在消息、助手、我之间切换。打开加号菜单。验证搜索、Ctrl+K、键盘发送、模板新增编辑插入删除、工作区切换、语言与 FAQ | [浏览器脚本](../tools/browser_check.py) · [结果](evidence/browser.txt) |
| 桌面三栏 | 1100 和 1440 像素宽度，拖动分隔条。电脑发起任务，手机视口审批，电脑更新日志与带行号的 Diff。并发、队列、取消、重试及删除通过 | [三栏](desktop.png) · [结果](evidence/browser.txt) |
| 提醒与统计 | 浏览器拒绝时开关保持关闭。模拟授权时生成不含任务原文的审批提醒，可关闭。统计页、模型用量和估算逻辑通过。真实桌面通知送达和账单金额待核 | [浏览器记录](evidence/browser.txt) · [统计测试](../tests/test_models_v1.py) |

三张 PNG 均从运行中的界面直接截取。手机视口为 393 × 852 CSS 像素，像素比 2，桌面为 1440 × 900。截图展示不同测试时刻。演示助手在内存中模拟补丁，文件助手在专属目录写文件。模型聊天只返回文本。CLI 的一次审批授权整个命令进程，务必先确认工作目录。

## 模型、钥匙与远程连接

| 检查 | 实测范围 | 证据 |
| --- | --- | --- |
| 13 个入口 | OpenAI、Claude、Gemini、Grok、DeepSeek、通义、Kimi、GLM、豆包、MiniMax，加自定义兼容端点和 Ollama，共 12 种 HTTP 配置。各用本机模拟服务跑过列表和流。Codex 单独走 CLI | [协议与地址](PROVIDERS.md) · [逐条结果](evidence/test-cases.txt) |
| 错密钥 | 拉取列表和发消息各模拟一次 HTTP 401。均提示核对密钥和服务商，没有回显错误密钥。更正后成功选模型并发消息 | [交互结果](evidence/browser.txt) |
| 流式与追问 | 测试服务暂停第二段输出，确认第一段在任务运行时已显示。释放后核对完整回复，再检查下一轮请求带有上一轮问答。另测无密钥 Ollama 兼容接口 | [浏览器脚本](../tools/browser_check.py) · [接口测试](../tests/test_provider_http.py) |
| 持久保存 | 实际使用主密码、scrypt 和 AES-256-GCM。新服务和全新浏览器会话复用已存密钥，输入框留空。删除后重启仍为空。测试也覆盖错密码、文件被改、临时密钥不落盘、系统钥匙环不可用 | [浏览器重启测试](evidence/vault.txt) · [接口记录](evidence/test-cases.txt) |
| 本机 CLI | 使用已安装的 Codex 执行版本查询。拒绝时任务状态为 failed 且没有命令输出，批准后取得版本。其他命令用测试程序覆盖 | [命令记录](evidence/extra.txt) · [适配器测试](../tests/test_adapters.py) |
| 局域网扫码 | 入口、地址生成与回退经过测试。当前环境找不到能绑定的私网网卡，自动退回本机。实体手机同网访问未测 | [本机检查](evidence/lan.txt) · [地址与二维码测试](../tests/test_remote_v1.py) |
| HTTPS 与隧道 | 本机 TLS 反向代理通过配对，ZXing-C++ 解码页面二维码，逐字匹配原始链接。收到 9 次 SSE 更新。验证二次确认的决定绑定、过期和重复提交 | [代理记录](evidence/tls.txt) · [确认测试](../tests/test_confirmation.py) |

真实云端账号、可用模型、配额和费用，实际 Ollama 推理，CLI 登录后的项目执行，Windows DPAPI、macOS 钥匙串和 Linux Secret Service 均需目标环境验证。Tailscale Serve、Cloudflare 命名隧道或 frp 要由使用者先配好访问控制和 HTTPS。本次未连接外网隧道。配对码等同控制权限，请勿公开。

## 构建与重跑

| Linux 上的 Python | 通过 | 耗时 | 原始输出 |
| --- | ---: | ---: | --- |
| 3.10.22 | 238 | 16.59 秒 | [3.10](evidence/result-3.10.txt) |
| 3.11.18 | 238 | 17.60 秒 | [3.11](evidence/result-3.11.txt) |
| 3.12.16 | 238 | 18.54 秒 | [3.12](evidence/result-3.12.txt) |
| 3.13.5 | 238 | 18.76 秒 | [3.13](evidence/result-3.13.txt) |
| 3.14.11 | 238 | 22.11 秒 | [3.14](evidence/result-3.14.txt) |

- 两个 POSIX 启动脚本在 Linux 上分别走通 HTTP、TLS、动态端口和浏览器启动钩子。修复了 Python 3.10 在分派请求时收到终止信号可能重复释放连接名额的问题。含空格路径下共 16 次启停通过。[启动记录](evidence/scripts.txt) · [连续启停](evidence/stop-stress.txt)
- macOS 脚本仅在 Linux 上执行过。Windows 批处理已提供，两个系统的原生启动、桌面权限提示与默认浏览器交接待实机核验。ShellCheck、actionlint 和 9 个 JavaScript 文件语法检查通过。GitHub 托管 CI 未触发。[静态检查](evidence/static.txt) · [CI 配置](../.github/workflows/ci.yml)
- 成功构建源码包和 wheel。离线安装到空环境，在源码目录外启动并验证版本、认证状态、主页和 22 个静态文件的返回字节。[打包记录](evidence/package.txt) · [MIT 许可证](../LICENSE)

### 自行复跑

先按[贡献指南](../CONTRIBUTING.md)创建并激活虚拟环境。运行下列命令需要下载测试依赖。演示本身无需这些依赖。

```sh
python -m pip install -e ".[test,vault]" playwright
python -m pytest -q
python -m playwright install --only-shell chromium
python tools/browser_check.py --output .venv/captures
```

如需复核交付 ZIP，在刚解压的项目根目录运行 Linux 的 `sha256sum -c SHA256SUMS` 或 macOS 的 `shasum -a 256 -c SHA256SUMS`。清单覆盖自身以外的交付文件。测试代码和主要浏览器脚本随包提供，旧版迁移、代理解码、构建安装等补充检查保留本次运行记录。
