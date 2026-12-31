"""Settings recording; owned page implementations with legacy exports in dialogs."""
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMenu, QScrollArea, QSizePolicy,
    QSpinBox, QStackedLayout, QVBoxLayout, QWidget
)
from . import theme
from .ui import ActionButton, HintLabel, SelectControl, StepperControl, ToggleSwitch, page_header as _page_head
from .settings_layout import SettingsColumns, SettingsSection, refresh_grid_item
from .encoders import ENCODER_CHOICES
from .recording_output import default_recording_directory
from .recording_keyword_tags import TagLayout
from .recording_names import MAX_FOLDERS, preview_name, split_template, template_fields, toggle_field
from .wall_replay_settings import memory_budget_mb, use_memory


class RecordingSettingsPage(QWidget):
    """录像参数；修改码率/帧率时自动切到重编码。"""

    presentation_refresh_requested = Signal()
    settings_edited = Signal()
    management_open_requested = Signal()

    def __init__(self, settings: dict, parent=None, *, recorder=None, defer_options=False):
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        self.managed = False
        outer = QStackedLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        self.scroll.setWidget(content)
        outer.addWidget(self.scroll)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, 0)
        layout.setSpacing(14)
        layout.addLayout(_page_head("录制与即时回放", ""))
        self.management_card = SettingsSection('', content)
        self.management_title = self.management_card.findChild(QLabel, 'SettingsSectionTitle')
        self.management_title.setWordWrap(True)
        self.management_note = QLabel('此页显示当前参数。请在插件设置中修改。', objectName='SettingsHint')
        self.management_note.setWordWrap(True)
        self.management_card.grid.addWidget(self.management_note, 0, 0, 1, 2)
        self.management_button = ActionButton('打开插件录制设置', self.management_card)
        self.management_button.setObjectName('PrimaryButton')
        self.management_button.setAutoDefault(False)
        self.management_button.clicked.connect(self.management_open_requested)
        self.management_card.grid.addWidget(self.management_button, 1, 0, 1, 2, Qt.AlignLeft)
        self.management_card.hide()
        layout.addWidget(self.management_card)
        self.recording_mode_layout = QVBoxLayout()
        layout.addLayout(self.recording_mode_layout)
        self.sections = SettingsColumns(content)
        layout.addWidget(self.sections)
        behavior = SettingsSection('录制行为', self.sections)
        storage = SettingsSection('保存与空间', self.sections)
        recording = SettingsSection('本体录制与编码', self.sections)
        replay = SettingsSection('本体即时回放缓存', self.sections)
        for key, card, wide in (('behavior', behavior, False), ('storage', storage, False),
                                ('recording', recording, False),
                                ('replay', replay, False)):
            card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
            self.sections.add_section(key, card, wide=wide)
        self.directory = QLineEdit(storage)
        self.directory.setAccessibleName('保存目录')
        self.directory.setClearButtonEnabled(True)
        self._recent_dirs = []
        directory_row = QHBoxLayout()
        directory_row.addWidget(self.directory, 1)
        self.browse = ActionButton("浏览…", storage)
        self.browse.clicked.connect(self._browse)
        directory_row.addWidget(self.browse)
        directory_label = QLabel('保存目录')
        directory_label.setBuddy(self.directory)
        storage.grid.addWidget(directory_label, 0, 0)
        storage.grid.addLayout(directory_row, 0, 1, 1, 2)
        self.directory_hint = HintLabel(parent=storage)
        self.open_directory_button = ActionButton('打开文件夹', storage)
        self.open_directory_button.setAccessibleName('打开录制保存目录')
        self.open_directory_button.clicked.connect(self._open_directory)
        self.restore_directory_button = ActionButton('恢复默认', storage)
        self.restore_directory_button.setAccessibleName('恢复默认录制保存目录')
        self.restore_directory_button.clicked.connect(self.directory.clear)
        actions = QHBoxLayout()
        actions.addWidget(self.directory_hint, 1)
        actions.addWidget(self.open_directory_button)
        actions.addWidget(self.restore_directory_button)
        storage.grid.addLayout(actions, 1, 0, 1, 3)
        self.recording_enabled = ToggleSwitch("启用录制功能", behavior)
        self.recording_enabled.setToolTip(
            "关闭后停止并保存录制。若启用即时回放，底栏按钮直接控制回放。")
        self.lock_quality = ToggleSwitch('录制时锁定可用最高分辨率', behavior)
        self.lock_quality.setToolTip('可用档位由直播源、平台和账号权限决定。录制结束后恢复录制前的画质。')
        self._field(behavior.grid, 0, '格子录制按钮', self.recording_enabled)
        self._field(behavior.grid, 1, '录制时锁定可用最高分辨率', self.lock_quality)
        self.danmaku_xml = ToggleSwitch('保存弹幕 XML', behavior)
        self.danmaku_xml.setToolTip('每段录像生成同名 XML，包含收到的公屏弹幕和发送者编号，也包含被屏蔽的内容。')
        self._field(behavior.grid, 2, '保存弹幕 XML', self.danmaku_xml)
        self.min_free = QSpinBox()
        self.min_free.setRange(256, 100000)
        self.min_free.setAccessibleName('磁盘剩余空间警戒线')
        self.min_free_stepper = StepperControl(self.min_free, storage)
        self._field(storage.grid, 2, '磁盘空间警戒线', self.min_free_stepper, 'MB')
        self._recorder = recorder
        self.history_page = None
        self.history_button = None
        if getattr(recorder, 'history', None) is not None:
            from .settings_navigation import add_setting_link_row
            self._history_row = QWidget(storage)
            grid = QGridLayout(self._history_row)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setVerticalSpacing(storage.grid.verticalSpacing())
            self.history_button = add_setting_link_row(grid, '录制历史', '查看记录')
            self.history_button.setAutoDefault(False)
            self.history_button.setToolTip('查看本体录制记录，重新导出或恢复中断的录像')
            self.history_button.clicked.connect(lambda: self.show_history())
            storage.grid.addWidget(self._history_row, 3, 0, 1, -1)

        def fixed_select(section):
            combo = SelectControl(section)
            combo.setFixedWidth(theme.SETTINGS_STEPPER_WIDTH)
            return combo

        self.format = fixed_select(recording)
        for label, value, hint in (
                ('MP4', 'mp4', 'MP4：剪辑软件兼容性优先。'),
                ('MKV', 'mkv', 'MKV：适合较长录制，抗意外中断。'),
                ('MOV', 'mov', 'MOV：剪辑软件常用容器。'),
                ('TS', 'ts', 'TS：流媒体常用容器。')):
            self.format.addItem(label, value)
            self.format.setItemData(self.format.count() - 1, hint, Qt.ToolTipRole)
        self.codec = fixed_select(recording)
        for label, value, hint in (
                ('原始流直存', 'copy', '直接保存原始流，画质不变、负载低。'),
                ('H.264 重编码', 'h264', '重新编码为 H.264 视频和 AAC 音频；下方码率、帧率与编码器设置生效。')):
            self.codec.addItem(label, value)
            self.codec.setItemData(self.codec.count() - 1, hint, Qt.ToolTipRole)
        self.encoder = fixed_select(recording)
        encoder_options = {
            'auto': ('自动', '优先使用可用的显卡编码器。不可用或编码失败时回退 CPU。'),
            'cpu': ('CPU', '使用 libx264 软件编码，兼容性最好。'),
            'nvenc': ('NVIDIA NVENC', '使用支持 NVENC 的 NVIDIA 显卡编码。不可用时回退 CPU。'),
            'qsv': ('Intel QSV', '使用 Intel Quick Sync 硬件编码。不可用时回退 CPU。'),
            'amf': ('AMD AMF', '使用支持 AMF 的 AMD 显卡编码。不可用时回退 CPU。'),
        }
        for value, label in ENCODER_CHOICES:
            title, hint = encoder_options.get(value, (label, label))
            self.encoder.addItem(title, value)
            self.encoder.setItemData(self.encoder.count() - 1, hint, Qt.ToolTipRole)
        self.bitrate = QSpinBox()
        self.bitrate.setRange(500, 50000)
        self.bitrate.setAccessibleName('视频码率')
        self.bitrate_stepper = StepperControl(self.bitrate, recording)
        self.fps = fixed_select(recording)
        for fps in (24, 25, 30, 50, 60):
            self.fps.addItem(str(fps), fps)
        self._options_setup = settings, behavior, recording, replay, fixed_select
        if defer_options:
            self.hide()
        else:
            self.finish_options()

    def finish_options(self):
        settings, behavior, recording, replay, fixed_select = self._options_setup
        del self._options_setup
        layout = self.scroll.widget().layout()
        self.segment_field = QWidget(behavior)
        self.segment_enabled = ToggleSwitch('按时长分段', self.segment_field)
        self.segment_enabled.setToolTip('按时长保存录像。关闭后仍可按大小或标题变化分段。适用于新开始的普通录制。')
        self.segment_minutes = QSpinBox()
        self.segment_minutes.setRange(1, 1440)
        self.segment_minutes.setAccessibleName('分段时长')
        self.segment_minutes.setToolTip('每隔设定时长保存一段，继续录制。')
        self.segment_stepper = StepperControl(self.segment_minutes, self.segment_field)
        self.segment_field.setFocusProxy(self.segment_enabled)
        self.segment_size_field = QWidget(behavior)
        self.segment_size_enabled = ToggleSwitch('按大小分段', self.segment_size_field)
        self.segment_size_field.setFocusProxy(self.segment_size_enabled)
        self.segment_size_mb = QSpinBox()
        self.segment_size_mb.setRange(1, 1048576)
        self.segment_size_mb.setAccessibleName('分段大小')
        self.segment_size_mb.setToolTip('达到设定大小后保存当前段，实际大小可能略有偏差。')
        self.segment_size_stepper = StepperControl(self.segment_size_mb, self.segment_size_field)
        for field, enabled, stepper in (
                (self.segment_field, self.segment_enabled, self.segment_stepper),
                (self.segment_size_field, self.segment_size_enabled, self.segment_size_stepper)):
            segment_row = QHBoxLayout(field)
            segment_row.setContentsMargins(0, 0, 0, 0)
            segment_row.setSpacing(10)
            segment_row.addWidget(enabled)
            segment_row.addWidget(stepper)
        for row, (title, control, unit) in enumerate((
                ('输出格式', self.format, ''), ('编码方式', self.codec, ''),
                ('编码器', self.encoder, ''), ('视频码率', self.bitrate_stepper, 'kbps'),
                ('帧率', self.fps, 'fps'))):
            self._field(recording.grid, row, title, control, unit)
        self._add_file_options()
        self._field(behavior.grid, 3, '按时长分段', self.segment_field, '分钟')
        self._field(behavior.grid, 4, '按大小分段', self.segment_size_field, 'MB')
        self.replay_storage = fixed_select(replay)
        self.replay_storage.addItem('内存 RAM', 'ram')
        self.replay_storage.addItem('磁盘', 'disk')
        self.replay_storage.setItemData(0, '直播回放和即时回放共享同一路播放器数据。切换方式会清空未保存的缓存。', Qt.ToolTipRole)
        self.replay_storage.setItemData(1, '使用原有磁盘分段缓存，可能额外拉流。切换方式会清空未保存的缓存。', Qt.ToolTipRole)
        self.replay_budget = QSpinBox()
        self.replay_budget.setRange(128, 8192)
        self.replay_budget.setSingleStep(100)
        self.replay_budget.setAccessibleName('共享媒体缓存')
        self.replay_budget.setToolTip('各路平分媒体预算。达到上限时淘汰较早的分段，播放器和导出另占内存。')
        self.replay_budget_stepper = StepperControl(self.replay_budget, replay)
        self.replay_fullscreen = ToggleSwitch('全屏临时缓存', replay)
        self.replay_fullscreen.setToolTip('全屏时临时开启内存缓存，退出时保留侧栏已选、手动或自动开启的缓存。')
        self.replay_enabled = ToggleSwitch('启用即时回放', replay)
        self.replay_enabled.setToolTip(
            '关闭后不再创建即时回放缓存，已有纯缓存会停止，结束录制时也不再额外保存回放。'
            '录制本身不受影响，仍保存完整文件。')
        self.replay_save_on_stop = ToggleSwitch('关闭即时回放时自动保存', replay)
        self.replay_save_on_stop.setToolTip('手动关闭缓存或结束随录制开启的回放时，自动保存最近一段。关闭后仍可点击剪刀保存。')
        self.replay_scope = fixed_select(replay)
        for label, value, hint in (
                ('所有播放格子', 'all', '为所有播放中的格子创建即时回放缓存；内存模式复用正在播放的直播流，磁盘模式额外取流。'),
                ('手动 / 录制时开启', 'recorded', '默认手动开启：从控制栏或右键菜单启动；录制时自动开启，可单独关闭。缓存未保存时会在停播后清理。')):
            self.replay_scope.addItem(label, value)
            self.replay_scope.setItemData(self.replay_scope.count() - 1, hint, Qt.ToolTipRole)
        self.replay_max = QSpinBox()
        self.replay_max.setRange(0, 99)
        self.replay_max.setSpecialValueText('不限制')
        self.replay_max.setAccessibleName('缓存格子数上限')
        self.replay_max.setToolTip('仅对「所有播放格子」生效。0 表示不限制。')
        self.replay_max_stepper = StepperControl(self.replay_max, replay)
        self.replay_minutes = QSpinBox()
        self.replay_minutes.setRange(1, 60)
        self.replay_minutes.setAccessibleName('回放缓存时长')
        self.replay_minutes_stepper = StepperControl(self.replay_minutes, replay)
        for row, (title, control, unit) in enumerate((
                ('回放缓存方式', self.replay_storage, ''),
                ('共享媒体缓存', self.replay_budget_stepper, 'MB'),
                ('全屏临时缓存', self.replay_fullscreen, ''),
                ('启用即时回放', self.replay_enabled, ''),
                ('关闭即时回放时自动保存', self.replay_save_on_stop, ''),
                ('缓存范围', self.replay_scope, ''),
                ('缓存格子上限', self.replay_max_stepper, ''),
                ('保留最近', self.replay_minutes_stepper, '分钟'))):
            self._field(replay.grid, row, title, control, unit)
        # Apply the initial values once before connecting the interactive refresh handlers.
        self._load(settings)
        self._update_choice_hints()
        self.codec.currentIndexChanged.connect(self._update_codec)
        self.replay_storage.currentIndexChanged.connect(self._update_enabled)
        self.replay_scope.currentIndexChanged.connect(self._update_enabled)
        self.replay_enabled.toggled.connect(self._update_enabled)
        self.recording_enabled.toggled.connect(self._update_enabled)
        self.segment_enabled.toggled.connect(self._update_enabled)
        self.segment_size_enabled.toggled.connect(self._update_enabled)
        for combo in (self.format, self.codec, self.encoder, self.replay_scope, self.replay_storage):
            combo.currentTextChanged.connect(self._update_choice_hints)
        self.bitrate.valueChanged.connect(self._enable_transcode)
        self.fps.currentIndexChanged.connect(self._enable_transcode)
        self.directory.textChanged.connect(self._update_directory)
        self.directory.textChanged.connect(self.settings_edited)
        self.name_template.textChanged.connect(self._preview_template)
        self.format.currentIndexChanged.connect(self._preview_template)
        self.name_template.textChanged.connect(self.settings_edited)
        self.skip_title.textChanged.connect(self.settings_edited)
        self.segment_size_mb.valueChanged.connect(self.settings_edited)
        for control in (self.recording_enabled, self.lock_quality, self.segment_enabled, self.segment_size_enabled,
                        self.replay_enabled, self.replay_save_on_stop, self.replay_fullscreen,
                        self.segment_by_title, self.danmaku_xml):
            control.toggled.connect(self.settings_edited)
        for control in (self.format, self.codec, self.encoder, self.fps, self.replay_scope, self.replay_storage):
            control.currentIndexChanged.connect(self.settings_edited)
        for control in (self.bitrate, self.segment_minutes, self.min_free, self.replay_max, self.replay_minutes, self.replay_budget):
            control.valueChanged.connect(self.settings_edited)
        layout.addStretch(1)

    @staticmethod
    def _name_tag(label, parent):
        button = ActionButton(label, parent)
        button.setObjectName('AppearanceChoice')
        button.setFocusPolicy(Qt.TabFocus)
        button.setStyleSheet(
            f'QPushButton#AppearanceChoice {{padding: 0 8px; border-radius: {theme.RADIUS_MD}px; '
            'border: 1px solid transparent; outline: none;}'
            'QPushButton#AppearanceChoice:hover:!disabled {border-color: rgba(131, 131, 145, 0.42);}'
            'QPushButton#AppearanceChoice:focus {border-color: palette(highlight);}')
        button.setFixedHeight(theme.CONTROL_HEIGHT)
        button.setCheckable(True)
        return button

    def _add_name_options(self, card):
        editor = QWidget(card)
        layout = QVBoxLayout(editor)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        card.grid.addWidget(editor, 1, 0, 1, 3)
        header = QHBoxLayout()
        layout.addLayout(header)
        header.addWidget(QLabel('文件名模板', editor), 1)
        self.restore_name = ActionButton('恢复默认', editor)
        self.restore_name.setAccessibleName('恢复默认文件名')
        header.addWidget(self.restore_name)
        self.edit_name = ActionButton('编辑模板', editor)
        self.edit_name.setCheckable(True)
        header.addWidget(self.edit_name)
        self.name_template = QLineEdit(editor)
        self.name_template.setClearButtonEnabled(True)
        self.name_template.setPlaceholderText('留空沿用原文件名')
        self.name_template.setAccessibleName('文件名模板')
        self.restore_name.clicked.connect(self.name_template.clear)
        self.restore_name.clicked.connect(self.name_template.editingFinished)
        self.name_presets = {}
        presets = TagLayout()
        layout.addLayout(presets)
        for label, template in (
                ('按主播归档', '{{name}}/{{date}} {{time}}'),
                ('按主播和日期归档', '{{name}}/{{date}}/{{time}} {{title}}'),
                ('按房间和场次归档', '{{roomid}}/{{date}} {{time}} {{title}} {{seq}}')):
            button = self._name_tag(label, editor)
            button.clicked.connect(lambda checked, text=template: self.name_template.setText(text if checked else ''))
            self.name_presets[template] = button
            presets.addWidget(button)
        self.folder_fields = {}
        self.name_fields = {}
        for title, note, buttons in (
                ('文件夹层级', '按点选顺序逐层归档，最多 3 层。', self.folder_fields),
                ('文件名字段', '按点选顺序组合，留空沿用默认文件名。', self.name_fields)):
            row = QHBoxLayout()
            row.addWidget(QLabel(title, editor))
            row.addWidget(HintLabel(note, editor), 1)
            layout.addLayout(row)
            fields = TagLayout()
            layout.addLayout(fields)
            for key, label in (('name', '主播名'), ('roomid', '房间号'), ('title', '标题'),
                               ('date', '日期'), ('time', '时间'), ('seq', '序号')):
                button = self._name_tag('', editor)
                button.setAccessibleName(label)
                button.setAccessibleDescription(title)
                button.clicked.connect(lambda _checked, field=key, folder=buttons is self.folder_fields:
                                       self.name_template.setText(toggle_field(
                                           self.name_template.text(), field, folder=folder)))
                buttons[key] = button
                fields.addWidget(button)
        layout.addWidget(self.name_template)
        hint = HintLabel('用 / 分隔文件夹，{{default}} 表示默认文件名。扩展名自动添加。', editor)
        layout.addWidget(hint)
        self.name_template.hide()
        hint.hide()

        def show_editor(visible):
            self.name_template.setVisible(visible)
            hint.setVisible(visible)
            editor.layout().invalidate()
            refresh_grid_item(card.grid, editor)
            if card.parentWidget() is self.sections:
                self.sections.refresh_section('files')
            if visible:
                self.name_template.setFocus()

        self.edit_name.toggled.connect(show_editor)
        self.name_preview = QLabel(editor)
        self.name_preview.setWordWrap(True)
        self.name_preview.setTextFormat(Qt.PlainText)
        self.name_preview.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        layout.addWidget(self.name_preview)

    def _add_file_options(self):
        card = self.file_options = SettingsSection('录像文件与分段', self.sections)
        card.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Maximum)
        self.sections.add_section('files', card, wide=True)
        self._add_name_options(card)
        self.segment_by_title = ToggleSwitch('标题变化时分段', card)
        self.segment_by_title.setToolTip('新标题稳定 10 秒后分段。首次取得标题和空标题不会分段。')
        self._field(card.grid, 4, '标题变化时分段', self.segment_by_title)
        card.grid.addWidget(HintLabel('时长、大小、标题变化可以同时启用，任一条件满足时保存一段。', card),
                            5, 0, 1, 3)
        self.skip_title = QLineEdit(card)
        self.skip_title.setAccessibleName('排除标题关键词')
        self.skip_title.setClearButtonEnabled(True)
        self.skip_title.setPlaceholderText('如 重播、挂机、休息中')
        label = QLabel('排除标题关键词', card)
        label.setBuddy(self.skip_title)
        card.grid.addWidget(label, 6, 0)
        card.grid.addWidget(self.skip_title, 6, 1, 1, 2)
        card.grid.addWidget(HintLabel('自动和定时录制时，标题含任一关键词就跳过。用逗号、顿号或分号分隔。', card),
                            7, 0, 1, 3)

    def _preview_template(self):
        template = self.name_template.text().strip()
        self.restore_name.setEnabled(bool(template))
        for preset, button in self.name_presets.items():
            button.setChecked(template == preset)
            button.setToolTip(preview_name(preset, self.format.currentData()))
        folders, filename = split_template(template)
        for buttons, part in ((self.folder_fields, '/'.join(folders)), (self.name_fields, filename)):
            fields = template_fields(part)
            for key, button in buttons.items():
                label = button.accessibleName()
                button.setChecked(key in fields)
                button.setText(f'{label} ×' if key in fields else f'+ {label}')
                if buttons is self.folder_fields:
                    button.setEnabled(key in fields or len(folders) < MAX_FOLDERS)
        try:
            example = preview_name(template, self.format.currentData())
        except ValueError as error:
            self.name_preview.setText(f'{error}，仍使用上次有效的命名规则。')
        else:
            self._valid_template = template
            self.name_preview.setText(('预览　' if template else '默认文件名　') + example)

    @staticmethod
    def _field(grid, row, title, control, unit=''):
        label = QLabel(title)
        label.setWordWrap(True)
        label.setBuddy(control)
        control.setAccessibleName(title)
        grid.addWidget(label, row, 0)
        if isinstance(control, ToggleSwitch):
            grid.addWidget(control, row, 1, 1, 2, Qt.AlignRight)
        else:
            grid.addWidget(control, row, 1, Qt.AlignRight)
        if unit:
            unit_label = QLabel(unit)
            unit_label.setObjectName('SettingsHint')
            grid.addWidget(unit_label, row, 2)

    def _update_choice_hints(self, *_args):
        for combo in (self.format, self.codec, self.encoder, self.replay_scope, self.replay_storage):
            combo.setToolTip(combo.currentData(Qt.ToolTipRole) or '')

    def add_recording_mode(self, widget):
        """Place plugin-owned capture routing above the native settings."""
        self.recording_mode_layout.addWidget(widget)

    def set_managed(self, managed, plugin_name='', *, shortcut=False):
        self.managed = managed
        self.sections.setEnabled(not managed)
        if self.history_button is not None:
            if managed:
                self.management_card.grid.addWidget(self._history_row, 2, 0, 1, -1)
            else:
                self.sections.section('storage').grid.addWidget(self._history_row, 3, 0, 1, -1)
        owner = f'「{plugin_name}」' if plugin_name else '插件'
        self.management_title.setText(f'录制设置已由{owner}接管')
        self.management_button.setVisible(managed and shortcut)
        self.management_card.setVisible(managed)

    def recording_controls(self):
        names = ('directory', 'browse', 'recording_enabled', 'lock_quality', 'min_free_stepper',
                 'format', 'codec', 'encoder', 'bitrate_stepper', 'fps', 'segment_stepper',
                 'replay_enabled', 'replay_scope', 'replay_max_stepper', 'replay_minutes_stepper',
                 'replay_storage', 'replay_budget_stepper', 'replay_fullscreen', 'replay_save_on_stop', 'file_options')
        controls = {name: getattr(self, name) for name in names}
        controls['segment_stepper'] = self.segment_field
        return controls

    def use_recording_view(self, widget):
        previous = self.scroll
        view = widget
        if self.history_button is not None:
            view = QWidget(self)
            content = QVBoxLayout(view)
            content.setContentsMargins(0, 0, 0, 0)
            content.addWidget(self._history_row)
            content.addWidget(widget, 1)
        self.layout().removeWidget(previous)
        self.layout().insertWidget(0, view)
        self.scroll = widget if isinstance(widget, QScrollArea) else widget.findChild(QScrollArea)
        previous.hide()
        if previous.isAncestorOf(self.danmaku_xml):
            self._field(self.file_options.grid, 0, '保存弹幕 XML', self.danmaku_xml)
        if previous.isAncestorOf(self.segment_size_field):
            self._field(self.file_options.grid, 3, '按大小分段', self.segment_size_field, 'MB')
        # A replacement written before the file options existed may only claim
        # the original controls. Keep the host options reachable in its scroll area.
        if previous.isAncestorOf(self.file_options) and self.scroll and self.scroll.widget():
            body = self.scroll.widget().layout()
            if isinstance(body, QVBoxLayout):
                index = body.count()
                if index and body.itemAt(index - 1).spacerItem() is not None:
                    index -= 1
                body.insertWidget(index, self.file_options)
                self.file_options.show()
        # Older plugins may reparent only the legacy controls; retain the others for values()/reset().
        for control in (*self.recording_controls().values(), self.directory_hint,
                        self.open_directory_button, self.restore_directory_button):
            if previous.isAncestorOf(control):
                control.setParent(self)
                control.hide()
        previous.deleteLater()

    def show_history(self, record_id=None):
        if self.history_button is None:
            return
        if self.history_page is None:
            from .recording_history_page import RecordingHistoryPage
            self.history_page = RecordingHistoryPage(self, self._recorder)
            self.history_page.backRequested.connect(self.show_settings)
            self.layout().addWidget(self.history_page)
        if self.layout().currentWidget() is not self.history_page:
            if self.scroll is not None:
                self._history_position = self.scroll.verticalScrollBar().value()
            self.layout().setCurrentWidget(self.history_page)
            self.history_page.back_button.setFocus(Qt.OtherFocusReason)
        if record_id is not None:
            self.history_page.select_record(record_id)

    def show_settings(self, *, focus=True):
        if self.history_page is None or self.layout().currentWidget() is not self.history_page:
            return
        self.layout().setCurrentIndex(0)
        if focus and self.isVisible():
            self.history_button.setFocus(Qt.OtherFocusReason)
        if self.scroll is not None:
            self.scroll.verticalScrollBar().setValue(self._history_position)

    def _update_directory(self):
        custom = self.directory.text().strip()
        if custom:
            self.directory.setPlaceholderText('')
        elif not self.directory.placeholderText():
            self.directory.setPlaceholderText(str(default_recording_directory(refresh=True)))
        self.directory.setToolTip(custom or self.directory.placeholderText())
        self.directory_hint.setText('当前使用自定义目录' if custom else '当前使用默认目录')
        active = self.recording_enabled.isChecked() or self.replay_enabled.isChecked()
        self.directory.setEnabled(active)
        self.browse.setEnabled(active)
        self.open_directory_button.setEnabled(active)
        self.restore_directory_button.setEnabled(active and bool(custom))

    def _open_directory(self):
        try:
            directory = Path(self.directory.text().strip() or self.directory.placeholderText()).expanduser().resolve()
            if not directory.exists():
                self.directory_hint.setText('首次录制或保存回放时会自动创建文件夹。')
                return
            if directory.is_dir() and QDesktopServices.openUrl(QUrl.fromLocalFile(str(directory))):
                self._update_directory()
                return
        except (OSError, RuntimeError, ValueError):
            pass
        self.directory_hint.setText('无法打开文件夹，请检查路径和权限。')

    def _browse(self) -> None:
        if not self._recent_dirs:
            self._choose_directory()
            return
        menu = QMenu(self.browse)
        menu.setAttribute(Qt.WA_DeleteOnClose)
        for path in self._recent_dirs:
            menu.addAction(path.replace('&', '&&')).triggered.connect(
                lambda checked=False, value=path: self.directory.setText(value))
        menu.addSeparator()
        menu.addAction('选择其他文件夹…', self._choose_directory)
        menu.popup(self.directory.mapToGlobal(self.directory.rect().bottomLeft()))

    def _choose_directory(self):
        value = QFileDialog.getExistingDirectory(self, "选择录制保存目录",
                                                 self.directory.text().strip() or self.directory.placeholderText())
        if value:
            self._remember_dir(value)
            self.directory.setText(value)

    def _remember_dir(self, path):
        if path:
            self._recent_dirs = [path, *(p for p in self._recent_dirs if p != path)][:5]

    def _load(self, settings: dict) -> None:
        self.directory.setText(str(settings.get("recording_dir") or ""))
        self._remember_dir(self.directory.text())
        self.format.setCurrentIndex(max(0, self.format.findData(settings.get("recording_format", "mp4"))))
        self.codec.setCurrentIndex(max(0, self.codec.findData(settings.get("recording_codec", "copy"))))
        self.encoder.setCurrentIndex(max(0, self.encoder.findData(
            settings.get("recording_encoder", "auto"))))
        self.bitrate.setValue(int(settings.get("recording_bitrate", 6000)))
        fps_index = self.fps.findData(int(settings.get("recording_fps", 30)))
        self.fps.setCurrentIndex(fps_index if fps_index >= 0 else self.fps.findData(30))
        self.segment_enabled.setChecked(bool(settings.get("recording_segment_enabled", True)))
        self.segment_minutes.setValue(int(settings.get("recording_segment_minutes", 60)))
        self._valid_template = ''
        self.name_template.setText(str(settings.get('recording_name_template') or ''))
        self._preview_template()
        size = int(settings.get('recording_segment_size_mb', 0))
        self.segment_size_mb.setValue(size if size > 0 else 1024)
        self.segment_size_enabled.setChecked(size > 0)
        self.segment_by_title.setChecked(bool(settings.get('recording_segment_by_title', False)))
        self.skip_title.setText(str(settings.get('recording_skip_title') or ''))
        self.danmaku_xml.setChecked(bool(settings.get('recording_danmaku_xml', False)))
        self.replay_storage.setCurrentIndex(0 if use_memory(settings) else 1)
        self.replay_budget.setValue(memory_budget_mb(settings))
        self.replay_fullscreen.setChecked(settings.get('recording_replay_fullscreen', True))
        self.replay_save_on_stop.setChecked(settings.get('recording_replay_save_on_stop', True))
        self.replay_minutes.setValue(int(settings.get("recording_replay_minutes", 3)))
        scope = self.replay_scope.findData(
            str(settings.get("recording_replay_scope", "recorded")))
        self.replay_scope.setCurrentIndex(scope if scope >= 0 else 0)
        self.recording_enabled.setChecked(bool(settings.get("recording_enabled", True)))
        self.replay_enabled.setChecked(bool(settings.get("recording_replay_enabled", True)))
        self.replay_max.setValue(int(settings.get("recording_replay_max_tiles", 3)))
        self.min_free.setValue(int(settings.get("recording_min_free_mb", 2048)))
        self.lock_quality.setChecked(bool(settings.get("recording_lock_quality", True)))
        self._update_enabled()

    def _update_codec(self) -> None:
        hint = ("当前为原始流直存；改动码率或帧率会自动切换为 H.264 重编码"
                if self.codec.currentData() == "copy" else
                "当前使用 H.264 重编码，码率和帧率均会生效")
        self.bitrate.setToolTip(hint)
        self.fps.setToolTip(hint)
        # 编码器只影响重编码；直存原始流时它没有意义，一并跟着录制总开关置灰。
        self.encoder.setEnabled(self.recording_enabled.isChecked()
                                and self.codec.currentData() != "copy")

    def _update_enabled(self) -> None:
        """按两个总开关把不起作用的项置灰，免得用户改了以为没生效。

        录制总开关管「录制参数」那一组；即时回放总开关管「即时回放」那一组，
        其中范围选「只跟着录制走」时，上限也没有意义。
        """
        recording = self.recording_enabled.isChecked()
        replay = self.replay_enabled.isChecked()
        self._update_directory()
        for widget in (self.format, self.codec,
                       self.bitrate_stepper, self.fps, self.segment_field, self.min_free_stepper,
                       self.lock_quality, self.danmaku_xml, self.segment_size_field, self.file_options):
            widget.setEnabled(recording)
        self.segment_stepper.setEnabled(self.segment_enabled.isChecked())
        self.segment_size_stepper.setEnabled(self.segment_size_enabled.isChecked())
        self._update_codec()
        ram = self.replay_storage.currentData() == 'ram'
        self.replay_budget_stepper.setEnabled(ram)
        self.replay_fullscreen.setEnabled(ram and replay)
        self.replay_save_on_stop.setEnabled(replay)
        self.replay_scope.setEnabled(replay)
        self.replay_minutes_stepper.setEnabled(replay)
        self.replay_max_stepper.setEnabled(replay and self.replay_scope.currentData() == "all")

    def _enable_transcode(self) -> None:
        if self.codec.currentData() == "copy":
            self.codec.setCurrentIndex(self.codec.findData("h264"))

    def reset(self) -> None:
        from .config import DEFAULT_SETTINGS
        if not self.managed:
            self.set_values(DEFAULT_SETTINGS)

    def set_values(self, values):
        with QSignalBlocker(self), QSignalBlocker(self.bitrate), QSignalBlocker(self.fps):
            self._load(values)

    def values(self) -> dict:
        return {
            "recording_enabled": self.recording_enabled.isChecked(),
            "recording_dir": self.directory.text().strip(),
            "recording_format": self.format.currentData(),
            "recording_codec": self.codec.currentData(),
            "recording_encoder": self.encoder.currentData(),
            "recording_bitrate": self.bitrate.value(),
            "recording_fps": self.fps.currentData(),
            "recording_segment_enabled": self.segment_enabled.isChecked(),
            "recording_segment_minutes": self.segment_minutes.value(),
            "recording_name_template": self._valid_template,
            "recording_segment_size_mb": self.segment_size_mb.value() if self.segment_size_enabled.isChecked() else 0,
            "recording_segment_by_title": self.segment_by_title.isChecked(),
            "recording_skip_title": self.skip_title.text().strip(),
            "recording_danmaku_xml": self.danmaku_xml.isChecked(),
            "recording_replay_storage": self.replay_storage.currentData(),
            "recording_replay_memory_mb": self.replay_budget.value(),
            "recording_replay_fullscreen": self.replay_fullscreen.isChecked(),
            "recording_replay_minutes": self.replay_minutes.value(),
            "recording_replay_scope": self.replay_scope.currentData(),
            "recording_replay_enabled": self.replay_enabled.isChecked(),
            "recording_replay_save_on_stop": self.replay_save_on_stop.isChecked(),
            "recording_replay_max_tiles": self.replay_max.value(),
            "recording_min_free_mb": self.min_free.value(),
            "recording_lock_quality": self.lock_quality.isChecked(),
        }
