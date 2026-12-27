"""Release an editor's focus when a pointer chooses another settings surface."""
from PySide6.QtCore import QEvent, QObject, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication, QComboBox,
                               QScrollArea, QSlider, QWidget)

from .motion import SettingsStack

WHEEL_SPEEDS = (1, 2, 3, 4)
_PAGE_INPUT = (QEvent.Wheel, QEvent.MouseButtonPress, QEvent.MouseButtonDblClick,
               QEvent.KeyPress, QEvent.InputMethod)


def normalize_wheel_speed(speed):
    return speed if type(speed) is int and speed in WHEEL_SPEEDS else 1


class SettingsInputFocus(QObject):
    def __init__(self, root):
        super().__init__(root)
        QApplication.instance().installEventFilter(self)
        from .settings_scroll_diagnostics import install
        install()

    def set_wheel_speed(self, speed):
        self.parent().setProperty('settings_wheel_speed', normalize_wheel_speed(speed))

    def eventFilter(self, watched, event):
        kind = event.type()
        if kind not in _PAGE_INPUT or not isinstance(watched, QWidget):
            return False
        root = self.parent()
        if not root.isVisible() or not (watched is root or root.isAncestorOf(watched)):
            return False
        # Hosted pages have their own input root. Keep navigation clicks outside
        # the page so rapid category changes still continue the current fade.
        stack = root if isinstance(root, SettingsStack) else getattr(root, 'stack', None)
        if isinstance(stack, SettingsStack) and (watched is stack or stack.isAncestorOf(watched)):
            stack.finish_transition()
        if kind == QEvent.Wheel:
            return self._wheel(watched, event)
        if kind == QEvent.MouseButtonPress:
            focus = QApplication.focusWidget()
            if (focus is not None and root.isAncestorOf(focus) and focus is not watched
                    and not focus.isAncestorOf(watched)):
                focus.clearFocus()
        return False

    def _wheel(self, watched, event):
        popup = QApplication.activePopupWidget()
        if popup is not None and (watched is popup or popup.isAncestorOf(watched)):
            return False
        owner, blocked = watched, False
        root = self.parent()
        pixels = event.pixelDelta().y()
        delta = pixels or event.angleDelta().y()
        while owner is not None and owner is not root:
            if owner.property('settingsWheelLocal'):
                return False
            if isinstance(owner, QSlider):
                if owner.orientation() == Qt.Horizontal and owner.isEnabled():
                    return False
                blocked = True
            elif isinstance(owner, (QComboBox, QAbstractSpinBox)):
                blocked = True
            elif isinstance(owner, QAbstractItemView):
                bar = owner.verticalScrollBar()
                can_scroll = delta > 0 and bar.value() > bar.minimum() or delta < 0 and bar.value() < bar.maximum()
                if not blocked and can_scroll:
                    return False
                blocked = True  # Chain to the page at either end of a nested list.
            elif isinstance(owner, QScrollArea):
                bar = owner.verticalScrollBar()
                can_scroll = (delta > 0 and bar.value() > bar.minimum()
                               or delta < 0 and bar.value() < bar.maximum())
                if not can_scroll:
                    blocked = True
                    owner = owner.parentWidget()
                    continue
                step = bar.singleStep() * max(1, round(abs(delta) / 120))
                speed = root.property('settings_wheel_speed') or 1
                if speed > 1 and not pixels:
                    ancestor = owner.parentWidget()
                    while ancestor is not None and ancestor is not root and not isinstance(ancestor, QScrollArea):
                        ancestor = ancestor.parentWidget()
                    if ancestor is root:
                        step *= speed
                bar.setValue(bar.value() - step if delta > 0 else bar.value() + step)
                event.accept()
                return True
            owner = owner.parentWidget()
        return blocked
