"""Browse application widgets without attaching real playback, accounts or plugins."""
from PySide6.QtCore import Qt, Signal, QSignalBlocker, QRectF, QVariantAnimation
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QScrollArea, QSplitter, QVBoxLayout, QWidget)
from ddm import motion, motion_profile, panel_motion, settings_genie, theme
from ddm.settings_material import DEFAULTS, set_segment_motion
from ddm.settings_navigation import SettingsCategoryDelegate
from ddm.ui import ActionButton, SegmentedControl, SettingsProgressBar, ToggleSwitch, selection
from dev.motion_lab.catalog import NAMES
from . import build
from .index import (AUDIT, BEWLY, BEWLY_GROUPS, BEWLY_KEYS, CANDIDATES, MOTION, RELATED, SCENES,
                    SEGMENT_REFERENCES, STYLES, STYLE_CLASSES, project_links, review_pairs)
from .review import TRIALS, trial


def caption(role):
    text = QLabel()
    text.setObjectName(role)
    return text


class PanelPreview(QWidget):
    """Draw the opening frame over the sample without opening a business popup."""
    def __init__(self, sample, scene, image):
        super().__init__(sample)
        self.scene = scene
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setGeometry(sample.rect())
        self.image = image
        self.animation = QVariantAnimation(self, duration=motion_profile.value(scene))
        self.animation.setStartValue(0.)
        self.animation.setEndValue(1.)
        self.animation.valueChanged.connect(lambda _: self.update())
        self.animation.finished.connect(self.hide)
        self.show()
        self.animation.start()

    def paintEvent(self, event):
        progress = self.animation.currentValue()
        bounds = QRectF(self.rect())
        with QPainter(self) as painter:
            painter.fillRect(bounds, theme.qcolor(theme.BG))
            if self.scene != 'genie':
                panel_motion.paint_panel(painter, self.image, self.scene, progress, bounds.bottomLeft(),
                                         bounds, motion_profile.value(self.scene, 'width') / 100,
                                         motion_profile.value(self.scene, 'height') / 100)
                return
            scale = self.image.devicePixelRatio()
            painter.setOpacity(min(1., progress * 7))
            for x, y, right, bottom, a, b in settings_genie.sheet_strips(
                    progress, bounds.bottomLeft(), bounds, self.image, scale):
                painter.drawPixmap(QRectF(x / scale, y / scale, (right-x) / scale, (bottom-y) / scale),
                                   self.image, QRectF(a, 0, b-a, self.image.height()))


class CatalogList(QListWidget):
    collapsed = False

    @property
    def nav(self):
        return self

    def heading(self, row):
        return self.item(row).data(Qt.UserRole + 2)


class CatalogDelegate(SettingsCategoryDelegate):
    icons = {
        '选择与输入': 'general', '按钮与导航': 'shortcuts', '信息展示': 'guide',
        '卡片与列表': 'wall', '工具栏与浮层': 'tray', '面板与对话框': 'danmaku',
        '设计试样': 'appearance', '候选试样': 'appearance', '插件实拍': 'plugins',
    }

    def paint(self, painter, option, index):
        heading = index.data(Qt.UserRole + 2)
        label = option.fontMetrics.elidedText(index.data(), Qt.ElideRight, max(1, option.rect.width()-80))
        self.paint_entry(painter, option, self.icons.get(index.data(Qt.UserRole + 3), 'guide'),
                         label, heading, 28 if heading else 0)


def preview_area():
    area = QScrollArea()
    area.setFrameShape(QFrame.NoFrame)
    area.setAlignment(Qt.AlignCenter)
    area.viewport().setObjectName('stage')
    return area


class Gallery(QWidget):
    motionRequested = Signal(str)

    def __init__(self):
        super().__init__()
        body = QHBoxLayout(self)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(14)
        left = QFrame()
        left.setObjectName('panel')
        left.setFixedWidth(266)
        nav = QVBoxLayout(left)
        nav.setContentsMargins(12, 14, 12, 12)
        nav.setSpacing(12)
        self.scope = SegmentedControl([('project', '本项目'), ('bewly', 'BewlyCat')], 'project')
        nav.addWidget(self.scope, 0, Qt.AlignHCenter)
        self.positions = {'project': 'collapse', 'bewly': BEWLY_KEYS[0]}
        self.pairs = review_pairs(hasattr(selection, 'ContentTabs'))
        self.choices = {}
        self.project_query = ''
        self.routes = [(ref, key) for styles in STYLES.values() for keys in styles.values()
                       for key in keys for ref in project_links(self.pairs, (key,))]
        self.route = QWidget()
        steps = QHBoxLayout(self.route)
        steps.setContentsMargins(0, 0, 0, 0)
        self.back_pair = ActionButton('上一组')
        self.next_pair = ActionButton('下一组')
        self.counter = caption('SettingsHint')
        self.counter.setAlignment(Qt.AlignCenter)
        self.counter.setToolTip('按本项目目录连续对照，跳过无对应的参考')
        self.back_pair.setToolTip('按项目目录切换对照 · Alt + ←')
        self.next_pair.setToolTip('按项目目录切换对照 · Alt + →')
        self.back_pair.clicked.connect(lambda: self.step_pair(-1))
        self.next_pair.clicked.connect(lambda: self.step_pair(1))
        for button in (self.back_pair, self.counter, self.next_pair):
            steps.addWidget(button)
        nav.addWidget(self.route)
        self.pair_filter = QComboBox()
        self.pair_filter.setAccessibleName('按本项目对应情况筛选')
        self.pair_filter.addItem(f'全部参考  ·  {len(self.pairs)}')
        self.pair_filter.addItem(f'有项目对照  ·  {len({ref for ref, _ in self.routes})}', 'paired')
        for kind in ('已有同类', '部分相近', '候选试样', '仅有源码对照', '暂无对应', '截图参考'):
            count = sum(pair.kind == kind for pair in self.pairs.values())
            self.pair_filter.addItem(f'{kind}  ·  {count}', kind)
        nav.addWidget(self.pair_filter)
        self.search = QLineEdit()
        self.search.setPlaceholderText('搜索样式、用途或源码')
        self.search.setClearButtonEnabled(True)
        nav.addWidget(self.search)
        self.listing = CatalogList()
        self.listing.setMouseTracking(True)
        self.listing.setProperty('customItemSurface', True)
        self.listing.setItemDelegate(CatalogDelegate(self.listing))
        self.listing.setObjectName('SettingsNav')
        self.listing.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.listing.setVerticalScrollMode(QListWidget.ScrollPerPixel)
        nav.addWidget(self.listing)
        body.addWidget(left)
        self.index = {}
        self.styles = {}
        for group, styles in STYLES.items():
            for style, keys in styles.items():
                label = style if len(keys) == 1 else f'{style}  ·  {len(keys)}'
                if keys[0] in AUDIT:
                    label = AUDIT[keys[0]]['编号'] + '  ' + label
                elif keys[0] in CANDIDATES:
                    label = AUDIT[CANDIDATES[keys[0]][0]]['编号'] + '  ' + label
                elif keys[0] == 'bw-tabs-image':
                    label = 'BC-001  ' + label
                row = QListWidgetItem(label, self.listing)
                row.setData(Qt.UserRole, keys[0])
                row.setData(Qt.UserRole + 3, group)
                row.setToolTip('\n'.join(self.usage_text(k) for k in keys))
                for key in keys:
                    self.index[key] = row
                    self.styles[key] = (style, keys)
        self.empty = QLabel('没有匹配项，请调整搜索词或筛选条件。')
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setObjectName('panel')
        self.empty.hide()
        body.addWidget(self.empty, 1)
        center = QFrame()
        center.setObjectName('panel')
        body.addWidget(center, 1)
        self.details = layout = QVBoxLayout(center)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        header = QHBoxLayout()
        layout.addLayout(header)
        self.title = caption('SettingsTitle')
        self.mode = caption('count')
        header.addWidget(self.title)
        header.addStretch()
        self.slide = ToggleSwitch('滑动分段指示器')
        self.panels = ToggleSwitch('功能栏视觉效果')
        self.slide_by_source = {'project': DEFAULTS['settings_segment_motion'], 'bewly': True, 'bw-s33': False}
        self.slide.setChecked(self.slide_by_source['project'])
        self.panels.setChecked(DEFAULTS['settings_panel_motion'])
        self.slide.toggled.connect(self.update_slide)
        self.panels.toggled.connect(self.preview_panel)
        self.overlay = None
        self.switch_labels = {}
        for switch in (self.slide, self.panels):
            title = QLabel(switch.accessibleName())
            self.switch_labels[switch] = title
            title.setBuddy(switch)
            header.addWidget(title)
            header.addWidget(switch)
            switch.setToolTip('仅在本次预览中生效，遵循系统动画设置')
        self.original = ActionButton('看原样')
        self.original.setCheckable(True)
        self.original.toggled.connect(self.toggle_trial)
        header.addWidget(self.original)
        header.addWidget(self.mode)
        self.location = caption('SettingsHint')
        self.location.setWordWrap(True)
        locations = QHBoxLayout()
        locations.addWidget(self.location, 1)
        self.linked = QComboBox()
        self.linked.setAccessibleName('选择对应的 BewlyCat 试样')
        self.linked.activated.connect(self.open_reference)
        locations.addWidget(self.linked)
        self.more = ActionButton(f'其他使用位置 · {len(SEGMENT_REFERENCES)}')
        self.more.setCheckable(True)
        locations.addWidget(self.more)
        layout.addLayout(locations)
        self.references = QListWidget()
        self.references.setAccessibleName('其他使用位置（仅供查阅）')
        self.references.setSelectionMode(QListWidget.NoSelection)
        self.references.setFixedHeight(136)
        for place, ref in SEGMENT_REFERENCES:
            module, attr = ref.split('.')
            self.references.addItem(f'{place}    ·    ddm/{module}.py  ›  {attr}')
        self.references.hide()
        self.more.toggled.connect(self.references.setVisible)
        self.usages = QListWidget()
        self.usages.setObjectName('SettingsNav')
        self.usages.setAccessibleName('使用位置')
        self.usages.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.usages.currentItemChanged.connect(self.select)
        layout.addWidget(self.usages)
        layout.addWidget(self.references)
        self.review = QWidget()
        tools = QHBoxLayout(self.review)
        tools.setContentsMargins(0, 0, 0, 0)
        self.previous = ActionButton('上一项')
        self.next = ActionButton('下一项')
        self.progress = caption('SettingsHint')
        self.previous.clicked.connect(lambda: self.step(-1))
        self.next.clicked.connect(lambda: self.step(1))
        for control in (self.previous, self.progress, self.next):
            tools.addWidget(control)
        tools.addSpacing(8)
        self.compare = QComboBox()
        self.compare.setAccessibleName('本项目对照控件')
        self.compare.addItem('仅看试样 · 可选本项目控件对照')
        for styles in STYLES.values():
            for style, keys in styles.items():
                for key in keys:
                    if key not in BEWLY_KEYS and SCENES[key][4] not in ('prototype', 'match'):
                        name = SCENES[key][1]
                        label = style if style == name else f'{style} · {name}'
                        if key in CANDIDATES:
                            label = '候选试样 · ' + self.index[key].text()
                        self.compare.addItem(label, key)
        self.compare.currentIndexChanged.connect(self.choose_comparison)
        tools.addWidget(self.compare, 1)
        self.restore = ActionButton('恢复推荐')
        self.restore.clicked.connect(self.restore_pair)
        tools.addWidget(self.restore)
        layout.addWidget(self.review)
        self.legend = caption('SettingsHint')
        self.legend.setWordWrap(True)
        self.legend.hide()
        layout.addWidget(self.legend)
        self.stage = preview_area()
        self.comparison = preview_area()
        self.comparison.hide()
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.addWidget(self.stage)
        self.split.addWidget(self.comparison)
        layout.addWidget(self.split, 1)
        self.source = caption('SettingsValue')
        self.source.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.description = caption('SettingsHint')
        self.description.setWordWrap(True)
        footer = QHBoxLayout()
        self.footer = footer
        self.replay = None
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
        self.key = 'collapse'
        self.listing.setCurrentItem(self.index[self.key])
        self.listing.currentItemChanged.connect(self.select)
        self.search.textChanged.connect(self.filter)
        self.pair_filter.currentIndexChanged.connect(lambda: self.filter(self.search.text()))
        self.scope.valueChanged.connect(self.change_scope)
        self.filter('')

    def change_scope(self, scope):
        self.switch(scope, self.positions[scope])
        if scope == 'project' and self.project_query:
            self.search.setText(self.project_query)
        self.project_query = ''

    def switch(self, scope, key):
        with QSignalBlocker(self.scope), QSignalBlocker(self.search), QSignalBlocker(self.pair_filter):
            self.scope.setValue(scope)
            self.search.clear()
            self.pair_filter.setCurrentIndex(0)
        # Leave the full-size search suggestions visible at the lab's default size.
        compact = scope == 'bewly'
        margins = (14, 12, 14, 10) if compact else (22, 20, 22, 18)
        self.details.setContentsMargins(*margins)
        self.details.setSpacing(6 if compact else 12)
        self.filter('', key)

    def open_reference(self, index):
        self.project_query = self.search.text()
        key = self.linked.itemData(index)
        self.choices[key] = self.key
        self.switch('bewly', key)

    def update_route(self):
        if self.scope.value() != 'bewly':
            self.route.hide()
            return
        self.queue = [(ref, project) for ref, project in self.routes if ref in self.matches]
        self.route.setVisible(bool(self.queue))
        current = (self.key, self.compare.currentData())
        if current in self.queue:
            self.cursor_index = self.queue.index(current)
        else:
            self.cursor_index = next((i for i, (ref, _) in enumerate(self.queue) if ref == self.key), -1)
        self.counter.setText(f'{self.cursor_index+1} / {len(self.queue)}' if self.cursor_index >= 0 else '未配对')
        self.back_pair.setEnabled(self.cursor_index > 0)
        self.next_pair.setEnabled(self.cursor_index+1 < len(self.queue))

    def step_pair(self, delta):
        index = self.cursor_index + delta
        if 0 <= index < len(self.queue):
            ref, project = self.queue[index]
            self.project_query = ''
            self.positions['project'] = project
            self.choices[ref] = project
            if ref == self.key:
                self.update_comparison()
            else:
                self.show_scene(ref)

    def keyPressEvent(self, event):
        if self.route.isVisible() and event.modifiers() == Qt.AltModifier:
            if event.key() in (Qt.Key_Left, Qt.Key_Right):
                self.step_pair(-1 if event.key() == Qt.Key_Left else 1)
                return
        super().keyPressEvent(event)

    def toggle_trial(self, original):
        self.original.setText('看改版' if original else '看原样')
        if self.key in self.pairs:
            self.update_comparison()
        else:
            self.refresh()

    def project_sample(self, key):
        if key in TRIALS and not self.original.isChecked():
            return trial(key)
        return build(key)

    def step(self, offset):
        self.show_scene(self.matches[self.matches.index(self.key) + offset])

    def update_review(self):
        active = self.scope.value() == 'bewly'
        self.update_route()
        self.review.setVisible(active)
        self.pair_filter.setVisible(active)
        if active:
            count = len(self.matches)
            pos = self.matches.index(self.key) + 1 if self.key in self.matches else 0
            self.progress.setText(f'{pos} / {count}')
            self.previous.setEnabled(pos > 1)
            self.next.setEnabled(0 < pos < count)

    @staticmethod
    def usage_text(key):
        group, name, location, _, _ = SCENES[key]
        if key in CANDIDATES:
            return f'{name}    ·    拟用位置 › {location}'
        if SCENES[key][4] in ('prototype', 'reference'):
            return f'{name}    ·    试样参考 › {location}'
        return f'{name}    ·    {group} › {location}'

    def filter(self, text, target=None):
        query = text.strip().casefold()
        kind = self.pair_filter.currentData()
        references = self.references.findItems(query, Qt.MatchContains) if query else []
        matches = []
        for group, styles in STYLES.items():
            before = len(matches)
            visible = (group in BEWLY_GROUPS) == (self.scope.value() == 'bewly')
            for style, keys in styles.items():
                row = self.index[keys[0]]
                common = (group, style, STYLE_CLASSES.get(style, ''))
                if keys[0] in CANDIDATES:
                    ref, _, hint = CANDIDATES[keys[0]]
                    common += (AUDIT[ref]['编号'], 'BewlyCat', hint)
                pair = self.pairs.get(keys[0])
                if pair:
                    common += (pair.kind, pair.note)
                    if pair.scene:
                        project_style = self.styles[pair.scene][0]
                        common += (project_style, STYLE_CLASSES.get(project_style, ''), *SCENES[pair.scene][:4])
                    if keys[0] == 'bw-s15':
                        common += ('字体选择器', '弹幕字体', 'FontSelectControl')
                show = visible and (not kind or not pair or pair.kind == kind or (kind == 'paired' and pair.scene))
                hits = [k for k in keys if show and query in ' '.join((
                    *common, k, *SCENES[k], *(AUDIT[k][f] for f in ('编号', '样式', '层级', '参考源码位置') if k in AUDIT))).casefold()]
                if visible and references and keys[0] == 'collapse' and not hits:
                    hits = list(keys)
                row.setHidden(not hits)
                row.setData(Qt.UserRole + 2, group if hits and len(matches) == before else '')
                if hits:
                    row.setData(Qt.UserRole, self.key if self.key in hits else hits[0])
                    matches.extend(hits)
        self.listing.doItemsLayout()
        self.matches = matches
        self.empty.setVisible(not matches)
        self.details.parentWidget().setVisible(bool(matches))
        if target or (matches and self.key not in matches):
            self.show_scene(target or matches[0])
        self.update_review()
        if not self.more.isHidden():
            self.more.setChecked(bool(references))
            if references:
                self.references.scrollToItem(references[0], QListWidget.PositionAtTop)

    def select(self, row, previous=None):
        if row and row.data(Qt.UserRole):
            self.show_scene(row.data(Qt.UserRole))

    def show_scene(self, key):
        scope = 'bewly' if key in BEWLY_KEYS else 'project'
        if self.scope.value() != scope:
            self.switch(scope, key)
            return
        self.positions[scope] = key
        row = self.index[key]
        with QSignalBlocker(self.listing):
            self.listing.setCurrentItem(row)
            self.listing.scrollToItem(row)
        if self.key != key or self.stage.widget() is None:
            self.key = key
            self.refresh()

    def show_usages(self):
        style, keys = self.styles[self.key]
        self.title.setText(style)
        self.linked.clear()
        for ref in project_links(self.pairs, keys):
            self.linked.addItem(self.index[ref].text(), ref)
        self.linked.setPlaceholderText(f'对照 BewlyCat  ·  {self.linked.count()}')
        self.linked.setCurrentIndex(-1)
        self.linked.setVisible(bool(self.linked.count()))
        self.more.setVisible(keys[0] == 'collapse')
        if keys[0] != 'collapse':
            self.more.setChecked(False)
        self.location.setText(self.usage_text(self.key) if len(keys) == 1 else
                              f'使用位置  ·  {len(keys)} 处可切换预览')
        self.usages.setVisible(len(keys) > 1)
        with QSignalBlocker(self.usages):
            if self.usages.property('styleKey') != keys[0]:
                self.usages.setProperty('styleKey', keys[0])
                self.usages.clear()
                if len(keys) > 1:
                    for key in keys:
                        item = QListWidgetItem(self.usage_text(key), self.usages)
                        item.setData(Qt.UserRole, key)
                        item.setToolTip(item.text())
                    self.usages.setFixedHeight(self.usages.sizeHintForRow(0) * len(keys)
                                               + 2 * self.usages.frameWidth())
            self.usages.setCurrentRow(keys.index(self.key))

    def slide_source(self):
        if self.key == 'bw-s33':
            return self.key
        return 'bewly' if self.key in BEWLY_KEYS else 'project'

    def update_slide(self, enabled):
        self.slide_by_source[self.slide_source()] = enabled
        set_segment_motion(self.stage, enabled)
        sample = self.stage.widget()
        if sample is not None and self.key == 'bw-s33':
            sample.set_slide(enabled)
        if sample is not None and self.key == 'bw-s13' and not enabled:
            sample.slide.stop()
            sample.interpolate(1.)
        if self.key == 'palette' and hasattr(sample, '_gallery_owner'):
            # The detached palette still delegates pointer selection to its editor.
            set_segment_motion(sample._gallery_owner, enabled)

    def preview_panel(self, enabled):
        if self.overlay is not None:
            self.overlay.hide()
            self.overlay.deleteLater()
            self.overlay = None
        sample = self.stage.widget()
        if enabled and sample is not None and not self.panels.isHidden() and motion.enabled():
            # Grab before attaching the overlay. Hidden parents can paint children during grab().
            self.overlay = PanelPreview(sample, MOTION[self.key], sample.grab())

    def clear(self):
        self.preview_panel(False)
        if self.replay is not None:
            self.replay.setParent(self.stage.widget())
            self.replay = None
        self.dispose(self.stage)
        self.dispose(self.comparison)

    @staticmethod
    def dispose(area):
        sample = area.takeWidget()
        if sample is not None:
            sample.hide()
            owner = getattr(sample, '_gallery_owner', None)
            if owner is not None:
                owner.deleteLater()
            sample.deleteLater()

    def refresh(self):
        self.clear()
        _, _, _, filename, owner = SCENES[self.key]
        # These four samples sit on the original settings group's tinted surface.
        settings_group = self.key in ('bw-s24', 'bw-s26', 'bw-s38', 'bw-s41')
        background = '#fafafb' if theme.is_light() else '#2c2d31'
        self.stage.viewport().setStyleSheet(f'#stage {{background:{background}}}' if settings_group else '')
        self.show_usages()
        self.jump.setVisible(self.key in MOTION)
        self.effects.clear()
        self.effects.setVisible(self.key in RELATED)
        if self.key in MOTION:
            for effect in (MOTION[self.key], *RELATED.get(self.key, ())):
                self.effects.addItem(NAMES[effect], effect)
            self.jump.setText('调节动效' if self.key in RELATED else '调节动效  ·  ' + NAMES[MOTION[self.key]])
        sample = self.project_sample(self.key)
        source = sample.property('sourceClass') or type(sample).__name__
        if owner == 'reference':
            if self.key in AUDIT:
                entry = AUDIT[self.key]
                self.mode.setText('交互试样')
                self.description.setText({
                    'S17': '输入“主题”或“搜索”定位设置，方向键选择，回车确认。',
                    'S18': '点击搜索框展开热搜和历史。输入试用本地建议，↑ ↓ 选择，回车确认，Esc 收起。',
                    'S19': '输入“云”或用户编号选择示例用户，支持方向键与回车。',
                    'S27': '拖动曲线控制点。仅修改当前示例。',
                    'S38': '拖动行调整顺序。单击切换显示，行内开关单独生效。',
                    'S47': '点一行模拟已读，点下方“演示未读变化”查看第一行数字的收起、恢复和 99+ 状态。',
                    'S48': '悬停暂停倒计时，移出继续。左右拖动可划走提示，松手未过六成会回弹。',
                    'S49': '用上下键选择，回车确认，Esc 收起。点原位置可重新打开。',
                    'S51': '二维码指向无效的示例地址，仅演示刷新和关闭，不能登录或授权。',
                    'S53': '在预览内展开本地图片。连续按两次 Esc 关闭抽屉。',
                    'S58': '输入标题和备注后回车新增。双击字段可编辑，空白或重复标题不可保存。',
                    'S64': '悬停预览稍后再看，右下角打开分组菜单。可滚动、用方向键选择，操作留在试样内。',
                    'S66': '悬停作者名或用 Tab 切换焦点。下方可演示新动态入场，预览不会打开外部页面。',
                    'S70': '单选后可点投票。仅预览未登录提示，不发送投票。',
                    'S71': '点击回复连线上的圆点，收起或展开子回复。',
                    'S73': '点击图片查看大图，Esc 返回网格。',
                    'S74': '拖动画面或使用左右键横向滚动，点击图片查看大图。',
                    'S75': '滚轮缩放，双击放大或复位，放大后可拖动。左右键切图，Esc 退出。',
                    'S77': '点击蓝框或快捷入口查看调整项，右侧勾选按钮可退出或重新进入编辑。仅预览。',
                    'S78': '独立开关只影响本次预览，重新载入恢复默认选择。',
                    'S79': '点击整行切换收藏夹，可多选。只保留当前试样状态。',
                    'S87': '点击查看大图，滚轮缩放，左右键切图。Esc 返回相册。',
                    'S88': '悬停显示缩略图，点击切换。可用左右键循环浏览。',
                    'S80': '在试样内预览画中画按钮，两个操作都收起示例，不会打开网页。',
                    'S81': '按住并水平拖动查看定位进度，松开收起。使用静音示例画面。',
                    'S82': '上下键或 W / S 切换，画面就绪后也可滚轮切换。仅模拟本地视频就绪。',
                    'S83': '悬停或用 Tab 聚焦调节按钮，试用镜像、均衡和滑杆。Esc 收起。',
                    'S84': '悬停查看最近 60 秒示例增益。仅在试样内切换和调节，不处理实际声音。',
                    'S85': '切换宽屏侧栏标签，退出后点下方“重新演示”再次打开。',
                    'S89': '悬停查看稍后再看，横向拖动预览定位进度。仅使用本地示例画面。',
                }.get(entry['编号'], '本地 Qt 交互预览，使用示例数据。重新载入可复位。'))
                self.source.setText(entry['参考源码位置'].split()[0])
                if self.key == 'bw-s77':
                    hint = self.description.text()
                    sample.targetSelected.connect(lambda name: self.description.setText(
                        f'已选择「{name}」。仅预览，不打开软件设置。' if name else hint))
                self.source.setWordWrap(True)
            else:
                self.mode.setText('截图参考')
                self.source.setText(filename)
                self.description.setText('原图保留深色。源码版本未确认，单独列出，不计入 89 种。')
        elif owner == 'candidate':
            self.mode.setText('候选试样')
            self.description.setText(CANDIDATES[self.key][2])
            self.source.setText(f'dev/control_library/{filename}    ·    {source}')
        elif owner == 'prototype':
            self.mode.setText('设计试样')
            self.description.setText(BEWLY[self.key][3] if self.key in BEWLY else {
                'lucide-bar': '切换原版与 Lucide 对照。点击暂停、音量、弹幕或全屏预览状态，开启回放后可试用剪刀。',
                'capture-entry': '开关只影响当前试样。剪刀用于保存片段，不会录制或写入文件。',
                'plain-text-buttons': '悬停时文字变蓝，按下时轻微收缩。仅供试用。',
                'text-buttons': '悬停或点击试用按钮，仅展示反馈，不会刷新页面。',
            }[self.key])
            self.source.setText(f'dev/control_library/{filename}    ·    {source}')
        elif owner == 'match':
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
        if self.key in TRIALS and not self.original.isChecked():
            self.mode.setText('改版试样')
            self.source.setText(f'dev/control_library/review.py    ·    {source}')
            self.description.setText(TRIALS[self.key])
        if self.key in AUDIT:
            entry = AUDIT[self.key]
            self.source.setToolTip(entry['参考源码位置'].replace(' ', '\n'))
        else:
            self.source.setToolTip('')
        self.mount(self.stage, sample)
        if self.key == 'bw-s75' and not (self.search.hasFocus() or self.listing.hasFocus()):
            # The already-open viewer loses its initial focus when mounted in the scroll area.
            sample.viewer.setFocus()
        if self.key in ('bw-s35', 'bw-s48', 'bw-s50', 'bw-s51', 'bw-s53', 'bw-s79', 'bw-s80', 'bw-s85'):
            # A replay button belongs to the gallery, outside the dismissed surface.
            self.replay = sample.trigger
            self.replay.setText('重新演示')
            self.footer.insertWidget(1, self.replay)
            self.replay.hide()
        elif self.key in ('bw-s47', 'bw-s66'):
            self.replay = sample.trigger
            self.footer.insertWidget(1, self.replay)
            self.replay.show()
        self.update_review()
        self.update_comparison()
        can_slide = owner != 'prototype' and (
            self.key in ('palette', 'theme-editor', 'bw-s13', 'bw-s33') or
            sample.findChild(selection.SegmentMotion) is not None)
        effect = MOTION.get(self.key)
        can_open = effect == 'genie' or effect in motion_profile.PANELS
        for switch, applicable in ((self.slide, can_slide), (self.panels, can_open)):
            switch.setVisible(applicable)
            self.switch_labels[switch].setVisible(applicable)
        if self.key == 'settings-material':
            for key, switch in (('settings_segment_motion', self.slide), ('settings_panel_motion', self.panels)):
                control = sample.controls[key]
                control.setChecked(switch.isChecked())
                control.toggled.connect(switch.setChecked)
        if can_slide:
            with QSignalBlocker(self.slide):
                self.slide.setChecked(self.slide_by_source[self.slide_source()])
            self.update_slide(self.slide.isChecked())
        if can_open:
            self.preview_panel(self.panels.isChecked())

    def choose_comparison(self):
        self.choices[self.key] = self.compare.currentData()
        self.update_comparison()

    def restore_pair(self):
        self.choices.pop(self.key, None)
        self.update_comparison()

    def update_comparison(self):
        self.dispose(self.comparison)
        pair = self.pairs.get(self.key)
        key = self.choices.get(self.key, pair.scene) if pair else None
        self.original.setVisible((key if pair else self.key) in TRIALS)
        self.comparison.setVisible(bool(key))
        self.legend.setVisible(bool(key))
        if not pair:
            return
        with QSignalBlocker(self.compare):
            self.compare.setCurrentIndex(self.compare.findData(key) if key else 0)
        self.update_route()
        manual = key != pair.scene
        self.restore.setVisible(bool(manual and pair.scene))
        _, name, location, _, owner = SCENES[self.key]
        if owner == 'prototype':
            name = f"{AUDIT[self.key]['编号']}  ·  {name}"
        note = f'推荐对照「{SCENES[pair.scene][1]}」' if manual and pair.scene else pair.note
        if self.key == 'bw-s15' and key == 'danmaku-font':
            note = '同类下拉。字体搜索为本项目功能，参考中没有专用字体选择器。'
        self.location.setText(f'{name}  ·  {location}    /    {pair.kind}    {note}')
        if key:
            sample = self.project_sample(key)
            self.mount(self.comparison, sample)
            folder = 'dev/control_library' if key in CANDIDATES else 'ddm'
            info = TRIALS[key] if key in TRIALS and not self.original.isChecked() else f'{folder}/{SCENES[key][3]}'
            self.comparison.setToolTip(f'{self.usage_text(key)}\n{info}')
            self.arrange_comparison()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange_comparison()

    def arrange_comparison(self):
        left, right = self.stage.widget(), self.comparison.widget()
        if left is None or right is None:
            return
        # Stack wide bars when they would otherwise scroll in both panes.
        areas = (self.stage, self.comparison)
        widths = [area.widget().width() + (area.verticalScrollBar().sizeHint().width()
                  if area.widget().height() > self.split.height() else 0) for area in areas]
        if self.comparison.widgetResizable():
            widths[1] = right.minimumWidth()
        heights = [left.height(), right.height()]
        handle = self.split.handleWidth()
        stack = (sum(widths) + handle > self.split.width() and
                 (sum(heights) + handle <= self.split.height() or min(heights) <= 100))
        self.split.setOrientation(Qt.Vertical if stack else Qt.Horizontal)
        sizes = heights if stack else widths
        room = (self.split.height() if stack else self.split.width()) - handle
        if sum(sizes) <= room:
            # Keep the divider centered unless a larger sample needs the space.
            first = max(sizes[0], min(room // 2, room - sizes[1]))
        else:
            # Keep the smaller sample whole so only the larger one has to scroll.
            small = min(room // 2, max(96, min(sizes)))
            first = small if sizes[0] < sizes[1] else room - small
        self.split.setSizes([first, room - first])
        key = self.compare.currentData()
        if isinstance(right, SettingsProgressBar):
            kind = '仅展示进度'
        elif right.property('displayOnly'):
            kind = '仅展示'
        else:
            kind = '只读取样' if right.property('readOnlySample') else '可交互'
        mode = '本项目' if self.key in project_links(self.pairs, (key,)) else '手动对照'
        if key in TRIALS:
            mode += ' · 原样' if self.original.isChecked() else ' · 改版试样'
        if key in CANDIDATES:
            mode += ' · 候选试样'
        a, b = ('上方', '下方') if stack else ('左侧', '右侧')
        self.legend.setText(f'{a} · BewlyCat    /    {b} · {mode}（{kind}）    {self.usage_text(key)}')

    @staticmethod
    def mount(area, sample):
        sample.setAttribute(Qt.WA_DontShowOnScreen, False)
        sample.setWindowFlags(Qt.Widget)
        sample.ensurePolished()
        if sample.property('readOnlySample'):
            sample.setFixedSize(sample.pixmap().deviceIndependentSize().toSize())
        elif sample.property('gallerySize') is not None:
            sample.resize(sample.property('gallerySize'))
        else:
            sample.adjustSize()
        area.setWidgetResizable(bool(sample.property('fitGalleryHeight')))
        area.setWidget(sample)
        sample.show()
