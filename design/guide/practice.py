"""只在导览期间显示的本地练习卡片和播放格，不注册到关注、播放或存储服务。"""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QVBoxLayout, QWidget

from ddm.sidebar_item import NavItem
from ddm.tile_widgets import Tile
from .qt_art import landscape


class PracticeRooms(QWidget):
    def __init__(self, guide):
        bar = guide.host.sidebar
        super().__init__(bar.scroll.parentWidget())
        self.guide = guide
        self.wall = guide.host.wall
        self.cards = []
        self.players = {}
        self.zoom = None
        self.press = None
        column = self.parentWidget().layout()
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(5)
        title = QLabel('导览练习 · 退出后自动移除', objectName='SectionLabel')
        title.setVisible(not bar.collapsed)
        box.addWidget(title)
        for i, name in enumerate(('晴山', '晚霞')):
            cover = QPixmap(640, 360)
            cover.fill(Qt.transparent)
            with QPainter(cover) as painter:
                painter.setRenderHint(QPainter.Antialiasing)
                landscape(painter, cover.rect(), i, 0)
            room = dict(room_id=f'guide-{i}', uname=name + ' · 虚拟主播', live=True,
                        title='本地练习', cover=cover, video_danmaku_enabled=False)
            card = NavItem(room, i, self)
            card.set_card_mode(False)
            card.set_room_avatar(cover.copy(140, 0, 360, 360))
            card.set_compact(bar.collapsed)
            card.setToolTip(name + ' · 导览练习')
            card.setContextMenuPolicy(Qt.PreventContextMenu)
            card.installEventFilter(self)
            card.addRequested.connect(lambda _room, item=card: self.place(item))
            box.addWidget(card)
            self.cards.append(card)
        column.insertWidget(column.indexOf(bar.scroll), self)
        self.show()
        column.activate()

    def slots(self):
        return [tile for tile in self.wall.visible_tiles() if not tile.room.get('room_id') and not tile._player_active]

    def instruction(self, page, default):
        if page == 'panel':
            return '虚拟主播没有真实弹幕来源。以后可以右键空格，选择「切换为弹幕」，再选择墙上的主播。'
        if page in ('split', 'divider'):
            return default
        slots = self.slots()
        if not slots:
            return '画面墙没有空位。练习不会替换已有画面，可以直接点「下一步」。'
        if page in ('double', 'drag'):
            if len(self.players) == len(slots):
                return '练习画面已上墙，暂时没有其他空位。点击「下一步」继续。'
            if page == 'double':
                return ('练习画面已上墙。点「下一步」，试着把另一张卡片拖到指定位置。' if self.players else
                        '现在没人开播。双击关注栏里的任一虚拟主播，试着把练习画面放到空格里。退出导览后会自动移除。')
            if len(self.players) == len(self.cards):
                return '两位虚拟主播都已上墙。你也可以把其中一张卡片拖到其他空格，调整画面的位置。'
            return '按住虚拟主播卡片，拖到想看的空格后松开。已上墙的虚拟主播也可以拖到其他空格。'
        if not self.players:
            return '先双击关注栏里的虚拟主播，将练习画面放到空格里。也可以直接点「下一步」。'
        if page == 'volume':
            return '试着拖动音量滑块，或点扬声器切换静音。练习画面没有声音，不会改变真实直播的音量。'
        if page == 'full':
            return '点右下角的全屏按钮将练习画面放大到画面墙，再点一次退出。点右上角的 × 可以关闭练习画面。'
        return default

    def place(self, card, target=None):
        slots = self.slots()
        source = next((s for s, player in self.players.items() if player.card is card), None)
        if target is None:
            if source is not None:
                return
            target = next((s for s in slots if s not in self.players), None)
        if target not in slots or target is source:
            return
        if source is not None:
            player = self.players.pop(source)
            if target in self.players:
                self.players[source] = self.players[target]
        else:
            if target in self.players:
                return
            player = Tile(card.room, self.wall)
            player.card = card
            player.setMinimumSize(0, 0)
            player.setContextMenuPolicy(Qt.PreventContextMenu)
            for button in (player.recording_button, player.quality_button, player.danmaku_settings_button):
                button.setEnabled(False)
            player.video.installEventFilter(self)
            player.pauseToggled.connect(lambda: player.set_paused(not player.paused))
            player.reloadRequested.connect(lambda: player.set_paused(False))
            player.closeRequested.connect(lambda: self.remove(player))
            player.fullscreenRequested.connect(self.toggle_zoom)
            player.video_danmaku.set_active(True)
            player.videoDanmakuChanged.connect(
                lambda enabled: enabled and player.video_danmaku.add_event({'text': '这是一条练习弹幕'}))
            card.set_on_wall(True)
        self.players[target] = player
        self.guide.refresh_targets()

    def remove(self, player):
        slot = next(s for s, p in self.players.items() if p is player)
        self.players.pop(slot)
        if self.zoom is player:
            self.zoom = None
        player.card.set_on_wall(False)
        player.hide()
        player.deleteLater()

    def toggle_zoom(self, player):
        self.zoom = None if self.zoom else player
        self.guide.refresh_targets()

    def sync(self):
        # 布局切换只重排临时播放格，绝不占用真实房间或弹幕格。
        slots = self.slots()
        for slot, player in list(self.players.items()):
            if slot not in slots:
                free = next((s for s in slots if s not in self.players), None)
                if free is None:
                    self.remove(player)
                    continue
                self.players[free] = self.players.pop(slot)
                slot = free
            if self.zoom and self.zoom is not player:
                player.hide()
                continue
            rect = self.wall.rect() if self.zoom else slot.geometry()
            if player.isHidden() or player.geometry() != rect:
                player.setGeometry(rect)
                player.show()
                player.raise_()

    def eventFilter(self, watched, event):
        # 只按真实鼠标按下、拖动、松开的位置练习，不发送宿主的房间拖放消息。
        kind = event.type()
        if kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.press = event.globalPosition().toPoint()
            return True
        if self.press is None or kind not in (QEvent.MouseMove, QEvent.MouseButtonRelease):
            return False
        point = event.globalPosition().toPoint()
        dragged = (point - self.press).manhattanLength() >= QApplication.startDragDistance()
        if kind == QEvent.MouseMove:
            if dragged:
                watched.setCursor(Qt.ClosedHandCursor)
            return True
        self.press = None
        watched.setCursor(Qt.PointingHandCursor)
        if dragged and self.zoom is None:
            card = watched if watched in self.cards else watched.parentWidget().card
            for slot in self.slots():
                if slot.rect().contains(slot.mapFromGlobal(point)):
                    self.place(card, slot)
                    break
        return True

    def dispose(self):
        for player in list(self.players.values()):
            self.remove(player)
        self.hide()
        self.deleteLater()
