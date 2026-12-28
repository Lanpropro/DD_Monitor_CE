"""Proposed gallery variants. The application controls remain available under 看原样."""
from PySide6.QtCore import Qt, QRectF
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QLabel, QListWidget, QWidget

from ddm import config, theme
from ddm.settings_material import segment_motion_enabled
from ddm.ui import ScaleCurveControl, SegmentedControl
from ddm.ui.color_dialog import ColorBoard
from .bewly_buttons import Tool
from .bewly_catalog import Popup, compact_board, row, shortcut, stack
from .bewly_motion import Reveal, move, popover_shadow, tween
from .bewly_search import Search
from .review_menus import FollowMenu, MenuOrganizer


class Decoder(Popup):
    def __init__(self):
        options = QListWidget()
        options.setAccessibleName('本机解码方式')
        options.addItems([name for name, value in config.DECODE_MODES])
        options.setStyleSheet('QListWidget{border:none;background:transparent;outline:0;}'
                              'QListWidget::item{height:36px;padding:0 8px;border-radius:7px;}'
                              'QListWidget::item:hover{background:rgba(131,131,145,40);}'
                              'QListWidget::item:selected{background:rgba(0,161,214,36);color:'+theme.ACCENT+';}')
        options.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        options.setCurrentRow(0)
        super().__init__(15, options.item(0).text(), options, opened=False)
        self.options = options
        self.trigger.setFocusPolicy(Qt.StrongFocus)
        self.trigger.setAccessibleName('本机解码方式')
        self.trigger.setFixedWidth(230)
        self.trigger.move(12, 6)
        self.panel.setFixedSize(226, 20+38*options.count())
        self.panel.move(14, 52)
        self.setFixedSize(254, self.panel.height()+75)
        options.itemClicked.connect(self.choose)
        options.itemActivated.connect(self.choose)

    def open_panel(self):
        super().open_panel()
        self.options.setCurrentItem(self.options.findItems(self.trigger.text(), Qt.MatchExactly)[0])
        self.options.scrollToItem(self.options.currentItem())
        self.options.setFocus()

    def choose(self, item):
        self.trigger.setText(item.text())
        self.close_panel()
        self.trigger.setFocus()


class Colors(QWidget):
    def __init__(self, palette):
        super().__init__()
        self.setFixedSize(308, 292)
        self.palette = palette
        if palette:
            from ddm.settings_theme_editor import SettingsThemeEditor
            self.editor = SettingsThemeEditor(dict(config.DEFAULT_SETTINGS), self)
            self.editor.hide()
            self.trigger = self.editor.swatch_palette
            self.trigger.selected.disconnect(self.editor._choose_accent)
            self.trigger.selected.connect(self.pick)
            self.board = self.editor.color_board
            self.current = QColor(theme.ACCENT)
        else:
            from ddm.video_danmaku_settings import VideoDanmakuSettings
            self.editor = VideoDanmakuSettings()
            self.editor.setParent(self, Qt.Widget)
            self.editor.hide()
            self.editor.apply_settings(dict(config.DEFAULT_SETTINGS))
            self.current = QColor(self.editor.color_button.text())
            self.trigger = self.editor.color_button
            self.trigger.clicked.disconnect(self.editor._choose_color)
            self.trigger.clicked.connect(lambda: self.pick('custom', False))
            self.board = ColorBoard(self.current, compact=True)
        self.trigger.setParent(self)
        self.trigger.adjustSize()
        self.trigger.move((self.width()-self.trigger.width())//2, 8)
        self.trigger.show()
        self.board.setParent(self)
        compact_board(self.board)
        self.board.setFixedWidth(304)
        self.board.move(2, 62)
        self.board.adjustSize()
        self.board.colorChanged.connect(self.change)
        self.board.validityChanged.connect(lambda _: self.board.adjustSize())
        self.effect = Reveal(self.board, 150, .96, -4, origin=(1, 0))

    def pick(self, key, pointer):
        opened = key == 'custom' and not self.effect.open
        if self.palette:
            self.trigger.set_current(key, animate=pointer and segment_motion_enabled(self.trigger))
            if key != 'custom':
                self.current = QColor(key or theme.ACCENT)
        if opened:
            self.board.setCurrentColor(self.current)
        self.effect.show_panel(opened)

    def change(self, color):
        self.current = color
        if self.palette:
            self.trigger.buttons['custom'].setToolTip(color.name().upper())
        else:
            self.editor.apply_settings({'video_danmaku_color': color.name()})

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.effect.show_panel(False)
        else:
            super().keyPressEvent(event)


class RoomSearch(Search):
    def __init__(self):
        super().__init__(17)
        self.setFixedSize(306, 224)
        self.bar.translate(-17, 0)
        for item in (self.edit, self.clear_button):
            item.move(item.x()-17, item.y())
        self.edit.setAccessibleName('关注搜索框')
        self.edit.setPlaceholderText('搜索主播 / 房间号 / 标题')

    def choose(self, value, *, keyboard=False):
        super().choose(value, keyboard=keyboard)
        self.edit.setText(value)

    def settings_results(self, query):
        rooms = [('小岚', '10001 · 午后直播'), ('阿海', '10002 · 城市漫步'), ('星河', '10003 · 夜间直播')]
        return [r for r in rooms if query.casefold() in ''.join(r).casefold()], '没有匹配的直播间'


def shortcut_row():
    from .bewly_surfaces import Shortcut
    keys = shortcut('M')
    keys.findChild(Shortcut).RESERVED = frozenset()
    return row(QLabel('静音'), keys)


def directory():
    from ddm.settings_recording import RecordingSettingsPage
    page = RecordingSettingsPage(dict(config.DEFAULT_SETTINGS))
    page.browse.clicked.disconnect(page._browse)
    page.directory.setEnabled(True)
    page.browse.setEnabled(True)
    page.directory.setClearButtonEnabled(True)
    page.directory.setText('C:/示例/录制')
    page.directory.setCursorPosition(0)
    choices = QListWidget()
    choices.addItems(['C:/示例/录制', 'D:/直播存档', 'D:/视频/临时录制'])
    choices.setAccessibleName('示例目录')
    choices.setFixedHeight(124)
    choices.setCurrentRow(0)
    sample = stack(row(page.directory, page.browse), choices)
    sample.layout().addStretch()
    sample.setFixedSize(396, 184)
    sample._gallery_owner = page
    effect = Reveal(choices, 150, .96, -4, origin=(1, 0))

    def choose(item):
        page.directory.setText(item.text())
        effect.show_panel(False)

    choices.itemClicked.connect(choose)
    choices.itemActivated.connect(choose)
    page.browse.clicked.connect(lambda: effect.show_panel(not effect.open))
    return sample


class AvatarStrip(QWidget):
    def __init__(self):
        super().__init__()
        from .controls import extra
        self.strip = extra('avatar-strip')
        self.strip.setParent(self)
        self.strip.move(8, 8)
        self.strip.roomClicked.connect(self.select)
        self.setFixedSize(self.strip.width()+16, self.strip.height()+16)
        self.ring = QWidget(self)
        self.ring.setAttribute(Qt.WA_TransparentForMouseEvents)
        side = self.strip.AVATAR+8
        self.ring.setFixedSize(side, side)
        self.ring.setStyleSheet(f'border:2px solid {theme.ACCENT};border-radius:{side//2}px;background:transparent;')
        self.ring.hide()

    def select(self, key):
        avatar = self.strip._avatars[key]
        self.ring.move(self.strip.pos()+avatar.pos()-self.ring.rect().center()+avatar.rect().center())
        self.ring.show()


class FollowCard(QWidget):
    def __init__(self):
        from .surfaces import following
        super().__init__()
        from .bewly_media import landscape
        self.card = following('follow-card')
        self.card.thumb.set_cover(landscape(520, 268))
        self.card.set_room_avatar(landscape(96, 96))
        self.card.setParent(self)
        self.card.adjustSize()
        self.card.setFixedSize(260, max(116, self.card.sizeHint().height()))
        self.card.move(16, 16)
        self.card.set_selected(False)
        self.card.setStyleSheet('#NavItem {border: 1px solid transparent;} #NavItem:hover {border-color: '+theme.ACCENT+';}')
        self.card.checkedChanged.connect(lambda: self.card.set_selected(self.card.check.isChecked()))
        self.setFixedSize(292, self.card.height()+36)
        self.lift = tween(self, 300, self.position, 'press')
        self.lift.setEndValue(0.)

    def position(self, value):
        self.card.move(16, 16-round(value*2))
        self.update()

    def enterEvent(self, event):
        move(self.lift, 1)

    def leaveEvent(self, event):
        move(self.lift, 0)

    def paintEvent(self, event):
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setOpacity(self.lift.currentValue())
            painter.setPen(Qt.NoPen)
            popover_shadow(painter, QRectF(self.card.geometry()), 12)


class StreamState(QWidget):
    def __init__(self):
        super().__init__()
        from ddm.playback_badges import LoadingIndicator
        self.setFixedSize(232, 126)
        self.mode = SegmentedControl([('connect', '连接中'), ('buffer', '缓冲中')], 'connect', self)
        self.mode.adjustSize()
        self.mode.move((self.width()-self.mode.width())//2, 4)
        self.badge = LoadingIndicator(self)
        self.badge.hide()
        self.badge._movie.frameChanged.connect(self.update)
        self.mode.valueChanged.connect(self.select)

    def select(self, key):
        self.badge.set_text('连接中…' if key == 'connect' else '缓冲中…')
        self.update()

    def showEvent(self, event):
        self.badge.refresh_theme()
        self.badge._movie.start()

    def hideEvent(self, event):
        self.badge._movie.stop()

    def paintEvent(self, event):
        # Draw the real badge without creating a separate native video overlay.
        with QPainter(self) as p:
            p.translate((self.width()-self.badge.width())//2, 62)
            self.badge._render_badge(p)


def curve():
    control = ScaleCurveControl()
    control.graph.setFixedHeight(192)
    control.setFixedSize(362, 272)
    return control


def reconnect():
    button = Tool('refresh', '重新连接', 'float')
    sample = row(button)
    sample.layout().setContentsMargins(12, 12, 12, 12)
    return sample


TRIALS = {
    'decoder': '展开选择解码方式，Esc 取消。仅演示开合动效。',
    'palette': '点击彩色圆点展开或收起，选择预设或输入自定义颜色。仅影响试样。',
    'danmaku-color': '点击按钮展开或收起，拖动选色或输入 RGB、HEX。仅影响试样。',
    'room-search': '输入小岚、房间号或直播标题试用，方向键选择，回车确认。',
    'shortcut-edit': '点击编辑录入静音快捷键，Esc 取消。仅修改示例。',
    'record-path': '可编辑路径，浏览仅提供示例目录，不访问磁盘。',
    'reconnect': '悬停放大，点击演示重连反馈，不连接直播间。',
    'sidebar-menu': '点击或使用上下键选择，回车确认，Esc 返回。仅操作示例菜单。',
    'avatar-strip': '点击头像切换选中外圈。',
    'stream-state': '切换连接与缓冲状态。使用本体加载动画，不播放直播。',
    'scale-curve': '拖动调整缩放，点击线段加点，右键删除可编辑点。',
    'follow-card': '悬停轻抬卡片，点击切换选中状态。',
    'menu-order': '筛选后仅调整匹配项之间的顺序，预览显示全部已启用项。仅修改示例。',
}


def trial(key):
    return {
        'decoder': Decoder, 'palette': lambda: Colors(True), 'danmaku-color': lambda: Colors(False),
        'room-search': RoomSearch, 'shortcut-edit': shortcut_row, 'record-path': directory,
        'reconnect': reconnect, 'sidebar-menu': FollowMenu, 'avatar-strip': AvatarStrip,
        'stream-state': StreamState, 'scale-curve': curve, 'follow-card': FollowCard,
        'menu-order': MenuOrganizer,
    }[key]()
