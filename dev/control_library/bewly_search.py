"""Settings search, top-bar search and user picker. All data stays in this preview."""
import re

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, QTimer, QSignalBlocker
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen,
                           QKeySequence, QRadialGradient, QShortcut)
from PySide6.QtWidgets import QApplication, QFrame, QScrollArea, QWidget, QLabel
from ddm import theme
from .bewly_icons import draw_icon, draw_loading
from .bewly_media import frosted, landscape
from .bewly_parts import PreviewScrollBar
from .bewly_surfaces import TextField
from .bewly_inputs import fill
from .bewly_motion import (Action, BLUE, Reveal, foreground, secondary, tertiary, tween, move,
                           ui_font, timing, blend, popover_shadow)


def top_bar_background(painter, width):
    light = theme.is_light()
    fog = QLinearGradient(0, 0, 0, 64)
    color = QColor('#ffffff' if light else '#1c1e21')
    for stop, alpha in ((0., 204), (.5, 153), (1., 0)):
        color.setAlpha(alpha)
        fog.setColorAt(stop, color)
    painter.fillRect(0, 0, width, 64, fog)
    if not light:
        shade = QLinearGradient(0, 48, 0, 80)
        for i in range(9):
            t = i/8
            shade.setColorAt(t, QColor(0, 0, 0, round(51*(1-t*t*(3-2*t)))))
        painter.fillRect(0, 0, width, 80, shade)


HOT = ('剧版哈利波特首播好看吗', '绿龙官宣下放zont1x', 'TLC闪存累计下跌60%', '守护解放西现抓马三角恋',
       '局部暴雪来了', '新生代歌手Live现场锐评', '谷歌Antigravity正式支持中文', '还原复联5终极预想',
       '英超十大最爽时刻', 'KPOP新歌首播')
SETTINGS = (('主题', '外观'), ('主题色', '外观'), ('在顶栏显示主题色渐变（仅在暗色模式下有效）', 'Bewly 组件 / 顶栏'),
            ('在暗色模式下使用渐变主题颜色作为背景', '外观'), ('使用 Bilibili Evolved 主题色', '外观'),
            ('悬浮侧栏', '通用'), ('适应其他页面样式', '通用'), ('Logo 颜色', 'Bewly 页面 / 搜索页'),
            ('听视频光晕颜色', 'Bilibili / 听视频'), ('仅视频播放页深色模式', '外观'),
            ('首页搜索栏', '首页 / 布局'), ('显示搜索历史', '搜索 / 搜索栏'), ('显示热搜', '搜索 / 搜索栏'),
            ('侧栏位置', '布局 / 侧栏'))
SETTINGS_KEYWORDS = {'悬浮侧栏': '主题 跟随', '适应其他页面样式': '主题 配色', 'Logo 颜色': '主题色',
                     '听视频光晕颜色': '主题色', '仅视频播放页深色模式': '主题'}
USERS = (('云间漫游', '10321'), ('林间小川', '10322'), ('晴空摄影', '10323'), ('云朵插画', '10324'))


class Result(Action):
    """Rows keep the input focused while the mouse or keyboard selects them."""
    def __init__(self, title, kind, info=''):
        duration = {'chip': 300, 'link': 300, 'suggestion': 300, 'delete': 300, 'clear': 0, 'submit': 0,
                    'setting': 200, 'hot': 200}
        super().__init__(title, kind=kind, ms=duration.get(kind, 150))
        self.setAccessibleName(title)
        self.info = info
        self.setFocusPolicy(Qt.NoFocus)
        self.setCheckable(kind not in ('clear', 'submit', 'delete', 'hot', 'link'))
        if kind == 'user':
            self.avatar = landscape(90, 90)
            self.signature = ''
        if kind == 'suggestion':
            font = ui_font()
            font.setLetterSpacing(QFont.AbsoluteSpacing, .05*font.pixelSize())
            self.setFont(font)
            self.setStyleSheet('font-size:15px;')
        if kind in ('chip', 'suggestion', 'link', 'delete'):
            self.hover.setEasingCurve(timing('ease'))
            self.choice.setEasingCurve(timing('ease'))

    def caption(self, painter, rect, text, centered=False):
        # The glass uses grayscale antialiasing. Keep the glyphs at fractional positions.
        if not hasattr(self, 'outline'):
            font = painter.font()
            metrics = QFontMetricsF(font)
            x = rect.center().x()-metrics.horizontalAdvance(text)/2 if centered else rect.x()
            baseline = rect.center().y()+(metrics.ascent()-metrics.descent())/2
            self.outline = QPainterPath()
            self.outline.setFillRule(Qt.WindingFill)
            self.outline.addText(QPointF(x, baseline), font, text)
        ink = painter.pen().color()
        if not theme.is_light():
            painter.strokePath(self.outline, QPen(ink, .25))
        painter.fillPath(self.outline, ink)

    def paintEvent(self, event):
        if self.kind == 'submit':
            # The search bar draws the magnifier and its animated glow together.
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            rect = QRectF(self.rect())
            hot, active = self.hover.currentValue(), self.choice.currentValue()
            p.setPen(Qt.NoPen)
            p.setFont(ui_font())
            if self.kind in ('clear', 'delete'):
                if self.kind == 'delete':
                    p.setOpacity(self.parentWidget().hover.currentValue())
                    p.setBrush(blend(fill(2), BLUE, hot))
                    p.drawEllipse(rect)
                    pen = blend(secondary(), '#ffffff', hot)
                elif self.info == 'settings':
                    pen = QColor('#3264a4' if theme.is_light() else '#ffffff')
                else:
                    p.setBrush(blend(fill(), fill(2), hot))
                    p.drawRoundedRect(rect, 6, 6)
                    pen = QColor(foreground())
                if self.info == 'settings':
                    a = 4
                    p.setPen(QPen(pen, 2.1, Qt.SolidLine, Qt.RoundCap))
                else:
                    # A 24-unit clear glyph in a 13.5px box, scaled to 80% on history chips.
                    scale = 13.5/24 * (.8 if self.kind == 'delete' else 1)
                    a = 6.3*scale
                    p.setPen(QPen(pen, 2*scale, Qt.SolidLine, Qt.FlatCap))
                c = rect.center()
                for y in (-a, a):
                    p.drawLine(c+QPointF(-a, y), c+QPointF(a, -y))
                return
            if active and self.kind in ('chip', 'suggestion'):
                # Keyboard selection adds an inset highlight even under a stationary pointer.
                radius = 6 if self.kind == 'chip' else 12
                for i, alpha in enumerate((112, 46, 36, 28, 18, 12, 7, 3) if theme.is_light() else (18, 5, 3, 1)):
                    p.setPen(QPen(QColor(255, 255, 255, round(active*alpha)), 1.))
                    inset = i+.5
                    p.drawRoundedRect(rect.adjusted(inset, inset, -inset, -inset),
                                      max(0, radius-i), max(0, radius-i))
                p.setPen(Qt.NoPen)
            if self.kind == 'chip':
                bg = blend(fill(), QColor(0, 161, 214, 51), hot)
                p.setBrush(blend(bg, fill(2), active))
                p.drawRoundedRect(rect, 6, 6)
                p.setPen(blend(QColor(foreground()), QColor(BLUE), max(hot, active)))
                self.caption(p, rect.translated(0, -1.25), self.text(), centered=True)
                return
            if self.kind == 'link':
                p.setFont(ui_font(15))
                p.setPen(blend(QColor(secondary()), QColor(BLUE), hot))
                p.drawText(rect.translated(-.5, -.5), Qt.AlignRight | Qt.AlignVCenter, self.text())
                return
            bg = fill(2)
            bg.setAlpha(round(bg.alpha()*max(active, hot)))
            p.setBrush(bg)
            r = 8 if self.kind in ('hot', 'user') else 12
            p.drawRoundedRect(rect, r, r)
            if self.kind == 'user':
                p.save()
                clip = QPainterPath()
                avatar = QRectF(8, (self.height()-32)/2, 32, 32)
                clip.addEllipse(avatar)
                p.setClipPath(clip)
                p.setRenderHint(QPainter.SmoothPixmapTransform)
                p.drawPixmap(avatar, self.avatar, QRectF(self.avatar.rect()))
                p.restore()
                p.setFont(ui_font(13))
                p.setPen(QColor(foreground()))
                top = 4 if self.signature else (self.height()-19)/2
                p.drawText(QRectF(48, top, 140, 19), Qt.AlignVCenter, self.text())
                x = 56+QFontMetricsF(p.font()).horizontalAdvance(self.text())
                p.setPen(QColor(tertiary()))
                p.setFont(ui_font(12))
                p.drawText(QRectF(x, top+1, 110, 18), Qt.AlignVCenter, 'UID '+self.info)
                if self.signature:
                    p.drawText(QRectF(48, 23, 220, 16), Qt.AlignVCenter, self.signature)
            elif self.kind == 'setting':
                p.setFont(ui_font(15, QFont.DemiBold))
                label = QFontMetricsF(p.font())
                side = QFontMetricsF(ui_font(13))
                width = self.width()-44
                a, b = label.horizontalAdvance(self.text()), side.horizontalAdvance(self.info)
                w = min(a, width*a/(a+b))
                p.setPen(QColor(foreground()))
                p.drawText(rect.adjusted(16, -.5, -16, -.5), Qt.AlignVCenter,
                           label.elidedText(self.text(), Qt.ElideRight, w+.5))
                p.setFont(ui_font(13))
                p.setPen(QColor(secondary()))
                right = rect.adjusted(16, 0, -16, 0)
                hint = side.elidedText(self.info, Qt.ElideRight, width-w+.5)
                if hint == '…' and self.info:
                    # Preserve the first glyph when the trailing label barely fits.
                    right.setLeft(right.right()-(width-w))
                    p.setClipRect(right)
                    p.drawText(right.adjusted(0, 0, 24, 0), Qt.AlignVCenter, self.info[0]+'…')
                else:
                    p.drawText(right, Qt.AlignVCenter | Qt.AlignRight, hint)
            elif self.kind == 'hot':
                i = self.info
                compact = bool(self.property('compact'))
                p.setFont(ui_font(12 if compact else 11, QFont.Bold))
                ranks = ('#f25d8e', '#ff7f24', '#f5b301') if compact else ('#ef4444', '#f97316', '#eab308')
                p.setPen(QColor(ranks[i] if i < 3 else tertiary()))
                side = 8 if compact else 7.5
                p.drawText(QRectF(side, -.5 if compact else 0, 2*side, rect.height()), Qt.AlignCenter, str(i+1))
                if i in (0, 1, 3):
                    w = 24 if i == 3 else 16
                    # The 28×16 exclusive image is contained in a 24×16 slot.
                    source = 28 if i == 3 else 16
                    p.save()
                    p.translate(rect.right()-w-side, (rect.height()-16*w/source)/2)
                    p.scale(w/source, w/source)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor('#fb7299' if i == 3 else '#ff5656'))
                    p.drawRoundedRect(QRectF(0, 0, source, 16), 3, 3)
                    p.setPen(Qt.white)
                    p.setFont(ui_font(11))
                    text = '独家' if i == 3 else '热'
                    p.drawText(QPointF((source-QFontMetricsF(p.font()).horizontalAdvance(text))/2, 12), text)
                    p.restore()
                    rect.adjust(0, 0, -w-8, 0)
                font = ui_font(13 if compact else 15)
                if compact:
                    font.setHintingPreference(QFont.PreferVerticalHinting)
                p.setFont(font)
                p.setPen(QColor(foreground()))
                area = rect.adjusted(32, .5, -8, .5) if compact else rect.adjusted(30, -.5, -7, -.5)
                text = p.fontMetrics().elidedText(self.text(), Qt.ElideRight, int(area.width()))
                if compact:
                    p.drawText(area, Qt.AlignVCenter, text)
                else:
                    self.caption(p, area, text)
            else:
                p.setFont(self.font())
                p.setPen(QColor(foreground()))
                self.caption(p, rect.adjusted(14.5, -.75, -15, -.75), self.text())


class ResultBackdrop(QWidget):
    """Keep the glass and its contents in the same opacity layer during a crossfade."""
    def __init__(self, search):
        super().__init__(search.scroll)
        self.search = search
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.lower()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            self.search.pane(p, QRectF(self.rect()), 12, self.search.glass,
                             QColor(255, 255, 255, 102 if theme.is_light() else 31), True)


class Search(QWidget):
    def __init__(self, n, *, embedded=False):
        super().__init__()
        self.n = n
        self.embedded = embedded
        self.setObjectName('bewSearch')
        self.home = n == 18
        self.glass = QColor(255, 255, 255, 173) if theme.is_light() else QColor(53, 56, 60, 173)
        if n == 17 and theme.is_light():
            self.glass = QColor('#adededf6')
        self.history = ['韶山', '猴子', 'ftb sky2', '玩机器 二路', 'fy1 玩机器',
                        'fying 玩机器', 'fying', '浮影', '玩机器', 'fy1', 'dd 监控室',
                        '弥月 mizuki', '小博兔', 'device', '表情包', '城市漫步', '日落延时', '旅行记录', '极光摄影', '长焦镜头']
        self.setFixedSize(*{17: (340, 496), 18: (646, 508), 19: (408, 310)}[n])
        self.bar = {17: QRectF(24, 11, 292, 34), 18: QRectF(23, 12, 600, 46),
                    19: QRectF(24, 22, 360, 40)}[n]
        self.setFocusPolicy(Qt.NoFocus)
        self.setMouseTracking(True)
        self.focus = tween(self, 0 if n == 19 else 300, lambda _: self.update())
        self.edge = tween(self, 200 if n == 17 else 0, lambda _: self.update())
        self.hover = tween(self, 200, lambda _: self.update())
        if self.home:
            self.glow = tween(self, 420, lambda _: self.update(), 'glow')
            self.glow_alpha = tween(self, 320, lambda _: self.update(), 'ease')
            self.icon = tween(self, 280, lambda _: self.update(), 'ease')
            self.wall = landscape(646, 508)
            if embedded:
                self.wall.fill(QColor('#f5f6f7' if theme.is_light() else '#222427'))
                with QPainter(self.wall) as p:
                    p.translate(0, 3)
                    top_bar_background(p, self.width())
            else:
                with QPainter(self.wall) as p:
                    p.fillRect(self.rect(), QColor(0, 0, 0, 45))
            self.blur = frosted(self.wall)
        for effect in (self.focus, self.edge, self.hover) + ((self.glow, self.glow_alpha, self.icon) if self.home else ()):
            if not effect.duration():
                effect.setEndValue(0.)
        self.edit = TextField(self, line_height=24 if n == 17 else 0, themed_hint=self.home)
        self.edit.setAccessibleName({17: '搜索设置', 18: '搜索', 19: '搜索用户'}[n])
        self.edit.setPlaceholderText({17: '搜索设置', 18: '', 19: '输入 UP 主 UID 或昵称'}[n])
        if n == 17:
            self.edit.setTextMargins(0, 0, 0, 1)
        x, y, w, h = self.bar.toRect().getRect()
        inset = {17: 37, 18: 21, 19: 35}[n]
        self.edit.setGeometry(x+inset, y+2, w-inset-(68 if self.home else 34 if n == 17 else 12), h-4)
        self.clear_button = Result('清空', 'clear', 'settings' if n == 17 else '')
        self.clear_button.setParent(self)
        self.clear_button.setFixedSize(21, 21)
        self.clear_button.move(x+w-(66 if self.home else 31), y+(h-21)//2)
        self.clear_button.clicked.connect(self.clear)
        self.clear_button.hide()
        if self.home:
            # Line edits accept printable shortcut overrides, including the gallery filter.
            shortcut = QShortcut(QKeySequence('/'), self)
            shortcut.activated.connect(self.edit.setFocus)
            self.submit = Result('搜索', 'submit')
            self.submit.setParent(self)
            self.submit.setFixedSize(35, 35)
            self.submit.move(x+w-41, y+(h-35)//2)
            self.submit.clicked.connect(lambda: self.choose(self.edit.text()))
            for button in (self.clear_button, self.submit):
                button.setFocusPolicy(Qt.StrongFocus)
                button.installEventFilter(self)
        self.outgoing = None
        self.create_popup()
        self.debounce = QTimer(self, singleShot=True, interval=300 if n == 19 else 200)
        if self.n == 19:
            self.loading = tween(self, 6000, lambda _: self.update(), 'linear')
        self.original = ''
        self.submitted = False
        self.composing = False
        self.debounce.timeout.connect(self.populate)
        self.items = []
        self.index = -1
        self.selected = ''
        self.edit.textChanged.connect(self.change)
        self.edit.installEventFilter(self)
        self.edit.setMouseTracking(True)

    def create_popup(self):
        self.scroll = QScrollArea(self)
        self.scroll.setFocusPolicy(Qt.NoFocus)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBar(PreviewScrollBar(Qt.Vertical))
        self.scroll.setStyleSheet('QScrollArea,QScrollArea>QWidget>QWidget{background:transparent;border:none;}'
                                  'QScrollBar:vertical{background:transparent;width:15px;margin:18px 0;}')
        self.scroll.viewport().setAutoFillBackground(False)
        if self.home:
            self.backdrop = ResultBackdrop(self)
        self.popup = Reveal(self.scroll, *{17: (240, .98, -4, 0, 'settings'),
                                          18: (300, .95, 15, 0, 'both'), 19: (150, 1, -4)}[self.n],
                            origin=(1, 0) if self.n == 17 else (.5, .5), delay=33)
        self.popup.smooth = self.home
        self.popup.animation.valueChanged.connect(lambda _: self.update())

    def release_outgoing(self):
        if self.outgoing:
            self.outgoing.animation.stop()
            self.outgoing.widget.hide()
            self.outgoing.widget.deleteLater()
            self.outgoing = None
            self.update()

    def clear(self):
        if self.home and self.clear_button.hasFocus():
            self.clear_button.clearFocus()
            self.edit.clear()
            return
        self.edit.clear()
        self.edit.setFocus()

    def highlight(self, index):
        self.index = index
        for i, (item, _) in enumerate(self.items):
            item.setChecked(i == index)

    def update_hover(self, hot):
        action = self.home and (self.submit.hasFocus() or self.clear_button.hasFocus())
        background = hot and not action
        if getattr(self, '_background', None) != background:
            self._background = background
            move(self.hover, background)
        hot = hot or action
        if getattr(self, '_hot', None) == hot:
            return
        self._hot = hot
        if self.home:
            for a in (self.glow, self.glow_alpha, self.icon):
                move(a, hot)

    def eventFilter(self, obj, event):
        typ = event.type()
        if self.home and obj in (self.edit, self.submit, self.clear_button):
            if typ == QEvent.FocusOut:
                # Moving focus inside the bar keeps the results and their keyboard selection.
                if QApplication.focusWidget() in (self.edit, self.submit, self.clear_button):
                    return False
                if obj is not self.edit:
                    self.dismiss()
            if obj is not self.edit:
                if typ == QEvent.FocusIn:
                    move(self.edge, 0)
                    self.update_hover(True)
                elif typ in (QEvent.Enter, QEvent.Leave):
                    self.update_hover(typ == QEvent.Enter or self.edit.hasFocus())
                elif typ == QEvent.KeyPress and event.key() in (Qt.Key_Enter, Qt.Key_Return):
                    obj.click()
                    return True
                return False
        if obj is not self.edit:
            if typ == QEvent.Enter:
                for i, (button, _) in enumerate(self.items):
                    if obj is button:
                        self.highlight(i)
                        break
            return False
        if typ == QEvent.InputMethod:
            self.composing = bool(event.preeditString())
        elif typ == QEvent.FocusIn:
            self.submitted = False
            move(self.focus, 1)
            move(self.edge, 1)
            self.update_hover(True)
            query = self.edit.text()
            if (self.home and query.strip() == self.original.strip() and self.items
                    and self.items[0][0].kind == 'suggestion'):
                # Reopening an already resolved term has no second debounce.
                self.highlight(-1)
                self.clear_button.show()
                self.popup.show_panel(True)
            else:
                self.change(query)
        elif typ == QEvent.FocusOut:
            self.dismiss()
        elif typ == QEvent.Enter:
            self.update_hover(True)
        elif typ == QEvent.Leave:
            self.update_hover(self.edit.hasFocus())
        elif typ in (QEvent.KeyPress, QEvent.KeyRelease) and not self.composing:
            # The home search handles arrows on keyup, leaving manual scrolling alone.
            if self.home and event.key() in (Qt.Key_Down, Qt.Key_Up):
                if typ == QEvent.KeyPress or event.isAutoRepeat():
                    return True
            elif typ == QEvent.KeyRelease:
                return False
            if event.key() == Qt.Key_Escape:
                if self.n == 17:
                    self.edit.clear()
                elif self.home:
                    self.edit.clearFocus()
                else:
                    self.highlight(-1)
                    self.popup.show_panel(False)
                return True
            if event.key() in (Qt.Key_Down, Qt.Key_Up) and self.items:
                if self.n == 19 and not self.popup.open:
                    self.popup.show_panel(True)
                    return True
                down = event.key() == Qt.Key_Down
                index = self.index+(1 if down else -1)
                if self.home:
                    self.highlight(max(-1, min(len(self.items)-1, index)))
                    with QSignalBlocker(self.edit):
                        self.edit.setText(self.items[self.index][1] if self.index >= 0 else self.original)
                    self.clear_button.setVisible(bool(self.edit.text()))
                else:
                    self.popup.show_panel(True)
                    self.highlight((len(self.items)-1 if self.index < 0 and not down else index) % len(self.items))
                if self.index >= 0 and not self.home:
                    self.scroll.ensureWidgetVisible(self.items[self.index][0], 0, 6)
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not event.modifiers() & Qt.ShiftModifier:
                if self.home:
                    self.choose(self.edit.text(), keyboard=True)
                elif self.items and self.popup.open:
                    self.choose(self.items[max(0, self.index)][1])
                return True
        elif typ == QEvent.MouseButtonPress and self.n == 19 and self.edit.text().strip():
            self.popup.show_panel(True)
        return super().eventFilter(obj, event)

    def dismiss(self):
        self.debounce.stop()
        if self.home:
            self.highlight(-1)
        if self.n == 19:
            self.loading.stop()
        self.popup.show_panel(False)
        self.clear_button.hide()
        move(self.focus, 0)
        move(self.edge, 0)
        self.update_hover(self.edit.underMouse() or self.home and self.submit.underMouse())

    def mouseMoveEvent(self, event):
        inside = self.bar.contains(event.position())
        self.update_hover(inside or self.edit.hasFocus())
        self.setCursor(Qt.IBeamCursor if inside else Qt.ArrowCursor)

    def leaveEvent(self, event):
        self.update_hover(self.edit.hasFocus())

    def mousePressEvent(self, event):
        if self.bar.contains(event.position()):
            self.edit.setFocus()
        else:
            self.edit.clearFocus()
            if self.home:
                self.clear_button.clearFocus()
                self.submit.clearFocus()

    def choose(self, value, *, keyboard=False):
        normalized = value.strip()
        if not normalized:
            return
        if self.home:
            value = normalized
            self.history = ([value]+[s for s in self.history if s != value])[:20]
            # Enter closes the suggestions but leaves the caret in the input until blur.
            self.submitted = keyboard
            if keyboard or self.submit.hasFocus():
                self.dismiss()
                self.items.clear()
        self.selected = value
        if self.n != 19 and not keyboard:
            self.edit.clearFocus()
        self.edit.setText(value if self.home else '')
        self.popup.show_panel(False)

    def change(self, value):
        self.debounce.stop()
        if self.n == 19 and not value.strip():
            self.loading.stop()
        if self.home and self.original.strip() and not value.strip():
            self.popup.show_panel(False)
        self.original = value
        self.index = -1
        self.items.clear()
        active = self.edit.hasFocus() and not self.submitted
        self.clear_button.setVisible(self.n != 19 and bool(value) and active)
        if not active or value.isspace() or (not value and not self.home):
            self.popup.show_panel(False)
        elif value and self.n != 17:
            self.debounce.start()
            if self.n == 19:
                self.loading.start()
                self.populate()
            else:
                self.popup.show_panel(False)
        else:
            self.populate()

    def remove(self, word=None):
        if word is None:
            self.history.clear()
            self.populate()
            self.edit.clearFocus()
            return
        elif word in self.history:
            self.history.remove(word)
        self.populate()

    def user_results(self, query):
        space = re.search(r'space\.bilibili\.com/([0-9]+)', query)
        uid = re.fullmatch(r'(?:uid:?)?([0-9]+)', query, re.I)
        if space or uid:
            number = space[1] if space else uid[1].lstrip('0')
            if not number:
                return [], '请输入有效的 UP 主 UID'
            return [(a, b, '') for a, b in USERS if b == number], '未找到该 UP 主'
        return [(a, b, '记录山川与日常') for a, b in USERS if query in a], '没有找到相关 UP 主，请尝试其他昵称'

    def settings_results(self, query):
        rows = [(name, place) for name, place in SETTINGS
                if query.casefold() in (name+place+SETTINGS_KEYWORDS.get(name, '')).casefold()]
        return rows, '没有找到相关设置'

    def populate(self):
        if self.n == 19 and not self.debounce.isActive():
            self.loading.stop()
        if not self.edit.hasFocus():
            return
        self.items.clear()
        self.index = -1
        # Keep the leaving list alive until the incoming list has started its own transition.
        if self.home and not self.popup.open and self.popup.animation.currentValue() > 0:
            self.release_outgoing()
            self.outgoing = self.popup
            self.outgoing.animation.finished.connect(self.release_outgoing)
            self.create_popup()
        old = self.scroll.takeWidget()
        if old:
            old.deleteLater()
        panel = QWidget()
        self.scroll.setWidget(panel)
        panel.hide()
        panel.setAutoFillBackground(False)
        query = self.edit.text().strip()
        width = int(self.bar.width())
        gap = {17: 10, 18: 8, 19: 4}[self.n]
        self.scroll.move(int(self.bar.left()), int(self.bar.bottom()+.5)+gap)

        def label(title, x, y, w, h, size=17, color=None):
            item = QLabel(title, panel)
            item.setGeometry(x, y, w, h)
            item.setAttribute(Qt.WA_TransparentForMouseEvents)
            item.setFont(ui_font(size, QFont.Medium if size > 15 else QFont.Normal))
            item.setStyleSheet(f'background:transparent;color:{color or foreground()};font-size:{size}px;')
            return item

        def action(title, x, y, w, h, kind, info=''):
            b = Result(title, kind, info)
            b.setParent(panel)
            b.setFixedSize(round(w), round(h))
            b.move(round(x), round(y))
            b.clicked.connect(lambda: self.choose(title))
            if kind != 'hot':
                self.items.append((b, title))
                if not self.home:
                    b.installEventFilter(self)
            return b

        if self.n == 19 and self.debounce.isActive():
            label('加载中...', 13, 5, 320, 34, 13, tertiary())
            height = 44
        elif self.home and not query:
            label('热搜', 15, 16, 150, 27)
            for i, title in enumerate(HOT):
                action(title, 16+(i % 2)*284, int(50+(i//2)*33.75), 269, 30, 'hot', i)
            height = 231
            if self.history:
                label('', 16, 226, 553, 1).setStyleSheet('background:rgba(131,131,145,41);')
                label('搜索历史', 15, 238, 150, 27)
                clear = Result('清空搜索历史', 'link')
                clear.setParent(panel)
                clear.setFixedSize(113, 26)
                clear.move(456, 238)
                clear.clicked.connect(lambda: self.remove())
                x, y = 16, 272
                metrics = QFontMetricsF(ui_font())
                for title in self.history:
                    w = min(553, metrics.horizontalAdvance(title)+45)
                    if x+w > 569.5:
                        x, y = 16, y+48.75
                    chip = action(title, x, y, w, 37.5, 'chip')
                    delete = Result('删除 '+title, 'delete')
                    delete.setParent(chip)
                    delete.setFixedSize(17, 17)
                    delete.move(round(w)-19, 2)
                    delete.hide()
                    chip.hover.valueChanged.connect(lambda t, d=delete: d.setVisible(t > 0))
                    delete.clicked.connect(lambda _, s=title: self.remove(s))
                    x += w+11.25
                height = chip.y()+chip.height()+16
        else:
            if self.home:
                rows = [(s, '') for s in self.history+list(HOT) if query.casefold() in s.casefold()]
                rows += [(query+' '+suffix, '') for suffix in ('视频', '直播', '合集')]
                for i, (title, _) in enumerate(rows[:10]):
                    action(title, 9, int(8.5+i*41.25), width-17, 37.5, 'suggestion')
                height = round(13.25+min(10, len(rows))*41.25)
            elif self.n == 17:
                rows, empty = self.settings_results(query)
                for i, (title, info) in enumerate(rows[:10]):
                    action(title, 9, 9+40*i, width-18, 40, 'setting', info)
                height = 18+40*min(10, len(rows))
                if not rows:
                    label(empty, 9, 9, 274, 42, 13, secondary()).setAlignment(Qt.AlignCenter)
                    height = 60
            else:
                rows, empty = self.user_results(query)
                y = 5
                for title, uid, signature in rows:
                    b = action(title, 5, y, width-10, 43 if signature else 40, 'user', uid)
                    b.signature = signature
                    y += b.height()
                height = y+5
                if rows:
                    self.highlight(0)
                else:
                    label(empty, 13, 5, 328, 34, 13, tertiary())
                    height = 44
        limit = 420 if self.home else self.height()-self.scroll.y()-14
        panel.resize(width-(15 if height > limit else 0), height)
        self.scroll.setFixedSize(width, min(height, limit))
        if self.home:
            self.backdrop.resize(self.scroll.size())
            if not query and self.outgoing:
                # Suggestions are painted above the history until they disappear.
                self.outgoing.widget.raise_()
        panel.show()
        self.scroll.verticalScrollBar().setValue(0)
        self.popup.show_panel(True)
        self.update()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            f, edge = self.focus.currentValue(), self.edge.currentValue()
            light = theme.is_light()
            r = self.bar
            t = self.hover.currentValue()
            glass = self.glass
            border = QColor(131, 131, 145, 46 if light else 41)
            radius = r.height()/2*(1-f)+12*f if self.n != 19 else 8
            if self.home:
                if not self.embedded:
                    p.drawPixmap(0, 0, self.wall)
                if not edge:
                    p.setPen(Qt.NoPen)
                    for dy, blur, inset, alpha in ((4, 6, 1, 20), (2, 4, 2, 10 if light else 15)):
                        for spread in range(-blur, blur+1):
                            d = spread-inset
                            p.setBrush(QColor(0, 0, 0, round(alpha*(blur+1-abs(spread))/(blur+1)**2)))
                            p.drawRoundedRect(r.translated(0, dy).adjusted(-d, -d, d, d),
                                              radius+d, radius+d)
                    p.setBrush(Qt.NoBrush)
                else:
                    for i in range(16, 0, -1):
                        p.setPen(QPen(QColor(0, 161, 214, round(6*edge*(1-i/18))), i*2))
                        p.drawRoundedRect(r.translated(0, 6), radius, radius)
                bg = blend(QColor(255, 255, 255, 102) if light else QColor(52, 55, 60, 102), glass, t)
                self.pane(p, r, radius, bg, border)
                if edge:
                    # The 6px inset glow starts inside the one-pixel input border.
                    for d, alpha in enumerate((33, 24, 15, 9, 5, 3, 1), 1):
                        p.setPen(QPen(QColor(0, 161, 214, alpha), 1))
                        p.drawRoundedRect(r.adjusted(d+.5, d+.5, -d-.5, -d-.5), radius-d, radius-d)
            else:
                bg = QColor('#ffffff' if light else '#2f3237') if self.n == 17 else fill()
                if self.n == 17:
                    p.fillRect(QRectF(0, 59, self.width(), 1), border)
                    border = blend(border, QColor(0, 161, 214, 102), self.hover.currentValue())
                self.pane(p, r, radius, bg, border)
                if self.n == 17 and not light:
                    # The settings header adds a soft white inset inside the input border.
                    for d, alpha in ((1.5, 9), (2.5, 4), (3.5, 2), (4.5, 1)):
                        p.setPen(QPen(QColor(255, 255, 255, alpha), 1))
                        p.drawRoundedRect(r.adjusted(d, d, -d, -d), radius-d, radius-d)
            if edge:
                p.setPen(QPen(QColor(0, 161, 214, round(255*edge)), 1 if self.n == 19 else 3))
                p.setBrush(Qt.NoBrush)
                offset = .5 if self.n == 19 else -.5
                p.drawRoundedRect(r.adjusted(offset, offset, -offset, -offset), radius, radius)
            p.save()
            self.draw_search_icon(p)
            p.restore()
            for panel in (self.outgoing, self.popup):
                if not panel or panel.animation.currentValue() <= 0:
                    continue
                p.save()
                p.translate(panel.widget.pos())
                panel.transform(p)
                rect = QRectF(panel.widget.rect())
                radius = 16 if self.n == 17 else 12
                popover_shadow(p, rect, radius)
                if not self.home:
                    self.pane(p, rect, radius, glass, QColor(255, 255, 255, 102 if light else 31), True)
                p.restore()

    def pane(self, painter, rect, radius, color, border, panel=False):
        path = QPainterPath()
        path.addRoundedRect(rect, radius, radius)
        painter.save()
        if self.home:
            painter.setClipPath(path)
            if panel:
                painter.drawPixmap(-self.scroll.pos(), self.blur)
            else:
                painter.drawPixmap(self.rect().topLeft(), self.wall)
        painter.fillPath(path, color)
        painter.restore()
        painter.setPen(QPen(border, 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), radius, radius)

    def draw_search_icon(self, p):
        r = self.bar
        center = QPointF(r.right()-23.5 if self.home else r.left()+(22 if self.n == 17 else 20), r.center().y())
        if self.home:
            color = blend(foreground(), BLUE, self.icon.currentValue())
            radius = 1+3.4*self.glow.currentValue()
            halo = QRadialGradient(center, radius+5)
            halo.setColorAt(0, QColor(0, 161, 214, round(85*self.glow_alpha.currentValue())))
            halo.setColorAt(1, QColor(0, 161, 214, 0))
            p.setPen(Qt.NoPen)
            p.setBrush(halo)
            p.drawEllipse(center, radius+5, radius+5)
        else:
            color = QColor(secondary() if self.n == 17 else tertiary())
        if self.n == 19 and self.debounce.isActive():
            ms = self.loading.currentTime() if self.loading.duration() else 720
            draw_loading(p, center, 16, color, ms)
            return
        name = 'mingcute:search-2-line' if self.n == 17 else 'tabler:search'
        draw_icon(p, name, center, {17: 18, 18: 20.25, 19: 16}[self.n], color)
