"""Search built-in settings without creating pages or starting their workers."""
from PySide6.QtCore import QModelIndex, Qt, QTimer, Signal
from PySide6.QtGui import QPainter, QPen, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (QAbstractButton, QCompleter, QLabel, QLineEdit,
                               QScrollArea, QTabWidget, QWidget)

from .search import matches_query, matches_text
from .settings_pages import SETTINGS_PAGES
from .tile_menu import MENU_ITEMS
from .tray_menu import TRAY_MENU_ITEMS
from .input_menu import INPUT_ITEMS


# Use the displayed label as the anchor. A section gives results context and
# provides a destination when an option is currently hidden by its dependency.
CATALOG = {
    'general': (
        ('窗口与托盘', '关闭窗口时|隐藏后暂停播放|防熄屏'),
        ('设置界面', '设置卡片布局|设置页滚轮灵敏度'),
        ('直播快照', '自动复制到剪贴板|同时保存到文件'),
        ('B 站直播', 'B站亲密度任务|观看时长上报范围|自动停止上报|基础顺序|切换方式|优先上报主播'),
    ),
    'playback': (
        ('直播起播画质', '默认起播画质|按主副画面分别设置|主画面起播画质|副画面起播画质'),
        ('默认声音', '新建格子初始静音|格子初始音量|全屏时独享声音'),
        ('播放与解码', '直播源格式|本机解码方式|回放倍速档位|B 站直播默认开启自动追帧|无感切换'),
        ('滚轮音量控制', '悬停画面时滚轮调音量|直接滚动每格音量|组合键滚动每格音量'),
        ('音量均衡', '音量均衡（减小直播间音量差异）|参考预设|目标响度|最大放大|最大压低|压低时间（95%）|保持时间|恢复时间（95%）'),
    ),
    'wall': (
        ('画面显示', '内部无边界|外部无边界|视频适应'),
        ('格子交换', '交换时声音跟随主播|交换时画面弹幕跟随主播|独立弹幕栏跟随主播|画面内替换面板'),
        ('自定义布局', '切入自定义网格时沿用原布局|显示自定义网格拖动虚线|临时放大遵守比例锁定'),
        ('全屏行为', '点击全屏右上角 × 时'),
    ),
    'appearance': (
        ('主题与颜色', '界面主题|应用图标|主题色|自定义主题色'),
        ('字体与显示', '界面字体|界面字号'),
        ('视觉效果', '毛玻璃效果|底色不透明度|功能栏视觉效果|滑动分段指示器|禁用卡片与控件阴影'),
        ('控制栏', '使用透明控制栏|非全屏时自动收起控制栏|全屏时自动收起控制栏'),
        ('背景皮肤', '背景图库|打开素材目录|恢复默认背景|启用背景遮罩|背景遮罩|启用视频|分区美化'),
    ),
    'danmaku': (
        ('弹幕字体与记录', '弹幕字体|弹幕格字号|显示弹幕栏字号滑块|显示 B 站舰队标识|最多保留|进入直播间时加载历史弹幕|历史弹幕数量|显示历史弹幕分隔线|表情大小|联动调整|Emoji 和类 Emoji 表情大小'),
        ('B 站弹幕发送', '发送前自动佩戴本房粉丝牌'),
        ('混合弹幕', '显示消息来源的主播头像|按来源为发言者昵称着色'),
        ('弹幕浮窗', '浮出后原格子|关闭后保留直播格|浮窗毛玻璃|浮窗底色不透明度|浮窗弹幕发送栏'),
        ('画面弹幕', '弹幕随画面缩放|OBS 窗口采集兼容|返回默认'),
        ('画面拖入弹幕栏', '未关联主播时|已关联主播时'),
        ('屏蔽管理', '屏蔽词|屏蔽用户|B 站等级过滤|最低本房粉丝牌等级|隐藏未佩戴本房粉丝牌|最低直播荣耀等级'),
        ('特看筛选', '启用特看|共用规则|按主播设置|启用独立规则|特定用户|特看用户 UID|用户身份|主播|房管|舰长|提督|总督|本房间粉丝牌等级|荣耀等级'),
        ('醒目留言（SC）', '显示醒目留言|自动折叠|不透明度（当前布局）|大小（当前布局）|SC 随画面缩放|同步画面与弹幕栏的 SC 位置'),
        ('SC 抽屉', '启用 SC 抽屉|最大列数|每列最小宽度|最多显示|仅展开时保留过期 SC'),
        ('SC 显示时长', '¥2 档|¥30 档|¥50 档|¥100 档|¥500 档|¥1,000 档|¥2,000 档'),
    ),
    'recording': (
        ('录制行为', '格子录制按钮|录制时锁定可用最高分辨率|保存弹幕 XML|按时长分段|按大小分段'),
        ('录像文件与分段', '文件名模板|文件夹层级|文件名字段|标题变化时分段|排除标题关键词'),
        ('保存与空间', '录制历史|保存目录|磁盘空间警戒线'),
        ('本体录制与编码', '输出格式|编码方式|编码器|视频码率|帧率'),
        ('本体即时回放缓存', '回放缓存方式|内存 RAM|共享媒体缓存|全屏临时缓存|启用即时回放|关闭即时回放时自动保存|缓存范围|缓存格子上限|保留最近'),
    ),
    'notifications': (
        ('接收通知', '显示应用内通知|接收开播提醒|全屏时隐藏弹窗|B 站天选与红包提醒|使用 Windows 通知'),
        ('背景预览', '显示通知背景图|背景模糊强度'),
        ('停留方式', '软件和插件更新|置顶主播开播|其他主播开播|警告和失败提示|操作结果'),
    ),
    'shortcuts': (
        ('主窗口 · 画面与关注', '全屏查看|退出全屏|关闭直播格或弹幕格|弹幕输入|全部关注文件夹'),
        ('主窗口 · 播放控制', '静音|声音轮询|录制|截取直播画面|画面弹幕|单路声音'),
        ('主窗口 · 全屏音量', '全屏增大音量|全屏减小音量'),
        ('滚轮组合键', '滚轮增大音量|滚轮减小音量'),
        ('画中画快捷键', '画中画增大音量|画中画减小音量|画中画静音|画中画单路声音|退出画中画'),
        ('自定义布局 · 窗口快捷键', '等比放大直播格|等比缩小直播格|增加直播格高度|减少直播格高度|收缩弹幕格|延长弹幕格'),
        ('自由布局 · 绘制', '删除选中格子|删除选中格子（备用）|组合格子|解组|取消当前操作'),
    ),
    'streamer_defaults': (
        ('关注列表', '关注列表刷新间隔|自动切换紧凑列表|自动切换数量|全部展开后的收起方式'),
        ('关注卡片与预览', '关注栏直播预览|紧凑关注卡片显示背景图（Banner／封面）|显示 B 站 Logo'),
        ('添加主播', '添加主播'),
        ('已配置的主播', '合并相同配置|监控开播状态|开播时发送 Windows 通知|默认播放画质|默认音量|'
                       '自动录制策略|编辑计划|录制时发送 Windows 通知|录制画质|自动录制方式|开播自动缓存|直播回看|回放并回看'),
    ),
    'tray': (
        ('画面右键菜单', '|'.join(label for _key, label in MENU_ITEMS)),
        ('托盘菜单', '|'.join([*(label for _key, label in TRAY_MENU_ITEMS), '分路音量'])),
        ('输入框右键菜单', '|'.join(['输入框右键菜单', *(label for _, label in INPUT_ITEMS)])),
    ),
    'plugins': (
        ('已安装', '装载插件…'),
        ('插件商店', '刷新插件商店'),
        ('插件更新', '接收插件 Preview 更新'),
    ),
    'updates': (
        ('版本与更新', '自动检查更新|检查更新'),
    ),
    'storage': (
        ('数据目录', '打开数据目录|迁移数据目录…'),
        ('设置与关注备份', '导出设置与关注…|导入备份…'),
        ('直播快照', '截图保存目录|打开快照目录'),
        ('图片缓存', '主播头像|直播间封面'),
        ('其他缓存与历史日志', '弹幕表情|SC 头像|直播间横幅|插件商店目录|网页登录 HTTP 缓存|历史日志与崩溃转储'),
    ),
    'guide': (
        ('新手导览', '从头观看|快速设置'),
        ('最近更新', '最近更新'),
        ('功能标记', '功能标记|全部已读|重置已读'),
    ),
    'diagnostics': (
        ('描述问题', '发生时间|复现情况'),
        ('图片附件（可选）', '添加图片'),
        ('收集范围', '记录增强崩溃转储|本次包含已有内存转储'),
        ('补充现场（可选）', '文件夹现场|拖放记录|功能栏高亮'),
        ('保存位置', '导出诊断包'),
    ),
}


ALIASES = {
    '录制历史': '录像记录 重新导出 尝试恢复 中断恢复',
    '按时长分段': '自动分段 分钟',
    '按大小分段': '自动分段 文件大小 MB',
    '文件夹层级': '录制归档 子目录 分文件夹',
    '输入框右键菜单': '输入菜单 编辑菜单 置顶 图钉 排序 隐藏',
    '功能栏视觉效果': '神灯 侧栏动画 面板动效 设置窗口动画 展开 收起',
    '全屏时独享声音': '全屏独享 全屏静音',
    '视频适应': '黑边 填充',
    '内部无边界': '无边界布局 格子间距 格间距',
    '外部无边界': '无边界布局 外边距 四周留白 贴边',
    '本机解码方式': '硬解 软解',
    '设置页滚轮灵敏度': '滚轮速度 页面滚动速度',
    '关闭窗口时': '最小化 关闭软件 退出程序',
    'B站亲密度任务': 'B 站观看时长上报 亲密度 挂机',
    '基础顺序': '上墙先后 常看优先 即将完成优先 观看时长',
    '切换方式': '轮次完成 单个完成 观看时长',
    '优先上报主播': '优先名单 观看时长',
    '防熄屏': '屏幕常亮',
    '默认起播画质': '清晰度 分辨率',
    '无感切换': 'B 站直播 切换画质 无缝切换 全屏升档 刷新 重连',
    '参考预设': '音量均衡曲线',
    '显示 B 站舰队标识': '舰长 提督 总督 大航海 粉丝牌',
    '发送前自动佩戴本房粉丝牌': '自动换牌 自动戴牌 自动切换粉丝牌 自动更换粉丝牌',
    '进入直播间时加载历史弹幕': 'B 站 进房 历史弹幕 弹幕历史',
    '弹幕随画面缩放': '画面弹幕缩放曲线',
    'OBS 窗口采集兼容': 'OBS 窗口捕获 滚动弹幕 录屏 WGC',
    'SC 随画面缩放': 'SC 缩放曲线',
}


class SettingsCompleter(QCompleter):
    def pathFromIndex(self, index):
        # Selecting a result navigates; it does not autocomplete the query.
        return self.widget().text()


class SettingsSearch(QLineEdit):
    resultChosen = Signal(int, str, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName('Search')
        self.setAccessibleName('搜索设置项')
        self.setClearButtonEnabled(True)
        self.results = QStandardItemModel(self)
        completion = SettingsCompleter(self.results, self)
        completion.setCompletionMode(QCompleter.UnfilteredPopupCompletion)
        completion.setMaxVisibleItems(8)
        completion.popup().setStyleSheet('QListView::item { min-height: 28px; padding: 2px 8px; }')
        self.setCompleter(completion)
        completion.activated[QModelIndex].connect(self._choose)
        self.textChanged.connect(self._filter)

    def _filter(self, query):
        completion = self.completer()
        self.results.clear()
        query = query.strip()
        if not query or not self.hasFocus():
            completion.popup().hide()
            return
        matches = []
        for index, (key, page) in enumerate(SETTINGS_PAGES):
            for section, labels in CATALOG[key]:
                for label in labels.split('|'):
                    if matches_query(label, query):
                        matches.append((0 if label.casefold() == query.casefold() else 1,
                                        index, page, section, label))
                    elif label in ALIASES and matches_query(ALIASES[label], query):
                        matches.append((2, index, page, section, label))
                    elif (any(matches_text(label, term) for term in query.split())
                          and matches_query(f'{label} {section} {page}', query)):
                        matches.append((2, index, page, section, label))
        for _rank, index, page, section, label in sorted(matches, key=lambda match: match[0]):
            item = QStandardItem(f'{label}   ·   {page}' if section == label else
                                 f'{label}   ·   {page} › {section}')
            item.setData((index, section, label), Qt.UserRole)
            self.results.appendRow(item)
        if not matches:
            empty = QStandardItem('没有匹配的设置项')
            empty.setEnabled(False)
            self.results.appendRow(empty)
        width = max(self.width(), min(560, self.window().width() - 40))
        rect = self.rect()
        rect.setLeft(rect.right() - width + 1)
        completion.complete(rect)
        if matches:
            completion.popup().setCurrentIndex(completion.completionModel().index(0, 0))

    def _choose(self, index):
        target = index.data(Qt.UserRole)
        if target is not None:
            # Let QLineEdit finish processing the completer's activation first.
            QTimer.singleShot(0, self, lambda: self._open(target))

    def _open(self, target):
        self.clear()
        self.resultChosen.emit(*target)


class _SettingHighlight(QWidget):
    def __init__(self, target):
        super().__init__(target.parentWidget())
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(target.geometry().adjusted(-4, -2, 4, 2))
        self.show()
        QTimer.singleShot(2400, self, self.deleteLater)

    def paintEvent(self, event):
        from . import theme
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(theme.qcolor(theme.ACCENT), 1.5))
            painter.setBrush(theme.qcolor(theme.ACCENT_SOFT))
            painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 6, 6)


def reveal_setting(page, section, label):
    """Locate the live control after its page has been laid out."""
    if hasattr(page, 'reveal_guide_section'):
        page.reveal_guide_section(section)
    if hasattr(page, 'show_settings'):
        page.show_settings()
    tabs = page.findChildren(QTabWidget)
    for tab in tabs:
        for index in range(tab.count()):
            if tab.tabText(index) == section:
                tab.setCurrentIndex(index)
                page = tab.widget(index)
                break
    labels = page.findChildren(QLabel)
    heading = next((widget for widget in labels if widget.text() == section and widget.isVisible()), None)
    target = next((widget for widget in (*labels, *page.findChildren(QAbstractButton))
                   if widget.text() == label and widget.isVisible()), None)
    if target is None:
        target = next((widget for widget in page.findChildren(QWidget)
                       if widget.accessibleName() == label and widget.isVisible()), heading)
    if target is None:
        return
    _SettingHighlight(target)
    ancestor = target.parentWidget()
    while ancestor is not None:
        if isinstance(ancestor, QScrollArea):
            ancestor.ensureWidgetVisible(target, 0, ancestor.viewport().height() // 3)
        ancestor = ancestor.parentWidget()
    control = target.buddy() if isinstance(target, QLabel) else target
    if control is not None and control.isEnabled() and control.isVisible() and control.focusPolicy() != Qt.NoFocus:
        control.setFocus(Qt.OtherFocusReason)
