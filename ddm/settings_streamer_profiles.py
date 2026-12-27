"""Expandable streamer cards and overlapped, independently selectable avatars."""
from PySide6.QtCore import QRectF, QSignalBlocker, Qt
from PySide6.QtGui import QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QPushButton,
                              QScrollArea, QSizePolicy, QSpinBox, QToolButton, QVBoxLayout, QWidget)

from . import theme
from .quality_labels import compact_quality_label, distinguish_quality_labels
from .recording_schedule import normalize_schedule, plan_hint
from .recording_schedule_dialog import RecordingScheduleDialog
from .room_artwork import platform_icon, room_platform
from .settings_layout import SettingsColumns
from .settings_navigation import _icon as paint_settings_icon
from .streamer_defaults import QUALITY_LABELS, monitors_live, recording_policy
from .wall_replay_settings import MAX_MINUTES
from .ui import Avatar, ElidedLabel, NavigationButton, SelectControl, StepperControl, ToggleSwitch

RECORDING_MODES = (('沿用全局', None), ('普通录制', 'normal'), ('DDCut 切片录制', 'clip'))
RECORDING_MODE_SUMMARY = {None: '全局', 'normal': '普通', 'clip': '切片'}


def quality_label(value, room_id=None):
    if isinstance(value, dict):
        return value['label'] if room_id is None else compact_quality_label(value, bili=room_id.isdigit())
    return QUALITY_LABELS.get(value, '继承')


class _SummaryIcon(QWidget):
    def __init__(self, field, parent):
        super().__init__(parent)
        self.field = field
        self.setFixedSize(16, 16)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if self.field == 'windows_notice':
            color = theme.qcolor(theme.ACCENT if self.isEnabled() else theme.TEXT3)
            paint_settings_icon(painter, 'notifications', QRectF(self.rect()), color)
            return
        color = theme.qcolor(theme.TEXT2)
        painter.setPen(QPen(color, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if self.field == 'recording':
            painter.setBrush(color)
            painter.drawEllipse(QRectF(4.2, 4.2, 7.6, 7.6))
            return
        if self.field == 'recording_mode':
            painter.drawRoundedRect(QRectF(3, 5, 10, 8), 1.5, 1.5)
            painter.drawLine(5, 2, 11, 2)
            return
        path = QPainterPath()
        if self.field == 'playback':
            path.moveTo(5, 3)
            path.lineTo(12, 8)
            path.lineTo(5, 13)
            path.closeSubpath()
        else:
            path.moveTo(2.5, 6)
            path.lineTo(5, 6)
            path.lineTo(8, 3.5)
            path.lineTo(8, 12.5)
            path.lineTo(5, 10)
            path.lineTo(2.5, 10)
            path.closeSubpath()
            path.moveTo(10.5, 5)
            path.quadTo(13.5, 8, 10.5, 11)
        painter.drawPath(path)


class StreamerProfileCard(QFrame):
    def __init__(self, page, members, room_id):
        super().__init__()
        self.page, self.members, self.room_id = page, members, room_id
        self.setObjectName('PluginCard')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(8)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.toggle = QToolButton()
        self.toggle.setAutoRaise(True)
        self.toggle.clicked.connect(self._toggle)
        header.addWidget(self.toggle)

        self.avatars = {}
        stack = QWidget()
        size, stride = 34, 23
        width = size + stride * (len(members) - 1)
        stack.setFixedSize(width, size)
        for index, key in enumerate(members):
            room = page.rooms[key]
            button = QPushButton(stack, objectName='StreamerStackAvatar')
            button.setAutoDefault(False)
            button.setCheckable(True)
            button.setFixedSize(size, size)
            button.setStyleSheet('QPushButton {border: 1px solid palette(mid); border-radius: 17px;'
                                 'background: palette(window);} QPushButton:checked, QPushButton:focus '
                                 '{border: 2px solid palette(highlight);} '
                                 'QPushButton:hover {background: palette(light);} '
                                 'QPushButton:pressed {background: palette(highlight);}')
            description = ' · '.join(part for part in (room['name'], room.get('platform'), key) if part)
            button.setAccessibleName(description)
            button.setToolTip(description)
            avatar = Avatar(room['name'], index, size=26, parent=button)
            avatar.move(4, 4)
            if room.get('avatar'):
                avatar.set_pixmap_image(QPixmap(room['avatar']))
            if room.get('platform'):
                logo = QLabel(button, objectName='StreamerAvatarPlatform')
                logo.setAttribute(Qt.WA_TransparentForMouseEvents)
                logo.setFixedSize(14, 14)
                logo.setAlignment(Qt.AlignCenter)
                logo.setStyleSheet('background: palette(window); border-radius: 7px;')
                logo.setPixmap(platform_icon(room_platform({'room_id': key})).pixmap(12, 12))
                logo.move(20, 20)
            button.move(stride * index, 0)
            button.clicked.connect(lambda _checked=False, selected=key: self.select(selected))
            self.avatars[key] = button
        if width > 126:
            scroll = QScrollArea()
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setFixedSize(126, 46)
            scroll.setWidget(stack)
            header.addWidget(scroll)
        else:
            header.addWidget(stack)
        self.name = ElidedLabel('', self)
        self.name.setTextFormat(Qt.PlainText)
        header.addWidget(self.name, 1)
        self.remove_button = NavigationButton('移除设置', 'clear', self)
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(lambda: page.remove(self.editing_rooms))
        header.addWidget(self.remove_button)
        self.summary = QWidget()
        summary = QHBoxLayout(self.summary)
        summary.setContentsMargins(0, 0, 0, 0)
        summary.setSpacing(14)
        self.summary_values = {}
        for key, label in (('playback', '播放画质'), ('recording', '录制画质'), ('volume', '音量')):
            metric = QHBoxLayout()
            metric.setSpacing(5)
            metric.addWidget(_SummaryIcon(key, self.summary))
            value = ElidedLabel('', self.summary)
            value.setTextFormat(Qt.PlainText)
            value.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Preferred)
            value.setProperty('summaryLabel', label)
            metric.addWidget(value, 1)
            summary.addLayout(metric, 1)
            self.summary_values[key] = value
        indicators = QHBoxLayout()
        indicators.setSpacing(5)
        self.monitor_summary = QLabel('开播监控', self.summary, objectName='SettingsHint')
        self.auto_record_summary = QLabel(self.summary, objectName='SettingsHint')
        self.windows_notice_summary = _SummaryIcon('windows_notice', self.summary)
        self.mode_summary_icon = _SummaryIcon('recording_mode', self.summary)
        self.mode_summary_value = QLabel(objectName='SettingsHint')
        for indicator in (self.monitor_summary, self.auto_record_summary, self.windows_notice_summary,
                          self.mode_summary_icon, self.mode_summary_value):
            indicators.addWidget(indicator)
        summary.addLayout(indicators)
        layout.addWidget(self.summary)

        self.details = SettingsColumns(self)
        layout.addWidget(self.details)
        playback_options, capture_options = QWidget(), QWidget()
        playback_form, capture_form = QFormLayout(playback_options), QFormLayout(capture_options)
        for form in (playback_form, capture_form):
            form.setContentsMargins(0, 0, 0, 0)
            form.setHorizontalSpacing(12)
            form.setVerticalSpacing(8)
            form.setFieldGrowthPolicy(QFormLayout.FieldsStayAtSizeHint)
            form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.details.add_section('playback', playback_options)
        self.details.add_section('capture', capture_options)
        playback_form.addRow(QLabel('开播监控', objectName='SettingsSectionTitle'))
        self.monitor_live = ToggleSwitch('监控开播状态')
        self.monitor_live.setToolTip('关闭后暂停 Windows 开播通知、自动缓存及后续自动录制，保留设置。')
        self.monitor_live.toggled.connect(lambda enabled: page.edit(
            'monitor_live', dict.fromkeys(self.editing_rooms, enabled)))
        playback_form.addRow('监控开播状态', self.monitor_live)
        playback_form.labelForField(self.monitor_live).setMinimumHeight(theme.CONTROL_HEIGHT)
        self.live_notice = ToggleSwitch('开播时发送 Windows 通知')
        self.live_notice.setToolTip('应用内开播提醒跟随「设置 → 通知」。')
        self.live_notice.toggled.connect(lambda enabled: page.edit(
            'windows_live_notice', dict.fromkeys(self.editing_rooms, True if enabled else None)))
        playback_form.addRow('开播时发送 Windows 通知', self.live_notice)
        playback_form.addRow(QLabel('播放偏好', objectName='SettingsSectionTitle'))
        capture_form.addRow(QLabel('自动录制', objectName='SettingsSectionTitle'))
        self.auto_record = SelectControl()
        self.auto_record.setAccessibleName('自动录制策略')
        for label, policy in (('关闭', 'off'),
                              ('开播即录', 'live'), ('按计划录制', 'schedule')):
            self.auto_record.addItem(label, policy)
        self.auto_record.setToolTip('自动录制须开启「设置 → 录制」中的录制功能。')
        self.auto_record.currentIndexChanged.connect(self._edit_recording_policy)
        recording_strategy = QWidget()
        strategy_layout = QHBoxLayout(recording_strategy)
        strategy_layout.setContentsMargins(0, 0, 0, 0)
        strategy_layout.setSpacing(6)
        strategy_layout.addWidget(self.auto_record)
        self.schedule_edit = NavigationButton('编辑计划', 'rename', recording_strategy)
        self.schedule_edit.setAutoDefault(False)
        self.schedule_edit.clicked.connect(self._edit_schedule)
        strategy_layout.addWidget(self.schedule_edit)
        capture_form.addRow('自动录制策略', recording_strategy)
        capture_form.labelForField(recording_strategy).setBuddy(self.auto_record)
        self.schedule_hint = QLabel(objectName='SettingsHint')
        self.schedule_hint.setWordWrap(True)
        self.windows_notice = ToggleSwitch('录制时发送 Windows 通知')
        self.windows_notice.setToolTip('自动开录、确认下播或计划结束时通知。')
        self.windows_notice.setAccessibleDescription(self.windows_notice.toolTip())
        self.windows_notice.toggled.connect(lambda enabled: page.edit(
            'windows_recording_notice', dict.fromkeys(self.editing_rooms, True if enabled else None)))
        capture_form.addRow('录制时发送 Windows 通知', self.windows_notice)
        capture_form.addRow(self.schedule_hint)
        self.playback, self.recording = SelectControl(), SelectControl()
        for key, label, control, form in (('playback', '默认播放画质', self.playback, playback_form),
                                          ('recording', '录制画质', self.recording, capture_form)):
            control.setAccessibleName(label)
            control.setFixedWidth(theme.SETTINGS_STEPPER_WIDTH)
            control.currentIndexChanged.connect(
                lambda _index, field=key, widget=control: self._edit_quality(field, widget.currentData()))
            form.addRow(label, control)
        self.volume = QSpinBox()
        self.volume.setAccessibleName('默认音量')
        self.volume.setRange(-1, 100)
        self.volume.setSpecialValueText('继承')
        self.volume.setSuffix('%')
        volume_stepper = StepperControl(self.volume)
        self.volume.valueChanged.connect(self._edit_volume)
        playback_form.addRow('默认音量', volume_stepper)
        self.status = QLabel(objectName='SettingsHint')
        self.status.setWordWrap(True)
        playback_form.addRow(self.status)

        self.auto_record_mode = None
        if page.clip_recording_available:
            self.auto_record_mode = SelectControl()
            self.auto_record_mode.setAccessibleName('自动录制方式')
            self.auto_record_mode.setAccessibleDescription('普通录制保存到本体录制目录，切片录制使用 DDCut 切片设置。')
            for label, mode in RECORDING_MODES:
                self.auto_record_mode.addItem(label, mode)
            self.auto_record_mode.currentIndexChanged.connect(lambda _index: page.edit(
                'auto_record_mode', dict.fromkeys(self.editing_rooms, self.auto_record_mode.currentData())))
            capture_form.addRow('自动录制方式', self.auto_record_mode)
        capture_form.addRow(QLabel('开播自动缓存', objectName='SettingsSectionTitle'))
        self.auto_cache = SelectControl()
        self.auto_cache.setFixedWidth(theme.SETTINGS_STEPPER_WIDTH)
        self.auto_cache.setAccessibleName('开播自动缓存')
        for label, mode in (('关闭', 'off'), ('即时回放', 'instant'), ('直播回看', 'history'), ('回放并回看', 'both')):
            self.auto_cache.addItem(label, mode)
        self.auto_cache.currentIndexChanged.connect(self._edit_cache)
        capture_form.addRow('缓存方式', self.auto_cache)
        self.instant_minutes, self.history_minutes = QSpinBox(), QSpinBox()
        for key, label, spin in (('instant_minutes', '即时回放', self.instant_minutes),
                                 ('history_minutes', '直播回看', self.history_minutes)):
            spin.setRange(0, MAX_MINUTES)
            spin.setSpecialValueText('继承')
            spin.setSuffix(' 分钟')
            spin.setAccessibleName(label + '缓存时长')
            spin.valueChanged.connect(lambda value, field=key: self._edit_minutes(field, value))
            capture_form.addRow(label, StepperControl(spin))
        hint = QLabel('仅主墙主播生效。即时回放需开启录制设置中的即时回放开关。', objectName='SettingsHint')
        hint.setWordWrap(True)
        capture_form.addRow(hint)
        self._loading = False
        self.load()

    @property
    def editing_rooms(self):
        return self.members if self.room_id is None else (self.room_id,)

    def _edit_cache(self):
        mode = self.auto_cache.currentData()
        self.page.edit('auto_cache', dict.fromkeys(self.editing_rooms, None if mode == 'off' else mode))
        self.update_summary()

    def _edit_minutes(self, key, value):
        self.page.edit(key, dict.fromkeys(self.editing_rooms, value or None))
        if key == 'instant_minutes' and self.auto_cache.currentData() == 'both':
            with QSignalBlocker(self.history_minutes):
                self.history_minutes.setValue(value)

    def _edit_recording_policy(self):
        policy = self.auto_record.currentData()
        self.page.edit('recording_policy', dict.fromkeys(self.editing_rooms, policy))
        self.update_summary()

    def _edit_schedule(self):
        row = self.page.entries[self.editing_rooms[0]]
        dialog = RecordingScheduleDialog(self, row.get('recording_schedule', ()),
                                         row.get('recording_title_keywords', ()))
        if dialog.exec() == QDialog.Accepted:
            self.page.edit_fields({
                'recording_schedule': dict.fromkeys(self.editing_rooms, dialog.schedule() or None),
                'recording_title_keywords': dict.fromkeys(self.editing_rooms, dialog.title_keywords() or None),
            })
            self.update_summary()
        dialog.deleteLater()

    def _edit_volume(self, value):
        if not self._loading:
            self.page.edit('volume', dict.fromkeys(self.editing_rooms, None if value < 0 else value))

    def _edit_quality(self, field, values):
        self.page.edit(field, values if values is not None else dict.fromkeys(self.editing_rooms))

    def _request_quality(self):
        for room_id in self.editing_rooms:
            self.page.request_quality(room_id)

    def _toggle(self):
        self.page.set_expanded(self.editing_rooms, self.details.isHidden())
        self.sync_expanded()

    def select(self, room_id):
        if len(self.members) > 1 and self.room_id == room_id:
            room_id = None
        self.room_id = room_id
        self.page.set_expanded(self.editing_rooms, True)
        self.load()

    def load(self):
        for key, avatar in self.avatars.items():
            avatar.setChecked(key == self.room_id)
            if key == self.room_id:
                avatar.raise_()
        if self.room_id is None:
            name = f'编辑整组 · {len(self.members)} 位主播'
        else:
            room = self.page.rooms[self.room_id]
            name = ' · '.join(part for part in (room['name'], room.get('platform')) if part)
        self.name.setText(name)
        self.name.setToolTip(name)
        self.remove_button.setToolTip('移除整组主播设置' if self.room_id is None else '移除该主播的独立设置')
        self._loading = True
        self.volume.setValue(self.page.entries[self.editing_rooms[0]].get('volume', -1))
        self._loading = False
        self.update_summary()
        self.sync_expanded()

    def sync_expanded(self):
        expanded = any(room_id in self.page.expanded for room_id in self.editing_rooms)
        self.toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self.toggle.setAccessibleName('收起主播设置' if expanded else '展开主播设置')
        self.details.setVisible(expanded)
        self.summary.setVisible(not expanded)
        if expanded:
            self._request_quality()
        self.update_quality()

    def update_summary(self):
        first = self.editing_rooms[0]
        values = self.page.entries[first]
        policy = recording_policy(values)
        schedule = normalize_schedule(values.get('recording_schedule'))
        keywords = values.get('recording_title_keywords', ())
        monitoring = monitors_live(values)
        auto_record = policy == 'live' or (policy == 'schedule' and bool(schedule or keywords))
        windows_notice = bool(values.get('windows_recording_notice'))
        live_notice = bool(values.get('windows_live_notice'))
        windows_available = self.page.windows_notice_available
        mode = values.get('auto_record_mode')
        with QSignalBlocker(self.monitor_live):
            self.monitor_live.setChecked(monitoring)
        with QSignalBlocker(self.auto_record):
            self.auto_record.setCurrentIndex(self.auto_record.findData(policy))
        self.schedule_edit.setVisible(policy == 'schedule')
        self.schedule_hint.setVisible(policy == 'schedule')
        self.schedule_hint.setText(plan_hint(schedule, keywords=keywords))
        with QSignalBlocker(self.windows_notice):
            self.windows_notice.setChecked(windows_notice)
        with QSignalBlocker(self.live_notice):
            self.live_notice.setChecked(live_notice)
        cache = values.get('auto_cache', 'off')
        with QSignalBlocker(self.auto_cache), QSignalBlocker(self.instant_minutes), QSignalBlocker(self.history_minutes):
            self.auto_cache.setCurrentIndex(self.auto_cache.findData(cache))
            self.instant_minutes.setValue(values.get('instant_minutes', 0))
            self.history_minutes.setValue(self.instant_minutes.value() if cache == 'both'
                                          else values.get('history_minutes', 0))
        self.auto_cache.setEnabled(monitoring)
        self.instant_minutes.parentWidget().setEnabled(monitoring and cache in ('instant', 'both'))
        self.history_minutes.parentWidget().setEnabled(monitoring and cache == 'history')
        self.auto_record.setEnabled(monitoring)
        self.live_notice.setEnabled(monitoring and windows_available)
        self.windows_notice.setEnabled(monitoring and auto_record and windows_available)
        if self.auto_record_mode is not None:
            with QSignalBlocker(self.auto_record_mode):
                self.auto_record_mode.setCurrentIndex(0 if mode is None else self.auto_record_mode.findData(mode))
        self.monitor_summary.setVisible(monitoring)
        self.auto_record_summary.setVisible(auto_record)
        self.auto_record_summary.setText(
            ('定时录制' if schedule or policy == 'schedule' else '自动录制') if monitoring else '自动录制已暂停')
        self.windows_notice_summary.setVisible(windows_notice or live_notice)
        windows_active = monitoring and windows_available and (live_notice or auto_record and windows_notice)
        self.windows_notice_summary.setEnabled(windows_active)
        show_mode = self.auto_record_mode is not None or mode is not None
        self.mode_summary_icon.setVisible(show_mode)
        self.mode_summary_value.setVisible(show_mode)
        self.mode_summary_value.setText(RECORDING_MODE_SUMMARY[mode])
        mode_hint = next(label for label, value in RECORDING_MODES if value == mode)
        notice_events = '、'.join(label for enabled, label in (
            (live_notice, '开播'), (windows_notice and (not windows_active or auto_record), '自动录制状态'))
            if enabled)
        for indicator, hint in (
                (self.auto_record_summary, self.auto_record_summary.text()),
                (self.windows_notice_summary, f'Windows 通知 · {notice_events}' if windows_active
                 else f'Windows 通知未生效 · {notice_events}'),
                (self.mode_summary_icon, f'自动录制方式 · {mode_hint}'),
                (self.mode_summary_value, f'自动录制方式 · {mode_hint}')):
            indicator.setAccessibleName(hint)
            indicator.setToolTip(hint)
        for key, view in self.summary_values.items():
            if key == 'volume':
                value = f"{values['volume']}%" if 'volume' in values else '继承'
            else:
                value = quality_label(values.get(key), first)
            hint = f"{view.property('summaryLabel')} · {value}"
            view.setText(value)
            view.setAccessibleName(hint)
            view.setToolTip(hint)

    def update_quality(self):
        rooms = self.editing_rooms
        first = rooms[0]
        pending = any(room_id in self.page.requests for room_id in rooms)
        catalogs = {room_id: self.page.qualities.get(room_id, ([], '')) for room_id in rooms}
        available = False
        highest = QUALITY_LABELS[0]
        for key, control in (('playback', self.playback), ('recording', self.recording)):
            selected = {room_id: self.page.entries[room_id].get(key) for room_id in rooms}
            saved = selected[first]
            with QSignalBlocker(control):
                control.clear()
                control.addItem('继承', None)
                control.addItem(highest, dict.fromkeys(rooms, 0))
                index = 1 if all(value == 0 for value in selected.values()) else 0
                choices_by_tier = self._quality_choices(key, catalogs)
                options = [choices[first] for choices in choices_by_tier]
                labels = distinguish_quality_labels(
                    [quality_label(option, first) for option in options], options)
                for label, choices in zip(labels, choices_by_tier):
                    available = True
                    control.addItem(f'{label}（平台）' if label == highest else label, choices)
                    if all(isinstance(selected[room_id], dict)
                           and selected[room_id]['qn'] == choice['qn'] for room_id, choice in choices.items()):
                        index = control.count() - 1
                if saved is not None and index == 0:
                    control.addItem(f'{quality_label(saved, first)}（已保存）', selected)
                    index = control.count() - 1
                control.setCurrentIndex(index)
        error = next((error for _choices, error in catalogs.values() if error), '')
        empty = '无共有档位。点头像查看。' if self.room_id is None else '暂无平台档位。'
        message = '正在读取平台画质…' if pending else error or ('' if available else empty)
        self.status.setText(message)
        self.status.setVisible(bool(message))

    def _quality_choices(self, field, catalogs):
        options = {room_id: [choice for choice in choices if field != 'recording' or choice['qn'] != -1]
                   for room_id, (choices, _) in catalogs.items()}
        first = self.editing_rooms[0]
        if self.room_id is not None:
            return [{first: choice} for choice in options[first]]
        bili_group = all(room_id.isdigit() for room_id in options)
        by_label = {}
        for room_id, choices in options.items():
            labels = by_label[room_id] = {}
            for choice in choices:
                key = ((quality_label(choice, room_id), choice['qn']) if bili_group
                       else choice['label'].strip().casefold())
                labels.setdefault(key, choice)
        return [{room_id: labels[key] for room_id, labels in by_label.items()}
                for key in by_label[first]
                if all(key in labels for labels in by_label.values())]
