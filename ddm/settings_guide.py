"""Settings home for the local onboarding guide and release information."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from .settings_layout import SettingsColumns, SettingsSection
from .ui import ActionButton, SettingsProgressBar, page_header


class GuidePage(QWidget):
    def __init__(self, dialog, progress, marks):
        super().__init__(dialog)
        self.setObjectName('SettingsPage')
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(14)
        outer.addLayout(page_header('使用指南', ''))
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 6, 0)
        self.sections = SettingsColumns(body)
        layout.addWidget(self.sections)
        layout.addStretch()
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)

        self._tour(dialog, progress)
        updates = SettingsSection('最近更新')
        for row, (title, detail) in enumerate((
                ('画面墙与布局', '新增等比十六格。「内部无边界」去掉格子间距，「外部无边界」去掉四周留白，可单独开启。拖到空格中央可缩为单格，拖到外围则尽量保留原尺寸。'),
                ('设置分类', '起播画质、解码和音量移至「播放与声音」，布局、交换和全屏移至「画面墙」，主播监控选项移至「关注与监控」。'),
                ('弹幕与互动', '独立弹幕栏可以跟随主播或主画面。弹幕设置中可开启浮窗发送栏和 OBS 窗口采集兼容。'),
                ('B 站亲密度任务', '可设置优先上报名单。「全部」改为在播放中的主播之间逐一轮换。'),
                ('关注与提醒', '再次点击爱心可暂时隐藏关注栏。从开播提醒替换画面时，可预览目标位置。'))):
            label = QLabel(title)
            updates.grid.addWidget(label, 2 * row, 0, 1, 2)
            updates.grid.addWidget(self._hint(detail), 2 * row + 1, 0, 1, 2)
        self.sections.add_section('recent', updates)
        if marks is not None:
            from .feature_mark_options import add_options
            add_options(self, marks)

    @staticmethod
    def _hint(text):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setObjectName('SettingsHint')
        return label

    def _tour(self, dialog, progress):
        from design.guide.qt_guide import lessons
        chapters, steps = lessons()
        last = progress.get('step')
        tour = SettingsSection('新手导览')
        if last in steps:
            step = steps[last]
            chapter = step['chapter']
            text = f"第 {chapter} / {len(chapters)} 章　{chapters[chapter - 1]} · {step['title']}"
            percent = round(100 * chapter / len(chapters))
        elif progress.get('completed'):
            text, percent = f'已完成全部 {len(chapters)} 章', 100
        else:
            text, percent = f'共 {len(chapters)} 章　从添加主播到调整画面和查看弹幕', 0
        status = QLabel(text)
        status.setWordWrap(True)
        tour.grid.addWidget(status, 0, 0)
        bar = SettingsProgressBar()
        bar.setAccessibleName('新手导览进度')
        bar.setValue(percent)
        tour.grid.addWidget(bar, 1, 0)
        tour.grid.addWidget(self._hint('导览会关闭设置窗口。练习中的操作会实际生效，临时主播会在退出后移除。'), 2, 0)
        tour.grid.setColumnStretch(0, 1)
        tour.grid.setColumnStretch(1, 0)
        actions = QHBoxLayout()

        def launch(action):
            dialog.setProperty('guideRequested', action)
            dialog.reject()

        choices = [('overview', '从头观看'), ('login', '快速设置')]
        if last in steps:
            choices.insert(0, ('resume', '继续上次'))
        self.actions = {}
        for action, title in choices:
            button = ActionButton(title)
            if action == choices[0][0]:
                button.setObjectName('PrimaryButton')
            self.actions[action] = button
            button.clicked.connect(lambda _, key=action: launch(key))
            actions.addWidget(button)
        tour.grid.addLayout(actions, 3, 0)
        self.sections.add_section('tour', tour, wide=True)
