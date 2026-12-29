"""Playback buttons and popup; playback state and native surfaces stay with the host."""
from functools import lru_cache
import math
from pathlib import Path

from PySide6.QtCore import QAbstractAnimation, QByteArray, QEasingCurve, QEvent, QPoint, QPointF, QRect, QRectF, QTimer, Qt, Signal, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QFrame, QPushButton, QStyle, QStyleOption, QStyleOptionButton, QVBoxLayout, QWidget, QWidgetAction

from .corner_geometry import continuous_path
from . import motion_profile, motion, theme
from .config import DEFAULT_VOLUME
from .dock_feedback import icon_color as navigation_icon_color
from .shortcut_actions import volume_wheel_delta
from .ui.slider import SettingsSlider
from .widget_support import REPLAY_ICON_PATH


class TileButton(QPushButton):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pointer_press = False
        self._press_scale = 1.
        self._press_animation = None
        self.pressed.connect(self._press_feedback)
        self.released.connect(self._release_feedback)

    def _press_feedback(self):
        if self.property('tileButton') and self._pointer_press:
            self._animate_press(motion_profile.value('press', 'scale') / 100)

    def _release_feedback(self):
        if self._press_animation is not None:
            self._animate_press(1.)

    def _animate_press(self, target):
        if self._press_animation is not None:
            self._press_animation.stop()
        if not motion.enabled():
            self._set_press_scale(1.)
            return
        if target == self._press_scale:
            return
        if self._press_animation is None:
            self._press_animation = QVariantAnimation(self)
            self._press_animation.setDuration(motion_profile.value('press'))
            self._press_animation.setEasingCurve(motion_profile.curve('press', motion.THEME_WAVE_EASING))
            self._press_animation.valueChanged.connect(self._set_press_scale)
        animation = self._press_animation
        animation.setStartValue(self._press_scale)
        animation.setEndValue(target)
        animation.start()

    def _set_press_scale(self, scale):
        self._press_scale = scale
        self.update()

    def _scale_press(self, painter):
        if self._press_scale != 1.:
            center = QRectF(self.rect()).center()
            painter.translate(center)
            painter.scale(self._press_scale, self._press_scale)
            painter.translate(-center)

    def icon_color(self):
        return _icon_color(self)

    def set_popup_open(self, open_):
        if self.property('playbackPopupOpen') == open_:
            return
        self.setProperty('playbackPopupOpen', open_)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def focusInEvent(self, event):
        self._keyboard_focus = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event):
        self._keyboard_focus = False
        super().focusOutEvent(event)
        self.update()

    def mousePressEvent(self, event):
        self._keyboard_focus = False
        if event.button() == Qt.LeftButton:
            self._pointer_press = True
        super().mousePressEvent(event)
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._pointer_press = False
        super().mouseReleaseEvent(event)

    def hideEvent(self, event):
        self._pointer_press = False
        if self._press_animation is not None:
            self._press_animation.stop()
            self._set_press_scale(1.)
        super().hideEvent(event)

    def paintEvent(self, event):
        if not self.property('tileButton'):
            return super().paintEvent(event)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        painter = QPainter(self)
        self._paint_button(painter, option)

    def _paint_button(self, painter, option):
        focused = self.hasFocus() and getattr(self, '_keyboard_focus', False)
        option.state &= ~QStyle.State_HasFocus
        parent = self.parentWidget()
        top_overlay = (self.property('overVideo') and parent is not None
                       and parent.property('topPlaybackControls'))
        frame = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        radius = frame.height() / 2
        self._scale_press(painter)
        painter.save()
        if focused:
            painter.setClipPath(continuous_path(frame.adjusted(1, 1, -1, -1), max(0, radius - 1)))
        from . import continuous_corners
        surfaces = continuous_corners._filter
        if surfaces is not None:
            values = surfaces.values(self)
            if top_overlay:
                # FullscreenBar uses this same rounded rectangle for the backplate.
                fill = values.get('background-color', values.get('background', 'transparent'))
                painter.setRenderHint(QPainter.Antialiasing)
                painter.setPen(Qt.NoPen)
                painter.setBrush(continuous_corners._color(fill, self.palette()))
                painter.drawRoundedRect(QRectF(self.rect()), theme.VIDEO_CONTROL_RADIUS,
                                        theme.VIDEO_CONTROL_RADIUS)
            else:
                continuous_corners._paint(painter, self.rect(), values, self.palette())
        else:
            self.style().drawPrimitive(QStyle.PE_Widget, option, painter, self)
        painter.restore()
        self.style().drawControl(QStyle.CE_PushButtonLabel, option, painter, self)
        if focused:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor('#ffffff'), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(continuous_path(frame, radius))


def apply_volume_wheel(control, event, settings=None, shortcuts=None):
    delta = volume_wheel_delta(event, settings, shortcuts)
    if delta and control.isEnabled():
        control.step_volume(delta)
        event.accept()
    else:
        event.ignore()


class VolumeButton(TileButton):
    """音量按钮：细线喇叭 + 声道标记，静音时喇叭右边打一个 ×。

    点击切换静音，滚轮调音量，L / R 标出当前声道。
    播放格会接收右键操作，轮换声道与静音。
    """

    volumeChanged = Signal(int)

    CHANNEL_LEFT = 3
    CHANNEL_RIGHT = 4

    def __init__(self, parent=None, size: int = theme.CONTROL_HEIGHT):
        super().__init__(parent)
        self.setObjectName("BiliVolumeButton")
        self._size = size
        # 喇叭 + 右边的 L / R 两个标记：比纯图标按钮宽一点，字才不会贴边
        self.setFixedSize(size + (8 if size >= 30 else 14), size)
        self.setCursor(Qt.PointingHandCursor)
        self.muted = False
        self.level = DEFAULT_VOLUME
        self.audio_channel = 0
        self.compact_popup = False
        self._update_tooltip()

    def set_state(self, muted: bool, level: int, audio_channel: int = 0) -> None:
        self.muted = bool(muted)
        self.level = max(0, min(100, int(level)))
        self.audio_channel = int(audio_channel)
        self._update_tooltip()
        self.update()

    def _update_tooltip(self) -> None:
        state = "已静音" if self.muted else f"音量 {self.level}"
        channel = {
            self.CHANNEL_LEFT: "　声道：左",
            self.CHANNEL_RIGHT: "　声道：右",
        }.get(self.audio_channel, "")
        action = "点击取消静音" if self.muted else "点击静音"
        if self.compact_popup:
            action += "，悬停展开音量"
        self.setToolTip(f"{state}{channel}　（{action}，滚轮调音量，右键轮换声道与静音）")

    def wheelEvent(self, event) -> None:
        apply_volume_wheel(self, event)

    def step_volume(self, delta) -> None:
        value = max(0, min(100, self.level + delta))
        if value == self.level:
            return
        self.level = value
        self.muted = self.level == 0
        self._update_tooltip()
        self.update()
        self.volumeChanged.emit(self.level)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)          # 背景由样式表画
        painter = QPainter(self)
        self._scale_press(painter)
        painter.setRenderHint(QPainter.Antialiasing, True)
        silent = self.muted or self.level == 0
        # B 站播放器风格：细线喇叭；悬停时切成主题蓝。
        color = (theme.qcolor(theme.TEXT3 if silent else theme.TEXT1)
                 if theme.is_light() and not self.property('overVideo')
                 else QColor("#9499a0" if silent else "#f1f2f3"))
        if self.property('tileButton'):
            color = _icon_color(self)
            if silent:
                color.setAlpha(min(color.alpha(), 165))
        elif _overlay_hovered(self):
            color = QColor("#04161f")
        elif self.underMouse() and not self.property('overVideo'):
            color = QColor(theme.ACCENT)
        pen = QPen(color, 1.7)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        center = QRectF(self.rect()).center()
        # Center the speaker and its right-hand indicator as a single icon.
        left = center.x() - 11
        top = center.y() - 6
        path = QPainterPath()
        path.moveTo(left, top + 4)
        path.lineTo(left + 3.5, top + 4)
        path.lineTo(left + 8, top)
        path.lineTo(left + 8, top + 12)
        path.lineTo(left + 3.5, top + 8)
        path.lineTo(left, top + 8)
        path.closeSubpath()
        painter.drawPath(path)
        if silent:
            # 静音：喇叭右边一个 ×（不再用斜线划掉整只喇叭）。
            cross = QPointF(left + 17, center.y())
            painter.drawLine(cross + QPointF(-3.5, -3.5), cross + QPointF(3.5, 3.5))
            painter.drawLine(cross + QPointF(-3.5, 3.5), cross + QPointF(3.5, -3.5))
        else:
            self._paint_channel(painter, top, left)

    def _paint_channel(self, painter: QPainter, top: float, left: float) -> None:
        """在喇叭右边标出当前声道：L / R，选中的那一路更亮。"""
        font = QFont(theme.FONT_DEFAULT)
        font.setPixelSize(8)
        font.setBold(True)
        for label, x, selected in (
            ("L", left + 14.75, self.audio_channel in (0, self.CHANNEL_LEFT)),
            ("R", left + 20.25, self.audio_channel in (0, self.CHANNEL_RIGHT)),
        ):
            if not self.property('tileButton') and _overlay_hovered(self):
                colour = QColor("#04161f")
                if not selected:
                    colour.setAlpha(135)
            elif selected:
                colour = QColor(theme.ACCENT)
            else:
                colour = QColor("#9499a0" if self.muted else "#6d737d")
                colour.setAlpha(150)
            # Center the visible glyph outline, avoiding font baseline/hinting
            # offsets that put these tiny capitals above or below the speaker.
            glyph = QPainterPath()
            glyph.addText(QPointF(), font, label)
            bounds = glyph.boundingRect()
            glyph.translate(x - bounds.center().x(), top + 6 - bounds.center().y())
            painter.fillPath(glyph, colour)



class VolumeSlider(SettingsSlider):
    """Give direct volume slider input priority over playback shortcuts."""

    def event(self, event):
        if (event.type() == QEvent.ShortcutOverride
                and event.modifiers() in (Qt.NoModifier, Qt.KeypadModifier)
                and event.key() in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down,
                                    Qt.Key_PageUp, Qt.Key_PageDown, Qt.Key_Home, Qt.Key_End)):
            event.accept()
            return True
        return super().event(event)

    def wheelEvent(self, event):
        apply_volume_wheel(self, event)

    def step_volume(self, delta):
        self.setValue(self.value() + delta)


class VolumePopup(QFrame):
    visibilityChanged = Signal(bool)

    def showEvent(self, event):
        super().showEvent(event)
        self.visibilityChanged.emit(True)

    def hideEvent(self, event):
        super().hideEvent(event)
        self.visibilityChanged.emit(False)

    def paintEvent(self, event) -> None:
        # Paint the styled background explicitly for this translucent tool window.
        option = QStyleOption()
        option.initFrom(self)
        painter = QPainter(self)
        self.style().drawPrimitive(QStyle.PE_Widget, option, painter, self)


@lru_cache(maxsize=2)
def _scissors_icon(accent):
    svg = Path(theme.asset('lucide-scissors.svg')).read_bytes()
    return QSvgRenderer(svg.replace(b'currentColor', accent.encode()))


class SaveClipButton(TileButton):
    def __init__(self):
        super().__init__()
        self.setObjectName('TileCtrl')
        self.setFixedSize(26, 26)
        self.setAccessibleName('保存即时回放片段')
        self.export_state = 'idle'
        self.export_key = None
        self._spin = QVariantAnimation(self, startValue=0., endValue=360.,
                                       duration=motion_profile.value('cache'), loopCount=-1)
        self._spin.valueChanged.connect(lambda _angle: self.update())
        self._restore = QTimer(self, singleShot=True, interval=2000)
        self._restore.timeout.connect(lambda: self.set_export_state('idle'))
        self._opacity_connection = None
        self.hide()

    def set_export_state(self, state, key=None):
        names = {'idle': '保存即时回放片段', 'exporting': '正在导出即时回放', 'saved': '已保存即时回放'}
        self.setAccessibleName(names[state])
        self.export_state = state
        self.export_key = key
        self._restore.stop()
        if state == 'saved':
            self._restore.start()
        self._sync_spin()
        self.update()

    def _sync_spin(self):
        if (self.export_state == 'exporting' and self.isVisible()
                and self.window().windowOpacity() > 0 and motion.enabled()):
            self._spin.start()
        else:
            self._spin.stop()

    def showEvent(self, event):
        super().showEvent(event)
        # A transparent control bar can stay mapped while its opacity is zero.
        window = self.window().windowHandle()
        if window is not None:
            self._opacity_connection = window.opacityChanged.connect(self._sync_spin)
        self._sync_spin()

    def hideEvent(self, event):
        self._spin.stop()
        if self._opacity_connection:
            self.disconnect(self._opacity_connection)
            self._opacity_connection = None
        super().hideEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as painter:
            self._scale_press(painter)
            if self.export_state == 'idle':
                _scissors_icon(theme.ACCENT).render(painter, QRectF(3, 3, 20, 20))
                return
            painter.setRenderHint(QPainter.Antialiasing)
            if self.export_state == 'exporting':
                painter.setPen(QPen(theme.qcolor(theme.ACCENT), 2, Qt.SolidLine, Qt.RoundCap))
                painter.drawArc(QRectF(5, 5, 16, 16), round(-16 * self._spin.currentValue()),
                                16 * motion_profile.value('cache', 'arc'))
            else:
                painter.setPen(QPen(theme.qcolor(theme.SUCCESS), 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
                check = QPainterPath(QPointF(5.5, 13.5))
                check.lineTo(10.5, 18.5)
                check.lineTo(20.5, 7.5)
                painter.drawPath(check)


class RecordingButton(TileButton):
    # The two capture buttons float over video, outside the text menu layout.
    ACTIONS_STYLE = ('QMenu { min-width: 0; background: transparent; border: none; padding: 0; }'
                     'QMenu::item:selected { background: transparent; }')

    def open_actions(self, tile, recording, caching, pending):
        menu = motion.AnimatedMenu(tile)
        menu.setWindowFlags(menu.windowFlags() | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint)
        menu.setAttribute(Qt.WA_TranslucentBackground)
        menu.setStyleSheet(self.ACTIONS_STYLE)
        label = '取消录制请求' if pending else '停止录制' if recording else '开始录制'
        for code, active, name, callback in (
                ('REC', recording or pending, label, tile.recordingRequested.emit),
                ('IR', caching, '关闭即时回放' if caching else '开启即时回放', tile.instantReplayRequested.emit)):
            action = QWidgetAction(menu)
            action.setText(name)
            item = CaptureActionButton(code, active, name, over_video=bool(self.property('overVideo')))
            item.setFixedSize(max(56, self.width()), self.height())
            item.clicked.connect(action.trigger)
            row = QWidget()
            layout = QVBoxLayout(row)
            layout.setContentsMargins(0, 4 if menu.actions() else 0, 0, 0)
            layout.addWidget(item)
            action.setDefaultWidget(row)
            action.triggered.connect(callback)
            menu.addAction(action)
            menu.hovered.connect(lambda current, a=action, b=item: b.set_popup_open(current == a))
        self.set_popup_open(True)
        menu.aboutToHide.connect(lambda: self.set_popup_open(False))
        menu.aboutToHide.connect(menu.deleteLater)
        tile.roomChanged.connect(menu.hide)
        size = menu.sizeHint()
        target = self.mapToGlobal(QPoint((self.width() - size.width()) // 2, -size.height() - 5))
        menu.popup(target)
        # Keyboard activation may leave the pointer on another monitor.
        if self.screen().availableGeometry().contains(QRect(target, menu.size())):
            menu.move(target)

    def _paint_button(self, painter, option):
        super()._paint_button(painter, option)
        if not self.property('captureMenu'):
            return
        color = self.palette().buttonText().color()
        if self.property('replayOnly'):
            color = theme.qcolor(theme.ACCENT)
        elif self.property('recording'):
            color = theme.qcolor(theme.ERROR)
        x = (self.width() + self.fontMetrics().horizontalAdvance(self.text().rstrip())) / 2 + 1
        y = self.height() / 2
        if self.property('playbackPopupOpen'):
            half = 3 if self.width() < 56 else 4
            x = min(x, self.width() - half - 1)
            arrow = QPainterPath(QPointF(x - half, y + half / 2))
            arrow.lineTo(x, y - half / 2)
            arrow.lineTo(x + half, y + half / 2)
        else:
            arrow = QPainterPath(QPointF(x - 2, y - 4))
            arrow.lineTo(x + 2, y)
            arrow.lineTo(x - 2, y + 4)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(color, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(arrow)

    def paintEvent(self, event):
        managed_recording = self.property('managedRecording') and self.property('recording')
        if not self.property('replayOnly') and not managed_recording:
            return super().paintEvent(event)
        option = QStyleOptionButton()
        self.initStyleOption(option)
        option.text = ''
        option.icon = QIcon()
        painter = QPainter(self)
        if self.property('tileButton'):
            self._paint_button(painter, option)
        else:
            self.style().drawControl(QStyle.CE_PushButton, option, painter, self)
        ink = theme.ERROR if managed_recording else (
            '#04161f' if not self.property('tileButton') and _overlay_hovered(self) else theme.ACCENT)
        painter.setPen(QColor(ink))
        painter.setFont(self.font())
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())


class CaptureActionButton(RecordingButton):
    def __init__(self, code, active, name, *, over_video):
        super().__init__('● REC' if code == 'REC' else '■ IR')
        self.setProperty('overVideo', over_video)
        self.setObjectName('TileCtrl')
        self.setProperty('tileButton', True)
        self.setProperty('recording', active and code == 'REC')
        self.setProperty('replayOnly', active and code == 'IR')
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.setCursor(Qt.PointingHandCursor)

    def _paint_button(self, painter, option):
        painter.save()
        self._scale_press(painter)
        rect = QRectF(self.rect()).adjusted(.5, .5, -.5, -.5)
        over_video = self.property('overVideo')
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen if over_video else QPen(theme.qcolor(theme.BORDER), 1))
        painter.setBrush(QColor(*theme.VIDEO_CONTROL_BACKING) if over_video else theme.qcolor(theme.ELEVATED))
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        painter.restore()
        super()._paint_button(painter, option)


def _overlay_hovered(button: QPushButton) -> bool:
    return bool(button.property('overVideo') and button.isEnabled()
                and (button.underMouse() or button.property('hovered') is True))


def _icon_color(button: QPushButton, hover_dark: bool = True) -> QColor:
    """图标颜色：平时浅色；悬停时按钮底变成主题色，图标要反过来用深色。"""
    if button.property('tileButton'):
        ink = '#ffffff' if button.property('overVideo') else ('#202630' if theme.is_light() else '#e7ebf0')
        color = QColor(ink)
        if not button.isEnabled():
            color.setAlpha(105)
        return color
    if button.property('overVideo'):
        return QColor('#04161f' if _overlay_hovered(button) else '#ffffff')
    if button.underMouse() or button.property("hovered") is True:
        return QColor("#04161f") if hover_dark else QColor(theme.ACCENT)
    if theme.is_light() and (button.objectName() in ("ChipButton", "BarIcon")
                            or button.objectName() == "TileCtrl"):
        return theme.qcolor(theme.TEXT2)
    return QColor("#e7ebf0")


class SidebarToggleButton(QPushButton):
    """分栏轮廓和方向箭头，随关注栏的摆放方向转动。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("SidebarToggle")
        self.setFixedSize(24, 24)
        self.setCursor(Qt.PointingHandCursor)
        self.set_orientation(False, False)

    def set_orientation(self, portrait: bool, collapsed: bool) -> None:
        self.portrait = bool(portrait)
        self.collapsed = bool(collapsed)
        self.setAccessibleName('展开关注栏' if self.collapsed else '收起关注栏')
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        pen = QPen(theme.qcolor(theme.TEXT1 if self.underMouse() else theme.TEXT2), 1.5)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        painter.translate(QRectF(self.rect()).center())
        if hasattr(self, '_dock_feedback'):
            self._dock_feedback.transform(painter)
        if self.portrait:
            painter.rotate(90)
        painter.drawRoundedRect(QRectF(-6.75, -6.75, 13.5, 13.5), 2.25, 2.25)
        painter.drawLine(QPointF(-2.25, -6.75), QPointF(-2.25, 6.75))
        tail, tip = (0.75, 3.0) if self.collapsed else (3.0, 0.75)
        painter.drawPolyline(QPolygonF([QPointF(tail, -2.25), QPointF(tip, 0), QPointF(tail, 2.25)]))


class ReplayButton(TileButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('TileCtrl')
        self.setFixedSize(26, 26)
        self.setCheckable(True)
        self.setToolTip('回看这路直播')
        self.setAccessibleName(self.toolTip())

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        self._scale_press(painter)
        center = QRectF(self.rect()).center()
        color = _icon_color(self)
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
               f'stroke="{color.name()}" stroke-opacity="{color.alphaF()}" stroke-width="1.9" '
               f'stroke-linecap="round" stroke-linejoin="round"><path d="{REPLAY_ICON_PATH}"/></svg>')
        QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(center.x() - 9, center.y() - 9, 18, 18))
        if self.isChecked():
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.qcolor(theme.ACCENT))
            painter.drawEllipse(QPointF(center.x() + 8, center.y() + 8), 1.6, 1.6)


class ReplayLatestButton(TileButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName('TileCtrl')
        self.setProperty('tileButton', True)
        self.setFixedSize(26, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip('回到最新时间')
        self.setAccessibleName(self.toolTip())

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        self._scale_press(painter)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(QRectF(self.rect()).center())
        painter.setPen(QPen(_icon_color(self), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPolygon(QPolygonF([QPointF(-6, -5), QPointF(2, 0), QPointF(-6, 5)]))
        painter.drawLine(QPointF(5.5, -5), QPointF(5.5, 5))


class DanmakuSettingsButton(TileButton):
    """Monochrome outline gear; never rendered through an emoji font."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TileCtrl")
        self.setFixedSize(26, 26)
        self.setCursor(Qt.PointingHandCursor)
        self.setAccessibleName("弹幕观看设置")

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        self._scale_press(painter)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.translate(QRectF(self.rect()).center())
        painter.setPen(QPen(_icon_color(self), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        path = QPainterPath()
        for index in range(32):
            angle = math.radians(index * 360 / 32 - 90)
            radius = 8 if index % 4 in (1, 2) else 6.3
            point = QPointF(radius * math.cos(angle), radius * math.sin(angle))
            if index == 0:
                path.moveTo(point)
            else:
                path.lineTo(point)
        path.closeSubpath()
        painter.drawPath(path)
        painter.drawEllipse(QPointF(0, 0), 2.6, 2.6)


class PauseButton(TileButton):
    """暂停 / 继续：最常见的 ⏸ / ▶ 图形按钮。"""

    def __init__(self, parent=None, size: int = theme.TILE_CONTROL_HEIGHT):
        super().__init__(parent)
        self.setObjectName("TileCtrl")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(size + 8, size)
        self.paused = False
        self._update_tooltip()

    def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)
        self._update_tooltip()
        self.update()

    def _update_tooltip(self) -> None:
        self.setToolTip("继续播放" if self.paused else "暂停这一路")

    def paintEvent(self, event) -> None:
        super().paintEvent(event)          # 背景交给样式表
        painter = QPainter(self)
        self._scale_press(painter)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setPen(Qt.NoPen)
        painter.setBrush(_icon_color(self))
        center = QRectF(self.rect()).center()
        if self.paused:
            # ▶ 继续
            path = QPainterPath()
            path.moveTo(center.x() - 10 / 3, center.y() - 6)
            path.lineTo(center.x() + 20 / 3, center.y())
            path.lineTo(center.x() - 10 / 3, center.y() + 6)
            path.closeSubpath()
            painter.drawPath(path)
        else:
            # ⏸ 暂停
            painter.drawRoundedRect(
                QRectF(center.x() - 5.2, center.y() - 6, 3.6, 12), 1.3, 1.3)
            painter.drawRoundedRect(
                QRectF(center.x() + 1.6, center.y() - 6, 3.6, 12), 1.3, 1.3)


class RefreshButton(TileButton):
    """刷新：两个箭头首尾相接的圆环图标。"""

    def __init__(self, parent=None, size: int = theme.TILE_CONTROL_HEIGHT,
                 object_name: str = "TileCtrl"):
        super().__init__(parent)
        self.setObjectName(object_name)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(size if object_name == 'TileCtrl' else size + (6 if size < 30 else 8), size)
        self.setToolTip("刷新")
        self._angle = 0.0
        self._spin = QVariantAnimation(self)
        self._spin.setStartValue(0.0)
        self._spin.setEndValue(360.0)
        self._spin.setDuration(motion_profile.value('reload'))
        self._spin.setLoopCount(-1)
        self._spin.setEasingCurve(QEasingCurve.Linear)
        self._spin.valueChanged.connect(self._spin_frame)

    def _spin_frame(self, angle):
        self._angle = angle
        self.update()

    def set_refreshing(self, busy):
        self.setProperty("refreshing", busy)
        if busy and self._spin.state() == QAbstractAnimation.Running and motion.enabled():
            return
        self._spin.stop()
        self._angle = 0.0
        if busy and self.isVisible() and motion.enabled():
            self._spin.start()
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self.set_refreshing(bool(self.property("refreshing")))

    def hideEvent(self, event):
        self._spin.stop()
        super().hideEvent(event)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        self._scale_press(painter)
        painter.setRenderHint(QPainter.Antialiasing, True)
        center = QPointF(self.width() / 2, self.height() / 2)
        painter.translate(center)
        if hasattr(self, '_dock_feedback'):
            self._dock_feedback.transform(painter)
        painter.rotate(self._angle)
        navigation = self.objectName() == 'NavigationButton'
        if self.property("refreshing"):
            color = QColor(theme.ACCENT)
        elif navigation:
            color = navigation_icon_color(self)
        else:
            color = _icon_color(self, hover_dark=self.objectName() not in ("ChipButton", "BarIcon"))
        radius = min(6.0 if navigation else 7.0, self.height() / 2 - 5)
        painter.translate(-center)
        rect = QRectF(center.x() - radius, center.y() - radius, radius * 2, radius * 2)
        pen = QPen(color, 1.3 if navigation else 1.7)
        pen.setCapStyle(Qt.RoundCap if navigation else Qt.FlatCap)
        painter.setPen(pen)
        painter.setBrush(Qt.NoBrush)
        painter.drawArc(rect, 40 * 16, 140 * 16)
        painter.drawArc(rect, 220 * 16, 140 * 16)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        for angle, direction in ((40, -1), (220, -1)):
            _draw_arrow_head(painter, center, radius, angle, direction, 2.5 if navigation else 3.4)


@lru_cache(maxsize=2)
def _reload_icon(color):
    svg = Path(theme.asset('tabler-reload.svg')).read_bytes()
    return QSvgRenderer(svg.replace(b'currentColor', color.encode()))


class ReconnectButton(TileButton):
    """BewlyCat floating refresh, fitted inside the existing tile hit target."""

    def __init__(self):
        super().__init__()
        self.setObjectName('TileCtrl')
        self.setProperty('customControlSurface', True)
        self.setFixedSize(theme.TILE_CONTROL_HEIGHT, theme.TILE_CONTROL_HEIGHT)
        self.setAccessibleName('重新连接这一路')
        self._zoom = QVariantAnimation(self, duration=300, startValue=1., endValue=1.)
        self._zoom.setEasingCurve(motion.SWITCH_TRANSITION_EASING)
        self._tint = QVariantAnimation(self, duration=300, startValue=0., endValue=0.)
        self._spin = QVariantAnimation(self, duration=600, startValue=0., endValue=360.)
        for animation, first, second in ((self._tint, (.25, .1), (.25, 1)),
                                          (self._spin, (.42, 0), (.58, 1))):
            curve = QEasingCurve(QEasingCurve.BezierSpline)
            curve.addCubicBezierSegment(QPointF(*first), QPointF(*second), QPointF(1, 1))
            animation.setEasingCurve(curve)
        for animation in (self._zoom, self._tint, self._spin):
            animation.valueChanged.connect(self.update)
        self._click_curve = self._spin.easingCurve()
        self.clicked.connect(self._rotate)

    def _rotate(self):
        if self.isVisible() and motion.enabled():
            self._spin.stop()
            self._spin.setLoopCount(1)
            self._spin.setEasingCurve(self._click_curve)
            self._spin.start()

    def set_refreshing(self, busy):
        self.setProperty('refreshing', busy)
        spin = self._spin
        if not busy:
            # Finish the current turn without snapping the arrow back to the top.
            if spin.loopCount() < 0:
                spin.setLoopCount(spin.currentLoop() + 1)
        elif self.isVisible() and motion.enabled():
            if spin.loopCount() != -1:
                # Keep the current angle when a click becomes a pending request.
                angle = spin.currentValue()
                spin.setLoopCount(-1)
                spin.setEasingCurve(QEasingCurve.Linear)
                spin.setCurrentTime(round(angle * spin.duration() / 360))
            if spin.state() != QAbstractAnimation.Running:
                spin.start()

    def showEvent(self, event):
        super().showEvent(event)
        if self.property('refreshing'):
            self.set_refreshing(True)

    def _press_feedback(self):
        self._feedback()

    def _release_feedback(self):
        self._feedback()

    def _feedback(self):
        hot = self.isEnabled() and (self.underMouse() or self.property('hovered'))
        zoom = .9 if self.isDown() else 1.1 if hot else 1.
        for animation, target in ((self._zoom, zoom), (self._tint, 1. if hot else 0.)):
            if animation.endValue() != target:
                current = animation.currentValue()
                animation.stop()
                animation.setDuration(300 if motion.enabled() else 0)
                animation.setStartValue(current)
                animation.setEndValue(target)
                animation.start()

    def event(self, event):
        result = super().event(event)
        if event.type() in (QEvent.Enter, QEvent.Leave, QEvent.EnabledChange) or (
                event.type() == QEvent.DynamicPropertyChange and event.propertyName() == b'hovered'):
            self._feedback()
        return result

    def hideEvent(self, event):
        for animation, value in ((self._zoom, 1.), (self._tint, 0.)):
            animation.stop()
            animation.setStartValue(value)
            animation.setEndValue(value)
        self._spin.stop()
        self._spin.setCurrentTime(0)
        super().hideEvent(event)

    def paintEvent(self, event):
        light = theme.is_light()
        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.Antialiasing)
            painter.translate(QRectF(self.rect()).center())
            # Leave room for the hover scale without clipping the rim or moving adjacent actions.
            scale = self.width() / 45 * self._zoom.currentValue()
            painter.scale(scale, scale)
            tint = self._tint.currentValue()
            fill = QColor('#adffffff' if light else '#ad35383c')
            hover = QColor('#add9d9d9' if light else '#ad383b3f')
            rgb = [round(a + (b - a) * tint) for a, b in zip(fill.getRgb(), hover.getRgb())]
            painter.setBrush(QColor(*rgb))
            painter.setPen(QPen(QColor(131, 131, 145, 46 if light else 41), .89))
            painter.drawEllipse(QPointF(), 19.48, 19.48)
            if light:
                edge = QRadialGradient(QPointF(), 19)
                edge.setColorAt(.48, Qt.transparent)
                edge.setColorAt(.8, QColor(255, 255, 255, 30))
                edge.setColorAt(1., QColor(255, 255, 255, 83))
                painter.setBrush(edge)
                painter.setPen(Qt.NoPen)
                painter.drawEllipse(QPointF(), 19, 19)
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(255, 255, 255, 61 if light else 15), 1))
            painter.drawEllipse(QPointF(), 18.5, 18.5)
            ink = '#15181e' if light else '#f1f2f4'
            if self.hasFocus() and getattr(self, '_keyboard_focus', False):
                painter.setPen(QPen(QColor(ink), 1.5))
                painter.drawEllipse(QPointF(), 17, 17)
            painter.rotate(self._spin.currentValue())
            _reload_icon(ink).render(painter, QRectF(-10.625, -10.625, 21.25, 21.25))


class DanmakuToggleButton(TileButton):
    """画面弹幕开关：开启时在右下角画一个勾（和 B 站播放器一样），不靠整块底色区分。"""

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.isChecked():
            return
        painter = QPainter(self)
        self._scale_press(painter)
        painter.setRenderHint(QPainter.Antialiasing, True)
        ink = '#04161f' if not self.property('tileButton') and _overlay_hovered(self) else theme.ACCENT
        pen = QPen(QColor(ink), 1.8)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        painter.setPen(pen)
        x = self.width() - 10.5
        y = self.height() - 8.0
        path = QPainterPath()
        path.moveTo(x, y)
        path.lineTo(x + 2.6, y + 2.6)
        path.lineTo(x + 6.0, y - 3.6)
        painter.drawPath(path)


def _draw_arrow_head(painter: QPainter, center, radius: float, angle: float,
                     direction: int, size: float = 3.4) -> None:
    """在圆环的指定角度处画一个顺着切线的箭头。"""
    radians = math.radians(angle)
    x = center.x() + radius * math.cos(radians)
    y = center.y() - radius * math.sin(radians)
    tangent = math.radians(angle + 90 * direction)
    tip = QPointF(x + size * math.cos(tangent), y - size * math.sin(tangent))
    left = QPointF(x + size * 0.95 * math.cos(tangent + 2.4),
                   y - size * 0.95 * math.sin(tangent + 2.4))
    right = QPointF(x + size * 0.95 * math.cos(tangent - 2.4),
                    y - size * 0.95 * math.sin(tangent - 2.4))
    painter.drawPolygon(QPolygonF([tip, left, right]))
