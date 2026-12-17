"""Responsive settings sections; pages keep ownership of controls and values."""
from PySide6.QtCore import QCoreApplication, QEvent, QSize, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget
from .ui import SettingsSurface


class SettingsSection(SettingsSurface):
    def __init__(self, title, parent=None, *, heading_action=None):
        super().__init__(parent)
        self.setObjectName('SettingsSection')
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 16, 18, 18)
        box.setSpacing(14)
        heading = QLabel(title, self)
        heading.setObjectName('SettingsSectionTitle')
        if heading_action is None:
            box.addWidget(heading)
        else:
            header = QHBoxLayout()
            header.setSpacing(6)
            header.addWidget(heading)
            header.addWidget(heading_action)
            header.addStretch(1)
            box.addLayout(header)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(12)
        self.grid.setColumnStretch(1, 1)
        box.addLayout(self.grid)
        box.addStretch(1)


def refresh_grid_item(grid, widget):
    # Qt caches the item's height for a given width across inline changes.
    # Replace just that item, preserving the widget, position and alignment.
    index = grid.indexOf(widget)
    position = grid.getItemPosition(index)
    item = grid.takeAt(index)
    grid.addWidget(widget, *position, item.alignment())


class SettingsColumns(QWidget):
    """Use two columns when both cards have useful space, otherwise stack them."""
    BREAKPOINT = 760
    columnCountChanged = Signal()

    def __init__(self, parent=None, *, respect_preference=True):
        super().__init__(parent)
        self.respect_preference = respect_preference
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(16)
        self.entries = []
        self.columns = 0
        self._layout_window = None

    def add_section(self, key, widget, *, wide=False):
        self.entries.append((key, widget, wide))
        if self._column_count() != self.columns:
            self._arrange()
            return
        row, column = 0, 0
        if len(self.entries) > 1:
            previous = self.grid.indexOf(self.entries[-2][1])
            row, column, _rows, span = self.grid.getItemPosition(previous)
            column += span
            if column == self.columns:
                row, column = row + 1, 0
        if wide and column:
            row, column = row + 1, 0
        alignment = Qt.AlignTop if widget.sizePolicy().verticalPolicy() == QSizePolicy.Maximum else Qt.Alignment()
        self.grid.addWidget(widget, row, column, 1, self.columns if wide else 1, alignment)
        self.updateGeometry()

    def section(self, key):
        return next(widget for name, widget, _wide in self.entries if name == key)

    def refresh_section(self, key):
        card = self.section(key)
        card.layout().invalidate()
        card.updateGeometry()
        refresh_grid_item(self.grid, card)
        self.grid.activate()
        self.updateGeometry()

    def minimumSizeHint(self):
        return QSize(0, self.grid.minimumSize().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        columns = self._column_count()
        if columns != self.columns:
            self._arrange()

    def _arrange(self):
        previous_columns = self.columns
        self.columns = self._column_count()
        while self.grid.count():
            self.grid.takeAt(0)
        row, column = 0, 0
        for _key, widget, wide in self.entries:
            if wide and column:
                row, column = row + 1, 0
            alignment = Qt.AlignTop if widget.sizePolicy().verticalPolicy() == QSizePolicy.Maximum else Qt.Alignment()
            self.grid.addWidget(widget, row, column, 1, self.columns if wide else 1, alignment)
            column += self.columns if wide else 1
            if column == self.columns:
                row, column = row + 1, 0
        self.grid.setColumnStretch(0, 1)
        self.grid.setColumnStretch(1, 1 if self.columns == 2 else 0)
        self.updateGeometry()
        if self.columns != previous_columns:
            self.columnCountChanged.emit()

    def _column_count(self):
        from . import theme
        window = self.window()
        mode = window.property('settings_card_layout') if self.respect_preference else 'auto'
        vertical = mode == 'vertical' or (mode != 'horizontal' and
            (window.property('settings_portrait') or window.height() > window.width()))
        threshold = round(self.BREAKPOINT * max(1, theme.FONT_CONTROL / 13))
        return 2 if not vertical and self.width() >= threshold else 1

    def _watch_window(self):
        window = self.window()
        if window is self._layout_window:
            return
        if self._layout_window is not None:
            self._layout_window.removeEventFilter(self)
            self._layout_window.destroyed.disconnect(self._window_destroyed)
        self._layout_window = window
        window.installEventFilter(self)
        window.destroyed.connect(self._window_destroyed)

    def _window_destroyed(self):
        self._layout_window = None

    def eventFilter(self, watched, event):
        if watched is self._layout_window and (event.type() == QEvent.Resize or
                (event.type() == QEvent.DynamicPropertyChange and event.propertyName() == b'settings_portrait')):
            if self._column_count() != self.columns:
                self._arrange()
        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        self._watch_window()
        self._arrange()


def settle_page_columns(page):
    """Resolve nested cards and the scrollbar before caching the first animation frame."""
    grids = page.findChildren(SettingsColumns)
    if not grids:
        return
    for columns in reversed(grids):
        if columns.isVisible():
            columns.grid.activate()
            layout = columns.parentWidget().layout()
            if layout is not None:
                layout.activate()
    scroll = page if isinstance(page, QScrollArea) else getattr(page, 'scroll', None)
    if isinstance(scroll, QScrollArea):
        # A two-column page may no longer overflow. Only flush this scroll area's
        # layout requests, never pump input, timers or another settings request.
        QCoreApplication.sendEvent(scroll, QEvent(QEvent.LayoutRequest))
        QCoreApplication.sendPostedEvents(scroll, QEvent.LayoutRequest)


def section_grid(grid, groups, *, anchor=None, full_width_rows=(), destinations=None, extra_rows=None):
    """Rehouse existing grid items without replacing controls or their signals.

    General's original outer grid stays in place for released plugin logo hooks.
    The hidden anchor remains a direct child of that grid, below the cards.
    """
    entries = []
    for index in range(grid.count()):
        row, column, rows, columns = grid.getItemPosition(index)
        entries.append((row, column, rows, columns, grid.itemAt(index)))
    while grid.count():
        grid.takeAt(0)
    sections = SettingsColumns()
    targets = {}
    for key, title, row_numbers, wide in groups:
        card = SettingsSection(title)
        target_sections = destinations.get(key, sections) if destinations else sections
        target_sections.add_section(key, card, wide=wide)
        for local_row, row in enumerate(row_numbers):
            targets[row] = (card.grid, local_row)
    if extra_rows:
        targets.update(extra_rows)
    for row, column, rows, columns, item in entries:
        widget, layout = item.widget(), item.layout()
        if anchor is not None and widget is anchor:
            continue
        target, local_row = targets[row]
        if row in full_width_rows:
            if column == 0:
                widget.hide()
                widget.deleteLater()
                continue
            column, columns = 0, 2
        if widget is not None:
            if isinstance(widget, QLabel):
                widget.setWordWrap(True)
            target.addWidget(widget, local_row, column, rows, columns, item.alignment())
        elif layout is not None:
            layout.setParent(None)
            target.addLayout(layout, local_row, column, rows, columns)
        else:
            target.addItem(item, local_row, column, rows, columns)
    grid.addWidget(sections, 0, 0, 1, 2)
    if anchor is not None:
        grid.addWidget(anchor, 1, 0, 1, 2)
    return sections
