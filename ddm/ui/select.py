"""Shared compact selector using Qt's model, popup placement and input handling."""
from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QFont, QFontDatabase, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QComboBox, QFrame, QLabel, QLineEdit, QListView, QSizePolicy, QStyle, QStyledItemDelegate, QVBoxLayout, QWidget

from .. import theme
from ..search import matches_query


def _paint_item_icon(painter, rect, icon):
    if not isinstance(icon, QIcon) or icon.isNull():
        return 0
    icon.paint(painter, round(rect.left()) + 10, round(rect.center().y()) - 10, 20, 20)
    return 26


class _SelectDelegate(QStyledItemDelegate):
    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        size.setHeight(max(theme.CONTROL_HEIGHT, option.fontMetrics.height() + 12))
        return size

    def paint(self, painter, option, index):
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(option.rect).adjusted(2, 1, -2, -1)
        selected = bool(option.state & QStyle.State_Selected)
        if not option.state & QStyle.State_Enabled:
            painter.setOpacity(.45)
        if selected:
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.qcolor(theme.ACCENT_SOFT))
            painter.drawRoundedRect(rect, theme.RADIUS_MD, theme.RADIUS_MD)
        painter.setPen(theme.qcolor(theme.ACCENT if selected else theme.TEXT1))
        painter.setFont(option.font)
        inset = _paint_item_icon(painter, rect, index.data(Qt.DecorationRole)) if self.show_icons else 0
        painter.drawText(rect.adjusted(10 + inset, 0, -10, 0), Qt.AlignVCenter | Qt.AlignLeft,
                         option.fontMetrics.elidedText(str(index.data()), Qt.ElideRight, max(0, int(rect.width()) - 20 - inset)))
        painter.restore()


class SelectControl(QComboBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._popup_prepared = False
        self._hint_key = None
        self._hint_width = None
        self._watch_size_model(self.model())
        self.setProperty('customControlSurface', True)
        self.setFixedHeight(theme.CONTROL_HEIGHT)
        self.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
        self.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(8)
        self.setMaxVisibleItems(8)
        self.setCursor(Qt.PointingHandCursor)
        self.currentTextChanged.connect(self.setToolTip)
        theme.signals().changed.connect(self.update)

    def _prepare_popup(self):
        if self._popup_prepared:
            return
        self._popup_prepared = True
        view = QListView(self)
        view.viewport().setCursor(Qt.PointingHandCursor)
        view.setFrameShape(QFrame.NoFrame)
        view.setProperty('customItemSurface', True)
        view.setStyleSheet('QListView {background: transparent; border: none; padding: 4px;}')
        view.viewport().setAutoFillBackground(False)
        delegate = _SelectDelegate(view)
        delegate.show_icons = bool(self.property('showItemIcons'))
        view.setItemDelegate(delegate)
        super().setView(view)
        popup = view.window()
        popup.setObjectName('SelectPopup')
        popup.setWindowFlag(Qt.FramelessWindowHint, True)
        popup.setAttribute(Qt.WA_TranslucentBackground)
        popup.setStyleSheet(f'#SelectPopup {{background: palette(tooltip-base); border: 1px solid palette(mid); '
                           f'border-radius: {theme.RADIUS_LG}px; padding: 4px;}}')

    def view(self):
        self._prepare_popup()
        return super().view()

    def setView(self, view):
        self._prepare_popup()
        super().setView(view)

    def _watch_size_model(self, model):
        self._size_model = model
        for name in ('dataChanged', 'rowsInserted', 'rowsRemoved', 'columnsInserted',
                     'columnsRemoved', 'modelReset', 'layoutChanged'):
            getattr(model, name).connect(self._invalidate_size_hint)

    def _invalidate_size_hint(self, *_args):
        self._hint_width = None
        self.updateGeometry()

    def setModel(self, model):
        for name in ('dataChanged', 'rowsInserted', 'rowsRemoved', 'columnsInserted',
                     'columnsRemoved', 'modelReset', 'layoutChanged'):
            getattr(self._size_model, name).disconnect(self._invalidate_size_hint)
        super().setModel(model)
        self._watch_size_model(model)
        self._invalidate_size_hint()

    def sizeHint(self):
        key = (self.font().key(), self.logicalDpiX(), self.logicalDpiY(),
               self.modelColumn(), self.rootModelIndex())
        if self._hint_width is None or self._hint_key != key:
            metrics = self.fontMetrics()
            icons = self.property('showItemIcons')
            self._hint_width = max((metrics.horizontalAdvance(self.itemText(index))
                                    + (26 if icons and not self.itemIcon(index).isNull() else 0)
                                    for index in range(self.count())), default=80) + 46
            self._hint_key = key
        return QSize(self._hint_width, theme.CONTROL_HEIGHT)

    def minimumSizeHint(self):
        return QSize(min(180, self.sizeHint().width()), theme.CONTROL_HEIGHT)

    def showPopup(self):
        from ..settings_material import base_color, shadows_enabled
        popup = self.view().window()
        background = base_color(self, 'card', 'palette(tooltip-base)')
        popup.setStyleSheet(f'#SelectPopup {{background: {background}; border: 1px solid palette(mid); '
                           f'border-radius: {theme.RADIUS_LG}px; padding: 4px;}}')
        if QApplication.platformName() != 'windows':
            popup.setWindowFlag(Qt.NoDropShadowWindowHint, not shadows_enabled(self))
        super().showPopup()
        self.update()

    def hidePopup(self):
        super().hidePopup()
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(.45)
        opened = self._popup_prepared and super().view().isVisible()
        focused = self.hasFocus() or opened
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        painter.setPen(QPen(theme.qcolor(theme.ACCENT if focused else theme.BORDER), 1.5 if focused else 1))
        from ..settings_material import base_color
        painter.setBrush(theme.qcolor(theme.CONTENT_HOVER if self.underMouse() or opened else
                                     base_color(self, 'control', theme.CONTENT)))
        painter.drawRoundedRect(rect, theme.RADIUS_MD, theme.RADIUS_MD)
        painter.setPen(theme.qcolor(theme.TEXT1))
        inset = (_paint_item_icon(painter, rect, self.itemIcon(self.currentIndex()))
                 if self.property('showItemIcons') else 0)
        painter.drawText(rect.adjusted(12 + inset, 0, -32, 0), Qt.AlignVCenter | Qt.AlignLeft,
                         self.fontMetrics().elidedText(self.currentText(), Qt.ElideRight, max(0, self.width() - 46 - inset)))
        center, middle = self.width() - 18, self.height() / 2
        direction = -1 if opened else 1
        arrow = QPainterPath()
        arrow.moveTo(center - 4, middle - direction * 2)
        arrow.lineTo(center, middle + direction * 2)
        arrow.lineTo(center + 4, middle - direction * 2)
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(theme.qcolor(theme.ACCENT if opened else theme.TEXT3), 1.8,
                            Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.drawPath(arrow)


class SearchSelectControl(SelectControl):
    """Filter the popup list without changing the committed selection."""

    def __init__(self, parent=None, *, placeholder='搜索', empty_text='没有匹配的选项', show_icons=False):
        super().__init__(parent)
        self.setProperty('showItemIcons', show_icons)
        popup = self.view().window()
        header = QWidget(popup)
        header.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Maximum)
        layout = QVBoxLayout(header)
        layout.setContentsMargins(8, 8, 8, 4)
        self.search = QLineEdit(header)
        self.search.setPlaceholderText(placeholder)
        self.search.setAccessibleName(placeholder)
        self.search.setClearButtonEnabled(True)
        self.search.setFixedHeight(theme.CONTROL_HEIGHT)
        layout.addWidget(self.search)
        self.empty = QLabel(empty_text, header)
        self.empty.setObjectName('SettingsHint')
        self.empty.hide()
        layout.addWidget(self.empty)
        popup.layout().insertWidget(0, header)
        self.search.textChanged.connect(self._filter_items)
        self.search.installEventFilter(self)
        self.view().installEventFilter(self)

    def showPopup(self):
        self.search.clear()
        super().showPopup()
        # Esc 可能留下未确认的搜索高亮，重新打开时以已提交值为准。
        self.view().setCurrentIndex(self.model().index(self.currentIndex(), self.modelColumn()))
        self._resize_popup()
        self.search.setFocus(Qt.PopupFocusReason)

    def _resize_popup(self):
        view = self.view()
        popup = view.window()
        if not popup.isVisible():
            return
        self.search.parentWidget().updateGeometry()
        popup.layout().invalidate()
        popup.layout().activate()
        visible = [row for row in range(self.count()) if not view.isRowHidden(row)]
        row_height = max(1, view.sizeHintForRow(visible[0]) if visible else theme.CONTROL_HEIGHT)
        margins = view.contentsMargins()
        padding = margins.top() + margins.bottom()
        bounds = self.screen().availableGeometry()
        overhead = popup.height() - view.height() + padding
        rows = min(max(1, len(visible)), self.maxVisibleItems(),
                   max(1, (bounds.height() - overhead) // row_height))
        width = max(popup.width(), self.width(), self.search.parentWidget().sizeHint().width() + 10)
        view.setFixedHeight(rows * row_height + padding)
        view.doItemsLayout()
        view.scrollTo(view.currentIndex())
        popup.layout().invalidate()
        popup.adjustSize()
        popup.resize(min(width, bounds.width()), min(popup.height(), bounds.height()))
        below = self.mapToGlobal(QPoint(0, self.height())).y()
        above = self.mapToGlobal(QPoint(0, 0)).y() - popup.height()
        top = below if below + popup.height() <= bounds.bottom() + 1 else above
        popup.move(max(bounds.left(), min(popup.x(), bounds.right() - popup.width() + 1)),
                   max(bounds.top(), min(top, bounds.bottom() - popup.height() + 1)))

    def _filter_items(self, text):
        view = self.view()
        visible = []
        for row in range(self.count()):
            matches = matches_query(self.itemText(row), text)
            view.setRowHidden(row, not matches)
            if matches:
                visible.append(row)
        self.empty.setVisible(not visible)
        current = view.currentIndex()
        if not current.isValid() or current.row() not in visible:
            view.setCurrentIndex(self.model().index(visible[0], 0) if visible else self.model().index(-1, 0))
        self._resize_popup()

    def eventFilter(self, watched, event):
        if watched is self.view() and event.type() == QEvent.Show:
            # Windows 弹出动画可能在 showPopup 返回后才完成布局。
            QTimer.singleShot(0, self, self._resize_popup)
        if watched in (self.search, self.view()) and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Escape:
                self.hidePopup()
                return True
            if event.key() in (Qt.Key_Down, Qt.Key_Up):
                view = self.view()
                visible = [row for row in range(self.count()) if not view.isRowHidden(row)]
                if visible:
                    current = view.currentIndex().row()
                    position = visible.index(current) if current in visible else 0
                    if watched is view:
                        position = max(0, min(len(visible) - 1,
                                             position + (1 if event.key() == Qt.Key_Down else -1)))
                    view.setCurrentIndex(self.model().index(visible[position], 0))
                    view.scrollTo(view.currentIndex())
                    view.setFocus(Qt.ShortcutFocusReason)
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                index = self.view().currentIndex()
                if not index.isValid() or self.view().isRowHidden(index.row()):
                    return True
                if watched is self.search:
                    self.view().setFocus(Qt.ShortcutFocusReason)
                    QApplication.sendEvent(self.view(), event)
                    return True
            if (watched is self.view() and event.text().isprintable()
                    and not event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier)):
                self.search.setFocus(Qt.ShortcutFocusReason)
                QApplication.sendEvent(self.search, event)
                return True
        return super().eventFilter(watched, event)


class FontSelectControl(SearchSelectControl):
    """Installed font families with the same compact surface and popup as settings."""
    currentFontChanged = Signal(QFont)

    def __init__(self, parent=None):
        super().__init__(parent, placeholder='搜索字体名称', empty_text='没有匹配的字体')
        self.addItems(QFontDatabase.families())
        self.currentTextChanged.connect(lambda family: self.currentFontChanged.emit(QFont(family)))

    def currentFont(self):
        return QFont(self.currentText())

    def setCurrentFont(self, font):
        index = self.findText(font.family(), Qt.MatchFixedString)
        if index < 0:
            self.addItem(font.family())
            index = self.count() - 1
        self.setCurrentIndex(index)
