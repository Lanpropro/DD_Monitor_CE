"""Room combinations live inside the existing layout picker."""
from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                               QMessageBox, QPushButton, QScrollArea, QStyle, QToolButton,
                               QVBoxLayout, QWidget)

from . import layouts, room_presets, theme
from .corner_geometry import continuous_path
from .sidebar_navigation import NavigationButton


def thumbnail(snapshot):
    image = QPixmap(224, 138)
    image.fill(theme.qcolor(theme.BG))
    painter = QPainter(image)
    painter.setRenderHint(QPainter.Antialiasing)
    font = painter.font()
    font.setPointSize(9)
    painter.setFont(font)
    slots = {slot["cell"]: slot for slot in snapshot["slots"]}
    panels = {item["cell"]: item for item in snapshot["layout"].get("panels", [])}
    for cell, rect in room_presets.thumbnail_geometry(snapshot, QRect(5, 5, 214, 128)).items():
        slot = slots.get(cell)
        occupied = bool(slot and slot['room_id'])
        fill = theme.mix(theme.qcolor(theme.CONTENT).name(), theme.ACCENT, .22) if occupied else theme.CONTENT
        painter.fillPath(continuous_path(QRectF(rect).adjusted(1, 1, -1, -1), 4), theme.qcolor(fill))
        painter.setPen(theme.qcolor(theme.TEXT1 if occupied else theme.TEXT2))
        name = (slot["label"] or slot["room_id"]) if slot and slot["room_id"] else ("空位" if slot else "弹幕")
        if cell in panels:
            source = panels[cell]["source"]
            target = slots.get(source, {})
            name = "弹幕 · " + ("自动" if source is None else target.get("label") or "等待关联")
        text = painter.fontMetrics().elidedText(name, Qt.ElideRight, max(0, rect.width() - 6))
        painter.drawText(rect.adjusted(3, 2, -3, -2), Qt.AlignCenter, text)
    painter.end()
    return image


class RoomPresetsPage(QWidget):
    def __init__(self, host, picker):
        super().__init__(picker)
        self.host, self.picker = host, picker
        self._columns = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout()
        self.summary = QLabel("保存布局、主播位置和每格声音")
        self.summary.setObjectName("SectionLabel")
        self.summary.setWordWrap(True)
        bar.addWidget(self.summary, 1)
        self.save_button = QPushButton("保存当前组合…")
        self.save_button.setObjectName("PrimaryButton")
        self.save_button.clicked.connect(self.save_new)
        bar.addWidget(self.save_button)
        outer.addLayout(bar)
        self.name_form = QWidget()
        self.name_form.setObjectName("RoomPresetNameForm")
        form = QVBoxLayout(self.name_form)
        form.setContentsMargins(10, 10, 10, 10)
        row = QHBoxLayout()
        row.addWidget(QLabel("组合名称"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("输入当前组合的名称")
        self.name_edit.setAccessibleName("组合名称")
        self.name_edit.textChanged.connect(self._name_changed)
        self.name_edit.returnPressed.connect(self._save_named)
        row.addWidget(self.name_edit, 1)
        self.confirm_save = QPushButton("保存")
        self.confirm_save.setObjectName("PrimaryButton")
        self.confirm_save.clicked.connect(self._save_named)
        row.addWidget(self.confirm_save)
        self.cancel_save = QPushButton("取消")
        self.cancel_save.setObjectName("IconButton")
        self.cancel_save.clicked.connect(self._cancel_name)
        row.addWidget(self.cancel_save)
        form.addLayout(row)
        self.name_hint = QLabel()
        self.name_hint.setWordWrap(True)
        form.addWidget(self.name_hint)
        self._overwrite_id = None
        self.name_form.hide()
        outer.addWidget(self.name_form)
        scroll = QScrollArea()
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.holder = QWidget()
        self.grid = QGridLayout(self.holder)
        self.grid.setContentsMargins(0, 4, 0, 0)
        self.grid.setAlignment(Qt.AlignTop)
        self.grid.setSpacing(12)
        scroll.setWidget(self.holder)
        outer.addWidget(scroll, 1)
        self.refresh()

    def _column_count(self):
        scrollbar = self.style().pixelMetric(QStyle.PM_ScrollBarExtent)
        return max(1, (self.width() - scrollbar + self.grid.spacing()) // (244 + self.grid.spacing()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        columns = self._column_count()
        if columns == self._columns:
            return
        self._columns = columns
        if not self.cards:
            if self.grid.count():
                self.grid.addWidget(self.grid.itemAt(0).widget(), 0, 0, 1, columns)
            return
        for index, card in enumerate(self.cards.values()):
            self.grid.addWidget(card.parentWidget(), index // columns, index % columns, Qt.AlignTop | Qt.AlignHCenter)

    def refresh(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        self.cards = {}
        self.delete_panels = {}
        self.save_button.setEnabled(self.host.room_presets["version"] == 1)
        records = self.host.room_presets["items"]
        self._columns = columns = self._column_count()
        if not records:
            label = QLabel("尚未保存直播间组合\n点击右上方“保存当前组合…”开始")
            label.setObjectName("SectionLabel")
            label.setAlignment(Qt.AlignCenter)
            self.grid.addWidget(label, 0, 0, 1, columns)
        try:
            current = self.host.room_preset_snapshot()
        except ValueError:
            current = None
        for index, record in enumerate(records):
            container = QFrame()
            container.setObjectName("RoomPresetEntry")
            container.setFixedWidth(244)
            box = QVBoxLayout(container)
            box.setContentsMargins(10, 10, 10, 10)
            actions = QHBoxLayout()
            name = str(record.get("name") or "无效组合")
            label = QLabel(name)
            label.setObjectName("RoomPresetName")
            label.setMaximumWidth(170)
            label.setWordWrap(True)
            actions.addWidget(label, 1)
            rename = NavigationButton("重命名", "rename")
            rename.setObjectName("PresetManageButton")
            rename.setFixedSize(28, 28)
            rename.setAccessibleName("重命名 " + name)
            rename.clicked.connect(lambda _checked=False, item=record: self._rename(item))
            actions.addWidget(rename)
            delete = NavigationButton("删除组合", "close")
            delete.setFixedSize(28, 28)
            delete.setAccessibleName("删除组合 " + name)
            delete.clicked.connect(lambda _checked=False, key=record.get('id', str(index)): self._ask_delete(key))
            actions.addWidget(delete)
            box.addLayout(actions)
            card = QToolButton()
            card.setObjectName("LayoutCard")
            card.setProperty("roomPresetId", record.get("id"))
            card.setToolButtonStyle(Qt.ToolButtonTextUnderIcon)
            card.setCheckable(True)
            card.setFixedSize(224, 175)
            card.setCursor(Qt.PointingHandCursor)
            try:
                if self.host.room_presets["version"] != 1 or not isinstance(record.get("id"), str):
                    raise ValueError("组合数据版本或标识暂不支持")
                snapshot = room_presets.validate(record)
                card.setIcon(QIcon(thumbnail(snapshot)))
                card.setIconSize(QSize(208, 128))
                active = record.get("id") == self.host._active_room_preset_id
                equal = current is not None and room_presets.same(snapshot, current)
                container.setProperty("current", active and equal)
                suffix = " · 已调整" if active and not equal else (" · 当前" if active else "")
                label.setText(name + suffix)
                count = sum(bool(slot["room_id"]) for slot in snapshot["slots"])
                layout = snapshot['layout']
                title = layout['free']['name'] if 'free' in layout else layouts.BY_ID[layout['id']]['name']
                text = f"{title} · {count} 个直播间"
                card.setText(card.fontMetrics().elidedText(text, Qt.ElideRight, 210))
                card.setChecked(active and equal)
                lines = [name, "点击恢复保存时的布局、主播和声音"]
                for slot in snapshot["slots"]:
                    channel = {0: "默认", 3: "左", 4: "右"}.get(slot["audio_channel"], str(slot["audio_channel"]))
                    lines.append(f"格子 {slot['cell'] + 1}：{slot['label'] or '空位'} · "
                                 f"音量 {slot['volume']} · {'静音' if slot['muted'] else '有声'} · 声道 {channel}")
                card.setToolTip("\n".join(lines))
                card.clicked.connect(lambda _checked=False, key=record["id"]: self.apply(key))
            except (ValueError, TypeError, KeyError) as error:
                card.setText("无法恢复：" + str(error))
                card.setToolTip(str(error))
                card.setEnabled(False)
            box.addWidget(card)
            confirmation = QWidget()
            confirmation.setFixedSize(224, 175)
            confirmation_box = QVBoxLayout(confirmation)
            confirmation_box.setContentsMargins(4, 12, 4, 12)
            prompt = QLabel("删除此组合？\n当前播放保持不变。")
            prompt.setAlignment(Qt.AlignCenter)
            prompt.setWordWrap(True)
            confirmation_box.addWidget(prompt, 1)
            buttons = QHBoxLayout()
            confirm = QPushButton("确认删除")
            confirm.setObjectName("PrimaryButton")
            confirm.setProperty("deleteConfirm", True)
            confirm.clicked.connect(lambda _checked=False, key=record.get('id'): self._delete_confirmed(key))
            buttons.addWidget(confirm)
            cancel = QPushButton("取消")
            cancel.setObjectName("IconButton")
            cancel.clicked.connect(self._cancel_delete)
            buttons.addWidget(cancel)
            confirmation_box.addLayout(buttons)
            box.addWidget(confirmation)
            confirmation.hide()
            self.delete_panels[record.get('id', str(index))] = (confirmation, card, confirm, cancel)
            self.cards[record.get("id", str(index))] = card
            self.grid.addWidget(container, index // columns, index % columns, Qt.AlignTop | Qt.AlignHCenter)

    def _ask_name(self, title, text=""):
        name, accepted = QInputDialog.getText(self.picker, title, "组合名称", text=text)
        if not self.host._closing:
            self.picker.show()
        return name.strip(), accepted

    def _error(self, error):
        QMessageBox.warning(self.picker, "直播间组合", str(error))
        if not self.host._closing:
            self.picker.show()

    def save_new(self):
        self.name_edit.clear()
        self._name_changed()
        self.name_form.show()
        self.save_button.hide()
        # A popup can give the editor Qt focus without owning Windows IME focus.
        self.picker.activateWindow()
        self.name_edit.setFocus(Qt.OtherFocusReason)

    def _name_changed(self):
        self._overwrite_id = None
        self.confirm_save.setText("保存")
        self.name_hint.clear()

    def _cancel_name(self):
        self.name_form.hide()
        self.name_edit.clear()
        self.save_button.show()

    def _save_named(self):
        name = self.name_edit.text().strip()
        existing = next((item for item in self.host.room_presets["items"] if item.get("name") == name), None)
        if existing and self._overwrite_id != existing.get("id"):
            self._overwrite_id = existing["id"]
            self.name_hint.setText(f"已存在“{name}”，再次确认将用当前画面覆盖此组合。")
            self.confirm_save.setText("确认覆盖")
            return
        try:
            key = self.host.save_room_preset(name, existing.get("id") if existing else None)
            self._cancel_name()
            self.refresh()
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.cards[key]) if key in self.cards else None)
        except ValueError as error:
            self.name_hint.setText(str(error))
            self.name_edit.setFocus()

    def apply(self, preset_id):
        try:
            if self.host.apply_room_preset(preset_id):
                self.picker.close()
            else:
                self.picker.show()
        except ValueError as error:
            self._error(error)

    def _cancel_delete(self):
        for panel, card, _confirm, _cancel in self.delete_panels.values():
            panel.hide()
            card.show()

    def _ask_delete(self, preset_id):
        self._cancel_delete()
        panel, card, _confirm, cancel = self.delete_panels[preset_id]
        card.hide()
        panel.show()
        cancel.setFocus()
        self.scroll.ensureWidgetVisible(panel)

    def _delete_confirmed(self, preset_id):
        self.host.delete_room_preset(preset_id)
        self.refresh()

    def _rename(self, record):
        name, accepted = self._ask_name("重命名组合", str(record.get("name") or ""))
        if not accepted:
            return
        try:
            self.host.rename_room_preset(record.get("id"), name)
            self.refresh()
        except ValueError as error:
            self._error(error)
