"""Local settings guide, tutorial browser and onboarding entry points."""
from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QFont, QKeySequence, QPainter, QPen, QShortcut, QTextDocument
from PySide6.QtWidgets import (QAbstractButton, QHBoxLayout, QLabel, QLineEdit,
                               QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from . import theme
from .guide_content import articles, search_articles
from .guide_updates import available_release, current_release
from .settings_layout import SettingsColumns, SettingsSection
from .settings_navigation import _icon
from .settings_pages import PAGE_INDEX, SETTINGS_PAGES
from .settings_search import CATALOG
from .ui import ActionButton, SettingsProgressBar, page_header


_ICONS = {
    '快速入门': 'guide', '账号与关注': 'streamer_defaults', '画面墙与布局': 'wall',
    '播放与音频': 'playback', '弹幕与互动': 'danmaku', '画中画': 'pip',
    '主播监控': 'notifications', '录制与回放': 'recording', '外观与个性化': 'appearance',
    '快捷键与实用技巧': 'shortcuts', '数据与软件管理': 'storage', '常见问题': 'diagnostics',
}


def _label(text, role='SettingsHint'):
    label = QLabel()
    label.setTextFormat(Qt.PlainText)
    label.setText(text)
    label.setWordWrap(True)
    label.setObjectName(role)
    label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
    return label


def _action(text, callback, role='IconButton'):
    button = ActionButton(text)
    button.setObjectName(role)
    button.setProperty('guideNavigation', True)
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


class GuideEntry(QAbstractButton):
    def __init__(self, category, title, detail, activate):
        super().__init__()
        self.category, self.detail = category, detail
        self.setText(title)
        self.setAccessibleDescription(detail)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.clicked.connect(activate)

    def sizeHint(self):
        return QSize(216, max(56, 2 * self.fontMetrics().height() + 20))

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            color = theme.qcolor(theme.ACCENT)
            p.setPen(QPen(color, 1) if self.hasFocus() else Qt.NoPen)
            from .settings_material_paint import glass_control_tint
            hover = glass_control_tint(self, hovered=True) or theme.qcolor(theme.CONTENT_HOVER)
            p.setBrush(theme.qcolor(theme.ACCENT_SOFT) if self.isDown() else
                       hover if self.underMouse() else Qt.NoBrush)
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 9, 9)
            y = self.height() / 2
            p.setPen(Qt.NoPen)
            p.setBrush(theme.qcolor(theme.ACCENT_SOFT))
            p.drawRoundedRect(QRectF(8, y - 17, 34, 34), 10, 10)
            _icon(p, _ICONS[self.category], QRectF(15, y - 10, 20, 20), color)
            p.setPen(QPen(theme.qcolor(theme.TEXT3), 1.5, Qt.SolidLine, Qt.RoundCap))
            x = self.width() - 16
            p.drawLine(x, int(y)-4, x+4, int(y))
            p.drawLine(x, int(y)+4, x+4, int(y))
            for i, text in enumerate((self.text(), self.detail)):
                font = QFont(self.font())
                font.setPixelSize(theme.FONT_CONTROL - i)
                font.setWeight(QFont.Normal if i else QFont.DemiBold)
                p.setFont(font)
                p.setPen(theme.qcolor(theme.TEXT2 if i else theme.TEXT1))
                rect = self.rect().adjusted(52, 0, -26, 0)
                if i:
                    rect.setTop(int(y) + 1)
                else:
                    rect.setBottom(int(y) - 1)
                p.drawText(rect, Qt.AlignLeft | (Qt.AlignTop if i else Qt.AlignBottom),
                           p.fontMetrics().elidedText(text, Qt.ElideRight, rect.width()))


class Categories(SettingsSection):
    def __init__(self, open_category):
        super().__init__(f'分类教程   ·   {len(articles())} 篇')
        self.grid.setSpacing(4)
        self.buttons = []
        self.columns = 0
        for category in _ICONS:
            count = sum(a.category == category for a in articles().values())
            if count:
                self.buttons.append(GuideEntry(category, category, f'{count} 篇教程',
                                               lambda _, name=category: open_category(name)))
        if not self.buttons:
            self.grid.addWidget(_label('找不到本地教程，请检查安装文件。'), 0, 0, 1, 2)
        else:
            self._arrange(1)

    def _arrange(self, columns):
        if not self.buttons or self.columns == columns:
            return
        self.columns = columns
        while self.grid.count():
            self.grid.takeAt(0)
        for i in range(3):
            self.grid.setColumnStretch(i, int(i < columns))
        for i, button in enumerate(self.buttons):
            self.grid.addWidget(button, *divmod(i, columns))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._arrange(max(1, min(3, (self.width() - 36) // (88 + 9 * theme.FONT_CONTROL))))


class GuidePage(QWidget):
    def __init__(self, dialog, progress, marks):
        super().__init__(dialog)
        self.dialog = dialog
        self.setObjectName('SettingsPage')
        self.history = []
        self.bindings = {}
        self.view = ('home', '')
        self.detail = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)
        top = QHBoxLayout()
        self.back = _action('返回', self._back)
        top.addWidget(self.back)
        top.addLayout(page_header('使用指南', ''), 1)
        self.explore = _action('自由探索', self._explore)
        self.explore.setToolTip('在正在使用的界面上悬停查看说明，不改变播放或设置。按 Esc 退出。')
        top.addWidget(self.explore)
        self.home = _action('指南首页', self._home)
        top.addWidget(self.home)
        self.mark_options = None
        if marks is not None:
            from .feature_mark_options import build_options
            self.mark_options = build_options(self, marks)
            top.addWidget(_action('功能标记', lambda: self._open('marks')))
        outer.addLayout(top)
        self.search = QLineEdit()
        self.search.setObjectName('Search')
        self.search.setAccessibleName('搜索使用指南')
        self.search.setPlaceholderText('搜索教程、操作步骤或快捷键，支持拼音和首字母')
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search)
        self.search.returnPressed.connect(self._first_result)
        outer.addWidget(self.search)
        self.escape = QShortcut(QKeySequence(Qt.Key_Escape), self)
        self.escape.setContext(Qt.WidgetWithChildrenShortcut)
        self.escape.activated.connect(self._back)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QScrollArea.NoFrame)
        body = QWidget()
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(2, 2, 8, 4)
        self.body.setSpacing(16)
        self.sections = SettingsColumns(body)
        self.body.addWidget(self.sections)
        self.categories = Categories(lambda name: self._open('category', name))
        self.body.addWidget(self.categories)
        if self.mark_options is not None:
            self.body.addWidget(self.mark_options)
        self.body.addStretch()
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)

        if not dialog.property('exploring'):
            self._tour(dialog, progress)
        self.installed = current_release()
        recent = SettingsSection('最近更新')
        self.version = _label('', '')
        self.summary = _label('')
        recent.grid.addWidget(self.version, 0, 0, 1, 2)
        recent.grid.addWidget(self.summary, 1, 0, 1, 2)
        recent.grid.addWidget(_action('查看更新内容', lambda: self._open('release')), 2, 0)
        recent.grid.addWidget(_action('软件更新', self._updates), 2, 1)
        recent.grid.setColumnStretch(0, 1)
        self.sections.add_section('recent', recent)
        self.refresh_release()
        self._render()

    def showEvent(self, event):
        super().showEvent(event)
        if self.view[0] in ('article', 'search') and self.bindings != self.dialog.shortcuts():
            bar = self.scroll.verticalScrollBar()
            position = bar.value()
            self._render()
            QTimer.singleShot(0, self, lambda: bar.setValue(position))

    def refresh_release(self):
        self.available = available_release(self.dialog.guide_offer)
        tag, date, points, _ = self.installed
        self.version.setText('当前版本 ' + tag + (f'   ·   {date}' if date else ''))
        self.summary.setText(f'可更新至 {self.available[0]}，查看新版说明或前往软件更新。'
                             if self.available else (points[0] if points else '此版本暂无更新摘要。'))
        if self.view[0] == 'release':
            self._render()

    def _explore(self):
        self.dialog.setProperty('guideRequested', 'explore')
        self.dialog.reject()

    def _updates(self):
        self.dialog.navigationRequested.emit('updates', '版本与更新', '检查更新')

    def _open(self, kind, value=''):
        if self.view == (kind, value):
            return
        self.history.append((self.view, self.scroll.verticalScrollBar().value()))
        self.view = kind, value
        self._render()

    def _home(self):
        self.history.clear()
        self.view = 'home', ''
        self._render()

    def _back(self):
        if self.history:
            self.view, scroll = self.history.pop()
            self._render()
            bar = self.scroll.verticalScrollBar()
            QTimer.singleShot(0, self, lambda: bar.setValue(scroll))

    def reveal_guide_section(self, section):
        self._home()
        if section == '功能标记' and self.mark_options is not None:
            self._open('marks')

    def _search(self, query):
        if not query.strip():
            self._home()
        elif self.view[0] == 'search':
            self.view = 'search', query
            self._render()
        else:
            self._open('search', query)

    def _first_result(self):
        if self.view[0] == 'search' and self.results:
            self._open('article', self.results[0].id)

    def _render(self):
        kind, value = self.view
        if self.detail is not None:
            self.detail.hide()
            self.body.removeWidget(self.detail)
            self.detail.deleteLater()
            self.detail = None
        self.back.setVisible(bool(self.history))
        self.escape.setEnabled(bool(self.history))
        self.home.setVisible(kind != 'home')
        self.explore.setVisible(kind == 'home' and not self.dialog.property('exploring'))
        self.search.textChanged.disconnect(self._search)
        self.search.setText(value if kind == 'search' else '')
        self.search.textChanged.connect(self._search)
        self.sections.setVisible(kind == 'home')
        self.categories.setVisible(kind == 'home')
        if self.mark_options is not None:
            self.mark_options.setVisible(kind == 'marks')
        self.scroll.verticalScrollBar().setValue(0)
        if kind in ('home', 'marks'):
            return
        if kind in ('article', 'search'):
            self.bindings = self.dialog.shortcuts()
        if kind == 'article':
            self.detail = self._article(articles()[value])
        elif kind == 'release':
            self.detail = self._release_details()
        else:
            self.results = (search_articles(value, self.bindings) if kind == 'search'
                            else [a for a in articles().values() if a.category == value])
            title = '搜索结果' if kind == 'search' else value
            self.detail = SettingsSection(f'{title}   ·   {len(self.results)} 篇')
            self.detail.grid.setVerticalSpacing(4)
            if not self.results:
                self.detail.grid.addWidget(_label('没有找到相关教程。试试「画中画」「录制」或「快捷键」。'), 0, 0, 1, 2)
            for i, article in enumerate(self.results):
                button = GuideEntry(article.category, article.title, article.summary,
                                    lambda _, key=article.id: self._open('article', key))
                self.detail.grid.addWidget(button, i, 0, 1, 2)
        self.body.insertWidget(0, self.detail)

    def _article(self, article):
        section = SettingsSection(article.title)
        box = section.grid
        box.addWidget(_label(article.category + '   ·   ' + article.summary), 0, 0, 1, 2)
        body = _label('\n\n'.join(filter(None, article.body.splitlines())), '')
        body.setTextInteractionFlags(Qt.TextSelectableByMouse)
        box.addWidget(body, 1, 0, 1, 2)
        bindings = article.bindings(self.bindings)
        if bindings:
            box.addWidget(_label('当前快捷键', 'SettingsSectionTitle'), 2, 0, 1, 2)
            box.addWidget(_label('\n'.join(bindings), ''), 3, 0, 1, 2)
        if article.target:
            key, group, label = article.target
            if any(name == group and label in labels.split('|') for name, labels in CATALOG.get(key, ())):
                page = SETTINGS_PAGES[PAGE_INDEX[key]][1]
                box.addWidget(_label(f'{page}  ›  {group}  ›  {label}'), 4, 0, 1, 2)
                jump = _action('定位到设置', lambda: self.dialog.navigationRequested.emit(*article.target),
                               'PrimaryButton')
                box.addWidget(jump, 5, 0)
        if article.related:
            box.addWidget(_label('相关教程', 'SettingsSectionTitle'), 6, 0, 1, 2)
            for i, key in enumerate(article.related):
                if key in articles():
                    link = _action(articles()[key].title, lambda _, k=key: self._open('article', k),
                                   'SettingsRelatedAction')
                    box.addWidget(link, 7+i, 0, 1, 2, Qt.AlignLeft)
        if self.dialog.property('exploring'):
            row = box.rowCount()
            box.addWidget(_label('新手导览包含实际操作，练习时会改变当前画面。'), row, 0, 1, 2)
            self.launch_tour = ActionButton('退出探索并开始新手导览')
            self.launch_tour.setAutoDefault(False)
            box.addWidget(self.launch_tour, row + 1, 0, 1, 2, Qt.AlignLeft)
        return section

    def _release_details(self):
        section = SettingsSection('最近更新', heading_action=_action('软件更新', self._updates))
        grid = section.grid
        for label, info in (('可用更新', self.available), ('当前版本', self.installed)):
            if not info:
                continue
            tag, date, points, notes = info
            title = f'{label} {tag}' + (f'   ·   {date}' if date else '')
            grid.addWidget(_label(title, 'SettingsSectionTitle'), grid.rowCount(), 0, 1, 2)
            if not notes:
                text = '\n\n'.join(points) or '此版本暂无更新说明。'
                grid.addWidget(_label(text, ''), grid.rowCount(), 0, 1, 2)
                continue
            doc = QTextDocument()
            doc.setMarkdown(notes, QTextDocument.MarkdownDialectGitHub | QTextDocument.MarkdownNoHTML)
            block = doc.begin()
            while block.isValid():
                text = block.text().replace('\ufffc', '').strip()
                heading = block.blockFormat().headingLevel()
                if text and not (heading == 1 and tag in text):
                    role = 'SettingsSectionTitle' if heading else ''
                    line = _label(('•  ' if block.textList() else '') + text, role)
                    line.setTextInteractionFlags(Qt.TextSelectableByMouse)
                    grid.addWidget(line, grid.rowCount(), 0, 1, 2)
                block = block.next()
        return section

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
        tour.grid.addWidget(_label('导览会关闭设置窗口。练习中的操作会实际生效，临时主播会在退出后移除。'), 2, 0)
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
        self.sections.add_section('tour', tour)
