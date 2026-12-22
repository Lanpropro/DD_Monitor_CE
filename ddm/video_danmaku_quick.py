"""Experimental shared Qt Quick texture layer for native video danmaku."""
import os
import threading
import time
from shiboken6 import isValid

# Animator clocks must follow real time even when the driver disables VSync.
os.environ.setdefault("QSG_USE_SIMPLE_ANIMATION_DRIVER", "1")

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRunnable, QTimer, QUrl, Qt, SIGNAL, SLOT
from PySide6.QtGui import QImage, QRegion, QSurfaceFormat
from PySide6.QtQml import QQmlComponent, QQmlEngine
from PySide6.QtQuick import QQuickImageProvider, QQuickWindow
from PySide6.QtWidgets import QApplication, QWidget


_WINDOW_EVENTS = frozenset((QEvent.Show, QEvent.Hide, QEvent.Close, QEvent.Move, QEvent.Resize,
                            QEvent.ScreenChangeInternal, QEvent.DevicePixelRatioChange,
                            QEvent.WindowStateChange, QEvent.DynamicPropertyChange))


def _owned_by(widget, owner):
    while widget is not None:
        if widget is owner:
            return True
        widget = widget.parentWidget()
    return False


def _native_occluder(layer, widget):
    return widget.property('topPlaybackControls') or widget.property('floatingDanmaku') or (
        widget.property('settingsGlassWindow') and layer.property('matchWindowedDanmaku'))


def _stack_below(window, anchors):
    """Leave an owned overlay behind the lowest of its native occluders."""
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    user32.GetTopWindow.argtypes = (wintypes.HWND,)
    user32.GetTopWindow.restype = wintypes.HWND
    user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
    user32.GetWindow.restype = wintypes.HWND
    user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
    overlay = int(window.winId())
    # The hovered top controls are usually the only anchor. Once the windows
    # are adjacent, new comments need no desktop z-order walk.
    if len(anchors) == 1 and user32.GetWindow(overlay, 3) == anchors[0]:  # GW_HWNDPREV
        return True
    hwnd = user32.GetTopWindow(None)
    above_anchor = False
    remaining = set(anchors)
    while hwnd:
        if hwnd == overlay:
            above_anchor = True
        if hwnd in remaining:
            remaining.remove(hwnd)
            if not remaining:
                if not above_anchor:
                    return True
                # SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE
                return bool(user32.SetWindowPos(overlay, hwnd, 0, 0, 0, 0, 0x13))
        hwnd = user32.GetWindow(hwnd, 2)  # GW_HWNDNEXT
    return False


class _CommentImages(QQuickImageProvider):
    def __init__(self):
        super().__init__(QQuickImageProvider.Image)
        self.images = {}
        self._lock = threading.Lock()

    def requestImage(self, identifier, size, requested_size):
        with self._lock:
            image = self.images.get(identifier, QImage())
        if not image.isNull() and requested_size.isValid():
            image = image.scaled(requested_size, Qt.KeepAspectRatio,
                                 Qt.SmoothTransformation)
        return image

    def set_image(self, identifier, image):
        with self._lock:
            self.images[identifier] = image

    def remove_image(self, identifier):
        with self._lock:
            self.images.pop(identifier, None)


class _RenderFence(QRunnable):
    """A no-op whose destruction marks the render queue as drained."""

    def run(self):
        pass


_STAGE_QML = b'''import QtQuick
Item {
    id: stage
    transformOrigin: Item.TopLeft
    property bool active: false
    Item {
        width: 1
        height: 1
        opacity: 0
        NumberAnimation on x {
            from: 0
            to: 1
            duration: 1000
            loops: Animation.Infinite
            running: stage.active
        }
    }
}'''


_GROUP_QML = b'''import QtQuick
import QtQuick.Effects
Item {
    id: root
    property bool rounded: true
    property alias content: contents
    property url maskImage
    property bool maskLoaded: bitmapMask.status === Image.Ready

    Item {
        id: contents
        anchors.fill: parent
        clip: true
        visible: false
    }
    MultiEffect {
        anchors.fill: parent
        visible: true
        source: contents
        maskEnabled: true
        // Preserve intermediate mask alpha instead of treating it as a hole or full coverage.
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1.0
        maskSource: root.maskImage.toString().length > 0 ? bitmapMask : shapeMask
        Image {
            id: bitmapMask
            width: root.width
            height: root.height
            source: root.maskImage
            visible: false
            asynchronous: false
            cache: false
            smooth: false
        }
        Item {
            id: shapeMask
            width: root.width
            height: root.height
            layer.enabled: true
            visible: false
            Rectangle {
                anchors.fill: parent
                radius: root.rounded ? 9 : 0
                antialiasing: true
                color: "white"
            }
            Rectangle {
                visible: root.rounded
                x: 0
                y: Math.max(0, parent.height - 9)
                width: parent.width
                height: Math.min(9, parent.height)
                color: "white"
            }
        }
    }
}'''


_COMMENT_QML = b'''import QtQuick
Item {
    id: sprite
    property url imageSource
    property bool imageLoaded: picture.status === Image.Ready
    property bool motionPaused: !travel.running || travel.paused
    XAnimator {
        id: travel
        target: sprite
        easing.type: Easing.Linear
    }
    function setMotion(startX, endX, milliseconds, paused) {
        travel.stop();
        sprite.x = startX;
        travel.from = startX;
        travel.to = endX;
        travel.duration = Math.max(1, Math.round(milliseconds));
        if (!paused) travel.start();
    }
    function setMotionPaused(paused) {
        if (paused) {
            if (travel.running) travel.pause();
        } else if (travel.running) travel.resume();
        else travel.start();
    }
    Image {
        id: picture
        anchors.fill: parent
        source: sprite.imageSource
        asynchronous: false
        cache: false
        smooth: true
    }
}'''


class _MovingDanmakuWindow(QQuickWindow):
    """Native clipping hides old textures even while the GUI cannot sync Quick items."""

    def __init__(self):
        super().__init__()
        self._base_mask = QRegion()
        self._move_pixels = None
        self._move_regions = {}
        self._move_frames = {}
        self._move_connection = None
        self._move_sync_connection = None
        self._move_epoch = 0
        self._mask_batch = 0
        self._mask_pending = False
        self._gui_thread = threading.get_ident()
        self._last_frame_release = 0.0
        self._refresh_connection = None
        self._pace_connection = None
        self.screenChanged.connect(self._follow_screen_refresh)
        self._follow_screen_refresh(self.screen())

    def show(self):
        super().show()
        if self._pace_connection is None:
            self._connect_render_pacing()

    def hide(self):
        self._disconnect_render_pacing()
        super().hide()

    def grabWindow(self):
        paced = self._pace_connection is not None
        self._disconnect_render_pacing()
        try:
            return super().grabWindow()
        finally:
            if paced:
                self._connect_render_pacing()

    def follow_wall(self, wall, *, keep_size):
        # The wall and its transparent top-level may be on different monitors.
        # Use the wall HWND's physical bounds, never a position converted twice by Qt.
        import ctypes
        from ctypes import wintypes

        api = ctypes.windll.user32
        target, frame = wintypes.RECT(), wintypes.RECT()
        hwnd = wintypes.HWND(int(self.winId()))
        if not (api.GetWindowRect(wintypes.HWND(int(wall.internalWinId())), ctypes.byref(target))
                and api.GetWindowRect(hwnd, ctypes.byref(frame))):
            return False
        if keep_size:
            target.right = target.left + frame.right - frame.left
            target.bottom = target.top + frame.bottom - frame.top
        if bytes(frame) == bytes(target):
            return True
        self._move_pixels = target.right - target.left, target.bottom - target.top
        try:
            # SWP_NOZORDER | SWP_NOACTIVATE. Keep the renderer and input focus intact.
            return bool(api.SetWindowPos(hwnd, None, target.left, target.top, *self._move_pixels, 0x14))
        finally:
            self._move_pixels = None

    def nativeEvent(self, event_type, message):
        if self._move_pixels is not None:
            from ctypes import wintypes
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x02e4 and msg.lParam:  # WM_GETDPISCALEDSIZE
                size = wintypes.SIZE.from_address(msg.lParam)
                size.cx, size.cy = self._move_pixels
                return True, 1
        return super().nativeEvent(event_type, message)

    def _connect_render_pacing(self):
        self._last_frame_release = 0.0
        self._pace_connection = self.frameSwapped.connect(self._pace_render_thread, Qt.DirectConnection)

    def _disconnect_render_pacing(self):
        if self._pace_connection is None:
            return
        QObject.disconnect(self._pace_connection)
        self._pace_connection = None
        if self.isExposed() and self.isSceneGraphInitialized():
            # Qt deletes the job on the render thread after run() returns.
            # Shiboken needs the GIL for that deletion, so wait until it finishes
            # before hiding or grabbing the window from Python.
            fence = _RenderFence()
            self.scheduleRenderJob(fence, QQuickWindow.NoStage)
            while isValid(fence):
                time.sleep(.001)

    def _follow_screen_refresh(self, screen):
        if self._refresh_connection:
            QObject.disconnect(self._refresh_connection)
        self._refresh_connection = (
            screen.refreshRateChanged.connect(self._set_refresh_rate) if screen else None)
        self._set_refresh_rate(screen.refreshRate() if screen else 60.0)

    def _set_refresh_rate(self, rate):
        self._frame_period = 1.0 / (rate if rate >= 1.0 else 60.0)

    def _pace_render_thread(self):
        if threading.get_ident() == self._gui_thread:
            return  # A non-threaded scene graph must never sleep on the GUI thread.
        now = time.perf_counter()
        frame_period = self._frame_period
        remaining = self._last_frame_release + frame_period - now
        # Rendering and any DXGI wait have already consumed part of the period.
        # Leave room for jitter when native VSync is already pacing the window.
        if remaining > frame_period * .05:
            time.sleep(remaining)
            now = time.perf_counter()
        self._last_frame_release = now

    def setMask(self, region):
        self._base_mask = QRegion(region)
        self._apply_move_mask()

    def begin_move(self, identifier, region):
        self._move_regions[identifier] = self._move_regions.get(identifier, QRegion()) | region
        self._move_frames.pop(identifier, None)
        if not self._move_frames:
            self._stop_move_frames()
        self._apply_move_mask()

    def commit_move(self, identifier):
        if identifier in self._move_regions:
            self._move_frames[identifier] = False
            self._stop_move_frames()
            epoch = self._move_epoch
            self._move_sync_connection = self.afterSynchronizing.connect(
                lambda: self._after_move_sync(epoch), Qt.QueuedConnection)
            self._move_connection = self.frameSwapped.connect(
                lambda: self._after_move_frame(epoch), Qt.QueuedConnection)
            self.requestUpdate()

    def cancel_move(self, identifier):
        self._move_regions.pop(identifier, None)
        self._move_frames.pop(identifier, None)
        if not self._move_frames:
            self._stop_move_frames()
        self._apply_move_mask()

    def _stop_move_frames(self):
        self._move_epoch += 1
        if self._move_connection is not None:
            QObject.disconnect(self._move_connection)
            self._move_connection = None
        if self._move_sync_connection is not None:
            QObject.disconnect(self._move_sync_connection)
            self._move_sync_connection = None

    def _after_move_sync(self, epoch):
        if epoch == self._move_epoch:
            for identifier in self._move_frames:
                self._move_frames[identifier] = True

    def _after_move_frame(self, epoch):
        if epoch != self._move_epoch:
            return  # Ignore queued swaps from before the latest geometry submission.
        self.begin_mask_batch()
        try:
            for identifier in tuple(self._move_frames):
                if self._move_frames[identifier]:
                    self.cancel_move(identifier)
        finally:
            self.end_mask_batch()
        if self._move_frames:
            self.requestUpdate()

    def begin_mask_batch(self):
        self._mask_batch += 1

    def end_mask_batch(self):
        self._mask_batch -= 1
        if not self._mask_batch and self._mask_pending:
            self._mask_pending = False
            self._apply_move_mask()

    def _apply_move_mask(self):
        if self._mask_batch:
            self._mask_pending = True
            return
        region = QRegion(self._base_mask)
        if self._move_regions:
            if region.isEmpty():
                region = QRegion(0, 0, self.width(), self.height())
            for moving in self._move_regions.values():
                region -= moving
            # Empty means no clipping; retain one edge pixel so Quick stays exposed and renders.
            if region.isEmpty():
                region = QRegion(0, max(0, self.height() - 1), 1, 1)
        if region != self.mask():
            super().setMask(region)


class QuickDanmakuLayer(QObject):
    """One transparent, refresh-synchronized window shared by a playback wall."""

    def __init__(self, parent):
        super().__init__(parent)
        self.parent = parent
        self._presentation_window = None
        self._presentation_changing = False
        self._surface_reset = QTimer(self)
        self._surface_reset.setSingleShot(True)
        self._surface_reset.timeout.connect(self._restore_surface)
        self._surface_dirty = False
        self.render_thread_animation = os.environ.get("DDM_QTQUICK_ANIMATOR", "1") != "0"
        self.images = _CommentImages()
        self.engine = QQmlEngine(parent)
        self.engine.addImageProvider("danmaku", self.images)
        self.stage_component = self._component(_STAGE_QML, "VideoDanmakuStage.qml")
        self.group_component = self._component(_GROUP_QML, "VideoDanmakuGroup.qml")
        self.comment_component = self._component(_COMMENT_QML, "VideoDanmaku.qml")

        # An owned top-level swap chain avoids opaque child-window composition
        # after Windows moves the playback wall between monitors.
        self.window = _MovingDanmakuWindow()
        self.window.setTransientParent(parent.window().windowHandle())
        parent.destroyed.connect(self.window.deleteLater)
        self._empty_hide = QTimer(self)
        self._empty_hide.setSingleShot(True)
        # Call Qt directly so the GUI does not hold the GIL while Quick stops rendering.
        QObject.connect(self._empty_hide, SIGNAL("timeout()"), self.window, SLOT("hide()"))
        surface_format = QSurfaceFormat()
        surface_format.setAlphaBufferSize(8)
        self.window.setFormat(surface_format)
        self.window.setFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                             Qt.WindowType.WindowTransparentForInput |
                             Qt.WindowType.WindowDoesNotAcceptFocus)
        self.window.setColor(Qt.GlobalColor.transparent)
        self.window.setGeometry(parent.mapToGlobal(QPoint()).x(), parent.mapToGlobal(QPoint()).y(),
                                parent.width(), parent.height())
        self.stage = self.stage_component.create()
        if self.stage is None:
            raise RuntimeError(self.stage_component.errorString())
        self.stage.setWidth(parent.width())
        self.stage.setHeight(parent.height())
        self.stage.setParentItem(self.window.contentItem())
        self.groups = {}
        self.items = {}
        self._group_sequence = 0
        self._item_sequence = 0
        self._mask_sequence = 0
        self.group_masks = {}
        self._active_groups = set()
        self._set_layered()
        self._occlusion_timer = QTimer(self)
        self._occlusion_timer.setSingleShot(True)
        self._occlusion_timer.timeout.connect(self.show)
        self._floating_stacked = False
        self._child_occlusion = QRegion()
        QApplication.instance().installEventFilter(self)
        self._surface_scale = parent.window().devicePixelRatioF()
        parent.window().windowHandle().screenChanged.connect(self._screen_changed)

    def _component(self, source, name):
        component = QQmlComponent(self.engine)
        component.setData(source, QUrl(f"qrc:/{name}"))
        if component.isError():
            raise RuntimeError(component.errorString())
        return component

    def _set_layered(self):
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
        user32.SetLayeredWindowAttributes.argtypes = [
            wintypes.HWND, wintypes.DWORD, wintypes.BYTE, wintypes.DWORD]
        hwnd = int(self.window.winId())
        style = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, style | 0x00080000 | 0x00000020)
        user32.SetLayeredWindowAttributes(hwnd, 0, 255, 0x00000002)

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in _WINDOW_EVENTS or not isinstance(watched, QWidget):
            return False
        # QWidget destruction can dispatch events before its child filter is removed.
        if isinstance(self.parent, QWidget) and not isValid(self.parent):
            return False
        if watched is not self.parent and watched is not self._presentation_window:
            if not watched.isWindow():
                return False
            owner = self.parent.window()
            if watched is not owner:
                relevant = kind in (QEvent.Show, QEvent.Hide, QEvent.Move, QEvent.Resize, QEvent.Close) or (
                    kind == QEvent.DynamicPropertyChange and bytes(event.propertyName()) == b'behindFullscreen')
                if relevant and _owned_by(watched, owner) and not (
                        self._floating_stacked and kind in (QEvent.Move, QEvent.Resize)
                        and _native_occluder(self, watched)):
                    self._occlusion_timer.start(0)
                return False
        if kind == QEvent.ScreenChangeInternal:
            self._screen_changed()
        elif kind == QEvent.DevicePixelRatioChange:
            if not getattr(self.parent.window(), '_interactive_resize', False):
                self.reset_surface()
        elif kind == QEvent.WindowStateChange:
            changed = event.oldState() ^ watched.windowState()
            if changed & (Qt.WindowMaximized | Qt.WindowFullScreen | Qt.WindowMinimized):
                self.reset_surface()
        elif kind in (QEvent.Hide, QEvent.Close):
            self.window.hide()
        elif kind in (QEvent.Move, QEvent.Resize):
            self.resize()
            self._occlusion_timer.start(0)
        elif kind == QEvent.Show:
            self.show()
        return False

    def _screen_changed(self, _screen=None):
        # Keep the current surface while moving. Check the final scale on release.
        owner = self.parent.window()
        if not getattr(owner, '_interactive_resize', False) and owner.devicePixelRatioF() != self._surface_scale:
            self.reset_surface()

    def reset_surface(self, _screen=None):
        # Hide the old swap chain until screen/DPI/fullscreen changes settle.
        self._surface_dirty = True
        self.window.hide()
        self._surface_reset.start(100)

    def _restore_surface(self):
        if not self.parent.isVisible() or self.parent.window().isMinimized():
            return
        # Recreate only the overlay surface; retain QML items, motion and video HWNDs.
        self.window.hide()
        self.window.destroy()
        self.resize()
        self._set_layered()
        self._surface_scale = self.parent.window().devicePixelRatioF()
        self._surface_dirty = False
        self.show()

    def show(self):
        self._empty_hide.stop()
        self.resize()
        has_items = any(self.groups[record["group"]].isVisible()
                        for record in self.items.values())
        owner = self._presentation_window or self.parent.window()
        if (self._presentation_changing or not has_items
                or not self.parent.isVisible() or not owner.isVisible()
                or owner.isMinimized()):
            self.window.hide()
            return
        if self._surface_dirty:
            if not self._surface_reset.isActive():
                self._surface_reset.start(100)
            return
        settings = getattr(self.parent.window(), '_settings_process', None)
        if (settings is not None and settings.visible and not settings.closing
                and not settings.window_hwnd):
            self.window.hide()  # Do not map above a settings window awaiting its HWND.
            return
        if not self._update_occlusion():
            self.window.hide()
            return
        if not self.window.isVisible():
            self.window.show()
            self.raise_()

    def set_child_occlusion(self, region):
        """Clip native children using a region in the layer parent's coordinates."""
        if region != self._child_occlusion:
            self._child_occlusion = QRegion(region)
            self.show()

    def _update_occlusion(self):
        # Owned native windows can be raised above sibling dialogs and notices.
        # Clip their regions out so comments cannot paint over application UI.
        canvas = self._presentation_window or self.parent
        origin = canvas.mapToGlobal(QPoint())
        region = QRegion(canvas.rect())
        owner = self.parent.window()
        clip_owner = canvas.window()
        clip = clip_owner.property('presentationMask') or clip_owner.mask()
        if not clip.isEmpty():
            region &= clip.translated(clip_owner.mapToGlobal(QPoint()) - origin)
        if not self._child_occlusion.isEmpty():
            region -= self._child_occlusion.translated(self.parent.mapToGlobal(QPoint()) - origin)
        widgets = self._occluding_widgets()
        settings = getattr(owner, '_settings_process', None)
        self._floating_stacked = self._stack_below_floats(widgets, settings)
        for widget in widgets:
            if self._floating_stacked and _native_occluder(self, widget):
                continue
            geometry = widget.frameGeometry()
            region -= QRegion(QRect(geometry.topLeft() - origin, geometry.size()))
        # Native stacking reveals comments in sync with settings movement.
        # Keep rectangle clipping only when that ordering cannot be established:
        # cross-process rectangles can trail the actual window by several frames.
        if (not self._floating_stacked and settings is not None and not settings.occlusion.isEmpty()
                and not settings.stack_overlay_below(self.window)):
            region -= QRegion(settings.occlusion.translated(-origin))
        scale = getattr(self, '_wall_scale', 1.0)
        if scale != 1.0:
            from PySide6.QtGui import QTransform
            region = QTransform.fromScale(scale, scale).map(region)
        if region != self.window.mask():
            self.window.setMask(region)
        return not region.isEmpty()

    def _occluding_widgets(self):
        owner = self.parent.window()
        return [widget for widget in QApplication.topLevelWidgets()
                if widget is not owner and widget is not self._presentation_window
                and not widget.property('behindFullscreen')
                and widget.isVisible() and not widget.isMinimized()
                and not widget.testAttribute(Qt.WA_DontShowOnScreen)
                and _owned_by(widget, owner)]

    def _stack_below_floats(self, widgets, settings):
        if QApplication.platformName() != 'windows':
            return False
        anchors = [int(widget.winId()) for widget in widgets if _native_occluder(self, widget)]
        if not anchors:
            return False
        if settings is not None and settings.visible and not settings.closing and settings.window_hwnd:
            anchors.append(settings.window_hwnd)
        return _stack_below(self.window, anchors)

    def move_window(self):
        owner = self._presentation_window or self.parent
        self.window.setPosition(owner.mapToGlobal(QPoint()))

    def set_presentation_window(self, widget):
        self.window.hide()
        self._presentation_window = widget
        owner = widget or self.parent.window()
        owner.winId()
        self.window.setTransientParent(owner.windowHandle())
        self.resize()

    def set_presentation_changing(self, active):
        self._presentation_changing = bool(active)
        self.show()

    def resize(self):
        owner = self._presentation_window or self.parent
        point = owner.mapToGlobal(QPoint())
        scale = 1.0
        if (self._presentation_window is None and getattr(owner.window(), '_interactive_resize', False)
                and QApplication.platformName() == 'windows' and self.window.isVisible()
                and owner.internalWinId() and self.window.follow_wall(
                    owner, keep_size=owner.size() == self.stage.size().toSize())):
            # During the short interval between the two screen changes, keep
            # the text and the occlusion mask in the same wall coordinates.
            scale = owner.devicePixelRatioF() / self.window.devicePixelRatio()
        else:
            self.window.setGeometry(point.x(), point.y(), owner.width(), owner.height())
        self._wall_scale = scale
        self.stage.setScale(scale)
        offset = self.parent.mapToGlobal(QPoint()) - point
        self.stage.setX(offset.x())
        self.stage.setY(offset.y())
        self.stage.setWidth(self.parent.width())
        self.stage.setHeight(self.parent.height())
        # Continuous position changes must not postpone the screen reset indefinitely.
        if self._surface_reset.isActive() and not getattr(owner.window(), "_interactive_resize", False):
            self._surface_reset.start(100)

    def raise_(self):
        if self.window.isVisible():
            settings = getattr(self.parent.window(), '_settings_process', None)
            if settings is not None and settings.visible and not settings.closing:
                if not settings.window_hwnd:
                    self.window.hide()
                    return
            if self._stack_below_floats(self._occluding_widgets(), settings):
                return
            if settings is not None and settings.visible and not settings.closing:
                if settings.stack_overlay_below(self.window):
                    return
            self.window.raise_()

    def create_group(self, x, y, width, height, opacity=80, rounded=True):
        self._group_sequence += 1
        identifier = self._group_sequence
        group = self.group_component.create()
        if group is None:
            raise RuntimeError(self.group_component.errorString())
        group.setX(x)
        group.setY(y)
        group.setWidth(width)
        group.setHeight(height)
        group.setOpacity(max(0, min(100, int(opacity))) / 100)
        group.setProperty("rounded", bool(rounded))
        group.setParentItem(self.stage)
        self.groups[identifier] = group
        return identifier

    def set_group_geometry(self, identifier, x, y, width, height):
        group = self.groups.get(identifier)
        if group is not None:
            group.setX(x)
            group.setY(y)
            group.setWidth(width)
            group.setHeight(height)
            self.window.commit_move(identifier)

    def begin_group_move(self, identifier, x, y, width, height):
        group = self.groups.get(identifier)
        if group is not None:
            old = QRect(int(group.x()), int(group.y()), int(group.width()), int(group.height()))
            target = QRect(x, y, width, height)
            if old != target:
                covered = QRegion(old) | QRegion(target)
                if (self.property('matchWindowedDanmaku') and old.topLeft() == target.topLeft()
                        and old.width() == target.width()):
                    # A vertical splitter resize leaves the shared upper lanes in place.
                    covered -= QRegion(old.intersected(target))
                self.window.begin_move(identifier, covered)

    def set_group_visible(self, identifier, visible):
        group = self.groups.get(identifier)
        if group is not None:
            group.setVisible(bool(visible))
            self.show()

    def set_group_opacity(self, identifier, opacity):
        group = self.groups.get(identifier)
        if group is not None:
            group.setOpacity(max(0, min(100, int(opacity))) / 100)

    def set_group_rounded(self, identifier, rounded):
        group = self.groups.get(identifier)
        if group is not None:
            group.setProperty("rounded", bool(rounded))

    def clips_sc_window(self, overlay):
        # _update_occlusion already cuts owned top-level windows out of the
        # entire Quick surface. Other presentation owners need a per-tile hole.
        return (overlay.isWindow() and not overlay.testAttribute(Qt.WA_DontShowOnScreen)
                and not overlay.property('behindFullscreen')
                and _owned_by(overlay, self.parent.window()))

    def set_group_mask(self, identifier, image):
        group = self.groups.get(identifier)
        if group is None:
            return
        old_key = self.group_masks.pop(identifier, None)
        if old_key is not None:
            self.images.remove_image(old_key)
        self._mask_sequence += 1
        key = f"mask-{identifier}-{self._mask_sequence}"
        self.images.set_image(key, image)
        group.setProperty("maskImage", QUrl(f"image://danmaku/{key}"))
        self.group_masks[identifier] = key

    def set_group_active(self, identifier, active):
        if identifier not in self.groups:
            return
        has_items = any(item["group"] == identifier for item in self.items.values())
        was_active = identifier in self._active_groups
        active = bool(active and has_items)
        if active:
            self._active_groups.add(identifier)
        else:
            self._active_groups.discard(identifier)
        if self.render_thread_animation and active != was_active:
            for record in self.items.values():
                if record["group"] == identifier:
                    record["item"].setMotionPaused(not active or record.get('held', False))
        self.stage.setProperty("active", bool(self._active_groups) and
                               not self.render_thread_animation)

    def add(self, group_id, image, x, y, width, height, speed=0):
        group = self.groups.get(group_id)
        if group is None:
            return 0
        content = group.property("content")
        self._item_sequence += 1
        identifier = self._item_sequence
        key = str(identifier)
        self.images.set_image(key, image)
        item = self.comment_component.create()
        if item is None:
            raise RuntimeError(self.comment_component.errorString())
        item.setWidth(width)
        item.setHeight(height)
        item.setX(x)
        item.setY(y)
        item.setProperty("imageSource", QUrl(f"image://danmaku/{key}"))
        item.setParentItem(content)
        self.items[identifier] = {"group": group_id, "item": item, "key": key,
                                  "speed": speed}
        self.set_group_active(group_id, True)
        self.move(identifier, x, y)
        self.show()
        return identifier

    def update(self, identifier, image, x, y, width, height, speed=0):
        record = self.items.get(identifier)
        if record is None:
            return
        self.images.remove_image(record["key"])
        self._item_sequence += 1
        key = str(self._item_sequence)
        self.images.set_image(key, image)
        item = record["item"]
        item.setWidth(width)
        item.setHeight(height)
        item.setX(x)
        item.setY(y)
        item.setProperty("imageSource", QUrl(f"image://danmaku/{key}"))
        record["key"] = key
        self.move(identifier, x, y, speed)

    def move(self, identifier, x, y, speed=None):
        record = self.items.get(identifier)
        if record is not None:
            item = record["item"]
            if speed is not None:
                record["speed"] = speed
            item.setY(y)
            if self.render_thread_animation and record["speed"] > 0:
                distance = max(0, x + item.width())
                item.setMotion(x, -item.width(), distance / record["speed"] * 1000,
                               record["group"] not in self._active_groups or record.get('held', False))
            else:
                item.setX(x)

    def pause_comment(self, identifier, paused, x):
        record = self.items.get(identifier)
        if record is not None:
            record['held'] = bool(paused)
            record['item'].setZ(1 if paused else 0)
            self.move(identifier, x, record['item'].y())

    def remove(self, identifier):
        record = self.items.pop(identifier, None)
        if record is None:
            return
        record["item"].setVisible(False)
        record["item"].setParentItem(None)
        record["item"].deleteLater()
        self.images.remove_image(record["key"])
        self.set_group_active(record["group"], record["group"] in self._active_groups)
        if not self.items:
            self._empty_hide.start(0)

    def clear_group(self, identifier):
        for item_id, record in tuple(self.items.items()):
            if record["group"] == identifier:
                self.remove(item_id)
        self.set_group_active(identifier, False)

    def remove_group(self, identifier):
        self.window.cancel_move(identifier)
        self.clear_group(identifier)
        group = self.groups.pop(identifier, None)
        if group is not None:
            mask_key = self.group_masks.pop(identifier, None)
            if mask_key is not None:
                self.images.remove_image(mask_key)
            group.setVisible(False)
            group.setParentItem(None)
            group.deleteLater()
