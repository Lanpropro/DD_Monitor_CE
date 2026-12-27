"""Browse the bundled playback icons without accessing any playback services."""
from PySide6.QtCore import Qt, QRectF, QSize, Signal
from PySide6.QtGui import QPainter, QPen
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QStyle, QStyledItemDelegate,
                               QVBoxLayout, QWidget)

from ddm import theme
from ddm.ui import ActionButton
from .lucide_bar import icon_renderer


ICONS = {
    'play': ('继续播放', '播放格暂停后，点击继续播放。'),
    'pause': ('暂停播放', '播放时点击暂停，再次点击恢复。'),
    'volume-1': ('低音量', '音量在 1 至 49 之间，扬声器显示一道声波。'),
    'volume-2': ('高音量', '音量达到 50 或更高，扬声器显示两道声波。'),
    'volume-x': ('静音', '音量为零或点击静音后显示。再次点击可取消静音。'),
    'history': ('直播回看', '从播放格底栏进入直播回看。试样不加载视频。'),
    'message-square-text': ('弹幕已开启', '显示画面弹幕时使用，点击可关闭弹幕。'),
    'message-square-off': ('弹幕已关闭', '隐藏画面弹幕后使用，点击可重新开启。'),
    'settings': ('弹幕设置', '播放格底栏的齿轮按钮，位于弹幕开关旁。'),
    'scissors': ('保存回放片段', '开启即时回放（IR）后出现剪刀按钮，点击模拟保存最近的片段。'),
    'maximize': ('进入全屏', '窗口模式下显示，点击切换全屏按钮状态。'),
    'minimize': ('退出全屏', '全屏状态下显示，点击恢复窗口模式。'),
    'refresh-cw': ('重新连接', '播放格右上角的刷新按钮，用于重连直播流。'),
    'x': ('关闭画面', '播放格右上角的关闭按钮，用于移除当前画面。'),
}


class IconGrid(QListWidget):
    def resizeEvent(self, event):
        super().resizeEvent(event)
        # IconMode reserves the scroll bar extent when wrapping items.
        width = max(1, self.contentsRect().width() - self.verticalScrollBar().sizeHint().width() - 2)
        columns = max(1, width // 150)
        size = QSize(width // columns, 124)
        if self.gridSize() != size:
            self.setGridSize(size)


class IconDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        return self.parent().grid.gridSize()

    def paint(self, painter, option, index):
        key = index.data(Qt.UserRole)
        selected = bool(option.state & QStyle.State_Selected)
        hover = bool(option.state & QStyle.State_MouseOver)
        focus = bool(option.state & QStyle.State_HasFocus)
        rect = QRectF(option.rect).adjusted(5, 5, -5, -5)
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(theme.qcolor(theme.ACCENT_SOFT if selected else
                                      theme.CONTENT_HOVER if hover else theme.BG))
        painter.setPen(QPen(theme.qcolor(theme.ACCENT if selected or focus else theme.BORDER), 1))
        painter.drawRoundedRect(rect, 12, 12)
        ink = theme.ACCENT if selected else theme.TEXT1
        self.parent().renderers[key, ink].render(painter, QRectF(rect.center().x()-13, rect.y()+18, 26, 26))
        painter.setPen(theme.qcolor(ink))
        painter.drawText(rect.adjusted(0, 49, 0, -30), Qt.AlignCenter, ICONS[key][0])
        font = option.font
        font.setPixelSize(11)
        painter.setFont(font)
        painter.setPen(theme.qcolor(theme.TEXT2))
        painter.drawText(rect.adjusted(0, 73, 0, -12), Qt.AlignCenter, key)
        painter.restore()


class Sizes(QWidget):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedHeight(174)
        self.renderer = None

    def paintEvent(self, event):
        if not self.renderer:
            return
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.qcolor(theme.BG))
            painter.drawRoundedRect(QRectF(0, 0, self.width(), 92), 12, 12)
            self.renderer.render(painter, QRectF(self.width()/2 - 26, 20, 52, 52))
            painter.translate(0, 96)
            painter.setPen(theme.qcolor(theme.TEXT2))
            for i, size in enumerate((16, 20, 24, 32)):
                center = self.width() * (i + .5) / 4
                self.renderer.render(painter, QRectF(center-size/2, 25-size/2, size, size))
                painter.drawText(QRectF(center-30, 52, 60, 22), Qt.AlignCenter, f'{size} px')


class IconLibrary(QWidget):
    compareRequested = Signal(str)

    def __init__(self):
        super().__init__()
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(14)
        catalog = QFrame(objectName='panel')
        layout.addWidget(catalog, 1)
        left = QVBoxLayout(catalog)
        left.setContentsMargins(16, 16, 16, 16)
        top = QHBoxLayout()
        left.addLayout(top)
        top.addWidget(QLabel('Lucide', objectName='SettingsTitle'))
        self.count = QLabel(objectName='count')
        top.addWidget(self.count)
        self.search = QLineEdit()
        self.search.setAccessibleName('搜索图标')
        self.search.setPlaceholderText('搜索名称或用途，如 volume、静音、回放')
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumWidth(315)
        top.addWidget(self.search, 1)
        self.grid = IconGrid()
        self.grid.setStyleSheet('QListWidget { background: transparent; border: none; padding: 0; }')
        self.grid.setAccessibleName('Lucide 控制栏图标')
        self.grid.setGridSize(QSize(150, 124))
        self.grid.setViewMode(QListView.IconMode)
        self.grid.setMovement(QListView.Static)
        self.grid.setResizeMode(QListView.Adjust)
        self.grid.setMouseTracking(True)
        self.grid.setFrameShape(QFrame.NoFrame)
        self.grid.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.grid.setVerticalScrollMode(QListView.ScrollPerPixel)
        self.grid.setItemDelegate(IconDelegate(self))
        left.addWidget(self.grid, 1)
        self.empty = QLabel('没有匹配的图标，试试其他名称或用途。')
        self.empty.setAlignment(Qt.AlignCenter)
        left.addWidget(self.empty, 1)

        detail = QFrame(objectName='panel')
        detail.setFixedWidth(302)
        layout.addWidget(detail)
        self.detail = detail
        right = QVBoxLayout(detail)
        right.setContentsMargins(22, 22, 22, 18)
        right.setSpacing(12)
        self.title = QLabel(objectName='SettingsTitle')
        self.filename = QLabel(objectName='SettingsHint')
        self.filename.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.sizes = Sizes(detail)
        self.usage = QLabel()
        self.usage.setWordWrap(True)
        self.compare = ActionButton('查看控制栏对照')
        self.compare.setObjectName('PrimaryButton')
        for item in (self.title, self.filename, self.sizes, QLabel('控件库  /  播放格', objectName='h2'),
                     self.usage, self.compare):
            right.addWidget(item)
        right.addStretch()
        note = QLabel('仅在试样中展示，正式界面保持原样。', objectName='hint')
        note.setWordWrap(True)
        right.addWidget(note)
        right.addWidget(QLabel('Lucide  ·  ISC / MIT', objectName='SettingsHint'))
        self.key = 'play'
        self.renderers = {}
        self.grid.currentItemChanged.connect(self.select)
        self.grid.itemActivated.connect(lambda item: self.compareRequested.emit(item.data(Qt.UserRole)))
        self.compare.clicked.connect(lambda: self.compareRequested.emit(self.key))
        self.search.textChanged.connect(self.filter)
        self.search.returnPressed.connect(self.grid.setFocus)
        self.refresh_theme()
        self.filter('')

    def refresh_theme(self):
        for renderer in self.renderers.values():
            renderer.deleteLater()
        self.renderers = {(name, color): icon_renderer(name, color, self)
                          for name in ICONS for color in (theme.TEXT1, theme.ACCENT)}
        self.sizes.renderer = self.renderers[self.key, theme.TEXT1]
        self.sizes.update()
        self.grid.viewport().update()

    def filter(self, query):
        words = query.casefold().split()
        exact = query.strip().casefold().removesuffix('.svg')
        preferred = exact if exact in ICONS else self.key
        self.grid.clear()
        current = None
        for key, (name, usage) in ICONS.items():
            if not all(word in f'{key}.svg {name} {usage} Lucide'.casefold() for word in words):
                continue
            item = QListWidgetItem(f'{name} {key}')
            item.setData(Qt.UserRole, key)
            item.setToolTip(usage)
            self.grid.addItem(item)
            if key == preferred:
                current = item
        count = self.grid.count()
        self.count.setText(f'{count} / {len(ICONS)}')
        self.empty.setVisible(not count)
        self.grid.setVisible(bool(count))
        self.detail.setVisible(bool(count))
        if count:
            self.grid.setCurrentItem(current or self.grid.item(0))

    def select(self, item):
        if item is None:
            return
        self.key = item.data(Qt.UserRole)
        self.title.setText(ICONS[self.key][0])
        self.filename.setText(self.key + '.svg')
        self.usage.setText(ICONS[self.key][1])
        self.sizes.renderer = self.renderers[self.key, theme.TEXT1]
        self.sizes.update()
