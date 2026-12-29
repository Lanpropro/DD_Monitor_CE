"""An in-memory version of the title/remark filter table."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QTextLayout, QTextOption
from PySide6.QtWidgets import QLabel, QWidget
from ddm import theme
from .bewly_inputs import fill
from .bewly_motion import Action, BLUE, blend, foreground, move, timing, tween, ui_font
from .bewly_panels import WarningHost
from .bewly_parts import Item, PreviewScrollBar, Surface, icon, label, scroll
from .bewly_surfaces import Input


def field(parent, name, x, y, width):
    edit = Input(name, size=13, line_height=28)
    edit.setParent(parent)
    edit.setFixedWidth(width+4)
    edit.move(x-2, y-2)
    edit.setTextMargins(8, 0, 8, 1)
    return edit


class RuleButton(Action):
    """Small primary and icon-only actions used by the filter list."""
    def __init__(self, parent, title, symbol, x):
        super().__init__(title, primary=symbol == 'add')
        self.setParent(parent)
        self.symbol = symbol
        self.keyboard = False
        self.setFixedSize(80 if self.primary else 30, 28)
        self.move(x, 8)

    def focusInEvent(self, event):
        self.keyboard = event.reason() in (Qt.TabFocusReason, Qt.BacktabFocusReason)
        self.parentWidget().update()
        super().focusInEvent(event)

    def focusOutEvent(self, event):
        self.keyboard = False
        self.parentWidget().update()
        super().focusOutEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            self.click()
        else:
            super().keyPressEvent(event)

    def outline(self, p):
        if self.keyboard:
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(0, 161, 214, 102), 2))
            p.drawRoundedRect(QRectF(self.geometry()).adjusted(-3, -3, 3, 3), 11, 11)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(self.rect())
            c = rect.center()
            p.translate(c)
            k = 1-.05*self.press.currentValue()
            p.scale(k, k)
            p.translate(-c)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(BLUE) if self.primary else blend(Qt.transparent, fill(2), self.hover.currentValue()))
            p.drawRoundedRect(rect, 8, 8)
            color = QColor('white' if self.primary else foreground())
            icon(p, f'mingcute:{self.symbol}-line', 15.2, c.y(), 14.4, color)
            if self.primary:
                p.setPen(color)
                p.setFont(ui_font(12, QFont.DemiBold))
                p.drawText(rect.adjusted(30.4, 0, -8, 0), Qt.AlignVCenter, self.text())


class Cell(QLabel):
    def __init__(self, parent, value):
        super().__init__(value, parent)
        self.setTextFormat(Qt.PlainText)

    def wrap(self, width):
        self.lines = QTextLayout(self.text(), ui_font(15))
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.lines.setTextOption(option)
        self.lines.beginLayout()
        while (line := self.lines.createLine()).isValid():
            line.setLineWidth(width)
            line.setPosition(QPointF(0, 21*line.lineNumber()))
        self.lines.endLayout()
        return 21*self.lines.lineCount()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setPen(QColor(foreground()))
            self.lines.draw(p, QPointF(0, (self.height()-21*self.lines.lineCount())/2))


class Rule(Item):
    def __init__(self, table, title, note):
        super().__init__(table.body, '', (0, 48, 620, 43), ms=300)
        self.table = table
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.ArrowCursor)
        self.hover.setEasingCurve(timing('ease'))
        self.stripe = tween(self, 300, self.background, 'ease')
        self.highlight_edit = tween(self, 300, lambda _: self.background(self.stripe.currentValue()), 'ease')
        self.stripe.setEndValue(0.)
        self.highlight_edit.setEndValue(0.)
        self.index = label(self, '', (15, 0, 50, 43))
        self.cells = []
        self.editors = []
        for x, name, value in ((72, '标题', title), (299, '备注', note)):
            cell = Cell(self, value)
            cell.installEventFilter(self)
            self.cells.append(cell)
            edit = field(self, name, x, 8, 219)
            edit.returnPressed.connect(self.submit)
            self.editors.append(edit)
        self.edit = RuleButton(self, '编辑', 'edit-2', 525)
        self.delete = RuleButton(self, '删除', 'delete-2', 559)
        self.edit.clicked.connect(self.submit)
        self.delete.clicked.connect(self.remove)
        self.set_editing(False)

    def place(self, y, width):
        cell_width = round((width-182.5)/2)
        height = 43
        if self.table.editing is not self:
            height = max(43, 15+max(cell.wrap(cell_width) for cell in self.cells))
        self.setFixedSize(width, height)
        self.move(0, y)
        self.index.setFixedHeight(height)
        for i, x in enumerate((72, round((width-22.5)/2))):
            self.cells[i].setGeometry(x, 0, cell_width, height)
            self.editors[i].setFixedWidth(cell_width+4)
            self.editors[i].move(x-2, 6)
        self.edit.move(width-95, round((height-28)/2))
        self.delete.move(width-61, self.edit.y())
        return height

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonDblClick:
            self.set_editing(True, self.cells.index(obj))
            return True
        return False

    def background(self, amount):
        normal = fill()
        normal.setAlpha(round(amount*normal.alpha()))
        ink = QColor(0, 161, 214, 51)
        t = self.highlight_edit.currentValue()
        self.normal = blend(normal, ink, t)
        self.highlight = blend(fill(2), ink, t)
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            self.edit.outline(p)
            self.delete.outline(p)

    def set_editing(self, active, focus=0):
        changed = active or self.table.editing is self
        if active:
            self.table.cancel_edit()
            self.table.editing = self
        elif self.table.editing is self:
            self.table.editing = None
            self.table.setFocus()
        for cell, edit in zip(self.cells, self.editors):
            cell.setVisible(not active)
            edit.setVisible(active)
            edit.setText(cell.text())
        if active:
            self.editors[focus].setFocus()
        if self.highlight_edit.endValue() != active:
            move(self.highlight_edit, active)
        self.background(self.stripe.currentValue())
        self.edit.symbol, self.delete.symbol = ('check', 'close') if active else ('edit-2', 'delete-2')
        self.edit.setText('确定' if active else '编辑')
        self.delete.setText('取消' if active else '删除')
        if changed:
            self.table.arrange()
        self.update()

    def submit(self):
        if self.table.editing is not self:
            self.set_editing(True)
        elif self.table.valid(self.editors[0], self):
            for cell, edit in zip(self.cells, self.editors):
                cell.setText(edit.text())
            self.set_editing(False)

    def remove(self):
        if self.table.editing is self:
            self.set_editing(False)
            return
        self.table.rows.remove(self)
        self.hide()
        self.deleteLater()
        self.table.arrange()


class Rules(WarningHost):
    def __init__(self):
        super().__init__('这个筛选项目已经存在！')
        self.editing = None
        self.title = field(self, '标题', 8, 8, 259)
        self.note = field(self, '备注', 270, 8, 259)
        for edit in (self.title, self.note):
            edit.returnPressed.connect(self.add)
            edit.installEventFilter(self)
        self.create = RuleButton(self, '新增', 'add', 532)
        self.create.clicked.connect(self.add)
        self.body = QWidget()
        self.view = scroll(self, self.body, (0, 50, 620, 400))
        self.view.setVerticalScrollBar(PreviewScrollBar(Qt.Vertical))
        self.view.verticalScrollBar().setStyleSheet('QScrollBar:vertical{width:15px;margin:18px 0;}')
        self.view.setFocusPolicy(Qt.NoFocus)
        self.header = Surface(620, 44, 8, fill(2).name(QColor.HexArgb), False, self.view.viewport())
        self.headings = [label(self.header, name, (0, 0, 55, 44), weight=QFont.Bold)
                         for name in ('索引', '标题', '备注', '操作')]
        self.rows = [Rule(self, '旅行', '示例')]
        self.arrange()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setPen(Qt.NoPen)
            p.setBrush(fill())
            p.drawRoundedRect(QRectF(0, 0, 620, 43), 12, 12)
            self.create.outline(p)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self.editing:
            self.cancel_edit()
        else:
            super().keyPressEvent(event)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress and obj in (self.title, self.note):
            self.cancel_edit()
        return super().eventFilter(obj, event)

    def cancel_edit(self):
        if self.editing:
            self.editing.set_editing(False)

    def valid(self, edit, current=None):
        title = edit.text().strip()
        if not title:
            return False
        if any(r is not current and r.cells[0].text() == title for r in self.rows):
            self.show_warning()
            return False
        return True

    def add(self):
        if not self.valid(self.title):
            return
        self.cancel_edit()
        self.rows.insert(0, Rule(self, self.title.text(), self.note.text()))
        self.title.clear()
        self.note.clear()
        self.arrange()

    def arrange(self):
        # The original list caps at 400px. A scrollbar consumes 15px of the columns.
        for width in (620, 605):
            height = 44
            for row in self.rows:
                height += 3.75
                height += row.place(round(height), width)
            if height <= 400:
                break
        self.body.setFixedSize(width, round(height))
        self.view.setFixedHeight(min(400, round(height)))
        self.setFixedSize(620, 50+self.view.height())
        self.header.setFixedWidth(width)
        for heading, x in zip(self.headings, (15, 72, round((width-22.5)/2), width-95)):
            heading.move(x, 0)
        for i, row in enumerate(self.rows):
            row.index.setText(str(i))
            if row.stripe.endValue() != i % 2:
                move(row.stripe, i % 2)
            row.show()
