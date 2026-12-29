"""画面格右下角的弹幕观看设置，拖动时实时生效。"""
from PySide6.QtCore import QElapsedTimer, QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import QApplication, QCheckBox, QFrame, QGridLayout, QLabel, QMenu, QScrollArea, QWidget, QWidgetAction

from . import theme
from .config import DEFAULT_SETTINGS
from .playback_material import style_menu
from .ui import SettingsSlider, SettingsValueLabel, ActionButton, ColorDialog


class VideoDanmakuSettings(QMenu):
    STYLE_DELAY_MS = 48
    STYLE_KEYS = ('video_danmaku_size', 'video_danmaku_outline_width')
    settingsChanged = Signal(dict)
    independentChanged = Signal(bool)
    advancedRequested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("VideoDanmakuSettings")
        self.setStyleSheet(f"""
            QSlider::sub-page:horizontal {{ background: {theme.PINK}; }}
            QSlider::handle:horizontal {{ background: palette(window-text); }}
        """)
        holder = QWidget(self)
        grid = QGridLayout(holder)
        grid.setContentsMargins(14, 12, 14, 12)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(14)
        self._last_drag_move = QElapsedTimer()
        self.controls = {}
        self.labels = {}
        self.independent = QCheckBox('独立调整此格弹幕', holder)
        self.independent.setToolTip('开启时继承当前参数，之后仅调整此格；关闭后立即跟随全局设置')
        self.independent.toggled.connect(self.independentChanged.emit)
        for row, (key, label, low, high, suffix) in enumerate((
                ("video_danmaku_area", "显示区域", 10, 100, "%"),
                ("video_danmaku_opacity", "不透明度", 10, 100, "%"),
                ("video_danmaku_size", "字体大小", 12, 64, " px"),
                ("video_danmaku_speed", "弹幕速度", 50, 200, "%"),
                ("video_danmaku_outline_width", "描边宽度", 0, 6, " px"))):
            grid.addWidget(QLabel(label), row, 0)
            slider = SettingsSlider(holder)
            slider.setRange(low, high)
            self.controls[key] = slider
            if key in self.STYLE_KEYS:
                slider.installEventFilter(self)
            value_label = SettingsValueLabel()
            self.labels[key] = value_label
            slider.valueChanged.connect(
                lambda value, k=key, s=suffix: self._change_value(k, value, s))
            grid.addWidget(slider, row, 1)
            grid.addWidget(value_label, row, 2)
        self.controls["video_danmaku_area"].setToolTip("从画面顶部起占用的高度")
        self.controls["video_danmaku_size"].setToolTip("随屏幕缩放开启时，以 720 像素高为基准；小画面缓慢缩小，保留可读性")
        self.controls["video_danmaku_speed"].setToolTip("100% 为适中，约 8 秒穿过画面")
        self.controls["video_danmaku_outline_width"].setToolTip("黑色描边宽度，0 为关闭；随弹幕字体缩放")
        self.scale = QCheckBox("弹幕随屏幕缩放", holder)
        self.scale.toggled.connect(lambda checked: self.settingsChanged.emit({"video_danmaku_scale": checked}))
        grid.addWidget(QLabel('弹幕颜色'), 5, 0)
        self.color_button = ActionButton(parent=holder)
        self.color_button.setToolTip('选择弹幕颜色；开启独立调整后仅应用于此格')
        self.color_button.clicked.connect(self._choose_color)
        self._color = QColor('#ffffff')
        grid.addWidget(self.color_button, 5, 1, 1, 2)
        grid.addWidget(self.scale, 6, 0, 1, 3)
        grid.addWidget(self.independent, 7, 0, 1, 3)
        self._holder = holder
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setWidget(holder)
        self.scroll.setObjectName('PlaybackDanmakuScroll')
        self.scroll.setStyleSheet('#PlaybackDanmakuScroll { background: transparent; border: none; }')
        self.scroll.viewport().setAutoFillBackground(False)
        holder.setAutoFillBackground(False)
        wrapper = QWidgetAction(self)
        wrapper.setDefaultWidget(self.scroll)
        self.addAction(wrapper)
        self.addSeparator()
        self.addAction("更多弹幕设置", self.advancedRequested.emit)

    def eventFilter(self, watched, event):
        # Outline has just seven stops. The handle can move for many frames
        # between two valueChanged signals.
        if event.type() == QEvent.MouseMove and isinstance(watched, SettingsSlider) and watched.isSliderDown():
            self._last_drag_move.start()
        return super().eventFilter(watched, event)

    @classmethod
    def remaining_drag_delay(cls):
        popup = QApplication.activePopupWidget()
        if cls.dragging_text_style() and popup._last_drag_move.isValid():
            return max(0, cls.STYLE_DELAY_MS - popup._last_drag_move.elapsed())
        return 0

    @classmethod
    def dragging_text_style(cls):
        # A global drag also updates overlays whose own menu is closed.
        popup = QApplication.activePopupWidget()
        return isinstance(popup, cls) and any(popup.controls[key].isSliderDown()
                                              for key in cls.STYLE_KEYS)

    def _change_value(self, key: str, value: int, suffix: str) -> None:
        self.labels[key].setText(f"{value}{suffix}")
        self.settingsChanged.emit({key: value})

    def _choose_color(self):
        # Keep the picker owned by the playback window, including independent fullscreen.
        self.hide()
        dialog = ColorDialog(self._color, self.parentWidget(), compact=True)
        dialog.setAttribute(Qt.WA_DeleteOnClose)
        dialog.setWindowModality(Qt.WindowModal)
        dialog.colorSelected.connect(self._select_color)
        dialog.open()

    def _select_color(self, color):
        self.settingsChanged.emit({'video_danmaku_color': color.name(), 'video_danmaku_color_mode': 'custom'})

    def apply_settings(self, settings: dict, *, independent=None) -> None:
        if independent is not None:
            self.independent.blockSignals(True)
            self.independent.setChecked(independent)
            self.independent.blockSignals(False)
        color = QColor(str(settings.get('video_danmaku_color') or '#ffffff'))
        if not color.isValid():
            color = QColor('#ffffff')
        if color != self._color or self.color_button.icon().isNull():
            self._color = color
            swatch = QPixmap(16, 16)
            swatch.fill(color)
            self.color_button.setIcon(QIcon(swatch))
            self.color_button.setText(color.name().upper())
        for key, slider in self.controls.items():
            value = int(settings.get(key) or DEFAULT_SETTINGS[key])
            if slider.value() == value and self.labels[key].text():
                continue
            slider.blockSignals(True)
            slider.setValue(value)
            slider.blockSignals(False)
            suffix = " px" if key in ("video_danmaku_size", "video_danmaku_outline_width") else "%"
            self.labels[key].setText(f"{slider.value()}{suffix}")
        self.scale.blockSignals(True)
        self.scale.setChecked(bool(settings.get("video_danmaku_scale", True)))
        self.scale.blockSignals(False)

    def open_at(self, button, settings: dict) -> None:
        self.apply_settings(settings)
        controls = getattr(self.parentWidget(), 'controls', None)
        style_menu(self, controls.property('playbackGlassOpacity') if controls is not None else None)
        self.ensurePolished()
        anchor = button.mapToGlobal(QPoint(button.width(), 0))
        screen = button.screen().availableGeometry()
        above = anchor.y()-screen.top()-6
        below = screen.bottom()-button.mapToGlobal(button.rect().bottomLeft()).y()-6
        available = max(above, below)
        self.scroll.setFixedSize(min(self._holder.sizeHint().width()+20, screen.width()-20),
                                 min(self._holder.sizeHint().height(), max(1, available-64)))
        self.adjustSize()
        x = max(screen.left(), min(anchor.x() - self.width(), screen.right() - self.width() + 1))
        y = anchor.y() - self.height() - 6
        if above < below:
            y = button.mapToGlobal(button.rect().bottomLeft()).y() + 6
        self.popup(QPoint(x, max(screen.top(), min(y, screen.bottom() - self.height() + 1))))
        # QWidgetAction receives its final height when the menu is first shown.
        # Re-anchor synchronously with that size before the next paint.
        x = max(screen.left(), min(anchor.x()-self.width(), screen.right()-self.width()+1))
        y = (anchor.y()-self.height()-6 if above >= below else
             button.mapToGlobal(button.rect().bottomLeft()).y()+6)
        self.move(x, max(screen.top(), min(y, screen.bottom()-self.height()+1)))
