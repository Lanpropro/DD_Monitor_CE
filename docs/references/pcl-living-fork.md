# PCL Living Fork 的面板与毛玻璃设计

> 类型：参考 ｜ 状态：维护中 ｜ 适用版本：不适用 ｜ 更新：2026-12-19 ｜ 读者：维护者、界面开发者

2026-12-19 维护者指定 [DDZmumo/PCL-Living-Fork](https://github.com/DDZmumo/PCL-Living-Fork) 作为界面参考。本文核对了 `main` 的[固定提交 dfb67258](https://github.com/DDZmumo/PCL-Living-Fork/commit/dfb672589206cf8f7530eba2e1fea1631da17452)、仓库预览图及 WPF 源码，未运行启动器，也未测量性能。下文给出的 Qt 应用建议仅供设计评审。

## 从两张官方预览图看层次

- [深色工作台](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/docs/assets/preview-workbench-dark.webp)把导航图标放进左侧窄栏，账号、版本和启动操作集中在第二列。插画主体在右侧清晰显示，操作区只留下柔和的背景色。高对比度留给主按钮，选中的导航用小面积底色标出。
- [浅色个性化页](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/docs/assets/preview-personalization-light.webp)在图标栏旁增加文字导航。两张布局缩略图直接解释界面区别，选中项还带描边和使用中标记。下方多个设置共用一个浅色底，每行用细线分隔，说明靠左，开关或下拉框靠右。

## 玻璃表面如何绘制

| 位置 | 源码中可核对的行为 | 对监控室的启发 |
| --- | --- | --- |
| [表面与高光](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/PCLLF.WPF.Core/Glass/GlassSurface.cs#L525-L585) | 先绘制底色，再按透明度叠加对齐的图像。收边层单独建立渐变高光和边框几何。 | 先确定文字需要的对比度，再决定背景保留多少颜色。标题、数值、头像和图表应保持清晰。 |
| [壁纸模糊缓存](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/PCLLF.WPF.Core/Glass/WallpaperBlurCache.cs#L17-L50)及[缓存键](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/PCLLF.WPF.Core/Glass/WallpaperBlurCache.cs#L108-L152) | 同一宿主的面板可共享一份模糊图。只处理指定图源，按图源版本、尺寸、DPI、缩放和半径区分结果，限制栅格尺寸和缓存数量。 | 设置页如果需要磨砂效果，可从本体提供的壁纸生成共用图像，避免逐卡抓取整个窗口。换壁纸、跨屏缩放和改变窗口大小时检查对齐。 |
| [弹出层](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/PCLLF.WPF.Core/Glass/GlassPopupBackdrop.cs#L117-L154)及[壁纸定位](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/PCLLF.WPF.Core/Glass/WallpaperPopupContext.cs#L78-L91) | 区分应用壁纸和系统后景。原生效果受系统透明度、高对比度、节能状态和平台能力约束。 | 面板应能独立使用不透明主题底。直播墙上的工具面板不应截取、模糊或显示播放器画面。 |
| [模态框](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/modern/Main/Glass/GlassModalEffects.cs#L16-L35) | 模糊目标是弹窗后方的主体，弹窗控件保留清晰的文字和交互。 | 需要突出设置弹窗时，可先尝试压暗背景。不要给包含文字和控件的整个窗口加模糊。 |

## 在监控室中的取舍

1. **DD轨迹浮动面板**采用独立的深浅主题纯色底，排除壁纸、视频和桌面后景。整页保留原有背景与不透明度。二者分别验收，检查从面板展开后整页能恢复原外观。
2. **设置页与功能中心**可参考分栏、浅描边、分组间距和布局预览。磨砂只作为壁纸区域的备选效果。保持无壁纸和纯色主题下的文字可读性。
3. **现场验证**可对照深浅主题、亮暗壁纸、跨屏缩放、窗口调整及多路播放。真实播放负载需要另行采集，本次静态阅读无法推断性能收益。

## DD轨迹整页对照（2026-12-19，仅分析）

- 参考展示图用浅色壁纸、大面积留白和一块主面板。[首页卡片](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/modern/Main/Glass/GlassHomePage.cs#L159-L172)的模糊半径为 24，描边为 0.8，高光为 0。[设置行](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/modern/Main/Glass/GlassSettingRows.cs#L60-L75)的描边为 0.7，高光为 0。
- DD轨迹整页在深色高反差壁纸上并列多块卡片。`src/material.py` 为表格、标题和卡片叠加不同浓度的色层，再绘制渐变高光和 1 像素描边。叠加表格交替行后，色块边界更明显。两种框架的缩放与模糊算法不同，不能直接比较半径数值。
- 后续可在同一壁纸和主题下，先对比降低高光、减淡边缘、统一底色后的可读性，再单独调整模糊程度。本次未改材质参数，浮动面板继续使用设置页纯色。

### DD轨迹 1.0.1.11 本地预览

保留原壁纸模糊半径和不透明度设置，整页各卡片采用同一种中性底色，移除渐变高光，改用低对比度细描边，减淡明细表头与交替行。使用同一壁纸、主题和窗口尺寸比较，重点看卡片边缘与正文可读性。浮动面板保持设置页纯色。预览方案已确认，待开发版人工验收。

仅记录设计思路与定位链接，未引入对方代码、图片或依赖。各部分来源和许可范围见项目的[来源与许可说明](https://github.com/DDZmumo/PCL-Living-Fork/blob/dfb672589206cf8f7530eba2e1fea1631da17452/README.md#来源与许可)。

[返回参考项目索引](README.md)
