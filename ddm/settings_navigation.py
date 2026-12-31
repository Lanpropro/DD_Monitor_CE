"""Follow-style settings categories with an explicit collapse/expand button."""
import weakref

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (QFrame, QHBoxLayout, QLabel, QListWidget,
                              QListWidgetItem, QPushButton, QStyle, QStyleOptionViewItem, QStyledItemDelegate, QVBoxLayout, QWidget)

from . import motion_profile, app_icon, motion, theme
from .corner_geometry import continuous_path
from .settings_pages import PAGE_INDEX, SETTINGS_PAGES
from .settings_search import SettingsSearch
from .sidebar_navigation import NavigationButton, PATHS
from .ui import ActionButton


GROUPS = ((0, PAGE_INDEX['playback'], '基础偏好'),
          (PAGE_INDEX['playback'], PAGE_INDEX['streamer_defaults'], '观看体验'),
          (PAGE_INDEX['streamer_defaults'], PAGE_INDEX['plugins'], '管理与操作'),
          (PAGE_INDEX['plugins'], PAGE_INDEX['guide'], '系统与扩展'))
ICONS = {
    'guide': '<path d="M12 6Q7 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14"/>',
    'playback': '<circle cx="12" cy="12" r="9"/><path d="M10 8l6 4-6 4Z"/>',
    'wall': '<rect x="3" y="3" width="18" height="18" rx="3"/><path d="M3 12h18M12 3v18"/>',
    'general': PATHS['settings'],
    'appearance': '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l2 2M17 17l2 2M5 19l2-2M17 7l2-2"/>',
    'danmaku': PATHS['danmaku'],
    'recording': '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="3"/>',
    'streamer_defaults': '<circle cx="12" cy="8" r="3"/><path d="M5 20v-2a7 7 0 0 1 14 0v2"/>',
    'notifications': '<path d="M6 9a6 6 0 0 1 12 0v6l2 3H4l2-3ZM10 21h4M12 2v1"/>',
    'shortcuts': '<rect x="2" y="5" width="20" height="14" rx="3"/><path d="M6 9h1M11 9h1M16 9h1M6 12h1M11 12h1M16 12h1M7 16h10"/>',
    'tray': '<path d="M3 13v7h18v-7M12 3v11M8 10l4 4 4-4"/>',
    'plugins': '<path d="M4 4h6V2a2 2 0 0 1 4 0v2h6v6h2a2 2 0 0 1 0 4h-2v6h-6v-2a2 2 0 0 0-4 0v2H4v-6H2a2 2 0 0 1 0-4h2Z"/>',
    'diagnostics': '<path d="M9 3h6v4h5v14H4V7h5ZM9 7h6M8 12h8M8 16h5"/>',
    'storage': '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 4 16 4 16 0V5M4 12c0 4 16 4 16 0"/>',
    'updates': '<path d="M5 8a8 8 0 0 1 14-2l2 2M21 3v5h-5M19 16a8 8 0 0 1-14 2l-2-2M3 21v-5h5"/>',
}


# Targets use the same page, section and accessible label as settings search.
LINKS = {
    'general': [('close', '托盘菜单', 'tray', '托盘菜单', '布局示意'),
                ('snapshot', '截图保存目录', 'storage', '直播快照', '截图保存目录')],
    'playback': [
        ('entry_quality', '单个主播起播画质', 'streamer_defaults', '已配置的主播', '默认播放画质'),
        ('playback', '交换时声音跟随', 'wall', '格子交换', '交换时声音跟随主播'),
        ('wheel', '滚轮组合键', 'shortcuts', '滚轮组合键', '滚轮增大音量'),
    ],
    'wall': [('fullscreen', '全屏控制栏', 'appearance', '控制栏', '全屏时自动收起控制栏')],
    'appearance': [('controls', '全屏关闭行为', 'wall', '全屏行为', '点击全屏右上角 × 时')],
    'shortcuts': [('wheel', '滚轮每格音量', 'playback', '滚轮音量控制', '直接滚动每格音量')],
    'recording': [('storage', '截图保存目录', 'storage', '直播快照', '截图保存目录')],
}


class SettingsLinkButton(ActionButton):
    """Keep the navigation mark separate from the searchable button text."""

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setWidth(max(hint.width(), self.fontMetrics().horizontalAdvance(self.text()) + 56))
        return hint

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(self.palette().buttonText().color(), 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        x, y = self.width() - 16, self.height() / 2
        arrow = QPainterPath()
        arrow.moveTo(x - 2, y - 4)
        arrow.lineTo(x + 2, y)
        arrow.lineTo(x - 2, y + 4)
        painter.drawPath(arrow)


def add_setting_link_row(grid, text, action):
    parent = grid.parentWidget()
    divider = QFrame(parent)
    divider.setObjectName('SettingsRelatedDivider')
    divider.setFixedHeight(1)
    grid.addWidget(divider, grid.rowCount(), 0, 1, -1)

    caption = QLabel(text, parent)
    caption.setWordWrap(True)
    button = SettingsLinkButton(action, parent)
    button.setObjectName('SettingsRelatedAction')
    button.setProperty('textActionKind', 'navigation')
    button.setMinimumWidth(theme.SETTINGS_STEPPER_WIDTH)
    button.setAccessibleName(f'{text}，{action}')
    caption.setBuddy(button)
    row = QHBoxLayout()
    row.setSpacing(12)
    row.addWidget(caption, 1)
    row.addWidget(button, 0, Qt.AlignRight)
    grid.addLayout(row, grid.rowCount(), 0, 1, -1)
    return button


def add_setting_links(key, page, requested):
    for source, text, target, section, label in LINKS.get(key, ()):
        card = page.sections.section(source)
        action = '管理菜单' if target == 'tray' else '前往' + SETTINGS_PAGES[PAGE_INDEX[target]][1]
        button = add_setting_link_row(card.grid, text, action)
        button.setProperty('settingsLink', (target, section, label))
        button.clicked.connect(lambda _checked=False, args=(target, section, label): requested.emit(*args))


def _icon(painter, key, rect, color):
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
           f'fill="none" stroke="{color.name()}" stroke-opacity="{color.alphaF()}" '
           'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
           + (ICONS.get(key) or PATHS[key]) + '</svg>')
    QSvgRenderer(QByteArray(svg.encode())).render(painter, rect)


class SettingsCategoryDelegate(QStyledItemDelegate):
    def __init__(self, navigation):
        super().__init__(navigation.nav)
        self.navigation = weakref.proxy(navigation)

    def sizeHint(self, option, index):
        heading = self.navigation.heading(index.row())
        return QSize(40, 44 + (28 if heading and not self.navigation.collapsed else
                              10 if heading and index.row() else 0))

    def paint(self, painter, option, index):
        heading = self.navigation.heading(index.row())
        header = 28 if heading and not self.navigation.collapsed else 10 if heading and index.row() else 0
        self.paint_entry(painter, option, index.data(Qt.UserRole), index.data(),
                         heading, header, index.data(Qt.UserRole+1))

    def paint_entry(self, painter, option, key, label, heading=None, header=0, badge=False):
        nav = self.navigation
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        # Own the complete row, including the group heading, so a selected first
        # row never paints the section title with the item's hover background.
        from .skin_parts import values_for
        surface = values_for('settings.navigation')
        from .settings_material_paint import draw_control_text, glass_control_tint
        glass = glass_control_tint(nav, hovered=True)
        transparent = glass or surface.get('image') or nav.window().property('settingsGlassWindow')
        background = surface.get('background', None if transparent else theme.SIDEBAR)
        if background is not None:
            painter.fillRect(option.rect, theme.qcolor(background))
        font = QFont(option.font)
        if heading and not nav.collapsed:
            font.setPixelSize(max(10, theme.FONT_CONTROL - 2))
            painter.setFont(font)
            painter.setPen(theme.qcolor(theme.TEXT3))
            painter.drawText(QRectF(option.rect).adjusted(12, 0, -8, -44), Qt.AlignVCenter, heading)
        elif header:
            painter.setPen(QPen(theme.qcolor(theme.BORDER_STRONG), 1))
            painter.drawLine(option.rect.left()+12, option.rect.top()+4,
                             option.rect.right()-12, option.rect.top()+4)
        rect = QRectF(option.rect).adjusted(3, header+3, -3, -3)
        selected = bool(option.state & QStyle.State_Selected)
        hovered = bool(option.state & QStyle.State_MouseOver)
        if selected or hovered:
            painter.setPen(QPen(theme.qcolor(theme.ACCENT), 1) if selected and not nav.collapsed else Qt.NoPen)
            fill = theme.TEXT1 if selected and nav.collapsed else theme.ACCENT_SOFT if selected else theme.CONTENT_HOVER
            painter.setBrush(glass if glass and not selected else theme.qcolor(fill))
            painter.drawPath(continuous_path(rect, theme.RADIUS_MD))
        normal = theme.TEXT1 if glass else theme.TEXT2
        color = theme.qcolor(theme.BG if selected and nav.collapsed else theme.ACCENT if selected else normal)
        icon_rect = QRectF(rect.left()+10, rect.center().y()-10, 20, 20)
        if nav.collapsed:
            icon_rect.moveCenter(rect.center())
        _icon(painter, key, icon_rect, color)
        if not nav.collapsed:
            font.setPixelSize(theme.FONT_CONTROL + 1)
            font.setWeight(QFont.DemiBold if selected else QFont.Normal)
            painter.setFont(font)
            painter.setPen(color)
            draw_control_text(painter, rect.adjusted(42, 0, -20, 0), Qt.AlignVCenter, label, glass)
        marks = getattr(nav, 'feature_marks', None)
        if marks is not None:
            from .feature_marks import PAGES
            from .feature_mark_ui import paint_dots
            dots = marks.dots(PAGES.get(key, ()))
            if dots:
                paint_dots(painter, dots, rect.right() - (21 if badge else 5),
                           rect.top() + 5 if nav.collapsed else rect.center().y())
        if badge:
            painter.setPen(Qt.NoPen)
            painter.setBrush(theme.qcolor(theme.ERROR))
            painter.drawEllipse(QRectF(rect.right()-11, rect.top()+5, 6, 6) if nav.collapsed else
                                QRectF(rect.right()-17, rect.center().y()-3, 6, 6))
        if option.state & QStyle.State_HasFocus:
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(theme.qcolor(theme.TEXT1), 1))
            painter.drawPath(continuous_path(rect.adjusted(2, 2, -2, -2), theme.RADIUS_MD-2))
        painter.restore()


class HelpButton(QPushButton):
    def __init__(self, nav):
        super().__init__(nav)
        self.setProperty('customControlSurface', True)
        self.setFixedHeight(44)
        self.setAttribute(Qt.WA_Hover)
        self.setCursor(Qt.PointingHandCursor)

    def mouseReleaseEvent(self, event):
        # clicked() fires on release, after QApplication.mouseButtons() has cleared.
        nav = self.parentWidget().nav
        previous = nav.currentRow()
        super().mouseReleaseEvent(event)
        if previous != nav.currentRow() and nav.currentRow() == PAGE_INDEX['guide']:
            self.window().stack.reveal_page(1)

    def paintEvent(self, event):
        view = self.parentWidget().nav
        option = QStyleOptionViewItem()
        option.initFrom(self)
        option.font = view.font()
        if view.currentRow() == PAGE_INDEX['guide']:
            option.state |= QStyle.State_Selected
        option.rect.setWidth(view.viewport().width())
        with QPainter(self) as painter:
            view.itemDelegate().paint_entry(painter, option, 'guide', self.accessibleName())


class SettingsNavigation(QWidget):
    EXPANDED_WIDTH = 224
    COMPACT_WIDTH = 58

    def __init__(self, pages, parent=None):
        super().__init__(parent)
        self.setObjectName('SettingsNavigation')
        self.setProperty('skinPart', 'settings.navigation')
        self.setAttribute(Qt.WA_StyledBackground)
        self.collapsed = False
        self.setFixedWidth(self.EXPANDED_WIDTH)
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 12, 8, 12)
        box.setSpacing(8)
        row = QHBoxLayout()
        self.title = QLabel('设置')
        self.title.setObjectName('SettingsNavigationTitle')
        self.rail_button = NavigationButton('收起设置分类', 'collapse', self)
        self.rail_button.setAutoDefault(False)
        self.rail_button.clicked.connect(self.toggle)
        row.addWidget(self.title, 1)
        row.addWidget(self.rail_button)
        box.addLayout(row)
        self.search = SettingsSearch(self)
        self.nav = QListWidget(self)
        self.nav.setObjectName('SettingsNav')
        self.nav.setProperty('customItemSurface', True)
        self.nav.setAccessibleName('设置分类')
        self.nav.setFocusPolicy(Qt.StrongFocus)
        self.nav.setMouseTracking(True)
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.setItemDelegate(SettingsCategoryDelegate(self))
        for key, label in pages:
            item = QListWidgetItem(label, self.nav)
            item.setData(Qt.UserRole, key)
            item.setToolTip(label)
            item.setHidden(key == 'guide')
        box.addWidget(self.nav, 1)
        self.footer = QWidget()
        brand = QHBoxLayout(self.footer)
        # Match the category icon center (23) and label start (45).
        brand.setContentsMargins(12, 0, 0, 0)
        brand.setSpacing(11)
        self.footer_icon = QLabel()
        self.footer_icon.setFixedSize(22, 22)
        self.footer_icon.setAlignment(Qt.AlignCenter)
        brand.addWidget(self.footer_icon)
        name = QLabel('DD监控室CE')
        name.setObjectName('SectionLabel')
        brand.addWidget(name)
        brand.addStretch()
        box.addWidget(self.footer)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(motion_profile.value('rail'))
        self.animation.setEasingCurve(motion_profile.curve('rail', motion.THEME_WAVE_EASING))
        self.animation.valueChanged.connect(self._set_width)

    def set_footer_icon(self, style):
        icon = app_icon.load_icon(style)
        self.footer_icon.setPixmap(icon.pixmap(self.footer_icon.size(), self.devicePixelRatioF()))

    def add_guide_entry(self, dialog):
        entry = HelpButton(self)
        entry.setAccessibleName('使用指南')
        entry.setToolTip('使用指南')
        entry.setAutoDefault(False)
        divider = QFrame(self)
        divider.setObjectName('SettingsRelatedDivider')
        divider.setFixedHeight(1)
        self.layout().insertWidget(self.layout().indexOf(self.footer), divider)
        self.layout().insertWidget(self.layout().indexOf(self.footer), entry)

        if hasattr(self, 'feature_marks'):
            self.feature_marks.changed.connect(entry.update)

        entry.clicked.connect(lambda: self.nav.setCurrentRow(PAGE_INDEX['guide']))
        self.nav.currentRowChanged.connect(entry.update)

    def heading(self, row):
        for start, end, name in GROUPS:
            if start <= row < end:
                return name if start == row else None

    def _set_width(self, width):
        self.setFixedWidth(round(width))

    def expand(self):
        self.set_collapsed(False)

    def toggle(self):
        self.set_collapsed(not self.collapsed)

    def set_collapsed(self, collapsed, *, animate=True):
        target = self.COMPACT_WIDTH if collapsed else self.EXPANDED_WIDTH
        if collapsed == self.collapsed and (self.animation.state() == QVariantAnimation.Running or self.width() == target):
            if animate:
                return
        self.animation.stop()
        self.collapsed = collapsed
        self.title.setVisible(not collapsed)
        self.footer.setVisible(not collapsed)
        action = '展开设置分类' if collapsed else '收起设置分类'
        self.rail_button.kind = 'expand' if collapsed else 'collapse'
        self.rail_button.setText(action)
        self.rail_button.setToolTip(action)
        self.rail_button.setAccessibleName(action)
        self.rail_button.update()
        self.nav.doItemsLayout()
        if animate and motion.enabled() and self.isVisible():
            self.animation.setStartValue(self.width())
            self.animation.setEndValue(target)
            self.animation.start()
        else:
            self.setFixedWidth(target)


    def hideEvent(self, event):
        self.animation.stop()
        self.setFixedWidth(self.COMPACT_WIDTH if self.collapsed else self.EXPANDED_WIDTH)
        super().hideEvent(event)
