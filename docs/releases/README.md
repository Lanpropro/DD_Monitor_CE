# 版本记录

> 类型：索引 ｜ 状态：维护中 ｜ 适用版本：全部版本 ｜ 更新：2026-12-12 ｜ 读者：维护者、贡献者、用户

本目录保存已发布版本的说明和下一版本的开发记录。同版本热修复累加在原版本的发布说明中，更新前归档线上原正文。

## 当前与进行中

| 文档 | 说明 |
| --- | --- |
| [RELEASE-v1.1.2](RELEASE-v1.1.2.md) | 当前正式版，画面墙、画中画、B 站弹幕和设置优化 |
| [RELEASE-v1.1.1](RELEASE-v1.1.1.md) | 含 hotfix.1，修复自由布局、解码回退、设置页滚动和弹幕显示 |
| [RELEASE-v1.1](RELEASE-v1.1.md) | 自由布局、直播截图、弹幕与表情、本体和插件增量更新 |
| [RELEASE-v1.0.1](RELEASE-v1.0.1.md) | 含 SC 抽屉与发送、弹幕栏批量关联及旧版关注导入 |
| [RELEASE-v1.0](RELEASE-v1.0.md) | 单格回放、自动追帧、录制计划和性能优化 |
| [RELEASE-v0.9.1](RELEASE-v0.9.1.md) | 自定义布局、弹幕浮窗、主播监控与醒目留言更新 |
| [RELEASE-v0.9](RELEASE-v0.9.md) | 主播监控、自定义布局与 B 站直播互动 |
| [RELEASE-v0.8](RELEASE-v0.8.md) | v0.8 正文，含 Hotfix 1 和 Hotfix 2 |
| [RELEASE-v0.8-hotfix.1](RELEASE-v0.8-hotfix.1.md) | 早期独立稿，修订 1 正文已并入 0.8 |
| [UNRELEASED](UNRELEASED.md) | 下一版本累积记录；按条目追加，发布前汇总 |

## 官方公告

维护者在官方仓库的 `main` 分支编辑 [announcement.json](announcement.json)。它独立于软件更新与 Release 附件。填入一条公告后，支持此接口的软件在启动时检查一次。例子如下。

```json
{
  "id": "service-maintenance-20261121",
  "title": "服务维护通知",
  "body": "维护将在周末进行。\n恢复时间以公告原文为准。",
  "markdown": "## 周末维护\n\n维护将在**周末**进行。恢复时间以公告原文为准。",
  "link": "https://github.com/Lanpropro/DD_Monitor_CE"
}
```

每条新公告使用新的 `id`，允许英文字母、数字、下划线和连字符。标题和 `body` 使用纯文本。编辑同一 `id` 不会再次提示已经收到该公告的用户。撤下公告时将文件内容改为 `null`。

- 可选的 `markdown` 正文支持标题、加粗、列表和 HTTPS 链接，禁用 HTML。旧版读取 `body`。两份正文各限 5000 字，整个 JSON 限 32 KiB。
- 可选的 `link` 供「查看原文」打开 HTTPS 网页或原图。若它指向官方公告图片，详情会在文末附图。要指定位置，可以在 `markdown` 中用 Markdown 图片语法引用同一地址，文末不会重复附图。
- 打开详情后才加载图片。仅加载 `https://raw.githubusercontent.com/Lanpropro/DD_Monitor_CE/main/docs/assets/announcements/` 下的静态 PNG、JPEG 或 WebP。文件名用公告 ID 加小写扩展名，每张最多 5 MiB、2000 万像素，每条最多 4 张不同的图片。其他图片只显示替代文字。

## 本体版本

| 版本 | 说明 |
| --- | --- |
| [v1.1.2](RELEASE-v1.1.2.md) | 画面墙、画中画、B 站弹幕和设置优化 |
| [v1.1.1](RELEASE-v1.1.1.md) | 混合弹幕、自由布局、字幕与多屏设置 |
| [v1.1](RELEASE-v1.1.md) | 自由绘制布局、直播截图、弹幕预览和增量更新 |
| [v1.0.1](RELEASE-v1.0.1.md) | SC 历史抽屉和发送、弹幕栏归属拖动、旧版关注导入 |
| [v1.0](RELEASE-v1.0.md) | 单格回放、自动追帧、录制计划、组合画中画和本体 MCP |
| [v0.9.1](RELEASE-v0.9.1.md) | 自定义布局、弹幕浮窗、独立开播监控与醒目留言 |
| [v0.9](RELEASE-v0.9.md) | 主播监控、自定义布局与 B 站直播互动 |
| [v0.8-hotfix.1](RELEASE-v0.8-hotfix.1.md) | 修订 1 的独立方案草稿归档 |
| [v0.8](RELEASE-v0.8.md) | 批量添加、画中画、画面墙全局控制、主播独立设置及通知改进 |
| [v0.7.3](RELEASE-v0.7.3.md) | 设置、弹幕管理、画面墙交互、更新器与诊断整理 |
| [v0.7.2-hotfix.2](RELEASE-v0.7.2-hotfix.2.md) | 独立发布的修订 2，正文包含修订 1 的累计说明 |
| [v0.7.2](RELEASE-v0.7.2.md) | 画中画、弹幕格、SC 与图片缓存 |
| [v0.7.1](RELEASE-v0.7.1.md) | 全屏控制、格子交换与头像封面缓存；正文含热修复 |
| [v0.7](RELEASE-v0.7.md) | 0.7 系列 |
| [v0.6](RELEASE-v0.6.md) | 0.6 系列 |
| [v0.5.2](RELEASE-v0.5.2.md) | 0.5.2 系列 |
| [v0.5.2 醒目留言](RELEASE-v0.5.2-super-chat.md) | 醒目留言补充说明 |
| [v0.5.1](RELEASE-v0.5.1.md) | 热修复 |
| [v0.5](RELEASE-v0.5.md) | 播放内核迁移与批量修复 |
| [v0.4](RELEASE-v0.4.md) | 外观、皮肤与直播间组合 |
| [v0.3.1](RELEASE-v0.3.1.md) | 0.3.1 修复 |
| [v0.3](RELEASE-v0.3.md) | 0.3 系列 |
| [v0.2](RELEASE-v0.2.md) | 0.2 系列 |
| [v0.1](RELEASE-v0.1.md) | 首个公开版本 |

## 比赛二路插件

插件版本独立于本体。当前正式版本、安装包及历史说明以[独立插件仓库](https://github.com/Lanpropro/DD_Monitor_Plugins/releases)为准；分离前的本体内二路插件源码可从本体 Git 历史追溯。2026-11-15 核对的最新正式版为 v1.7.0。

## 发布约定

- 本体发布：从日常开发版验收拟纳入的功能 → 冻结候选源码前核对本轮是否有遗漏 → 核对上一正式标签至候选提交的差异 → 准备发布说明与候选包并运行发布检查 → 请维护者人工验收改动并确认发布说明 → 打标签并创建 GitHub Release。正文经维护者修改后，发布前重新运行相关文档和产物检查；人工验收前不得发布。
- 为软件更新页在 `ddm/assets/release-history.json` 补齐正式 Release 的独立更新点，并按从新到旧排列。`published_on` 使用官方 `published_at` 转换得到的 UTC+8 日期。同标签的热修复补入原版本；没有独立公开 Release 的版本沿用正式累计说明。
- 发布说明标题固定为 `# DD监控室CE v<版本> 更新说明`；网站与软件更新页直接读取该正文。
- 新版正文参照上一正式版本的 `RELEASE-v<版本>.md` 和 GitHub Release 正文安排结构；只写本版实际包含的变化，核对兼容、验证和限制，不复制旧版仍未解决的结论。
- 本体同版本热修复直接更新原 GitHub Release，保留原发布标签和下载链接形式。每次递增内部 `revision`，将修复内容累加到原 `RELEASE-v<版本>.md` 和线上正文。发布前归档被替换的线上原文、附件及其 SHA-256，记录旧标签、新构建所用的源码提交和新附件的对应关系，先完成候选验证和人工验收。
- 正式版本号升级使用新 Release。历史上已独立发布的 `-hotfix.N` Release 和相应说明按原版本保留。
- 每次完成拟纳入本体版本的修改后及时更新 `UNRELEASED.md`，按时间倒序写明变更、提交和状态（待人工验收、已验收等）。准备发布时，用它和 Git 差异生成本机临时审核单 `docs/local/release-drafts/v<版本>.md`，逐项列出相对上一正式版新增、修复、未纳入的内容，以及对应提交、验证范围和待人工验收项。
- 将临时审核单和 `docs/releases/RELEASE-v<版本>.md` 草稿一同展示给维护者；维护者对实际软件改动人工验收，并审阅、修改或确认发布正文。只有两者明确通过，才把已包含且已验收的条目写入正式说明并继续发布；未纳入条目留在 `UNRELEASED.md`。
- 发布成功并核对版本标签、源码提交与公开附件后，删除本机临时审核单，从 `UNRELEASED.md` 移走本次已发布条目。正式说明和 Git 历史保留。上一版本的正式 ZIP 按附件原名平铺到 `results/archive/` 顶层，配套资料按[工作区归档规则](../development/workspace-maintenance.md#results-写入与发布收尾)留存。最新版本在 `results/` 保留正式附件和一个解压入口。
- 插件发布说明在插件仓库维护；分离前的本体二路源码 README 由 Git 历史追溯，不在本体发布目录重复存放。
- 版本、标签、源码 commit 和构建产物必须对应；具体命令与验证见[贡献指南](../../CONTRIBUTING.md)
  和[Windows 安装包](../development/windows-installer.md)。

### 本轮遗漏核对

冻结候选源码前，用 [UNRELEASED](UNRELEASED.md) 和本轮拟发版的任务或 PR 清单逐项核对。记录每项改动的来源 PR 或提交、实际开发版的集成提交 SHA、人工验收状态，以及候选源码是否包含该改动。以日常主工作区的已提交源码和候选提交为准。

- 候选直接继承集成提交时，可用 `git merge-base --is-ancestor` 验证。经 squash、cherry-pick 或重整历史导致 SHA 不同的，按实际文件差异核对等价改动。
- 本轮拟纳入的改动若仍只在功能分支、只存在于未提交内容，或未进入候选，先补齐集成并从日常开发版根 `run.cmd` 复测和验收。维护者明确同意延后时，在审核单写明去向并保留未发布记录。核对结论落在本轮审核单后再打包。
- 功能人工验收以日常开发版为入口。候选包的安装、升级和产物校验仍按本页发布流程执行。

### 版本与交付物对齐

- **发布前**：在准备发布批次时，将 `ddm/version.py` 的 `VERSION` 和 `UPDATE_REVISION` 随已验收的源码一起提交。构建记录须写明源码 SHA、版本、修订号和附件 SHA-256。将实际发布源码集成到 `develop` 与 `main`，并核对两条远端分支上的版本字段。初发用正式标签对应的提交。同版本热修复保留原标签，以本轮更新清单和包内 `ddm-build.json` 指向的实际构建提交核对。
- **发布后**：执行 `git fetch origin main develop --tags`，核对 `origin/develop`、`origin/main`、发布附件和日常 `run.cmd` 所在工作区。对日常工作区记录路径、分支、提交和实际版本。干净且可快进时同步正式基线，有未提交改动或历史分叉时保留原工作区，记录尚未同步的版本和路径，必要时另建干净的工作树核对正式基线。从日常 `run.cmd` 的「关于」确认版本后，才能将该工作区记为已同步。版本变更与对应源码一起同步，避免仅改版本字段。
- **独立插件**：以插件仓库中该 ID 的 `plugin.json` 为准。本体发版时只核对涉及的插件是否兼容。插件发版后分别核对它在 `origin/develop`、`origin/main`、公开 ZIP 和本机明确指定的开发或验收入口中的版本与来源。[插件发布规范](https://github.com/Lanpropro/DD_Monitor_Plugins/blob/develop/CONTRIBUTING.md#版本打包与网站发布)
- **产物验收**：候选构建与包检查在 `work/release-builds/` 执行，实际使用自定义暂存路径时，两条命令使用同一路径。发布后由同一发布执行者核对线上附件 SHA-256，再将正式产物转入 `results/` 并核对目录清单。交付记录同时写明版本同步结果、正式产物位置和测试包的原路径与现路径。[本机工作区维护](../development/workspace-maintenance.md#results-写入与发布收尾)

### 独立诊断工具发布

1. 发布新的独立诊断工具版本时，将上一版 GitHub Release 的标题、正文、标签及源码提交、全部上传附件和 SHA-256 归档到 `results/archive/diagnostics-v<旧版本>/`，并核对归档文件的 SHA-256。
2. 发布新版独立 Release，从公开下载地址核对新版附件及其 SHA-256。
3. 归档完整且新版可下载后，删除上一版 GitHub Release 页面及其线上附件，保留旧版 Git 标签。
