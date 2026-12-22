"""Qt sample data and isolated hosts. No players, network or account state."""
from types import SimpleNamespace

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, QEasingCurve
from PySide6.QtGui import QColor, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QLabel, QWidget

from ddm import motion, motion_profile, panel_motion, settings_genie, theme, theme_transition
from dev.control_library import build


PANEL_SOURCES = {
    'layout': 'layout-picker', 'functions': 'function-hub', 'notifications': 'notices',
    'monitor': 'monitor-panel', 'add': 'room-add', 'remove': 'wall-remove',
    'replace': 'replace-room', 'pip': 'pip-composer', 'replay': 'replay-panel',
}


def capture(key, width=390, height=280):
    """Feed the motion renderer the same pixels as the native gallery."""
    widget = build(key)
    if widget.property('readOnlySample'):
        image = widget.pixmap()
    else:
        widget.ensurePolished()
        widget.adjustSize()
        image = widget.grab()
    widget.deleteLater()
    ratio = image.devicePixelRatio()
    if image.width() > width * ratio or image.height() > height * ratio:
        image = image.scaled(round(width*ratio), round(height*ratio),
                             Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return image


def prepare_themes():
    # Capture before opening the lab so a ripple never changes the user's workspace.
    app = QApplication.instance()
    if hasattr(app, '_gallery_themes'):
        return
    original = theme.mode()
    app._gallery_themes = {}
    try:
        for light in (True, False):
            theme.apply('light' if light else 'dark')
            app._gallery_themes[light] = capture('appearance-page')
    finally:
        theme.apply(original)


def sample_notice(parent):
    from ddm.notification_center import NoticeEntry, NoticeRow
    row = NoticeRow(NoticeEntry('直播间已更新，点击查看详情', 'info', '20:15'), parent)
    row.resize(340, 114)
    return row


class Sample(QWidget):
    """Logical 420 × 320 scene. Each side owns separate Qt widgets and animation state."""
    def __init__(self, scene, light, source=None):
        super().__init__()
        self.setFixedSize(420, 320)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.scene = scene
        self.source = source
        self.light = light
        self.t = 0.
        self.values = motion_profile.DEFAULTS[scene]
        self.subject = None
        if scene in PANEL_SOURCES:
            self.image = capture(PANEL_SOURCES[scene])
        elif scene in ('genie', 'theme'):
            prepare_themes()
            samples = QApplication.instance()._gallery_themes
            self.image = samples[light]
            if scene == 'theme':
                self.other = samples[not light]
        elif scene == 'paper':
            row = sample_notice(self)
            self.image = row.grab()
            row.deleteLater()
        elif scene == 'page':
            self.image = capture('settings-material')
        elif scene == 'tabs':
            self.image = capture('plugin-tabs')
        elif scene in ('dialog', 'menu', 'notice'):
            self.image = capture({'dialog':'close-choice', 'menu':'sidebar-menu', 'notice':'update-notice'}[scene])
        elif scene in ('alert', 'dismiss', 'sc', 'drawer'):
            self.make_message()
        elif scene in ('rows', 'swap', 'bar', 'tools', 'picker', 'rail'):
            self.make_layout()
        else:
            self.make_control()

    def center(self, widget):
        widget.setParent(self)
        widget.ensurePolished()
        widget.adjustSize()
        widget.move((420-widget.width())//2, (320-widget.height())//2)
        widget.show()
        return widget

    def make_message(self):
        if self.scene == 'alert':
            from ddm.live_alert import LiveAlert
            badge = QLabel('  直播中  ', self, alignment=Qt.AlignCenter)
            badge.setGeometry(164, 211, 92, 34)
            badge.setObjectName('PrimaryButton')
            self.subject = LiveAlert(self)
            self.subject.play(badge.geometry())
            self.subject._timer.stop()
        elif self.scene == 'dismiss':
            self.subject = sample_notice(self)
            self.subject.move(40, 40)
            self.subject._paper = self.subject.grab()
            self.subject._collapse_height = self.subject.height()
            for child in self.subject.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
                child.hide()
            self.second = sample_notice(self)
            self.second.move(40, 166)
        elif self.scene == 'sc':
            from ddm.super_chat_widgets import SuperChatStack
            self.subject = SuperChatStack(self)
            self.subject.setGeometry(60, 90, 300, 162)
            self.subject.set_events([dict(id='1', uname='星空电台', price=30,
                                          message='今晚也一起看直播！', end_time=4102444800)])
            self.subject.presentation.entrance.stop()
        else:
            from ddm.super_chat_drawer import SuperChatDrawer
            self.header, self.composer_bar = QWidget(self), QWidget(self)
            self.header.setFixedHeight(30)
            self.composer_bar.hide()
            self.subject = SuperChatDrawer(self, self.header)
            self.subject.room_id = '1'
            self.subject.setFixedWidth(350)
            self.subject.move(35, 56)

    def make_control(self):
        key = self.scene
        defaults = {'switch':'preview', 'segment':'collapse', 'palette':'palette',
                    'stepper':'interval', 'press':'pause', 'reload':'reconnect'}
        if key in defaults:
            if key == 'segment':
                self.setProperty('settings_segment_motion', True)
            group = self.center(build(self.source or defaults[key]))
            owner = getattr(group, '_gallery_owner', None)
            if owner is not None:
                owner.setParent(self)
                owner.hide()
            self.subject = group.layout().itemAt(0).widget()
            return
        elif key in ('follow', 'plus'):
            from ddm.sidebar_navigation import AddRoomButton, NavigationButton
            from ddm.dock_feedback import HOVER_POSES
            widget = AddRoomButton(self) if key == 'plus' else NavigationButton('关注', 'follow')
            widget.set_navigation_mode(True)
            widget._dock_feedback._poses = HOVER_POSES['follow']
        elif key == 'cache':
            from ddm.cache_settings import CacheRefreshButton
            widget = CacheRefreshButton()
            widget.set_refreshing(True)
        elif key == 'refresh':
            from importlib.util import find_spec
            if find_spec('ddm.plugin_action_ui'):
                from ddm.plugin_action_ui import PluginRefreshButton
                widget = PluginRefreshButton()
                widget.setText('刷新中…')
            else:
                from ddm.playback_controls import RefreshButton
                widget = RefreshButton()
        else:
            raise KeyError(key)
        self.subject = self.center(widget)

    def make_layout(self):
        if self.scene == 'rail':
            from ddm.settings_navigation import SettingsNavigation
            self.subject = SettingsNavigation([('general','常规'), ('appearance','外观'), ('playback','播放')], self)
            self.subject.search.hide()
            self.subject.move(30, 18)
            self.subject.setFixedHeight(284)
            self.body = QLabel(self)
            self.body.setPixmap(capture('settings-material', 198, 262))
            self.body.setAlignment(Qt.AlignCenter)
        elif self.scene == 'tools':
            from ddm.free_layout_tools import DrawingDrawer
            orientation = SimpleNamespace(portrait=False)
            self.host = SimpleNamespace(sidebar=SimpleNamespace(
                presentation_control=SimpleNamespace(orientation=orientation)))
            self.subject = DrawingDrawer(self, build('drawing'))
            self.subject.show()
        elif self.scene == 'bar':
            from ddm.tile_controls import TileControls, TILE_BAR_HEIGHT
            self.bottom = QLabel(self)
            self.bottom.resize(420, TILE_BAR_HEIGHT)
            self.bottom.setPixmap(capture('tile-bar', 420, TILE_BAR_HEIGHT))
            self.bottom.setAlignment(Qt.AlignCenter)
            self.bottom.timeline_height = 0
            self.bottom.qt_composited = False
            self.bottom.set_tile_geometry = self.bottom.setGeometry
            self._bar_target = 0.
            self.video_caption = None
            self.subject = TileControls(self)
        elif self.scene == 'picker':
            from ddm.pane_source_picker import SourceAvatar, SourcePicker
            self.avatars = []
            for i, color in enumerate(['#4379dd','#469386','#a87348','#8b68b5','#be6d85']):
                pixmap = QPixmap(26, 26)
                pixmap.fill(QColor(color))
                avatar = SourceAvatar(self)
                avatar.sync(str(i+1), i, str(i+1), pixmap)
                self.avatars.append(avatar)
            self.step = SourcePicker.STEP
        else:
            self.items = []
            titles = ['星空电台','夏日放映室','夜间自习室','音乐现场']
            for i, title in enumerate(titles[:3 if self.scene=='rows' else 4]):
                if self.scene == 'rows':
                    from ddm.sidebar_item import NavItem
                    item = NavItem(dict(room_id=str(10001+i), uname=title, title='直播中', live=True), i, self)
                    item.set_card_mode(False)
                else:
                    item = QLabel(title, self, alignment=Qt.AlignCenter)
                    item.setStyleSheet('background:'+['#30509a','#2c5269','#21766a','#6247ad'][i]+
                                       ';color:white;border-radius:10px;font-size:14px')
                self.items.append(item)
            if self.scene == 'rows':
                from ddm.row_motion import glide_to
                self._animation_clock = QTimer(self)
                self._animations, self._animation_started = {}, {}
                for i, row in enumerate(self.items):
                    row.setGeometry(55, 60+70*i, 310, 58)
                    glide_to(self, row, 55, 60+70*((i+1)%3), True)
                self._animation_clock.stop()

    def seek(self, t, values):
        self.t, self.values = t, values
        key, w = self.scene, self.subject
        if key == 'switch':
            w._set_position(t)
        elif key == 'segment':
            rects = w._segment_rects()
            if len(rects) >= 2:
                rect = QRectF(next(iter(rects.values())))
                end = next(reversed(rects.values()))
                rect.moveLeft(rect.left() + (end.left()-rect.left())*t)
                rect.setWidth(rect.width()+(end.width()-rect.width())*t)
                w._selection._draw(rect)
        elif key == 'rail':
            w._set_width(w.COMPACT_WIDTH+(w.EXPANDED_WIDTH-w.COMPACT_WIDTH)*t)
            self.body.setGeometry(40+w.width(), 26, 346-w.width(), 268)
        elif key == 'palette':
            colors = [k for k in w.buttons if k != 'custom']
            first, last = w._center(colors[0]), w._center(colors[-1])
            w._move_ring(first+(last-first)*t)
        elif key == 'stepper':
            w._set_hover(t)
        elif key == 'plus':
            w._set_angle(w._OPEN_ANGLE*t)
        elif key == 'press':
            w._set_press_scale(1-(1-values['scale']/100)*t)
        elif key == 'reload':
            w._spin_frame(t*360)
        elif key == 'cache':
            w.arc = values['arc']
            w._spin.stop()
            w._spin.setCurrentTime(round(t*w._spin.duration()))
            w.update()
        elif key == 'refresh':
            step = int(t*12)
            if hasattr(w, '_advance_spin'):
                w._spin_angle = (step-1)*30
                w._advance_spin()
            else:
                w._spin_frame(step*30)
        elif key == 'follow':
            w._dock_feedback._hover_frame(t)
        elif key == 'alert':
            for part, ms in values.items():
                setattr(w, part.upper()+'_MS', ms)
            w._elapsed = round(t*sum(values.values()))
            w.update()
        elif key == 'sc':
            w.presentation._reveal(t)
        elif key == 'dismiss':
            w._frame(t)
            self.second.move(40, 40+round(126*(1-t)))
        elif key == 'drawer':
            w._set_height(round(156*(1-t)))
        elif key == 'tools':
            h = round(145*t)
            w.set_extent(h)
            w.setGeometry(42, 243-h, 336, 34+h)
        elif key == 'bar':
            w.slide_fullscreen_bar(1-t)
        elif key == 'picker':
            for i, avatar in enumerate(self.avatars):
                avatar.move(round(257-i*self.step*t), 147)
        elif key == 'rows':
            for anim in self._animations.values():
                anim.setEasingCurve(QEasingCurve.Linear)
                anim.setCurrentTime(round(t*anim.duration()))
        elif key == 'swap':
            for i, item in enumerate(self.items):
                x, y = [(t,t), (1,0), (0,1), (1-t,1-t)][i]
                item.setGeometry(round(40+175*x), round(58+106*y), 165, 96)
        self.update()

    def paintEvent(self, event):
        key, t, v = self.scene, self.t, self.values
        if not hasattr(self, 'image'):
            return
        with QPainter(self) as p:
            image = self.image
            size = image.deviceIndependentSize()
            bounds = QRectF(QPointF(), size)
            bounds.moveCenter(QPointF(210, 160))
            if key in PANEL_SOURCES:
                p.translate(bounds.topLeft())
                panel_motion.paint_panel(p, image, key, t, QPointF(0, size.height()),
                                         QRectF(QPointF(), size), v['width']/100, v['height']/100)
            elif key == 'genie':
                scale = self.devicePixelRatioF()
                start = QPointF(34, 292)
                p.setPen(QColor(theme.ACCENT))
                from ddm.settings_navigation import _icon
                _icon(p, 'general', QRectF(20, 279, 28, 26), theme.qcolor(theme.ACCENT))
                if t >= settings_genie._ALIGNED:
                    p.drawPixmap(bounds.topLeft(), image)
                    return
                # Composite at the source DPR before the view scales the entire scene.
                layer = QPixmap(round(self.width()*scale), round(self.height()*scale))
                layer.fill(Qt.transparent)
                strips = settings_genie.sheet_strips(t, start, bounds, image, scale,
                    delay_ratio=v['lag']/100, bend_ratio=v['bend']/100)
                with QPainter(layer) as painter:
                    for x,y,right,bottom,a,b in strips:
                        painter.drawPixmap(QRectF(x,y,right-x,bottom-y), image,
                                           QRectF(a,0,b-a,image.height()))
                layer.setDevicePixelRatio(scale)
                p.setOpacity(min(1., t*7))
                p.drawPixmap(0, 0, layer)
            elif key == 'theme':
                p.drawPixmap(bounds.topLeft(), image)
                p.setClipPath(theme_transition.wave_path(t, 420, 320, QPoint(303, 133)))
                p.drawPixmap(bounds.topLeft(), self.other)
            elif key == 'page':
                p.translate(bounds.topLeft())
                local = QRectF(QPointF(), size)
                p.save()
                p.setClipRect(local.adjusted(0, 0, 0, 52-size.height()))
                p.drawPixmap(0, 0, image)
                p.restore()
                motion.paint_page_body(p, image, local.adjusted(0, 52, 0, 0), QPoint(),
                                       .75+.25*t, v['distance'])
            elif key == 'paper':
                motion.paint_paper_discard(p, bounds, image, t)
            else:
                distance = round(v['distance']*(1-t))
                if key == 'tabs':
                    p.translate(distance, 0)
                elif key == 'notice':
                    p.setOpacity(t)
                    p.translate(-distance, 0)
                else:
                    p.translate(0, distance)
                p.drawPixmap(bounds.topLeft(), image)
