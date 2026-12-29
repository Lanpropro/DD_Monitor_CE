"""Inline disclosure with one painted surface in every input state."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QPushButton

from .. import theme


class DisclosureButton(QPushButton):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setProperty('customControlSurface', True)
        self.setCheckable(True)
        self._summary = ''
        self.setAutoDefault(False)
        self.setStyleSheet(f'min-height: {theme.CONTROL_HEIGHT}px; max-height: {theme.CONTROL_HEIGHT}px; '
                          'padding: 0px; border: none; background: transparent;')
        self.setFixedHeight(theme.CONTROL_HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        theme.signals().changed.connect(self.update)

    def set_summary(self, text):
        self._summary = text
        self.setAccessibleDescription(text)
        self.update()

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(max(hint.width(), self.fontMetrics().horizontalAdvance(self.text()) + 50))
        return hint

    def minimumSizeHint(self):
        return self.sizeHint()

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        active = self.isChecked() or self.hasFocus()
        painter.setPen(QPen(theme.qcolor(theme.ACCENT if active else theme.BORDER_STRONG), 1))
        from ..settings_material import base_color
        from ..settings_material_paint import draw_control_text, glass_control_tint
        tint = glass_control_tint(self, hovered=self.underMouse(), selected=self.isChecked())
        painter.setBrush(tint or theme.qcolor(theme.ACCENT_SOFT if self.isChecked() else
                                             theme.CONTENT_HOVER if self.underMouse() else
                                             base_color(self, 'control', theme.CONTENT)))
        painter.drawRoundedRect(rect, theme.RADIUS_MD, theme.RADIUS_MD)
        ink = theme.TEXT1 if tint else theme.ACCENT if self.isChecked() else theme.TEXT2
        painter.setPen(theme.qcolor(ink))
        extra = 0
        if self._summary:
            extra = self.fontMetrics().horizontalAdvance(self._summary) + 14
            draw_control_text(painter, rect.adjusted(12, 0, -36, 0), Qt.AlignVCenter | Qt.AlignRight,
                              self._summary, tint)
        text = self.fontMetrics().elidedText(self.text(), Qt.ElideRight, max(0, self.width() - 50 - extra))
        draw_control_text(painter, rect.adjusted(12, 0, -36-extra, 0), Qt.AlignVCenter | Qt.AlignLeft, text, tint)
        x, y = self.width() - 18, self.height() / 2
        arrow = QPainterPath()
        arrow.moveTo(x - 4, y + (2 if self.isChecked() else -2))
        arrow.lineTo(x, y + (-2 if self.isChecked() else 2))
        arrow.lineTo(x + 4, y + (2 if self.isChecked() else -2))
        painter.setPen(QPen(theme.qcolor(theme.TEXT1 if tint else theme.TEXT2), 1.5,
                            Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(arrow)
