"""Appearance controls for custom backgrounds and plugin ownership."""
from pathlib import Path
from copy import deepcopy

from PySide6.QtCore import QThreadPool, Qt, Signal, Slot
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout,
    QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QTabBar, QVBoxLayout, QWidget)

from .settings_layout import SettingsColumns, SettingsSection
from .ui import ActionButton, ElidedLabel, SegmentedControl, SettingsSlider, SettingsValueLabel, ToggleSwitch
from .skins import AssetImport
from .folder_icons import IconDropArea


from .skin_controls import (_background_name, SkinAssetDropArea)


class SkinSettings(QWidget):
    changed = Signal(dict)
    videoRowsChanged = Signal()
    _imageReady = Signal(str, QImage, str)

    def __init__(self, settings, controller=None, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.path = settings.get('skin_background', '')
        self._video_enabled = bool(settings.get('skin_video_enabled', True))
        self._mask_enabled = bool(settings.get('skin_mask_enabled', True))
        self.job = None
        self._pending_image = None
        self._reading_image = False
        self._imageReady.connect(self._image_ready, Qt.QueuedConnection)
        self._overrides = {key: bool(settings.get(key, False)) for key in
                           ('skin_background_override', 'skin_mask_override', 'skin_sidebar_override')}
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        title = QLabel('背景皮肤', self)
        title.setObjectName('SettingsTitle')
        layout.addWidget(title)
        self.status = QLabel(self)
        self.status.setWordWrap(True)
        self.status.setObjectName('SettingsHint')
        self.background_name = ElidedLabel(parent=self)
        self.background_name.setObjectName('SettingsSectionTitle')
        self.background_name.setTextFormat(Qt.PlainText)
        background_info = QHBoxLayout()
        background_info.setSpacing(8)
        background_info.addWidget(self.status)
        background_info.addWidget(self.background_name, 1)
        layout.addLayout(background_info)
        gallery_label = QLabel('背景图库', self)
        gallery_label.setObjectName('SettingsText')
        gallery_label.setWordWrap(True)
        gallery_actions = QHBoxLayout()
        gallery_actions.addWidget(gallery_label, 1)
        layout.addLayout(gallery_actions)
        self.gallery_folder = ActionButton('打开素材目录', self)
        self.gallery_folder.setObjectName('SettingsRelatedAction')
        self.gallery_folder.setFixedWidth(180)
        self.gallery_folder.setAutoDefault(False)
        self.gallery_folder.clicked.connect(self._open_gallery_folder)
        gallery_actions.addWidget(self.gallery_folder)
        from .skin_gallery import SkinGallery
        self.gallery = SkinGallery(self)
        self.gallery.selected.connect(self._select_background)
        layout.addWidget(self.gallery)
        self.choose = self.gallery.import_button
        self.choose.setToolTip(self.choose.toolTip() + '\n重复导入会保留副本。')
        self.choose.clicked.connect(self._choose)
        self.choose.fileDropped.connect(self.import_file)
        self.clear = ActionButton('恢复默认背景', self)
        self.clear.setObjectName('SettingsRelatedAction')
        self.clear.setAutoDefault(False)
        self.clear.setFixedWidth(180)
        self.clear.clicked.connect(self.reset)
        layout.addWidget(self.clear, 0, Qt.AlignRight)
        enabled_row = QHBoxLayout()
        enabled_row.addWidget(QLabel('启用背景遮罩', self), 1)
        self.mask_toggle = ToggleSwitch('启用背景遮罩', self)
        self.mask_toggle.toggled.connect(self._mask_enabled_changed)
        enabled_row.addWidget(self.mask_toggle)
        layout.addLayout(enabled_row)
        mask_row = QHBoxLayout()
        mask_row.addWidget(QLabel('背景遮罩', self))
        self.mask_slider = SettingsSlider(self)
        self.mask_slider.setRange(0, 100)
        try:
            value = int(settings.get('skin_mask', 35))
        except (TypeError, ValueError):
            value = 35
        self.mask_slider.setValue(value)
        self._mask = self.mask_slider.value()
        self.mask_label = SettingsValueLabel(parent=self)
        mask_row.addStretch(1)
        mask_row.addWidget(self.mask_slider)
        mask_row.addWidget(self.mask_label)
        self.mask_slider.valueChanged.connect(self._mask_changed)
        layout.addLayout(mask_row)
        self.video_row = QWidget(self)
        video_row = QHBoxLayout(self.video_row)
        video_row.setContentsMargins(0, 0, 0, 0)
        video_row.addWidget(QLabel('启用视频', self.video_row), 1)
        self.video_toggle = ToggleSwitch('启用视频', self.video_row)
        self.video_toggle.setChecked(self._video_enabled)
        self.video_toggle.toggled.connect(self._video_changed)
        video_row.addWidget(self.video_toggle)
        layout.addWidget(self.video_row)
        self.video_mode_row = QWidget(self)
        modes = QHBoxLayout(self.video_mode_row)
        modes.setContentsMargins(0, 0, 0, 0)
        modes.addWidget(QLabel('视频背景性能', self.video_mode_row))
        self.video_mode = SegmentedControl([('compat', '兼容'), ('eco', '节能'), ('smooth', '流畅')],
                                           parent=self.video_mode_row)
        self.video_mode.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.video_mode.setMaximumWidth(222)
        self.video_mode.setAccessibleName('视频背景性能')
        self.video_mode.setToolTip('兼容使用原有播放器。节能以 30 帧/秒输出背景。流畅跟随视频帧率。后两档优先使用 GPU。')
        self._sync_mode(settings)
        self.video_mode.valueChanged.connect(lambda _value: self.changed.emit(self.values()))
        modes.addWidget(self.video_mode, 1)
        layout.addWidget(self.video_mode_row)
        self.gallery.setToolTip('图片居中铺满。')
        self.video_row.setToolTip('视频静音循环，最小化时暂停。关闭“启用视频”后使用视频首帧作为静态背景。')
        self.parts_button = QPushButton('分区美化', self)
        self.parts_button.setObjectName('IconButton')
        self.parts_button.setEnabled(controller is not None)
        self.parts_button.clicked.connect(self._edit_parts)
        layout.addWidget(self.parts_button)
        if controller is not None:
            self.changed.connect(controller.window.set_skin)
            controller.changed.connect(self.sync)
        self.sync()

    def _sync_mode(self, settings):
        mode = settings.get('skin_video_mode')
        previous = self.video_mode.blockSignals(True)
        self.video_mode.setValue(mode if mode in ('eco', 'smooth') else 'compat')
        self.video_mode.blockSignals(previous)

    def values(self):
        return {'skin_background': self.path, 'skin_mask': self._mask,
                'skin_video_mode': self.video_mode.value(),
                'skin_mask_enabled': self._mask_enabled,
                'skin_sidebar': True, 'skin_video_enabled': self._video_enabled, **self._overrides}

    def _open_gallery_folder(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from . import config
        QDesktopServices.openUrl(QUrl.fromLocalFile(str((Path(config.data_root()) / 'utils/skins').resolve())))

    def _locked(self):
        override = self.controller.override if self.controller else None
        return override is not None and override.get('version', 1) == 1

    def _edit_parts(self):
        dialog = PartSettings(self.controller.window, self)
        dialog.exec()
        dialog.deleteLater()

    def sync(self):
        if self.controller is not None:
            settings = self.controller.window.settings
            self.path = settings.get('skin_background', '')
            self._sync_mode(settings)
            self._mask = settings.get('skin_mask', 35)
            self._video_enabled = bool(settings.get('skin_video_enabled', True))
            self._mask_enabled = bool(settings.get('skin_mask_enabled', True))
            self._overrides = {key: bool(settings.get(key, False)) for key in self._overrides}
        override = self.controller.override if self.controller is not None else None
        locked = self._locked() or self.job is not None
        for widget in (self.choose, self.clear, self.gallery, self.mask_toggle, self.video_toggle):
            widget.setEnabled(not locked)
        self.mask_slider.setEnabled(not locked and self._mask_enabled)
        previous = self.mask_toggle.blockSignals(True)
        self.mask_toggle.setChecked(self._mask_enabled)
        self.mask_toggle.blockSignals(previous)
        self.gallery.set_current(self._pending_image[0] if self._pending_image else self.path)
        from . import config
        folder = Path(config.data_root()) / 'utils/skins'
        self.gallery_folder.setToolTip(str(folder.resolve()))
        self.gallery_folder.setEnabled(folder.is_dir())
        from .skins import VIDEOS
        path = self.controller.layer.path if self.controller else self.path
        video = Path(path).suffix.lower() in VIDEOS
        was_video = not self.video_row.isHidden()
        self.video_row.setVisible(video)
        self.video_mode_row.setVisible(video)
        self.video_mode.setEnabled(not locked and self._video_enabled)
        self.video_toggle.setVisible(video)
        value = self.controller.layer.mask if self.controller and self._mask_enabled else self._mask
        previous = self.mask_slider.blockSignals(True)
        self.mask_slider.setValue(value)
        self.mask_slider.blockSignals(previous)
        previous = self.video_toggle.blockSignals(True)
        self.video_toggle.setChecked(self._video_enabled)
        self.video_toggle.blockSignals(previous)
        self.mask_label.setText(str(value) + '%')
        if self.job is not None:
            self._set_background_status('正在导入背景文件…')
        elif self._pending_image is not None:
            self._set_background_status('正在读取背景图片…')
        elif self.controller is not None and self.controller.error:
            self._set_background_status(('皮肤插件背景错误：' if override else '背景错误：') + self.controller.error)
        elif override and self._locked():
            self._set_background_status('皮肤插件「' + override['name'] + '」接管，自定义选项已锁定。')
        elif video and self.controller and self.controller.layer.gpu_error:
            self._set_background_status('GPU 不可用，已使用兼容模式', _background_name(path))
        elif path:
            self._set_background_status('当前背景', _background_name(path))
        else:
            self._set_background_status('当前：默认背景')
        if was_video != video:
            self.videoRowsChanged.emit()

    def _set_background_status(self, text, filename=''):
        self.status.setText(text)
        self.background_name.setText(filename)
        self.background_name.setAccessibleName(filename)
        self.background_name.setToolTip(filename)
        self.background_name.setVisible(bool(filename))

    def _mask_changed(self, value):
        if self._locked():
            self.sync()
            return
        self._mask = value
        self._overrides['skin_mask_override'] = True
        self.changed.emit(self.values())
        self.sync()

    def _mask_enabled_changed(self, value):
        if self._locked():
            self.sync()
            return
        self._mask = self.mask_slider.value()
        self._mask_enabled = value
        self._overrides['skin_mask_override'] = True
        self.changed.emit(self.values())
        self.sync()

    def _select_background(self, path):
        if self.job is not None or self._locked():
            return
        if not path:
            self.reset()
            return
        self._pending_image = None
        from . import config
        from .skin_assets import IMAGES, asset_file
        try:
            managed = (Path(config.data_root()) / path).resolve()
            if not managed.is_relative_to((Path(config.data_root()) / 'utils/skins').resolve()):
                return
            if managed.suffix.lower() in IMAGES:
                self._pending_image = (path, managed)
                self._read_pending_image()
                self.sync()
                return
            asset_file(managed)
        except (OSError, ValueError) as error:
            self.sync()
            self._set_background_status(str(error))
            return
        self._apply_background(path)

    def _read_pending_image(self):
        # Keep one decode in flight while new selections replace the pending choice.
        if not self._reading_image and self._pending_image is not None:
            from .skin_assets import GalleryImageRead
            self._reading_image = True
            QThreadPool.globalInstance().start(GalleryImageRead(self._pending_image[1], self._imageReady))

    @Slot(str, QImage, str)
    def _image_ready(self, filename, image, error):
        self._reading_image = False
        pending = self._pending_image
        if pending is None or self._locked():
            self._pending_image = None
            self.sync()
            return
        path, asset = pending
        if asset != Path(filename):
            self._read_pending_image()
            return
        self._pending_image = None
        if error:
            self.sync()
            self._set_background_status(error)
            return
        if self.controller is not None:
            layer = self.controller.layer
            layer.prepared_image = (asset, image)
            try:
                self._apply_background(path)
            finally:
                layer.prepared_image = None
        else:
            self._apply_background(path)

    def _apply_background(self, path):
        self.path = path
        self._video_enabled = True
        self._overrides['skin_background_override'] = True
        self.changed.emit(self.values())
        self.sync()

    def _video_changed(self, value):
        if self._locked():
            return
        self._video_enabled = value
        self.video_mode.setEnabled(value)
        self.changed.emit(self.values())

    def _choose(self):
        source, _filter = QFileDialog.getOpenFileName(self, '导入背景皮肤', '',
            '图片或视频 (*.png *.jpg *.jpeg *.webp *.bmp *.mp4 *.webm *.mkv *.mov)')
        if source:
            self.import_file(source)

    def import_file(self, source):
        if self.job is not None or self._locked():
            return
        self._pending_image = None
        # The application owns the worker so closing settings cannot destroy a
        # running copy thread. A completed copy does not change a closed page.
        parent = self.controller.window if self.controller is not None else self.window()
        job = AssetImport(source, parent)
        self.job = job
        job.imported.connect(self._imported)
        job.failed.connect(self._failed)
        job.finished.connect(self._finished)
        self.sync()
        job.start()

    def _imported(self, path):
        if self.job is None or self.job.isInterruptionRequested():
            return
        self.path = path
        self._video_enabled = True
        self._overrides['skin_background_override'] = True
        self.changed.emit(self.values())

    def _failed(self, message):
        self._import_error = message

    def _finished(self):
        job, self.job = self.job, None
        self.sync()
        self.gallery.refresh()
        error = getattr(self, '_import_error', '')
        if error:
            self._set_background_status(error)
            self._import_error = ''
        job.deleteLater()

    def reset(self):
        if not self.clear.isEnabled():
            return
        self._pending_image = None
        self.path = ''
        self._video_enabled = True
        self._mask_enabled = True
        self._overrides = dict.fromkeys(self._overrides, True)
        self._mask = 35
        self.changed.emit(self.values())
        self.sync()

    def hideEvent(self, event):
        self._pending_image = None
        if self.job is not None:
            self.job.requestInterruption()
        super().hideEvent(event)


from .skin_part_settings import (PartSettings)
