"""Inline accent and installed-font choices using the shared settings controls."""
from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QSize, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFontDatabase, QPainter
from PySide6.QtWidgets import QGraphicsEffect, QGridLayout, QLabel, QLayout, QSpinBox, QVBoxLayout, QWidget

from . import motion, theme
from .appearance_preferences import normalize
from .settings_material import segment_motion_enabled
from .ui import ActionButton, SelectControl, StepperControl
from .ui.color_dialog import ColorBoard, ColorPalette


class _BoardEffect(QGraphicsEffect):
    progress = 0.

    def draw(self, painter):
        t = self.progress
        right = self.sourceBoundingRect().right()
        painter.save()
        painter.setOpacity(t)
        painter.translate(right, -4 * (1 - t))
        painter.scale(.96 + .04*t, .96 + .04*t)
        painter.translate(-right, 0)
        offset = QPoint()
        image = self.sourcePixmap(Qt.LogicalCoordinates, offset)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        painter.drawPixmap(offset, image)
        painter.restore()


class _BoardClip(QWidget):
    def minimumSizeHint(self):
        # Let the board shrink to zero before the outer settings card catches up.
        return QSize(0, 0)


class SettingsThemeEditor(QWidget):
    changed = Signal()

    def __init__(self, settings, parent=None, *, font_grid=None):
        super().__init__(parent)
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setVerticalSpacing(14)
        grid.setColumnStretch(1, 1)
        palette = QGridLayout()
        palette.setAlignment(Qt.AlignTop)
        grid.setAlignment(Qt.AlignTop)
        palette.setVerticalSpacing(0)
        palette.setColumnStretch(1, 1)
        grid.addLayout(palette, 0, 0, 1, 2)
        palette.addWidget(QLabel('主题色'), 0, 0)
        self.swatch_palette = ColorPalette((
            ('', '默认蓝色', lambda: '#007ba8' if theme.is_light() else '#00a1d6'),
            ('#20b976', '绿色', '#20b976'), ('#8866ee', '紫色', '#8866ee'),
            ('#ef638e', '粉色', '#ef638e'), ('#f58b32', '橙色', '#f58b32'),
            ('custom', '自定义主题色', None)), self)
        self.swatch_palette.selected.connect(self._choose_accent)
        palette.addWidget(self.swatch_palette, 0, 1, Qt.AlignRight)

        self.custom_controls = _BoardClip(self)
        self.custom_controls.hide()
        self.custom_controls.setMaximumHeight(0)
        self._board = None
        self._expanded = False
        palette.addWidget(self.custom_controls, 1, 0, 1, 2)
        if font_grid is not None:
            grid = font_grid
        grid.addWidget(QLabel('界面字体'), 2, 0)
        self.font = SelectControl(grid.parentWidget())
        self.font.setFixedWidth(180)
        self.font.setAccessibleName('界面字体')
        self.font.addItem('系统默认', '')
        for family in QFontDatabase.families():
            self.font.addItem(family, family)
        self.font.currentIndexChanged.connect(self._font_changed)
        grid.addWidget(self.font, 2, 1, Qt.AlignRight)
        font_size_label = QLabel('界面字号')
        font_size_hint = '字体与字号用于主界面、设置、按钮和列表；弹幕及视频内文字仍由各自设置控制。'
        font_size_label.setToolTip(font_size_hint)
        grid.addWidget(font_size_label, 3, 0)
        self.font_size = QSpinBox()
        self.font_size.setRange(11, 20)
        self.font_size.setSuffix(' px')
        self.font_size.setAccessibleName('界面字号')
        self.font_size.setToolTip(font_size_hint)
        self.font_size.valueChanged.connect(self._font_changed)
        grid.addWidget(StepperControl(self.font_size), 3, 1, Qt.AlignRight)
        self.set_values(settings)

    def set_values(self, settings):
        self._values = normalize(settings)
        self._expanded = False
        if self._board is not None:
            self._reveal.stop()
            self._settle()
        index = self.font.findData(self._values['appearance_font'])
        previous = self.font.blockSignals(True)
        self.font.setCurrentIndex(max(0, index))
        self.font.blockSignals(previous)
        previous = self.font_size.blockSignals(True)
        self.font_size.setValue(self._values['appearance_font_size'])
        self.font_size.blockSignals(previous)
        self._sync_swatch()

    def values(self):
        return {**self._values, 'appearance_font': self.font.currentData() or '',
                'appearance_font_size': self.font_size.value()}

    def _prepare_board(self):
        if self._board is not None:
            return
        # Clip a full-size board so the colour field never changes shape mid-transition.
        clip = QVBoxLayout(self.custom_controls)
        clip.setSizeConstraint(QLayout.SetNoConstraint)
        clip.setContentsMargins(0, 0, 0, 0)
        self._board = QWidget(self.custom_controls)
        clip.addWidget(self._board, 0, Qt.AlignTop)
        self._effect = _BoardEffect(self._board)
        self._board.setGraphicsEffect(self._effect)
        self._reveal = QVariantAnimation(self)
        self._reveal.setDuration(150)
        curve = QEasingCurve(QEasingCurve.BezierSpline)
        curve.addCubicBezierSegment(QPointF(.22, .61), QPointF(.36, 1), QPointF(1, 1))
        self._reveal.setEasingCurve(curve)
        self._reveal.valueChanged.connect(self._frame)
        self._reveal.finished.connect(self._settle)
        custom_layout = QVBoxLayout(self._board)
        custom_layout.setContentsMargins(0, 14, 0, 0)
        custom_layout.setSpacing(9)
        color = self._values['appearance_accent'] or theme.ACCENT
        self._color_board = ColorBoard(QColor(color), self._board, compact=True)
        custom_layout.addWidget(self._color_board)
        self._apply_color = ActionButton('应用', self._board)
        self._apply_color.setAccessibleName('应用自定义主题色')
        self._apply_color.clicked.connect(self._apply_custom_accent)
        self._color_board.validityChanged.connect(self._apply_color.setEnabled)
        custom_layout.addWidget(self._apply_color, 0, Qt.AlignRight)
        self._settle()

    @property
    def color_board(self):
        # The control library takes the board directly without opening the swatch.
        self._prepare_board()
        return self._color_board

    @property
    def apply_color(self):
        self._prepare_board()
        return self._apply_color

    def _frame(self, progress):
        self._effect.progress = progress
        self._effect.update()
        self.custom_controls.setMaximumHeight(round(self._board.sizeHint().height() * progress))

    def _settle(self):
        self._effect.setEnabled(False)
        self._board.setMinimumHeight(0)
        self._effect.progress = float(self._expanded)
        self.custom_controls.setVisible(self._expanded)
        self.custom_controls.setMaximumHeight(16777215 if self._expanded else 0)

    def _show_board(self, expanded):
        if self._expanded == expanded:
            return
        self._expanded = expanded
        self._reveal.stop()
        self.custom_controls.setAttribute(Qt.WA_TransparentForMouseEvents, not expanded)
        if not self.isVisible() or not motion.enabled():
            self._settle()
            return
        self._board.setMinimumHeight(self._board.sizeHint().height())
        self._effect.setEnabled(True)
        self.custom_controls.show()
        self._reveal.setStartValue(self._effect.progress)
        self._reveal.setEndValue(float(expanded))
        self._reveal.start()

    def _choose_accent(self, key, pointer):
        if key != 'custom':
            self._show_board(False)
            self.set_accent(key, pointer)
            return
        if self._board is None:
            self._prepare_board()
        elif self.custom_controls.isHidden():
            color = self._values['appearance_accent'] or theme.ACCENT
            self.color_board.setCurrentColor(QColor(color))
        self._show_board(not self._expanded)
        self._sync_swatch(pointer)

    def _apply_custom_accent(self):
        self._show_board(False)
        self.set_accent(self.color_board.currentColor().name())
        self.swatch_palette.buttons['custom'].setFocus(Qt.OtherFocusReason)

    def set_accent(self, color, pointer=False):
        self._values['appearance_accent'] = color
        self._sync_swatch(pointer)
        self.changed.emit()

    def _sync_swatch(self, pointer=False):
        color = self._values['appearance_accent']
        key = color if not self._expanded and color in self.swatch_palette.buttons else 'custom'
        self.swatch_palette.set_current(key, animate=pointer and segment_motion_enabled(self))

    def _font_changed(self, *_args):
        self.changed.emit()
