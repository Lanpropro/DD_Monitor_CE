# 开发与贡献

[第一次运行源码](#第一次运行源码) · [选择贡献仓库](#选择贡献仓库) · [日常开发](#日常开发) · [提交前最小检查](#提交前最小检查) · [提交问题与建议](#提交问题与建议)

## 提交问题与建议

在 [新建 Issue](https://github.com/Lanpropro/DD_Monitor_CE/issues/new/choose) 中选择表单：

- **问题反馈**：简述问题，按需附上诊断包、截图或视频；诊断包已有的版本、系统、插件、设置与问题细节无需重复填写。没有诊断包时可在描述中补充版本与相关环境，暂时无法复现也可以反馈。自动添加 `bug`、`待确认`。
- **功能与优化建议**：说明使用场景、当前不便和预期改进，自动添加 `enhancement`、`待确认`。
- **使用帮助咨询**：描述使用疑问及已尝试的方法，自动添加 `question`、`待确认`。

问题反馈中的“复现情况”由用户选择“稳定复现”“偶发”或“尚不确定”；提交后自动添加对应的 `复现：稳定`、`复现：偶发` 或 `复现：不确定` 标签。编辑 Issue 正文中的“复现情况”并更改选项后也会同步，只替换这三个复现标签，不修改维护进度或其他标签。这是用户自述，不表示维护者已复现；旧 Issue 没有该字段时不猜测分类。

表单位于 `.github/ISSUE_TEMPLATE/`，合入默认分支 `main` 后在 GitHub 生效。仍可提交空白 Issue；空白提交不自动添加模板标签。
类型标签用于分类，不表示维护者已经确认根因。维护者按实际进度将状态标签替换为 `待复现`、`处理中`、`待验收`、`已完成` 或 `暂缓`，同一问题通常保留一个当前状态。关闭 Issue 不自动等于修复；`已完成` 也不等于已经发布，发布状态以版本说明为准。

## 第一次运行源码

只想使用软件时，请直接[下载正式版](README.md#下载)。以下步骤适用于新的 Windows 64 位开发目录。先安装 Git、带 `py` 启动器的 Python 3.12 x64 和 7-Zip。已有工作区请先检查 `git status --short --branch`，不要覆盖未提交内容。

在 PowerShell 中克隆仓库。能直接推送功能分支的贡献者使用下列地址。通过 Fork 贡献时，将克隆地址换成自己的仓库，再用 `git remote add upstream https://github.com/Lanpropro/DD_Monitor_CE.git` 添加上游，后文的基线改用 `upstream/develop`。

```powershell
git clone --branch develop https://github.com/Lanpropro/DD_Monitor_CE.git
Set-Location DD_Monitor_CE
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

播放还需要 `libmpv-2.dll`。在新目录中按[运行库清单](ddm/assets/licenses/libmpv-SOURCE.json)下载并校验。下面使用 7-Zip 默认安装位置，已有 DLL 时不会覆盖。

```powershell
$source = Get-Content -Raw ddm/assets/licenses/libmpv-SOURCE.json | ConvertFrom-Json
$archive = Join-Path $env:TEMP $source.asset
if (-not (Test-Path -LiteralPath .\libmpv-2.dll)) {
    Invoke-WebRequest -Uri $source.url -OutFile $archive -ErrorAction Stop
    if ((Get-FileHash -LiteralPath $archive).Hash -ne $source.sha256) { throw 'libmpv archive checksum mismatch' }
    & "$env:ProgramFiles\7-Zip\7z.exe" e $archive libmpv-2.dll -aos
    if ($LASTEXITCODE -ne 0) { throw 'libmpv extraction failed' }
}
if ((Get-FileHash -LiteralPath .\libmpv-2.dll -ErrorAction Stop).Hash -ne $source.dll_sha256) { throw 'libmpv DLL checksum mismatch' }
.\run.cmd
```

看到主窗口和画面墙即完成首次启动。启动失败时用 `.\run-console.cmd` 查看错误。录制、回放和部分原生测试还需要 FFmpeg，请把其 `bin` 目录加入 PATH，用 `ffmpeg -version` 确认可用。下文的 `python` 指项目虚拟环境中的解释器，可在当前 PowerShell 执行 `.\.venv\Scripts\Activate.ps1`，或直接使用 `.\.venv\Scripts\python.exe`。

## 选择贡献仓库

准备提交界面改动时，先读[界面设计](docs/features/interface-design.md)和[本体与插件界面贡献指南](docs/development/ui-contribution.md)。按 [Qt 图鉴](docs/development/ui-gallery.md)选择控件与动效，说明头像、图标、预览和窄窗处理，并按指南提供 PR 验收材料。

- 本仓库维护播放、界面、设置、插件宿主和 `plugins_user/_template_platform` 开发模板。平台专属功能和比赛二路在[独立插件仓库](https://github.com/Lanpropro/DD_Monitor_Plugins)的 `plugins/<插件ID>/` 下开发。
- 修改插件后在插件仓库运行 `python tools/build_plugins.py` 和 `python tests/check_packages.py --host ../DD_Monitor_CE`。两仓不相邻时替换宿主路径。安装副本、插件 ZIP 和本体发布包分别管理。
- 跨仓更改应在各自的 PR 中注明接口依赖、兼容版本和合入顺序。宿主接口变化还要在本体检查插件契约，并从日常开发版根目录 `run.cmd` 联调。

## 分支和目录

日常开发以 `develop` 为基线，`main` 保存经整体验证后接收的主线代码。
版本标签（如 `v1.1.3`）和 GitHub Releases 标识正式发布版本；分支上的进度不表示已经发布了同版本的 EXE。

| 分支 | 用途 |
| --- | --- |
| `main` | 从 `develop` 接收准备发布的改动 |
| `develop` | 汇总功能、修复和日常维护，进行整体验证 |
| `function/<名称>` | 从 `develop` 创建的一项功能或修复 |
| `release/<版本>` | 保留发布标签对应的源码基线，不承载日常开发 |
| `archive/<名称>` | 保留旧方案或整理前的历史，不作为新任务基线 |

维护者的人工验收入口是日常开发版主工作区的根目录 `run.cmd`。功能分支和独立 worktree 用于实现、审查和内部专项检查。确需隔离测试的功能，完成后仍要集成回根目录再交付。

源码开发版（`run.cmd`、`run-console.cmd` 或直接运行 `main.py`）允许多开；打包后的软件保留单实例及重复启动唤回窗口的行为。

发布从根目录当前已提交的完整开发源码构建，默认包含当时已完成的全部功能。确需延期时，由维护者明确确认，并在发布审核单列出延期原因、涉及提交、候选差异与后续去向。冻结前逐项复核，避免遗漏已验收改动。配置、账号、缓存、日志、录制和本机插件安装副本不进入发布包；插件仍按独立仓库发布。开发入口与打包使用同一固定版本的 Qt 依赖，当前为 PySide6 6.11.2。

分支是同一仓库中的代码历史，不是文件夹。先检查当前目录与分支：

```powershell
git status --short --branch
git branch --show-current
git worktree list
```

- 维护者的小型文档或注释修改可以直接在 `develop` 完成、验证、提交，不强制创建 PR 或 Draft PR。
- 一项独立功能或修复使用 `function/<名称>`，如 `function/emoticon-tabs`。
- 功能、修复和外部贡献通过 PR 提交到 `develop`。未完成时可使用 Draft；准备好审查后使用普通 PR。
- 功能回归通过并满足集成条件后，先集成到日常开发版，从日常主工作区根目录 `run.cmd` 复测，再请维护者人工验收并更新未发布记录。
- 同一功能的相关修复、样式调整和验收反馈优先追加到尚未合入的原 PR；不要为每次微调新建 PR，独立需求再拆分。
- 开发候选以 commit 和原 PR 的验收记录区分，不为每次改动递增版本号；版本号在准备正式发布或明确划分发布批次时统一确定，同版本验收包用 commit SHA 标识。
- 准备发布时，验证完整的 `develop`，再通过 PR 合入 `main`；已有面向 `main` 的 PR 先检查依赖与差异，再决定是否调整目标。
- 拟纳入本体版本的修改及时写入 `docs/releases/UNRELEASED.md`。发布前依[发布约定](docs/releases/README.md#发布约定)对照上一正式构建与候选提交的实际差异，将本次实际发布的全部新增、修改、修复和优化写入 `RELEASE-v<版本>.md` 草稿。维护者人工验收改动并审阅、修改或确认正文后，才可创建版本标签和 GitHub Release。
- 发布收尾同时核对远端开发基线、实际日常工作区与正式附件，并按工作区规范登记暂存和归档去向。具体验收见[版本与交付物对齐](docs/releases/README.md#版本与交付物对齐)。
- PR 模板区分日常贡献与发布；创建时核对 GitHub 的 base，日常贡献选择 `develop`，发布选择 `main`。
- 特殊项目使用独立 worktree 和分支时，不覆盖日常配置；完成后集成回根目录并清理临时入口。
- 合并后的功能分支可在确认不再被 worktree 使用后删除；备份和未合并成果先保留。

## 日常开发

1. 先检查未提交内容。工作区未归类清楚时，不切换分支或拉取合并。
2. 同步 `develop`，在干净的工作区开始小修改，或从它创建 `function/<名称>`。
3. 修改一项内容，补充相关测试，并执行与改动对应的验证。所有本体与插件的搜索框遵守[搜索框统一约定](docs/development/ui-components.md#搜索框统一约定)，支持中文、全拼及首字母，复用共用匹配接口。
4. 检查差异，按文件或交互式暂存，创建一个能独立说明的提交。
5. 结束开发前再次检查状态，说明剩余文件属于源码、未完成内容还是本机资料。

```powershell
git switch develop
git pull --ff-only origin develop
git switch -c function/emoticon-tabs

git add -p
# 新增文件需要明确指定路径添加。
git diff --cached
git diff --cached --check
git commit -m "fix(sidebar): correct selection marker position"
```

提交前缀可使用 `feat:`、`fix:`、`perf:`、`test:`、`docs:`、`chore:`。
未完成工作可在功能分支保存为 `wip:`；提交是保存进度，发布需要单独验收。

## 尝试与提交整理

- 开发中可以多次提交保存进度；合入 `develop` 时通常用 Squash and merge，将最终成果汇总成一个清晰的提交。
- 完全放弃的尝试可以关闭 PR、删除对应功能分支，无需合入开发主线。删除前确认没有需要保留的未提交内容或 worktree。
- 未推送的个人功能分支可以整理提交；已推送但未合并的个人功能分支，先确认无人基于它开发并保留备份，再用 `--force-with-lease` 更新。
- 已进入 `main` 或 `develop` 的历史保留；撤销代码使用 `git revert`，不通过删除共享提交撤销功能。
- 版本对照快照整理前保留原提交引用或 bundle，并核对整理前后的代码树一致，保留贡献者与来源记录。

## PR 集成

- 每次修复或更新交付前，刷新并核对 `origin/develop`，记录功能提交、日常提交、目标 PR 和远端合入 SHA。仅进日常版或 PR 未合并时标为「待集成」，写入 `docs/releases/UNRELEASED.md`。合并后按实际入口复核远端业务代码与回归测试，另记发布版本和人工验收状态。
- 描述目的、修改范围、相关问题、验证命令和已知限制；界面修改提供截图或复现步骤。
- PR 依赖另一个 PR 时，在描述中写明顺序，依赖解决前保持 Draft。
- 集成时核对作者的最新提交 SHA；本地曾经 cherry-pick 某一版本，不代表已经包含后续更新。
- 在测试分支或 worktree 中验证组合后的代码，保留贡献者信息与原 PR 链接。
- 独立功能通常使用 squash merge；需要保留多个提交或处理分支历史时逐项决定，不强制改写已共享历史。
- 不强推 `main` 或 `develop`，不以整树覆盖的方式忽略远端改动，也不自动关闭仍未完成核对的 PR。

### 开发版人工验收交付

1. 按 PR 流程集成并核对日常主工作区的实际源码。共享集成分支是 `develop`。本机日常主工作区与共享分支分叉时，按实际改动核对集成结果，保留其他任务的未提交内容。
2. 在日常主工作区根目录 `run.cmd` 复测。交付回复和未发布记录写明实际验收提交 SHA 与状态，交付回复同时给出根入口的可点击绝对路径、实际分支、验证结果、人工操作步骤和预期表现。维护者确认后才标记「已人工验收」。
3. 无法集成时标记「待集成」，根入口复测未通过时标记「待复测」，报告具体阻塞。只有维护者明确要求时才提供功能分支预览。正式人工验收仍从日常开发版进行。

## 文档

开发文档统一从[文档中心](docs/README.md)进入；分层、元信息、命名、生命周期和跨仓库约定见
[开发文档规范](docs/standards/documentation.md)。代码、行为或发布范围变化时同步更新对应文档，
不把说明只留在 PR 描述或提交信息里。

- 新增文档放在 `docs/` 的对应子目录，并在[文档中心](docs/README.md)或所属子目录索引登记。
- 长期维护文档写元信息：类型、状态、适用版本、更新日期、读者；发布说明和历史归档除外。
- 跨仓库引用使用完整 GitHub URL；不写本机路径、真实账号、Cookie 或令牌。
- 发布说明保持历史原文，新的结论追加到新的记录；已发布的事实不随新版本改写。
- 提交前运行 `python dev/selfcheck_documents.py`，它检查元信息、索引可达、相对链接与锚点、发布索引完整性。

插件和网站的文档分别从各自仓库的文档入口进入；共享规则以本规范为准。

## 验证范围

### 提交前最小检查

从功能分支根目录运行下面的命令。使用 Fork 时改为 `git fetch upstream develop`，并把下方两处 `origin/develop` 替换为 `upstream/develop`。基础仓库检查仅依赖 Python 和 Git，不读取个人配置。

```powershell
git fetch origin develop
python dev/run_checks.py --suite repository
python -m compileall -q ddm blivedm main.py
git diff --check
git diff --cached --check
python dev/run_checks.py --changed origin/develop --plan
python dev/run_checks.py --changed origin/develop
```

逐条确认命令成功。`--plan` 只预览，最后一条才执行离屏专项。用 `scripts` 对照下方必跑表，补跑遗漏的检查。`native: true` 表示还需核对 Windows 原生专项，选测命令本身不会启动原生验收或访问真实直播。

### 按改动选择检查

选择范围包含共同祖先以来的功能差异、已暂存、未暂存和未忽略的新文件。仅 Markdown 或文档截图会跳过图形测试。跨区域取并集，未知代码、公共入口、测试基础设施变动扩大至完整离屏回归并提示原生检查。缺少基线时先刷新，不能将选测失败当成通过。

| 场景 | GitHub Actions |
| --- | --- |
| 功能分支推送 | 等待 PR，避免对同一次推送重复执行 |
| 目标为 develop 的 PR | 基础检查；有功能改动时合并核心 smoke 和相关专项，按风险追加原生检查；新提交取消同一 PR 的旧运行 |
| develop 推送 | 基础检查 |
| 目标为 main 的发布 PR、main 推送、手动运行 | 基础检查、`regression` 完整离屏回归与 Windows 原生检查，保留画中画双渲染模式和多 DPI 验证 |

正式发布前必须等最终候选完整回归通过。测试入口和依赖发生变化也要验证完整流程。CI 校验 libmpv 与 FFmpeg 下载内容。真实播放、跨屏和人工验收仍按下表执行。

本地只需补齐适用的专项。相同代码、环境与参数下，已通过的脚本无需再跑。需要模拟普通 PR 时用 `python dev/run_checks.py --suite smoke --changed origin/develop` 合并去重。复核发布候选时用 `python dev/run_checks.py --suite regression`，另核对 Windows 原生检查。

失败时保留首轮 `summary.json` 和日志，先用 `python dev/run_checks.py --script 脚本名` 带原参数单项复查。写明初次失败与复查结果，不用整套重跑覆盖失败。上游有新提交时核对新增差异，仅复测受影响区域及冲突解决。环境或依赖变化时重新评估覆盖范围。

使用 AI 辅助开发时，先让工具说明选测范围。只读取成功摘要和失败脚本的相关日志，记录提交、命令、结果及未覆盖项。不要将真实账号、Cookie 或私人日志附到 PR。

使用 `python dev/run_checks.py --list` 查看已审查的测试套件。完整命令、依赖与全部专项脚本的分类入口见[验证指南](docs/development/testing.md)。新增测试同步更新分类索引；确认隔离条件后再纳入批量套件。

涉及界面、账号或播放的专项检查应使用独立测试数据，通常设置：

```powershell
$env:DDM_NO_SAVE = '1'
$env:QT_QPA_PLATFORM = 'offscreen'
```

需要原生 Windows 视频窗口时使用 `QT_QPA_PLATFORM=windows`。
真实直播、音频听感、高 DPI 和跨屏检查单独列出；未执行或未通过的项目明确说明。
测试不向公开直播间自动发送消息，不使用真实 Cookie 作为测试数据。

### 改动区域 → 必跑测试

所有改动先运行 `repository` 套件、源码编译和 `git diff --check`。下表为在此基础上的最低要求；跨区域改动取并集。核对选测计划，缺少的专项由贡献者补跑并在 PR 记录结果。

| 改动区域 | 必跑功能检查 | 额外验收条件 |
| --- | --- | --- |
| 设置、设置保存与默认值 | `python dev/run_checks.py --script selfcheck_general_settings` | 修改具体页面时补充该页专项；检查打开、切换、保存、取消与重置 |
| 通知、开播提醒、快捷键入口 | `python dev/run_checks.py --script selfcheck_main_notices` | 手动检查点击、关闭、遮挡及连续通知 |
| 关注排序、常看记录 | `python dev/run_checks.py --script selfcheck_frequent_sort`；`python dev/run_checks.py --script selfcheck_sort_manager` | 检查启用／停用、置顶、普通及智能文件夹、手动刷新和重启恢复；悬停不计次 |
| 布局、格子数量与状态恢复 | `python dev/run_checks.py --script selfcheck_layout_16`；`python dev/run_checks.py --script selfcheck_layout_growth_empty` | 拖拽、全屏或方向相关改动还需 `--suite native` 及实际播放验收 |
| 自由布局与格子编辑 | `python dev/run_checks.py --script selfcheck_free_layout` | 核对复制、粘贴、比例调整和撤销。涉及交换或弹幕来源时补测 `--script selfcheck_wall_sources` |
| B 站亲密度与观看上报 | `python dev/run_checks.py --script selfcheck_bili_intimacy`、`python dev/run_checks.py --script selfcheck_bili_viewing` | 用替身验证任务、轮换和停止条件，不向真实房间上报或发送弹幕 |
| 弹幕发送、凭据快照与协议 | `python dev/run_checks.py --script selfcheck_bili_plugin_boundary`；发送协议在独立插件仓执行对应专项；连接改动另跑 `--script selfcheck_danmaku_connection` | 使用替身或本机服务，不向真实直播间发送测试消息 |
| 弹幕绘制、浮层和控件 | `python dev/run_checks.py --script selfcheck_video_danmaku`；`python dev/run_checks.py --script selfcheck_video_danmaku_controls` | Quick 渲染或透明窗口改动另跑 native 套件并检查高 DPI |
| 插件接口、事件和装载 | `python dev/run_checks.py --script selfcheck_plugin_contract` | 安装／更新／启用交互需按插件主题索引选择专项，使用临时插件目录 |
| 播放器、解码与原生窗口 | `python dev/run_checks.py --suite native` | 实际播放、音频听感及跨屏检查，必要时显式运行 live 单项 |
| 录制、回放与退出收尾 | `python dev/selfcheck_recording.py`；`python dev/selfcheck_recording_shutdown.py` | 需 FFmpeg；隔离输出，核对生成文件、分段、回放和停止行为 |
| CI、测试入口和工作流文档 | `python dev/selfcheck_check_runner.py`；`python dev/selfcheck_project_workflow.py` | 修改测试入口、选项或依赖时运行 regression，并确认远端完整 CI |

未登记的专项先核对[分类索引](dev/checks/README.md)，确认不会读取真实账号配置、加载安装中的插件或产生外部写入后再执行。测试结果写明命令、退出码和未覆盖范围，不能以 smoke 通过代替改动区域的专项验收。

### 文档改动复查

修改 README 时，核对标题上方的 Logo、截图、版本徽章、安装版和便携版链接是否对应正式发布。修改贡献指南时，核对首次启动路径、测试命令及 PR 分支规则。仓库检查已覆盖 README、工作流和已登记专项，只有失败或调整相应用例时才需要单独复查。

## 本机资料与发布

- `utils/`、缓存、账号、皮肤、安装中的插件和插件更新备份只保留在本机，不进入源码提交。
- 插件归属见[源码、模板与安装副本边界](docs/plugins.md#源码模板与安装副本的边界)：本仓库只跟踪 `plugins_user/_template_platform` 开发模板；比赛二路及各平台插件的现行源码在独立插件仓库维护。`plugins_user/match_sync` 等本机安装副本被忽略不代表其改动已经备份或提交。修改应落实到独立插件仓库的所属源码、验证并提交，再重新打包安装。
- `work/` 保存临时 worktree、构建文件和本机备份；这些内容不进入发布包。
- 打包前检查 `git status`、提交与版本号，按确定的 commit 构建；正式发布给该 commit 打版本标签。
- 发布说明记录源码 SHA、依赖或插件版本及验收范围。不要将开发目录里遗留的 EXE 当作最新构建。
