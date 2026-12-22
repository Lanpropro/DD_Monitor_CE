"""Browse application widgets without attaching real playback, accounts or plugins."""
from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QScrollArea, QVBoxLayout, QWidget)
from ddm.ui import ActionButton
from dev.motion_lab.catalog import NAMES
from . import build
from .index import MOTION, RELATED, SCENES


def caption(role):
    text = QLabel()
    text.setObjectName(role)
    return text


class Gallery(QWidget):
    motionRequested = Signal(str)

    def __init__(self):
        super().__init__()
        body = QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)
        left = QFrame()
        left.setObjectName('panel')
        left.setFixedWidth(242)
        nav = QVBoxLayout(left)
        nav.setContentsMargins(12, 14, 12, 12)
        nav.setSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText(f'搜索 {len(SCENES)} 项控件或源码')
        self.search.setClearButtonEnabled(True)
        nav.addWidget(self.search)
        self.listing = QListWidget()
        self.listing.setObjectName('SettingsNav')
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listing.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        nav.addWidget(self.listing)
        body.addWidget(left)
        self.index = {}
        self.groups = {}
        for key, (group, name, location, filename, owner) in SCENES.items():
            if group not in self.groups:
                title = QListWidgetItem(group, self.listing)
                title.setFlags(Qt.NoItemFlags)
                title.setSizeHint(QSize(160, 38))
                self.groups[group] = title
            row = QListWidgetItem(name, self.listing)
            row.setData(Qt.UserRole, key)
            row.setToolTip(location)
            self.index[key] = row
        self.empty = QLabel('没有匹配项')
        self.empty.hide()
        nav.addWidget(self.empty)
        center = QFrame()
        center.setObjectName('panel')
        body.addWidget(center, 1)
        layout = QVBoxLayout(center)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.title = caption('SettingsTitle')
        self.mode = caption('count')
        header.addWidget(self.title)
        header.addStretch()
        header.addWidget(self.mode)
        self.location = caption('SettingsHint')
        layout.addWidget(self.location)
        self.stage = QScrollArea()
        self.stage.setFrameShape(QFrame.NoFrame)
        self.stage.setAlignment(Qt.AlignCenter)
        self.stage.viewport().setObjectName('stage')
        layout.addWidget(self.stage, 1)
        self.source = caption('SettingsValue')
        self.source.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.description = caption('SettingsHint')
        self.description.setWordWrap(True)
        footer = QHBoxLayout()
        info = QVBoxLayout()
        info.addWidget(self.source)
        info.addWidget(self.description)
        footer.addLayout(info, 1)
        self.reset = ActionButton('重新载入')
        self.reset.clicked.connect(self.refresh)
        footer.addWidget(self.reset)
        self.effects = QComboBox()
        footer.addWidget(self.effects)
        self.jump = ActionButton()
        self.jump.setObjectName('PrimaryButton')
        self.jump.clicked.connect(lambda: self.motionRequested.emit(self.effects.currentData()))
        footer.addWidget(self.jump)
        layout.addLayout(footer)
        self.key = 'settings-nav'
        self.listing.setCurrentItem(self.index[self.key])
        self.listing.currentItemChanged.connect(self.select)
        self.search.textChanged.connect(self.filter)

    def filter(self, text):
        visible = set()
        for key, row in self.index.items():
            scene = SCENES[key]
            match = text.strip().casefold() in ' '.join((key, *scene)).casefold()
            row.setHidden(not match)
            if match:
                visible.add(scene[0])
        for group, title in self.groups.items():
            title.setHidden(group not in visible)
        self.empty.setVisible(not visible)

    def select(self, row, previous=None):
        if row and row.data(Qt.UserRole):
            self.key = row.data(Qt.UserRole)
            self.refresh()

    def clear(self):
        sample = self.stage.takeWidget()
        if sample is not None:
            sample.hide()
            owner = getattr(sample, '_gallery_owner', None)
            if owner is not None:
                owner.deleteLater()
            sample.deleteLater()

    def refresh(self):
        self.clear()
        group, name, location, filename, owner = SCENES[self.key]
        self.title.setText(name)
        self.location.setText(f'{group}   /   {location}')
        self.jump.setVisible(self.key in MOTION)
        self.effects.clear()
        self.effects.setVisible(self.key in RELATED)
        if self.key in MOTION:
            for effect in (MOTION[self.key], *RELATED.get(self.key, ())):
                self.effects.addItem(NAMES[effect], effect)
            self.jump.setText('调节动效' if self.key in RELATED else '调节动效  ·  ' + NAMES[MOTION[self.key]])
        sample = build(self.key)
        source = sample.property('sourceClass') or type(sample).__name__
        if owner == 'match':
            self.mode.setText('插件实拍')
            self.description.setText('独立插件的 Windows Qt 对照图，未载入本机插件。')
            self.source.setText('DD_Monitor_Plugins  /  match_sync')
        else:
            self.source.setText(f'ddm/{filename}    ·    {source}')
            if sample.property('readOnlySample'):
                self.mode.setText('原生取样')
                self.description.setText('由当前版本的 Qt 控件即时渲染，只读展示。')
            else:
                self.mode.setText('原生控件')
                self.description.setText('可在此试用控件。使用示例数据，重新载入可复位。')
        sample.setAttribute(Qt.WA_DontShowOnScreen, False)
        sample.setWindowFlags(Qt.Widget)
        sample.ensurePolished()
        sample.adjustSize()
        self.stage.setWidget(sample)
        sample.show()
