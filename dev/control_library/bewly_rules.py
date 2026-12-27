"""An in-memory version of the title/remark filter table."""
from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import QWidget
from .bewly_buttons import Tool
from .bewly_inputs import fill
from .bewly_motion import Action, foreground, move, timing, tween
from .bewly_parts import Item, Surface, label
from .bewly_surfaces import Input


def field(parent, name, x, y, width):
    edit = Input(name)
    edit.setParent(parent)
    edit.setFixedSize(width, 28)
    edit.move(x, y)
    edit.setTextMargins(8, 0, 8, 0)
    edit.setStyleSheet(f'padding:0;background:transparent;border:none;color:{foreground()};font-size:13px;')
    return edit


class Rule(Item):
    def __init__(self, table, title, note):
        super().__init__(table, '', (0, 98, 620, 43), ms=300)
        self.table = table
        self.setFocusPolicy(Qt.NoFocus)
        self.setCursor(Qt.ArrowCursor)
        self.hover.setEasingCurve(timing('ease'))
        self.stripe = tween(self, 300, self.background, 'ease')
        self.stripe.setEndValue(0.)
        self.index = label(self, '', (15, 0, 50, 43))
        self.cells = []
        self.editors = []
        for x, name, value in ((72, '标题', title), (299, '备注', note)):
            cell = label(self, value, (x, 0, 219, 43))
            cell.setAttribute(Qt.WA_TransparentForMouseEvents, False)
            cell.installEventFilter(self)
            self.cells.append(cell)
            edit = field(self, name, x, 8, 219)
            edit.returnPressed.connect(self.submit)
            self.editors.append(edit)
        self.edit = Tool('edit', '编辑')
        self.delete = Tool('trash', '删除')
        for x, tool in ((525, self.edit), (563, self.delete)):
            tool.setParent(self)
            tool.setFixedSize(30, 28)
            tool.move(x, 8)
        self.edit.clicked.connect(self.submit)
        self.delete.clicked.connect(self.remove)
        self.set_editing(False)

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonDblClick:
            self.set_editing(True)
            self.editors[self.cells.index(obj)].setFocus()
            return True
        return False

    def background(self, amount):
        if self.table.editing is self:
            self.normal = self.highlight = QColor(0, 161, 214, 51)
        else:
            self.normal = fill()
            self.normal.setAlpha(round(amount*self.normal.alpha()))
            self.highlight = fill(2)
        self.update()

    def set_editing(self, active):
        if active:
            self.table.cancel_edit()
            self.table.editing = self
        elif self.table.editing is self:
            self.table.editing = None
        for cell, edit in zip(self.cells, self.editors):
            cell.setVisible(not active)
            edit.setVisible(active)
            edit.setText(cell.text())
        if active:
            self.editors[0].setFocus()
        self.background(self.stripe.currentValue())
        self.edit.name, self.delete.name = ('tick', 'close') if active else ('edit', 'trash')
        self.edit.setAccessibleName('确定' if active else '编辑')
        self.delete.setAccessibleName('取消' if active else '删除')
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


class Rules(QWidget):
    def __init__(self):
        super().__init__()
        self.editing = None
        Surface(620, 43, 8, fill().name(QColor.HexArgb), False, self)
        self.title = field(self, '标题', 8, 8, 259)
        self.note = field(self, '备注', 270, 8, 259)
        for edit in (self.title, self.note):
            edit.returnPressed.connect(self.add)
            edit.installEventFilter(self)
        self.create = Action('＋  新增', True)
        self.create.setParent(self)
        self.create.setFixedSize(80, 28)
        self.create.move(532, 8)
        self.create.clicked.connect(self.add)
        header = Surface(620, 44, 8, fill(2).name(QColor.HexArgb), False, self)
        header.move(0, 51)
        for x, name in zip((15, 72, 299, 525), ('索引', '标题', '备注', '操作')):
            label(header, name, (x, 0, 55, 44), weight=QFont.DemiBold)
        self.rows = [Rule(self, '旅行', '示例')]
        self.arrange()

    def eventFilter(self, obj, event):
        if event.type() == QEvent.MouseButtonPress:
            self.cancel_edit()
        return False

    def cancel_edit(self):
        if self.editing:
            self.editing.set_editing(False)

    def valid(self, edit, current=None):
        title = edit.text().strip()
        if not title or any(r is not current and r.cells[0].text().strip() == title for r in self.rows):
            edit.setFocus()
            edit.selectAll()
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
        self.setFixedSize(620, 95+round(46.75*len(self.rows)))
        for i, row in enumerate(self.rows):
            row.move(0, 98+round(46.75*i))
            row.index.setText(str(i))
            if row.stripe.endValue() != i % 2:
                move(row.stripe, i % 2)
            row.show()
