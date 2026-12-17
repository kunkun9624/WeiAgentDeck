# WeiAgentDeck · CI 稳定性修复与 Muse 验收报告

**交付结论：** 已修复可复现的 Chromium 视口竞态，调整了 macOS 的常规调度策略。Linux CI 矩阵内的 5 个 Python 版本各 238 项通过；两版 Chromium 共 16 次完整验收、120 次独立布局回归均通过。**尚未在 GitHub 执行修改后的工作流。**

基线：`cf08822b0c7c09f8e94c42995a02a55dcf8ef428`。本报告和补丁用于本地复核，最终提交由 Muse 决定。GitHub 仅做公开读取和 clone；没有 push、PR、Issue 操作、取消、重跑、触发 CI 或修改远端设置。

## 1. 核实结果

日期为 **2026-12-17**，以下时间均为 **UTC**（北京时间加 8 小时）。

- [公开仓库](https://github.com/kunkun9624/WeiAgentDeck)及 [Issues](https://github.com/kunkun9624/WeiAgentDeck/issues)：0 星、0 fork、0 个 open issue；开始时 `GET /issues?state=all` 也为空。默认分支 `main`。GitHub API 返回该分支 `protected: false`。
- 初始 `git clone` 后，`git status --short --branch` 仅输出 `## main...origin/main`，工作区干净，95 个跟踪文件。`git rev-parse HEAD` 与 [main](https://github.com/kunkun9624/WeiAgentDeck/commit/cf08822b0c7c09f8e94c42995a02a55dcf8ef428) 一致，提交于 03:29:24，摘要为 `docs: unify brand name to WeiAgentDeck in README and changelog`。交付前复核：仍为同一提交，星数、fork、open issue 均未变化。
- `README.md` 和 `README.zh-CN.md` 均以 `# WeiAgentDeck` 开头；正文无独立旧品牌名。两份 README 和应用源码均未改。包名、命令、数据目录和既有 CLI 版本输出仍沿用原项目值，不做无关改名。
- [CI #8](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49968037211)（本基线，attempt 1）于 03:29:27 触发。03:40 首查网页、03:41:26 查 API 时均 **queued**，实际是 7 项成功、仅 macOS 等待。03:44:29 远端自然结束，结论 **failure**，历时 15m02s。03:53:00 再查仍为此结论。
- [#8 jobs](https://api.github.com/repos/kunkun9624/WeiAgentDeck/actions/runs/49968037211/jobs)：5 个 Linux、Windows、Chromium 全部成功，浏览器脚本用时 25 秒。仅 [macOS job](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49968037211/job/154019248852) 在 03:44:28 被平台取消，`runner_id=0`、无步骤。[注释](https://api.github.com/repos/kunkun9624/WeiAgentDeck/check-runs/154019248852/annotations)再次指向 arm64 容量与未获取 runner。此运行用的是未打补丁的旧工作流。

## 2. CI #6 取证：两件独立的事

[运行概要](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908) · [GitHub jobs/steps 原始数据](https://api.github.com/repos/kunkun9624/WeiAgentDeck/actions/runs/49966607908/jobs) · [当时的工作流](https://github.com/kunkun9624/WeiAgentDeck/blob/ef0b8ae647fc8bcd901c66e4a4ee6629691bf8b3/.github/workflows/ci.yml)

`ef0b8ae647fc8bcd901c66e4a4ee6629691bf8b3`，push 到 main，attempt 1，03:19:10 至 03:34:12，**failure，902 秒**。6 个成功、1 个失败、1 个被取消。下表时长按 API 起止时间相减，精度为秒；0 表示同秒完成，非跳过。各列与总耗时差异包括初始化、checkout、setup、清理及 API 时间戳粒度。

| Job（点击查看原页） | 结果 | 开始至结束 | 总秒数 | pip 安装 | 测试/检查 | 已安装包检查 |
|---|---|---|---:|---:|---:|---:|
| [test (3.10)](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014452228) | success | 03:19:12–03:19:39 | 27 | 4 | 11 | 1 |
| [test (3.11)](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014452174) | success | 03:19:12–03:19:33 | 21 | 4 | 11 | 0 |
| [test (3.12)](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014452465) | success | 03:19:13–03:19:34 | 21 | 5 | 11 | 0 |
| [test (3.13)](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014452362) | success | 03:19:12–03:19:31 | 19 | 5 | 10 | 1 |
| [test (3.14)](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014452153) | success | 03:19:13–03:19:39 | 26 | 8 | 11 | 1 |
| [Native launcher (windows-latest)](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014452256) | success | 03:19:12–03:19:40 | 28 | 9 | 6 | — |
| [Native launcher (macos-latest)](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014452259) | cancelled | 03:19:10–03:34:11 | 901 | — | — | — |
| [Chromium interaction checks](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014451709) | failure | 03:19:16–03:19:49 | 33 | 6 | 10 | — |

1. **macOS 没有启动测试。** [macOS 注释](https://api.github.com/repos/kunkun9624/WeiAgentDeck/check-runs/154014452259/annotations)指明托管 runner 多次未接单、macOS arm64 容量受限。`runner_id=0`、`runner_name` 为空、`steps=[]`。901 秒是等待分配至取消的区间，不是 Python 执行 15 分钟，也不能据此把 job 的 8 分钟改长。核对 [CI 历史](https://github.com/kunkun9624/WeiAgentDeck/actions/workflows/ci.yml)，#1 至 #8 的 macOS job 均为 cancelled、无 runner、无步骤。
2. **Chromium 独立报错。** [浏览器 job](https://github.com/kunkun9624/WeiAgentDeck/actions/runs/49966607908/job/154014451709) 的 checkout、setup-python 都成功；03:19:19–25 安装 Playwright 成功，03:19:25–36 安装 Chromium 和系统依赖成功（11 秒）；03:19:36–46 执行 `python tools/browser_check.py` 退出 **1**。这不是依赖下载失败，也不是 15 分钟超时。随后 setup-python 的 post 步骤为 skipped，checkout 清理成功。[Checks 注释](https://api.github.com/repos/kunkun9624/WeiAgentDeck/check-runs/154014451709/annotations)只提供退出码，注释定位的 `.github:28` 并非 Python 栈帧。
3. 概要还列出平台内部错误，关联号 `87f6cac4-9094-4646-9783-3f671860bb8b`。没有证据把它归到某个 Python 断言。未登录的 GitHub 页面要求登录才能看日志，run 与 job 日志下载 API 均返回 HTTP 403，CLI 未连接已认证账号。**无法确认 #6 的远端断言行。** 以下是基于失败步骤、耗时、原始提交复现和浏览器事件的高可信解释，不能替代当次原始 traceback。

### 为什么判断是布局检查竞态

- `git diff --name-only ef0b8ae..cf08822` 只有 `CHANGELOG.md` 和 `README.zh-CN.md`；从 #1 到 #8，测试脚本、CI 和运行代码未变。#2、#3、#6 的浏览器脚本均约 10 秒失败，另 5 次约 25–30 秒成功。即使解决 macOS，#6 的浏览器失败仍会独立导致红灯。
- 在 **#6 原提交** 上，使用原命令、Python 3.12.16、Playwright 1.66.0 和 Chrome Headless Shell 160.0.8195.19 跑 8 轮。第 7 轮 **10.449 秒**在 [第 435 行](https://github.com/kunkun9624/WeiAgentDeck/blob/ef0b8ae647fc8bcd901c66e4a4ee6629691bf8b3/tools/browser_check.py#L435)拖拽后宽度未增加；第 8 轮 **10.543 秒**在 [第 425 行](https://github.com/kunkun9624/WeiAgentDeck/blob/ef0b8ae647fc8bcd901c66e4a4ee6629691bf8b3/tools/browser_check.py#L425)误判左右区域重叠。其余 6 轮通过。无法从公开数据证明远端安装的 Playwright 小版本与本地相同。
- [应用布局逻辑](https://github.com/kunkun9624/WeiAgentDeck/blob/cf08822b0c7c09f8e94c42995a02a55dcf8ef428/agentdeck/static/app.js#L825-L875)在 `resize` 事件里重设两侧宽度。原验收脚本在 1440→1100→1440 变更后立即分次取坐标。事件跟踪捕获到旧左栏宽 **295** 和新中栏起点 **261** 出现在同一次判断里；另一种情况是脚本记住分隔条旧位置 **x=260**，鼠标按下时分隔条已移到 **x=295**，实际命中 `task-list`。如果起始宽度也从旧帧读取，单靠窗口回弹就能令 `after > before` 成立，形成假通过。
- 两种内核各用独立上下文跟踪 `resize`、`pointerdown`、指针捕获及实际宽度。基线 80 次中 20 次断言失败；另有 **18 次误点仍通过**。修复后 120 次都命中 `split-left`，从 295 拖至 323，零失败、零误点、零未处理页面错误。没有使用重试掩盖单次失败。

## 3. 修改范围与取舍

| 文件 | 修改及理由 |
|---|---|
| `tools/browser_check.py` | 每次调整桌面视口后，用 `divider.hover(trial=True)` 等待分隔条可交互且位置稳定，再读各栏几何数据。保留不重叠、可见性和拖后宽度增大等全部旧检查；新增 `aria-valuenow` 必须准确增加 28 的断言。GitHub Actions 下捕获异常时，只向公开 annotation 写脚本行号、函数和异常类型，并重新抛出，避免泄露页面正文或 URL。 |
| `.github/workflows/ci.yml` | 按下述策略分配平台、合并同一 ref 的过时运行、启用 pip 缓存、固定浏览器工具版本、为浏览器验收单步限时并即时刷新日志。 |
| `SHA256SUMS` | 原版 94 条有 3 条不匹配，恰为此前改过的 CHANGELOG 与两份 README。只更新它们的摘要，不改其内容；另更新两个修复文件并收录 REPORT.md。按项目约定不包含清单自身。 |
| `REPORT.md` | 本次审查证据、验证记录、风险与应用说明；同样包含在补丁中。 |

### 工作流设计

- **原来已有** 5 个 Python 测试、2 个原生启动器和 1 个 Chromium job，彼此无 `needs`，两个 matrix 也已 `fail-fast: false`。原有 test / launch / browser 的 10 / 8 / 15 分钟上限全部保留。测试在几十秒内完成，无需再切分或砍掉 Python 版本；浏览器的依赖安装、浏览器安装、运行验收存在先后依赖，不强行并行。新加的 5 分钟限时只作用于浏览器脚本，不占安装时间。
- **常规分支 push / PR** 在 `windows-latest` 与 `macos-26-intel` 上各跑同样的 4 个测试文件。**tag push / 手动触发** 另外加跑 `macos-latest`（当前 arm64），两种架构都必须通过。共 8 / 9 个 job。所有事件保留 Linux、Windows、macOS 与 Chromium；没有 `continue-on-error` 或吞错。取舍是日常 macOS CPU 从 ARM64 改为 x64，ARM 专属回归可能推迟到 tag 或手动检查。因原 ARM 队列连续 8 次未分配，选择另一个[官方标准 runner 池](https://docs.github.com/en/actions/reference/runners/github-hosted-runners)，而非宣称标签已弃用；`macos-26` 和 `macos-latest` 都是 ARM，换同池标签无助于此次问题。Intel 容量未获保证，ARM 在发布时仍可能排队。
- **并发策略**按工作流、事件类型和 ref 分组，后续同分支更新或同 PR 修订可取消过时运行；tag 和手动检查改用独立 run ID，互不覆盖。仅改变未来合入后的行为，本次没有执行任何远程取消。[Actions concurrency](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#concurrency)
- **依赖缓存**用 [setup-python 内建 pip 缓存](https://github.com/actions/setup-python#caching-packages-dependencies)：测试和启动器用 `pyproject.toml` 作键，浏览器用声明 pin 的 workflow 作键。浏览器固定 `playwright==1.66.0`，不把浏览器安装目录缓存或纳入交付。保留只读权限、`persist-credentials: false` 和仓库已有的 v7 actions。缓存不能解决 runner 未分配。[Playwright 稳定性判定](https://playwright.dev/python/docs/actionability#stable) · [hover 的 trial 参数](https://playwright.dev/python/docs/api/class-locator#locator-hover)

## 4. 本地验证记录

**环境。** Debian 13 x86_64、SQLite、pytest 9.2.0、cryptography 51.0.1、build 1.6.1；使用完全隔离的工作副本、虚拟环境、临时 HOME 与回环模型服务。没有使用真实供应商凭据、用户数据库或公网服务跑业务测试。`pyproject.toml` 采用 setuptools ≥77.0.3、Python ≥3.10，核心运行零外部依赖，`test` 和 `vault` 为可选依赖。`agentdeck/` 是 Python 服务和静态 UI，`scripts/` 是三平台启动器，`tests/` 用 pytest，`tools/browser_check.py` 是独立 Playwright 验收；`MANIFEST.in` 控制 sdist。没有 package.json、Makefile、独立前端构建、mypy、Pyright 或其他配置的类型检查命令。下列编译检查不是类型检查；ShellCheck、actionlint、JS 语法按 `docs/SELF-CHECK.md` 和 `docs/evidence/static.txt` 重跑。

除另注外，每一检查前后**退出码均为 0**；时间单位为秒，独立进程墙钟时间，含启动，三位小数。执行独立副本时可并行，耗时不可简单累加；后测可复用本机下载缓存，不代表 GitHub 缓存命中或基准提速。`前` 指干净 cf08822，`后` 指本地修复，另有 #6 单独复现。

### CI Linux 全矩阵（各列为前 / 后）

1. `python -m pip install ".[test,vault]"`
2. `python -m pytest -q`
3. 在源码目录外运行 `agentdeck --version`
4. 同样在源码目录外运行 `python -c "from importlib.resources import files; assert files('agentdeck').joinpath('static', 'index.html').is_file()"`

| Python | 安装 | 全量 pytest | 每轮通过 / 失败 / 跳过 | CLI | 包内 UI |
|---|---:|---:|---|---:|---:|
| 3.10.22 | 7.160 / 2.189 | 17.991 / 17.978 | 238 / 0 / 0 | 0.114 / 0.116 | 0.032 / 0.064 |
| 3.11.18 | 1.726 / 2.380 | 15.855 / 17.836 | 238 / 0 / 0 | 0.115 / 0.115 | 0.064 / 0.066 |
| 3.12.16 | 7.365 / 2.082 | 17.732 / 17.678 | 238 / 0 / 0 | 0.114 / 0.115 | 0.064 / 0.066 |
| 3.13.5 | 7.318 / 2.034 | 17.480 / 17.664 | 238 / 0 / 0 | 0.114 / 0.115 | 0.065 / 0.064 |
| 3.14.11 | 1.873 / 2.287 | 15.315 / 17.894 | 238 / 0 / 0 | 0.114 / 0.167 | 0.064 / 0.068 |

每组矩阵 1,190 次通过，实际为 238 个不同用例。两阶段每个版本的 CLI 和 UI 检查均为 1/1。下表中的用例重跑不再计入 1,190。

### 开发、启动器、构建与静态检查

| 命令或检查 | 前 / 后秒数 | 每轮结果 |
|---|---:|---|
| `python -m pip install -e ".[test,vault]"`（3.12） | 4.292 / 4.381 | 1/1，开发安装 |
| `python -m pytest -q`（上述空环境） | 16.805 / 17.008 | 238 通过，失败/跳过 0 |
| 启动子集，3.13 + test/vault | 1.976 / 2.387 | 62 通过，失败/跳过 0 |
| 启动子集，3.13 仅 pytest | 2.141 / 1.986 | 62 通过，失败/跳过 0 |
| `python -m build`（3.12） | 2.683 / 3.499 | 2/2：sdist、wheel |
| `python -m pip install --no-index --no-deps dist/*.whl`（包路径按实际工作副本调整） | 1.128 / 1.024 | 1/1，离线安装 |
| `python wheel_smoke.py before` / `after`（外部验证脚本） | 0.873 / 0.873 | 4/4，内容及实际启动见下 |
| `shellcheck scripts/start-linux.sh scripts/start-macos.command` | 0.071 / 0.033 | 2/2，ShellCheck 0.12.0 |
| `actionlint .github/workflows/ci.yml` | 0.016 / 0.018 | 1/1，actionlint 1.7.12 |
| `python -m compileall -q agentdeck tests tools` | 0.116 / 0.064 | 31/31 Python 文件 |
| `node --check agentdeck/static/app.js` | 0.115 / 0.115 | 1/1，Node 24.24.0 |
| `node --check agentdeck/static/chat.js` | 0.114 / 0.116 | 1/1，Node 24.24.0 |
| `node --check agentdeck/static/connections.js` | 0.064 / 0.115 | 1/1，Node 24.24.0 |
| `node --check agentdeck/static/icons.js` | 0.066 / 0.115 | 1/1，Node 24.24.0 |
| `node --check agentdeck/static/mobile.js` | 0.064 / 0.115 | 1/1，Node 24.24.0 |
| `node --check agentdeck/static/panels.js` | 0.064 / 0.118 | 1/1，Node 24.24.0 |
| `node --check agentdeck/static/review.js` | 0.116 / 0.115 | 1/1，Node 24.24.0 |
| `node --check agentdeck/static/sidebar.js` | 0.114 / 0.065 | 1/1，Node 24.24.0 |
| `node --check agentdeck/static/sw.js` | 0.067 / 0.116 | 1/1，Node 24.24.0 |

- 启动子集实际命令：`python -m pytest -q tests/test_launcher.py tests/test_config.py tests/test_qr.py tests/test_remote_v1.py`。这里的启动器结果是 **Linux 上的 POSIX 测试**（实际执行两个 shell 脚本），不能替代 macOS 或 Windows 原生验证。
- 构建产物为 `agentdeck-1.0.0rc1.tar.gz` 和 `agentdeck-1.0.0rc1-py3-none-any.whl`。补充检查在空环境、源码目录外启动 `agentdeck --no-open --db :memory: --port 0 --no-qr`，验证鉴权状态、首页、22 个静态资源与源码逐字节一致，同时核对包内容、双语指南、测试、workflow、浏览器脚本和启动器。构建产物不打入源码 ZIP。
- 附加工作流校验：`python check-ci.py`（工作区外部验证脚本，PyYAML + GitHub `@actions/expressions` 0.3.62，0，0.525s）对两个分支、两个 PR、tag、手动事件各取两个 run ID，12/12 通过；同时确认平台、触发器、超时、缓存路径、权限和凭据策略。这是本地表达式求值，不是托管运行。

**安装明细。** 使用 `uv venv --seed --python <版本> <独立目录>`，再按上文命令安装项目；预装 `python -m pip install "pytest>=8" "cryptography>=42"`，3.12 另含 `build playwright PyYAML`。五版预装耗时按 3.10 至 3.14 顺序为 9.353 / 5.384 / 11.706 / 4.332 / 4.529 秒，均退出 0。纯启动器环境 `python -m pip install "pytest>=8"` 为 1.621 秒、退出 0。`python -m pip install shellcheck-py actionlint-py` 为 19.324 秒、退出 0。外部诊断用 `@actions/expressions` 和 `@sparticuz/chromium` 只装在临时目录，不引入项目依赖。

### Chromium 完整流程

独立安装 `python -m pip install playwright`（0，2.122s），修复后固定 `python -m pip install "playwright==1.66.0"`（0，0.525s）。本环境 `python -m playwright install --only-shell chromium` 的 CDN 返回 403（1，11.463s），与远端 #6 已安装成功是两件事。按项目支持的 `--browser` 路径先用 Chromium 158.0.8127.0；再从 [Chrome for Testing 官方版本元数据](https://googlechromelabs.github.io/chrome-for-testing/160.0.8195.19.json) 下载匹配 Playwright revision 1259 的 Linux Chrome Headless Shell 160.0.8195.19，解压到独立缓存，实际运行无 `--browser` 的 CI 入口。未修改系统依赖，不在本机执行需要改系统软件包的 `--with-deps`，GitHub 中保留该步骤。

每整轮成功输出 16 组 PASS；上述布局失败均在完成 4 组后中止，未将余下组算为通过。以下按轮次列出 **退出码 / 秒数**；没有只挑最后一次成功结果。

| 代码、内核、命令 | 成功 / 总轮数 | 各轮 退出码/秒 |
|---|---:|---|
| #6 原提交 · 160 · `python tools/browser_check.py` | 6/8 | 0/31.217，0/31.236，0/30.452，0/31.476，0/28.402，0/27.611，1/10.449，1/10.543 |
| cf08822 · 158 · `python tools/browser_check.py --browser ../browsers/chromium` | 3/7 | 0/29.176，1/10.154，0/29.316，1/10.102，1/9.751，1/10.060，0/27.806 |
| cf08822 · 160 · `python tools/browser_check.py --browser ../browsers/chrome-headless-shell-linux64/chrome-headless-shell` | 4/4 | 0/30.033，0/30.242，0/32.816，0/32.194 |
| 修复布局 · 158 · `python tools/browser_check.py --browser ../browsers/chromium` | 8/8 | 0/29.374，0/29.073，0/29.399，0/28.494，0/30.525，0/29.920，0/32.172，0/32.388 |
| 最终修复 · 160 · `python -u tools/browser_check.py` | 8/8 | 0/32.584，0/32.810，0/32.695，0/32.483，0/31.888，0/32.160，0/29.998，0/30.008 |

工作区诊断脚本（`python probe_layout.py <副本> <轮数>` 与 `python probe_cft.py <副本> <轮数>`）对真实 `check_layout` 记录窗口 resize、每次读取的元素几何与指针落点，每轮新建页面上下文，不改应用响应。被断言提前中止、尚未发生点击的轮次不计误点；误点数可与失败数重叠。此脚本仅用于诊断，非产品依赖。

| 内核 | 版本 | 通过 / 失败 | 误点 / 其中假通过 | 退出码 / 秒 |
|---|---|---:|---:|---:|
| 158 | 基线 | 26 / 14 | 18 / 13 | 1 / 27.881 |
| 158 | 修复 | 60 / 0 | 0 / 0 | 0 / 51.489 |
| 160 | 基线 | 34 / 6 | 8 / 5 | 1 / 38.671 |
| 160 | 修复 | 60 / 0 | 0 / 0 | 0 / 66.994 |

负向自检：`GITHUB_ACTIONS=true python -u tools/browser_check.py --browser ../browsers/absent-for-intentional-test` 指向刻意不存在的浏览器。按预期退出 1（0.617s），生成 1 条仅含文件位置、`run: Error` 的公开错误注释，并保留原异常；不是未修复的回归。

## 5. 交付核对、剩余风险与 Muse 应用

- ZIP 直接以仓库文件为根，共 **96 个文件**：根目录 12、`.github/` 1、`agentdeck/` 37、`docs/` 27、`scripts/` 3、`tests/` 15、`tools/` 1。包含隐藏工作流及启动脚本执行位，不含 `.git`、venv、node_modules、缓存、本次临时日志、构建目录或真实凭据。原有的脱敏测试占位符、二维码测试向量和历史测试记录保留，它们不是接入凭据。
- 原始 `sha256sum -c SHA256SUMS` 返回 1，91/94 匹配（0.019s）；修复后退出 0，95/95 通过，清单不自校验。已执行 `git apply --check`、`git apply --index`、`git diff --cached --check`、ZIP CRC 与 96 个文件的字节和执行位一致性检查，均通过。ZIP 与补丁为等价交付，外层 SHA-256 在对话中提供，避免自引用。
- 远端未验证项：未来 GitHub Intel 分配、缓存命中、Actions 实际调度和原生 Windows/macOS 执行。合入前若启用了必需检查，应核对常规 macOS job 名从 `Native launcher (macos-latest)` 改为 `Native launcher (macos-26-intel)` 的影响。未更改任何保护规则。升级 Playwright 时应成对复测浏览器版本。
- 如需把 #6 归到精确断言行，请由有日志权限的维护者查看该次 Chromium 第 6 步的 traceback，对照上文 425 / 435 行。不要提供密码、token 或浏览器会话。

### 应用方式，二选一

**A. 已有本地克隆：** 把 patch 放在仓库根目录的上一级，先确认工作区干净，再用单独 worktree 验收。命令不提交、不推送。

```sh
git status --short --branch
git worktree add --detach ../WeiAgentDeck-review cf08822b0c7c09f8e94c42995a02a55dcf8ef428
cd ../WeiAgentDeck-review
git apply --check ../WeiAgentDeck-fix-cf08822.patch
git apply --index ../WeiAgentDeck-fix-cf08822.patch
git diff --cached --check
git diff --cached --stat
sha256sum -c SHA256SUMS
```

**B. 只用 ZIP：** 解压到全新空目录，不再重复应用补丁。Linux 执行 `sha256sum -c SHA256SUMS`，macOS 使用 `shasum -a 256 -c SHA256SUMS`。若从 Windows 克隆后核验，注意 Git 自动换行转换会影响逐字节摘要，优先用原始 ZIP 或关闭自动转换的独立副本。

### 正式验收建议

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install ".[test,vault]" build "playwright==1.66.0"
python -m pytest -q
python -m playwright install --only-shell chromium
python -u tools/browser_check.py
python -m build
shellcheck scripts/start-linux.sh scripts/start-macos.command
actionlint .github/workflows/ci.yml
for f in agentdeck/static/*.js; do node --check "$f" || exit 1; done
```

建议再重复浏览器验收，核实每轮 16 组均通过。评审时先看两处实质修改，再看清单和报告。由 Muse 验收决定是否提交；后续在获授权的托管运行中核实常规 8 个 job，以及 tag/手动模式的第 9 个 ARM64 job。报告不意味着已获准提交或触发远端操作。

**建议 commit message：** `fix(ci): stabilize Chromium splitter checks and route routine macOS jobs to Intel`
