"""Right-anchored room avatars for choosing a chat pane's video source."""
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QVariantAnimation
from PySide6.QtGui import QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QWidget

from . import motion_profile, motion, theme
from .avatar_widgets import Avatar
from .corner_geometry import continuous_path
from .danmaku_sources import is_live_danmaku_source
from .pane_chat_mix import PaneChatMix
from .sidebar_navigation import NavigationButton


class SourceAvatar(QPushButton):
    def __init__(self, parent):
        super().__init__(parent)
        self.setFixedSize(26, 26)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet('''QPushButton {background: transparent; border: none; padding: 0;}
            QPushButton:checked, QPushButton:focus {border: 1px solid ACCENT; border-radius: 13px;}
            QPushButton[sourceEmpty="true"]:checked, QPushButton[sourceEmpty="true"]:focus {
                border: 1px solid NEUTRAL; border-radius: 7px;}
            '''.replace('ACCENT', theme.ACCENT).replace('NEUTRAL', theme.TEXT2))
        self.avatar = None
        self.identity = None
        self.face_key = None
        self.pointer_activation = True
        self.mark = QLabel(self, alignment=Qt.AlignCenter)
        self.mark.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.mark.setFixedSize(11, 11)
        self.mark.move(15, 15)
        self.mark.hide()

    def mousePressEvent(self, event):
        self.pointer_activation = True
        super().mousePressEvent(event)

    def keyPressEvent(self, event):
        self.pointer_activation = False
        super().keyPressEvent(event)

    def sync(self, name, index, room_id, pixmap):
        identity = (room_id, name)
        if self.identity != identity:
            if self.avatar is not None:
                self.avatar.hide()
                self.avatar.deleteLater()
            self.avatar = None
            self.identity, self.face_key = identity, None
        if room_id:
            if self.avatar is None:
                self.avatar = Avatar(name, index, size=24, parent=self)
                self.avatar.move(1, 1)
                self.avatar.show()
            if pixmap is not None and not pixmap.isNull() and pixmap.cacheKey() != self.face_key:
                self.avatar.set_pixmap_image(pixmap)
                self.face_key = pixmap.cacheKey()
        if self.property('sourceEmpty') != (self.avatar is None):
            self.setProperty('sourceEmpty', self.avatar is None)
            self.style().unpolish(self)
            self.style().polish(self)
        self.setToolTip(name)
        self.setAccessibleName(name)
        self.update()

    def set_source_mark(self, mark):
        if mark:
            self.mark.setText(mark)
            self.mark.setStyleSheet(f'background: {theme.ACCENT}; color: {theme.CONTENT};'
                                    'border-radius: 5px; font-size: 9px; font-weight: bold;')
            self.mark.raise_()
        self.mark.setVisible(bool(mark))

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.identity is None or self.avatar is not None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(theme.qcolor(theme.TEXT2), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(continuous_path(QRectF(6, 5, 15, 11), 3))
        rear = QPainterPath(QPointF(4, 9))
        rear.lineTo(4, 16)
        rear.cubicTo(4, 18, 5, 19, 7, 19)
        rear.lineTo(16, 19)
        painter.drawPath(rear)
        painter.drawLine(QPointF(12, 9), QPointF(16, 9))
        painter.drawLine(QPointF(14, 7), QPointF(14, 11))


class SendTargets(QScrollArea):
    SIZE, GAP = 26, 3

    def __init__(self, picker):
        super().__init__(picker.panel.composer_bar)
        self.picker = picker
        self.setAccessibleName('混合弹幕发送目标')
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setStyleSheet('QScrollArea, QScrollArea > QWidget {background: transparent; border: none;}')
        self.setFixedHeight(self.SIZE)
        self.content = QWidget()
        self.row = QHBoxLayout(self.content)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(self.GAP)
        self.setWidget(self.content)
        self.buttons = {}
        self.selected = ''
        self.hide()

    def sync(self, rooms, primary_id, faces):
        sources_changed = list(rooms) != list(self.buttons)
        if sources_changed:
            for button in self.buttons.values():
                self.row.removeWidget(button)
                button.hide()
                button.deleteLater()
            self.buttons.clear()
            for room_id in rooms:
                button = SourceAvatar(self.content)
                button.clicked.connect(lambda _checked=False, rid=room_id: self.picker.choose_send_target(rid))
                self.row.addWidget(button)
                self.buttons[room_id] = button
        for index, (room_id, tile) in enumerate(rooms.items()):
            button = self.buttons[room_id]
            name = str(tile.room.get('uname') or room_id)
            button.sync(name, index, room_id, self.picker.mix.face(room_id, faces))
            button.setChecked(room_id == primary_id)
            if room_id == primary_id:
                button.set_source_mark('●')
            else:
                button.set_source_mark('')
            label = f'当前发送目标 · {name}' if room_id == primary_id else f'切换发送目标 · {name}'
            button.setToolTip(label)
            button.setAccessibleName(label)
        self.resize_to_panel()
        if sources_changed or self.selected != primary_id:
            self.selected = primary_id
            if button := self.buttons.get(primary_id):
                self.row.activate()
                self.ensureWidgetVisible(button, 0, 0)

    def resize_to_panel(self):
        count = len(self.buttons)
        total = count * self.SIZE + max(0, count - 1) * self.GAP
        self.content.resize(total, self.SIZE)
        budget = max(self.SIZE, min(110, (self.picker.panel.width() - 16) // 3))
        # Keep each visible portrait whole by sizing the viewport to a whole number of buttons.
        fit = min(count, (budget + self.GAP) // (self.SIZE + self.GAP))
        self.setFixedWidth(fit * self.SIZE + max(0, fit - 1) * self.GAP)
        self.setVisible(count > 1)

    def wheelEvent(self, event):
        bar = self.horizontalScrollBar()
        if not bar.maximum():
            super().wheelEvent(event)
            return
        delta = event.angleDelta().x() or event.angleDelta().y()
        bar.setValue(bar.value() - round(delta / 120 * (self.SIZE + self.GAP)))
        event.accept()


class SourcePicker(QWidget):
    SIZE, STEP = 26, 30

    def __init__(self, panel, controller):
        super().__init__(panel.header)
        self.panel, self.controller = panel, controller
        self.mix = PaneChatMix(panel)
        self.mix.apply_settings(getattr(controller.wall.window(), 'settings', {}))
        self.summary = {}
        self.setFixedSize(self.SIZE, self.SIZE)
        self.anchor = SourceAvatar(self)
        self.anchor.installEventFilter(self)
        self.anchor.clicked.connect(lambda: self.set_expanded(
            not self.expanded, animate=self.anchor.pointer_activation))
        self.tray = QFrame(panel.header)
        self.tray.setObjectName('PaneSourceTray')
        self.tray.setStyleSheet('#PaneSourceTray {background: transparent; border: none;}')
        self.tray.setAttribute(Qt.WA_StyledBackground)
        self.tray.hide()
        self.mix_button = self._mix_tool('多选弹幕来源', 'multiselect', panel.header)
        self.mix_button.toggled.connect(lambda _: self.refresh())
        self.mix_button.clicked.connect(self.set_expanded)
        self.send_targets = SendTargets(self)
        panel.composer_bar.layout().insertWidget(0, self.send_targets, 0, Qt.AlignLeft)
        self.scroll = QScrollArea(self.tray)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setStyleSheet('QScrollArea, QScrollArea > QWidget {background: transparent; border: none;}')
        self.content = QWidget()
        self.scroll.setWidget(self.content)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.horizontalScrollBar().valueChanged.connect(lambda _value: self._render())
        self.empty = QLabel('暂无可关联画面', self.tray)
        self.empty.setObjectName('SettingsHint')
        self.buttons = {}
        self.order = []
        self.covered = None
        self._placing = False
        self.expanded = False
        self.progress = 0.0
        self.animation = QVariantAnimation(self)
        self.animation.setEasingCurve(motion_profile.curve('picker', motion.THEME_WAVE_EASING))
        self.animation.valueChanged.connect(self._frame)
        self.animation.finished.connect(self._settled)
        panel.header.installEventFilter(self)
        panel.installEventFilter(self)
        layout = panel.header.layout()
        layout.insertWidget(layout.indexOf(panel.count), self)
        layout.insertWidget(layout.indexOf(self), self.mix_button)

    def _mix_tool(self, label, icon, parent):
        button = NavigationButton(label, icon, parent)
        button.setFixedSize(self.SIZE, self.SIZE)
        button.setCheckable(True)
        return button

    def wall_sources(self):
        controller = self.controller
        return [(cell, tile) for cell, tile in controller.cell_tiles().items()
                if cell not in controller.bindings() and is_live_danmaku_source(tile.room)]

    def float_send_enabled(self):
        settings = getattr(self.controller.wall.window(), 'settings', {})
        return settings.get('danmaku_float_send_bar') is True

    def available_rooms(self):
        return {str(tile.room['room_id']): tile for _, tile in self.wall_sources()}

    def sidebar_faces(self):
        sidebar = getattr(self.controller.wall.window(), 'sidebar', None)
        return {str(item.room.get('room_id')): item.thumb.face_pixmap()
                for item in sidebar.items()} if sidebar is not None else {}

    def refresh(self):
        controller = self.controller
        tiles = self.wall_sources()
        faces = self.sidebar_faces()
        selected = controller.target(self.panel)
        selecting_mix = self.expanded and self.mix_button.isChecked()
        if selecting_mix and selected is not None and all(tile is not selected for _, tile in tiles):
            tiles.insert(0, (controller.cell_for_tile(selected) or 0, selected))
        self.order = [tile for _cell, tile in tiles]
        for tile in list(self.buttons):
            if tile not in self.order:
                button = self.buttons.pop(tile)
                button.hide()
                button.deleteLater()
        for cell, tile in tiles:
            if tile not in self.buttons:
                button = SourceAvatar(self.content)
                button.clicked.connect(lambda _checked=False, t=tile: self.choose(t))
                button.installEventFilter(self)
                self.buttons[tile] = button
            room_id = str(tile.room['room_id'])
            name = str(tile.room.get('uname') or room_id)
            button = self.buttons[tile]
            button.sync(name, cell, room_id, faces.get(room_id))
            is_main = tile is selected
            included = is_main or selecting_mix and room_id in self.mix.active
            button.setChecked(included)
            button.set_source_mark('✓' if selecting_mix and included else '')
            if selecting_mix:
                action = '正在接收 · 点击停止接收' if included else '点击接收此房间弹幕'
                button.setToolTip(f'{name} · {action}')
                button.setAccessibleName(f'{name} · {action}')
        if selected is not None:
            room_id = str(selected.room['room_id'])
            name = str(selected.room.get('uname') or room_id)
            face = self.mix.face(room_id, faces) if self.mix.active else faces.get(room_id)
            self.anchor.sync(name, controller.cell_for_tile(selected) or 0,
                             room_id, face)
            self.anchor.setToolTip(name + ' · 点击更换弹幕来源，按住拖动可应用到其他弹幕栏')
        else:
            self.anchor.sync('选择弹幕来源', 0, '', None)
            self.anchor.setToolTip('选择弹幕来源 · 按住拖动可清空其他弹幕栏的所属')
        self.anchor.setChecked(selected is not None)
        sources = {str(tile.room['room_id']): tile for _, tile in tiles}
        mixed = {room_id: sources[room_id] for room_id in self.mix.active if room_id in sources}
        if mixed and selected is not None:
            mixed[str(selected.room['room_id'])] = selected
        sources.update(mixed)
        mixed = {room_id: tile for room_id, tile in sources.items() if room_id in mixed}
        self.mix.refresh({room_id: (str(tile.room.get('uname') or room_id), index)
                          for index, (room_id, tile) in enumerate(mixed.items())}, faces)
        if mixed:
            label = f'混合 {len(mixed)} 路弹幕'
            self.anchor.setAccessibleName(label)
            self.anchor.setToolTip(label + ' · ' + '、'.join(name for name, _ in self.mix.rooms.values())
                                   + '\n点击展开接收来源 · 按住拖动关联房间')
        self._sync_summary(mixed, selected, faces)
        show_targets = self.panel not in controller.floating or self.float_send_enabled()
        targets = mixed if show_targets and len(mixed) > 1 else {}
        sender = controller.send_target(self.panel)
        old_width = self.send_targets.width() if not self.send_targets.isHidden() else 0
        self.send_targets.sync(targets, str(sender.room['room_id']) if sender is not None else '', faces)
        new_width = self.send_targets.width() if not self.send_targets.isHidden() else 0
        if new_width != old_width and self.panel._tile_controls is not None:
            self.panel._tile_controls.layout_panel()
        self.panel.refresh_composer_bar()
        self.mix_button.setEnabled(bool(tiles))
        floating = controller.floating.get(self.panel)
        show_float_button = bool(selected or mixed) if floating is None else floating.window.tabs.count() <= 1
        self.panel.float_button.setVisible(show_float_button)
        self.empty.setVisible(not tiles)
        self._place()

    def _sync_summary(self, mixed, primary, faces):
        others = {room_id: tile for room_id, tile in mixed.items() if tile is not primary}
        for room_id in self.summary.keys() - others.keys():
            button = self.summary.pop(room_id)
            button.hide()
            button.deleteLater()
        for index, (room_id, tile) in enumerate(others.items()):
            if room_id not in self.summary:
                button = SourceAvatar(self)
                button.setCheckable(False)
                button.clicked.connect(self.anchor.click)
                self.summary[room_id] = button
            name = str(tile.room.get('uname') or room_id)
            self.summary[room_id].sync(name, index, room_id, self.mix.face(room_id, faces))
            self.summary[room_id].setToolTip(f'{name} · 点击展开弹幕来源')

    def _place_summary(self, header_width):
        count = len(self.summary)
        # Leave room for the title, drawers, float action and connection indicator.
        budget = min(header_width // 2, header_width - 150 - (0 if self.panel.focus_drawer.trigger.isHidden() else 30))
        step = max(1, min(self.SIZE - 2, (budget - self.SIZE) // max(1, count)))
        offset = count * step
        self.setFixedWidth(self.SIZE + offset)
        self.anchor.move(offset, 0)
        for index, button in enumerate(self.summary.values()):
            button.move(index * step, 0)
            button.setVisible(not self.expanded and not self.tray.isVisible())
            button.raise_()
        self.anchor.raise_()

    def _place(self):
        if self._placing:
            return
        self._placing = True
        try:
            self._place_header()
        finally:
            self._placing = False

    def _place_header(self):
        header = self.panel.header
        self._place_summary(header.width())
        layout = header.layout()
        left = layout.contentsMargins().left()
        if self.covered is not None:
            avatars = max(self.SIZE, len(self.buttons) * self.STEP - 4)
            button = self.panel.float_button
            float_width = 0 if button.isHidden() else button.width() + layout.spacing()
            mix_width = self.mix_button.width() + layout.spacing()
            triggers = [d.trigger for d in self.panel.drawers if not d.trigger.isHidden()]
            drawer_width = sum(button.width() + layout.spacing() for button in triggers)
            controls = sum(max(widget.minimumWidth(), min(widget.maximumWidth(), widget.sizeHint().width()))
                           for widget in self.covered)
            required = (left + controls + float_width + mix_width + layout.spacing() * (len(self.covered) + 1)
                        + avatars + self.panel.count.width() + drawer_width + layout.contentsMargins().right())
            compact = header.width() < required
            for widget in self.covered:
                widget.setVisible(not compact)
            layout.activate()
            left = max((widget.geometry().right() + 1 + layout.spacing()
                        for widget in (*self.covered, button, self.mix_button, *triggers)
                        if not widget.isHidden()), default=left)
        width = max(self.SIZE, self.panel.count.x() - layout.spacing() - left)
        self.tray.setGeometry(left, 0, width, header.height())
        self.scroll.setGeometry(0, (header.height() - self.SIZE) // 2, width, self.SIZE)
        self.content.resize(max(width, len(self.buttons) * self.STEP - 4), self.SIZE)
        self.empty.setGeometry(self.tray.rect())
        self._render()

    def _render(self):
        anchor = self.scroll.horizontalScrollBar().value() + self.scroll.viewport().width() - self.SIZE
        right = self.content.width() - self.SIZE
        for index, tile in enumerate(self.order):
            button = self.buttons[tile]
            button.move(round(anchor + (right - index * self.STEP - anchor) * self.progress), 0)
            button.setVisible(self.expanded or self.progress > 0)
        selected = self.controller.target(self.panel)
        if selected in self.buttons:
            self.buttons[selected].raise_()

    def _frame(self, value):
        self.progress = float(value)
        self._render()

    def _settled(self):
        if not self.expanded:
            self.tray.hide()
            self._place_summary(self.panel.header.width())
            if self.covered is not None:
                self._move_header_actions(expanded=False)
                for widget in self.covered:
                    widget.show()
                self.covered = None
                self.panel.header.layout().activate()
            self.anchor.show()
            QApplication.instance().removeEventFilter(self)

    def set_expanded(self, expanded, *, animate=True):
        progress = self.progress
        self.animation.stop()
        if not expanded and self.tray.isVisible():
            # Hiding a focused avatar lets Qt tab into the newly bound composer.
            focus = QApplication.focusWidget()
            if focus is not None and self.tray.isAncestorOf(focus):
                self.panel.body.setFocus(Qt.OtherFocusReason)
        self.expanded = expanded
        self.mix_button.setChecked(expanded and (self.mix_button.isChecked() or bool(self.mix.active)))
        if expanded:
            if self.covered is None:
                layout = self.panel.header.layout()
                reserved = (self, self.mix_button, self.panel.count, *(d.trigger for d in self.panel.drawers),
                            self.panel.float_button)
                self.covered = [layout.itemAt(index).widget() for index in range(layout.count())
                    if layout.itemAt(index).widget() is not None and
                    layout.itemAt(index).widget() not in reserved and
                    not layout.itemAt(index).widget().isHidden()]
                self._move_header_actions(expanded=True)
            self.refresh()
            self.anchor.hide()
            self.tray.show()
            self.tray.raise_()
            self.scroll.horizontalScrollBar().setValue(self.scroll.horizontalScrollBar().maximum())
            QApplication.instance().installEventFilter(self)
        target = 1.0 if expanded else 0.0
        if animate and motion.enabled() and self.isVisible() and abs(target - progress) > .001:
            self.animation.blockSignals(True)
            self.animation.setDuration(max(1, round(motion_profile.value('picker') * abs(target - progress))))
            self.animation.setStartValue(progress)
            self.animation.setEndValue(target)
            self.animation.setCurrentTime(0)
            self.animation.blockSignals(False)
            self._frame(progress)
            self.animation.start()
        else:
            self._frame(target)
            self._settled()

    def _move_header_actions(self, *, expanded):
        layout = self.panel.header.layout()
        actions = (self.panel.float_button, self.mix_button)
        for button in actions:
            layout.removeWidget(button)
        # Move the pair together across the stretch to make room for the expanded tray.
        index = layout.indexOf(self) - int(expanded)
        for offset, button in enumerate(actions):
            layout.insertWidget(index + offset, button)

    def choose(self, tile):
        if tile not in self.buttons:
            return
        if self.mix_button.isChecked():
            self._choose_mixed(tile)
            return
        self.mix.selected = ()
        self.controller.choose_source(self.panel, tile)
        self.refresh()
        if self.controller.target(self.panel) is tile:
            self.set_expanded(False, animate=self.buttons[tile].pointer_activation)

    def _choose_mixed(self, tile):
        current = self.controller.target(self.panel)
        primary_id = str(current.room['room_id']) if current is not None else ''
        room_id = str(tile.room['room_id'])
        choices = self.available_rooms()
        extras = [source for source in self.mix.active if source in choices]
        primary = current
        if room_id == primary_id:
            primary = choices[extras.pop(0)] if extras else -1
        elif room_id in extras:
            extras.remove(room_id)
        elif primary is None:
            primary = tile
        else:
            extras.append(room_id)
        self.mix.selected = tuple(extras)
        self.controller.choose_source(self.panel, primary, mixed=True)
        self.controller.wall.window().sync_danmaku()

    def choose_send_target(self, room_id):
        if room_id not in self.send_targets.buttons:
            return
        self.mix.send_room_id = room_id
        self.controller.wall._sync_danmaku_controls()
        self.refresh()

    def eventFilter(self, watched, event):
        kind = event.type()
        if watched is self.anchor and kind == QEvent.MouseButtonPress and event.button() == Qt.LeftButton:
            self.controller.source_drag.arm(self.panel, self.anchor, event.globalPosition().toPoint())
        elif watched is self.panel.header and (kind == QEvent.Resize or
                                             self.expanded and kind == QEvent.LayoutRequest):
            self._place()
        elif watched is self.panel and kind == QEvent.Hide:
            self.set_expanded(False, animate=False)
        elif watched is self.panel and kind == QEvent.Resize:
            self.send_targets.resize_to_panel()
        elif self.expanded and kind == QEvent.ShortcutOverride and event.key() == Qt.Key_Escape:
            event.accept()
            return True
        elif self.expanded and kind == QEvent.KeyPress and event.key() == Qt.Key_Escape:
            self.set_expanded(False, animate=False)
            self.anchor.setFocus(Qt.OtherFocusReason)
            return True
        elif self.expanded and kind == QEvent.MouseButtonPress:
            point = event.globalPosition().toPoint()
            # The window receives the press before Qt forwards it to the actual button.
            inside_toggle = self.mix_button.rect().contains(self.mix_button.mapFromGlobal(point))
            if not inside_toggle and not self.tray.rect().contains(self.tray.mapFromGlobal(point)):
                self.set_expanded(False)
        elif self.expanded and kind == QEvent.ApplicationDeactivate:
            self.set_expanded(False, animate=False)
        elif kind == QEvent.Wheel and (watched is self.scroll.viewport() or watched in self.buttons.values()):
            delta = event.angleDelta().x() or event.angleDelta().y()
            bar = self.scroll.horizontalScrollBar()
            bar.setValue(bar.value() - round(delta / 120 * self.STEP))
            event.accept()
            return True
        return False
