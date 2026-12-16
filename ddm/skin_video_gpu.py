"""One native wallpaper beneath cached Qt chrome, clipped around live widgets."""
import ctypes

from PySide6.QtCore import QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QImage, QPainter, QRegion
from PySide6.QtWidgets import QApplication, QWidget

from . import theme
from .video_danmaku_composition import Composition


class VideoWallpaper(QWidget):
    def __init__(self, layer):
        super().__init__(layer.parentWidget())
        self.layer = layer
        self.host = layer.window()
        self.player = self.scene = None
        self.rendering = False
        self.ready = False
        self.active = True
        self.textures = {}
        self.sidebar_dirty = True
        self.layout_timer = QTimer(self, singleShot=True)
        self.layout_timer.timeout.connect(self.sync)
        self.watch = QTimer(self, interval=500)
        self.watch.timeout.connect(self.check_player)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WA_DontCreateNativeAncestors)
        self.hide()

    def start(self, asset, mode):
        from .player import EMBEDDED_OPTIONS, mpv

        self.setGeometry(self.parentWidget().rect())
        flag = Qt.AA_DontCreateNativeWidgetSiblings
        previous = QApplication.testAttribute(flag)
        QApplication.setAttribute(flag, True)
        try:
            hwnd = int(self.winId())
        finally:
            QApplication.setAttribute(flag, previous)
        # Mouse transparency in Qt alone does not exclude the child HWND from hit testing.
        ctypes.windll.user32.EnableWindow(ctypes.c_void_p(hwnd), False)
        self.scene = Composition(hwnd)
        options = {'vf': 'fps=fps=30'} if mode == 'eco' else {'video_sync': 'display-resample'}
        self.player = mpv.MPV(wid=str(hwnd), vo='gpu', gpu_api='d3d11', gpu_context='d3d11',
                              hwdec='d3d11va', audio='no', ao='null', mute=True, panscan=1.,
                              loop_file='inf', dither_depth='no', osd_level=0, input_default_bindings=False,
                              input_vo_keyboard=False, input_cursor=False,
                              **EMBEDDED_OPTIONS, **options)
        self.player.play(asset)
        self.attempts = 0
        self.watch.start()
        for widget in (self.host, self.parentWidget(), self.host.sidebar, self.host._content,
                       self.host.wall, self.host.empty_hint):
            widget.installEventFilter(self)
        for widget in self.host.wall.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
            widget.installEventFilter(self)

    def close_player(self):
        self.watch.stop()
        self.layout_timer.stop()
        self.hide()
        if self.scene is not None:
            self.scene.close()
            self.scene = None
        if self.player is not None:
            self.player.terminate()
            self.player = None
        self.deleteLater()

    def check_player(self):
        try:
            self.scene.dll.check_canvas(self.scene.handle)
            if self.player.video_out_params:
                if not self.ready:
                    self.ready = True
                    self.sync()
                self.attempts = 0
            elif self.active:
                self.attempts += 1
                if self.attempts >= 10:
                    self.layer.fallback('No video output')
        except (OSError, RuntimeError) as error:
            self.layer.fallback(error)

    def eventFilter(self, obj, event):
        if self.rendering or self.player is None:
            return False
        kind = event.type()
        if kind == QEvent.Paint:
            if obj is self.host.sidebar:
                self.sidebar_dirty = True
                if not self.layout_timer.isActive():
                    self.layout_timer.start(0)
        elif kind == QEvent.ChildPolished and obj is self.host.wall:
            event.child().installEventFilter(self)
            self.layout_timer.start(0)
        elif kind in (QEvent.Move, QEvent.Resize, QEvent.Show, QEvent.Hide, QEvent.ZOrderChange,
                      QEvent.LayoutRequest, QEvent.ChildRemoved, QEvent.DevicePixelRatioChange):
            self.layout_timer.start(0)
        return False

    def _texture(self, key, obj, origin):
        scale = self.devicePixelRatioF()
        image = QImage(obj.size() * scale, QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(scale)
        color = theme.qcolor(theme.BG)
        color.setAlphaF(self.layer.mask / 100)
        image.fill(color)
        with QPainter(image) as painter:
            if obj is self.host.wall:
                if obj._has_custom_backdrop():
                    obj.paint_backdrop(painter, obj.rect(), custom_layout=True)
            else:
                obj.render(painter, QPoint(), renderFlags=QWidget.DrawChildren)
        pixels = ctypes.addressof(ctypes.c_ubyte.from_buffer(image.bits()))
        self.scene.dll.set_text(self.scene.handle, key, pixels, image.width(), image.height(),
                                image.bytesPerLine(), 1., origin.x() * scale, origin.y() * scale, 0.)

    def sync(self):
        if self.rendering or self.player is None:
            return
        self.rendering = True
        try:
            self._sync()
        except (OSError, RuntimeError) as error:
            self.layer.fallback(error)
        finally:
            self.rendering = False

    def _sync(self):
        host = self.host
        wall = host.wall
        sidebar = host.sidebar
        active = (host.isVisible() and not host.isMinimized() and self.layer.mask < 100
                  and wall.fullscreen_tile is None and not getattr(host, '_closing', False))
        if self.active != active:
            self.active = active
            self.player.pause = not active
        if not active or not self.ready:
            self.hide()
            return
        root = self.parentWidget()
        self.setGeometry(root.rect())
        region = QRegion()
        parts = {}
        content = host.empty_hint if host.empty_hint.isVisible() else wall
        for key, widget in ((1, content), (2, sidebar)):
            if widget.window() is host and widget.isVisible() and not widget.size().isEmpty():
                origin = widget.mapTo(root, QPoint())
                region |= QRegion(widget.rect().translated(origin))
                parts[key] = (widget, origin, widget.size(), self.layer.mask, theme.BG,
                              self.devicePixelRatioF(), wall._has_custom_backdrop())
        # Leave native players, chat, drag guides and editors in their own HWNDs.
        if wall.window() is host and wall.isVisible():
            offset = wall.mapTo(root, QPoint())
            for child in wall.findChildren(QWidget, options=Qt.FindDirectChildrenOnly):
                if child.isVisible() and not child.isWindow():
                    region -= QRegion(child.geometry().translated(offset))
        if region.isEmpty():
            self.hide()
            return
        if self.mask() != region:
            self.setMask(region)
        if parts != self.textures or self.sidebar_dirty:
            for key in self.textures.keys() - parts.keys():
                self.scene.dll.remove_text(self.scene.handle, key)
            for key, signature in parts.items():
                widget, origin = signature[:2]
                if signature != self.textures.get(key) or (widget is sidebar and self.sidebar_dirty):
                    self._texture(key, widget, origin)
            self.scene.dll.commit_canvas(self.scene.handle, 1.)
            self.textures = parts
            self.sidebar_dirty = False
        if self.isHidden():
            self.show()
            self.raise_()
