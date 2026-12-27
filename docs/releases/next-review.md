# v1.1.2 之后的发布范围与功能标记核对表

> 类型：记录 ｜ 状态：历史核对记录 ｜ 适用版本：v1.1.3 ｜ 更新：2026-12-16 ｜ 读者：维护者

基线为正式标签 `v1.1.2`（`62adae49`）。[v1.1.3 更新说明](RELEASE-v1.1.3.md) 只列本轮拟发布的用户功能，不代表已对外发布。维护者已确认原 21 个草稿全部人工验收过，#161 按要求保留。指南首页与标记 #374、离页已读与无边界布局调整 #376 均已通过人工验收并合入 develop。

## 标记与指南

按[已读规则](../../design/guide/README.md#更新和已读)在入口、分类与布局卡片显示圆点，在设置项旁显示胶囊。新增绿色、优化蓝色、变更橙色。设置页停留 2 秒或自定义布局停留 1 秒，只在切页或关闭窗口时清除本页提示。停留不足时只清除点过的功能或选用布局对应的提示。快速路过保留未读，按类改色和隐藏不影响已读。首次启动本批次满 5 天后隐藏。只在本机保存。功能标记管理在「设置 → 使用指南」，和导览进度、最近更新同页。

| 变化 | 软件内标记 | 演示与通知 |
| --- | --- | --- |
| 新手导览 #371 与指南首页 [#374](https://github.com/Lanpropro/DD_Monitor_CE/pull/374) | 使用指南绿点 | 可继续上次、从头观看及快速设置 |
| 画面墙布局及独立弹幕关联 #357 | 布局分类橙点，独立弹幕栏跟随主播绿胶囊 | 只列已确认的换位跟随与主画面关联 |
| 设置分类与跳转 #340 #342 #344 | 仅分类调整不打点 | 使用指南和更新说明列出新路径 |
| 无边界布局 #376 | 画面墙绿点、外部无边界开关旁标注新增 | 内部开关沿用旧设置，外部开关默认关闭，可同时开启 |
| 外观图库与双列排版 #344、页脚图标 #372 | 外观蓝点，装饰图标不重复打点 | 无 |
| 图文公告 #351 | 公告详情绿点 | 无 |
| 标题重影、网页交互、底栏与焦点、静音、图片回收 #354 #355 #356 #358 #360 | 普通修复不标记 | 见更新说明 |

本轮未新增主动通知或独立演示。沿用原定暂缓范围，新版自由绘制、临时放大、绘制草稿和五张狭长布局均不进入指南、标记或用户说明。上版已有的视频适应、防熄屏、粉丝牌过滤、观看时长上报、自由布局和原网格手势不重复标为新增。

## 原 21 个草稿的处理记录

11 项直接合入开发分支，8 项保留原提交随 [#373](https://github.com/Lanpropro/DD_Monitor_CE/pull/373) 联调，#337 仅补上版发布记录，#161 不动。#368 保留 #363 的原始作者贡献。联调提交 `0197961d`、`f020cbfa`，日常版 OBS 断言和临时路径分别同步于 `ffb6993f`、`c982f777`。

| 来源和原始提交 | 内容 | 类型和位置 | 处理结果 |
| --- | --- | --- | --- |
| [#370](https://github.com/Lanpropro/DD_Monitor_CE/pull/370) `1fd4dbe2` | 透明模式下 LIVE 人数、直播时长及标题底色 | 修复 · 无 | develop `ff9b5f66` |
| [#369](https://github.com/Lanpropro/DD_Monitor_CE/pull/369) `4e197923` | OBS 窗口采集兼容，默认关闭 | 新增 · 弹幕设置绿胶囊 | #373 → develop `260edc40` |
| [#368](https://github.com/Lanpropro/DD_Monitor_CE/pull/368) `b3030c06` | 持牌主播名单、优先队列及「全部」改为单路轮换 | 新增 · 名单绿胶囊，变更 · 上报范围橙胶囊 | #373 → develop `260edc40` |
| [#367](https://github.com/Lanpropro/DD_Monitor_CE/pull/367) `b47c86cf` | 开播提醒替换目标预览 | 优化 · 替换入口蓝点 | develop `ffcb7461` |
| [#366](https://github.com/Lanpropro/DD_Monitor_CE/pull/366) `4d8b57b4` | 关闭确认窗双排按钮和浅色说明文字 | 优化 · 无 | develop `f9ec948d` |
| [#364](https://github.com/Lanpropro/DD_Monitor_CE/pull/364) `7088dd24` | 再次点爱心临时隐藏关注栏，切回时不抢搜索焦点 | 变更 · 爱心橙点 | develop `aa4834d3` |
| [#363](https://github.com/Lanpropro/DD_Monitor_CE/pull/363) `9236b3ab` | B 站亲密度进度行和手动点赞 | 新增 · 亲密度任务绿胶囊 | #373 → develop `260edc40` |
| [#362](https://github.com/Lanpropro/DD_Monitor_CE/pull/362) `decd26b4` | 游戏切换显示模式时减少重复排布和裁剪 | 修复 · 无 | develop `ebdb92e5` |
| [#361](https://github.com/Lanpropro/DD_Monitor_CE/pull/361) `bfe19c8f` | 浅色主题的图标下拉列表对比度 | 修复 · 无 | develop `8ffac84b` |
| [#359](https://github.com/Lanpropro/DD_Monitor_CE/pull/359) `7a325971` | 等比十六格，拖入空格中央缩为单格，外围尽量保留尺寸，修正 Alt 加滚轮调高 | 新增 · 布局卡绿点 | #373 → develop `260edc40` |
| [#350](https://github.com/Lanpropro/DD_Monitor_CE/pull/350) `b1f8fe20` | 多张醒目留言拖动、开播提醒补位与计时 | 优化 · 无 | #373 → develop `260edc40` |
| [#349](https://github.com/Lanpropro/DD_Monitor_CE/pull/349) `d3162971` | 插件目录的双通道签名分发 | 内部优化 · 无 | #373 → develop `260edc40` |
| [#348](https://github.com/Lanpropro/DD_Monitor_CE/pull/348) `f55fe237` | 相邻弹幕格按来源集合合并，不再受选择顺序影响 | 修复 · 无 | develop `04e9abc4` |
| [#347](https://github.com/Lanpropro/DD_Monitor_CE/pull/347) `c45cef4e` | 浮窗缩放、圆角恢复和宿主诊断 | 修复 · 无 | develop `d5707e55` |
| [#346](https://github.com/Lanpropro/DD_Monitor_CE/pull/346) `1106d91a` | 自定义网格换位和替换提示 | 修复 · 无 | develop `a074c31b` |
| [#345](https://github.com/Lanpropro/DD_Monitor_CE/pull/345) `bc9936a3` | 可选的浮窗弹幕发送栏和输入框主题适配 | 新增 · 浮窗发送栏绿胶囊 | #373 → develop `260edc40` |
| [#343](https://github.com/Lanpropro/DD_Monitor_CE/pull/343) `a1a1a3db` | B 站 HLS 缓冲后的反复停顿 | 修复 · 无 | develop `9f1428e9` |
| [#341](https://github.com/Lanpropro/DD_Monitor_CE/pull/341) `14249213` | 浮窗圆角、吸附和拖动透明度 | 修复 · 无 | #373 → develop `260edc40` |
| [#338](https://github.com/Lanpropro/DD_Monitor_CE/pull/338) `4eea2bd4` | 透明顶部控件高亮和底板圆角 | 修复 · 无 | develop `fc656bef` |
| [#337](https://github.com/Lanpropro/DD_Monitor_CE/pull/337) `375b035b` | 上一个版本的发布元数据 | 排除 · 无 | 补齐历史记录，`17d2057e` → main `3af86091` |
| [#161](https://github.com/Lanpropro/DD_Monitor_CE/pull/161) `fe8be0fa` | 早期嵌入工作区和录制后端 | 不标记 | 保留原状，排除在发布范围外 |

## 冻结前复核

- 指南首页与标记 [#374](https://github.com/Lanpropro/DD_Monitor_CE/pull/374) 在功能分支 `3442a765`、`95b9f505`、`ea3b1dd0`，联调同步 `3a13454b`，日常 `function/settings-copy` 已同步至 `2a9b0542`、`c04f98f2`。已于 `08bab869` 通过人工验收并合入 develop 的 `1dd535ad`，合并树与验收树一致。日常入口为根目录 [run.cmd](../../run.cmd)。
- [#376 离页已读](https://github.com/Lanpropro/DD_Monitor_CE/pull/376) 基于 `1dd535ad` 单独开发，功能提交 `91287913`、`994408b4`，日常提交 `e35feaf6`、`d5b46e3e`。无边界布局与分类标记提交 `3c1ddc8f`、`d74b0c72`，日常提交 `6704423d`、`0993dd01`。单开关已验收，拆分内外无边界提交 `a735a144`，日常提交 `0a1e2f3e`。拆分及离页已读已通过人工验收，合入 develop 的 `f741fa27` 与 `a735a144` 匹配。
- #375 窗口恢复和两项布局复验均通过。#375 已合入 `f2677041`。#377 同步已验收的侧栏刷新、点播时间轴、稍后再看缓存与弹幕回执兼容。
- #349 的[插件目录生成](https://github.com/Lanpropro/DD_Monitor_Plugins/pull/225)和[官网镜像](https://github.com/Lanpropro/DD_Monitor_Website/pull/55)已分别进入对应 develop（`3aee14d1` 和 `f2b8d8d9`）。已通过插件 #234、官网 #58 上线，Pages 的两个通道均已验签，内容与源目录逐字节一致。
- 日常和共享开发分支历史分叉。日常为 1.1，开发分支为 1.1.2。日常缺少上版 B 站限流缓存等内容，原有 51 项修改、1 项删除和 14 项未跟踪（含本机插件目录）不随本轮提交。禁止将工作区直接当成发布源码。
- 冻结时按 [开发记录](UNRELEASED.md) 中的布局暂缓清单检查候选，保留 #359 的等比十六格及已确认布局调整。日常隐藏预设和切回空画面的 `7308dfef` 与功能提交 `12e480be` 尚需在冻结前核对，不能直接发布当前 develop。版本说明和标记筛选不会移除已有的开发代码。
- #337 合并后，以 main 的 `3af86091` 和 develop 的 `f2677041` 做三方合并预检，未发现文本冲突，合并树保留完整的 v1.1.2 发布说明。正式发布前仍需复核最新主线、已提交的完整源码、依赖、Windows 多 DPI 回归、版本号、标签及安装包。未经确认不发版。
