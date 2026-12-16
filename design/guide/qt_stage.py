"""原型画面墙和只读演示层。坐标始终来自当前窗口及控件。"""
from PySide6.QtCore import QElapsedTimer, QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from ddm.notification_center import _draw_bell
from ddm.sidebar_navigation import NavigationButton, RAIL_WIDTH
if __package__:
    from .qt_art import AVATARS, circle, landscape, rounded, text
else:
    from qt_art import AVATARS, circle, landscape, rounded, text


GROUPS = [('follow', 'functions'), ('layout', 'clear', 'global', 'replay', 'pip'),
          ('monitor', 'notice', 'theme', 'settings')]
PANEL_TARGETS = ('store', 'search', 'import', 'select', 'selected', 'undo')
PANELS = {
    'functions': ['搜索功能、插件', '1 / 1 个功能 · 可固定常用入口到侧栏', '示例插件                     固定为常用', '插件商店 / 管理插件'],
    'layout': ['左右两分', '上下两分', '四分'],
    'global': ['整体音量                         60%', '画质                              自动', '弹幕                              开启'],
    'replay': ['主播 A', '缓存时长                     5 分钟', '开始缓存'],
    'pip': ['主播 A', '主播 B', '左右排列', '开启画中画'],
    'monitor': ['主播 A                      监控中', '主播 B              录制中   00:08:16', '主播监控设置'],
    'notice': ['主播 A 开播了', '关注列表已更新'],
    'settings': ['常规、外观', '播放与声音、画面墙', '弹幕、录制', '快捷键、菜单管理', '使用指南'],
    'add': ['粘贴房间号或分享链接，可输入多行', '', '', '添加直播间'],
}
# 指针到达时刻、目标。每步只运行一次，重播和翻页都重置同一个时钟。
MOVES = {
    'functions': [(2300, 'functions')],
    'pip': [(1270, 'pip'), (2250, 'pick0'), (3000, 'pick1'), (3750, 'pick2'),
            (4550, 'pick3'), (6820, 'pick3')],
    'split': [(1270, 'layout'), (2510, 'pick0')],
    'add': [(1270, 'add'), (3140, 'pick3')],
    'double': [(1270, 'room0'), (1440, 'room0')],
    'drag': [(1350, 'room1'), (2940, 'tile1')],
    'swap': [(1350, 'tile0'), (2940, 'tile1')],
    'divider': [(1270, 'divide'), (2250, 'divide')],
    'full': [(1300, 'full')],
    'panel': [(1270, 'tile1'), (2290, 'tile1'), (3200, 'tile1')],
}


def ease(value):
    t = min(1., max(0., value))
    return t * t * (3 - 2 * t)


class Stage(QWidget):
    switchTheme = Signal(bool)
    resized = Signal()

    def __init__(self, parent):
        super().__init__(parent)
        self.page = 'welcome'
        self.step = {}
        self.transparent = False
        self.anchors = {}
        self.imported = []
        self.ms = 0
        self.speed = 1
        self.clock = QElapsedTimer()
        self.timer = QTimer(self, interval=33)
        self.timer.timeout.connect(self.tick)
        self.tools = {}
        for group in GROUPS:
            for key in group:
                if key in ('notice', 'theme'):
                    continue
                kind = 'wall_settings' if key == 'global' else key
                button = NavigationButton(key, kind, self)
                button.setFocusPolicy(Qt.NoFocus)
                button.setAttribute(Qt.WA_TransparentForMouseEvents)
                button.setCheckable(True)
                self.tools[key] = button
        self.overlay = Overlay(self)
        self.overlay.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.colors(False)

    def colors(self, dark):
        self.bg, self.card, self.soft, self.ink, self.muted, self.accent = (
            ('#25282c', '#393e45', '#2c3036', '#f1f2f5', '#b6bdc7', '#37c5ff') if dark else
            ('#f4f6f9', '#ffffff', '#ebeef3', '#202630', '#617187', '#009bd3'))
        self.update()

    def sync_sidebar(self):
        self.anchors = {}
        guide = self.parentWidget()
        self.transparent = guide.host is not None
        if self.transparent and self.step:
            self.anchors = guide.host_anchors()
        for tool in self.tools.values():
            tool.setVisible(not self.transparent)

    def start(self, page, step, speed):
        self.page, self.step, self.speed = page, step, speed
        self.sync_sidebar()
        click = page in PANELS or page in ('clear', 'theme', 'volume', 'pause', 'chat')
        self.moves = [] if self.transparent else MOVES.get(page, [(1270, page)] if click else [])
        self.clock.start()
        self.seek(0)
        if self.transparent:
            self.timer.stop()
        else:
            self.timer.start()

    def tick(self):
        self.seek(int(self.clock.elapsed() * self.speed))
        if self.page != 'chat' and self.ms >= (7400 if self.page == 'pip' else 4000):
            self.timer.stop()

    def seek(self, ms):
        old, self.ms = self.ms, ms
        if not self.transparent and self.page == 'theme' and (1270 <= old < 3200) != (1270 <= ms < 3200):
            self.switchTheme.emit(1270 <= ms < 3200)
        self.arrange()
        self.update()
        self.overlay.update()

    def resizeEvent(self, event):
        self.overlay.setGeometry(self.rect())
        self.arrange()
        self.resized.emit()

    def arrange(self):
        if self.transparent:
            self.r = self.anchors
            self.opened = False
            self.split = False
            return
        w, h = self.width(), self.height()
        side = min(246, max(182, int(w * .21)))
        rail = RAIL_WIDTH
        r = self.r = {'rail': QRect(0, 0, rail, h), 'list': QRect(rail, 0, side, h),
                      'wall': QRect(rail + side, 0, w - rail - side, h)}
        gap = min(9, max(3, (h - 435) // 11))
        for i, group in enumerate(GROUPS):
            start = [10, h - 28 - 9 * (34 + gap), h - 10 - 4 * (34 + gap)][i]
            for n, key in enumerate(group):
                r[key] = QRect(7, start + n * (34 + gap), 34, 34)
                if key in self.tools:
                    self.tools[key].move(r[key].topLeft())
            r['area' + str(i + 1)] = r[group[0]].united(r[group[-1]])
        self.tools['follow'].setChecked(self.page != 'functions' or self.ms < 2300)
        self.tools['functions'].setChecked(not self.tools['follow'].isChecked())
        r['add'] = QRect(rail + side - 64, 12, 28, 28)
        for i in range(6):
            pitch = min(70, (h - 160) // 6)
            r[f'room{i}'] = QRect(rail + 10, 155 + i * pitch, side - 20, pitch - 6)
        page, ms = self.page, self.ms
        self.split = self.step.get('chapter', 0) >= 5 or (page == 'split' and ms >= 3050)
        self.zoom = page == 'full' and 1300 <= ms < 2810
        wall = r['wall'].adjusted(9, 9, -9, -9)
        if self.split:
            ratio = .5 + (.15 * ease((ms - 1270) / 980) if page == 'divider' else 0)
            cut = wall.x() + int(wall.width() * ratio)
            r['divide'] = QRect(cut - 4, wall.top(), 8, wall.height())
            r['tile0'] = wall if self.zoom else QRect(wall.x(), wall.y(), cut - wall.x() - 4, wall.height())
            r['tile1'] = QRect(cut + 4, wall.y(), wall.right() - cut - 3, wall.height())
        else:
            dx, dy = (wall.width() + 7) / 3, (wall.height() + 7) / 3
            for i, (x, y) in enumerate([(0, 0), (2, 0), (2, 1), (0, 2), (1, 2), (2, 2)]):
                span = 1 if i else 2
                r[f'tile{i}'] = QRect(wall.x() + round(x * dx), wall.y() + round(y * dy),
                                      round(span * dx) - 7, round(span * dy) - 7)
        t = r['tile0']
        for name, x, width in [('pause', 5, 54), ('volume', 62, 78),
                               ('chat', 143, 26), ('full', t.width() - 36, 32)]:
            r[name] = QRect(t.x() + x, t.bottom() - 32, width, 30)
        self.panel = 'layout' if page == 'split' else page
        self.opened = self.panel in PANELS and ms >= (2300 if page == 'functions' else 1270)
        if (page == 'pip' and ms >= 6820) or (page == 'split' and self.split):
            self.opened = False
        if self.panel in PANELS:
            anchor = r[self.panel]
            width = 352 if page == 'functions' else 322
            height = 60 + 45 * len(PANELS[self.panel])
            x = min(w - width - 8, anchor.right() + 8)
            y = max(9, min(anchor.top(), h - height - 10))
            r['popup'] = QRect(x, y, width, height)
            for i in range(len(PANELS[self.panel])):
                r[f'pick{i}'] = QRect(x + 14, y + 48 + i * 45, width - 28, 37)

    def highlights(self):
        if not self.step:
            return []
        if self.transparent:
            for key in (*PANEL_TARGETS, 'choices', 'source', 'linked', 'noSource'):
                if key in self.r:
                    return [key]
        keys = self.step['target'].split(',')
        if self.page == 'overview':
            keys = ['rail', 'list', 'wall']
        elif 'extra' in self.r:
            keys.append('extra')
        elif self.opened:
            keys.append('popup')
        elif self.page == 'split' and self.split:
            keys = ['tile0', 'tile1']
        return [key for key in keys if key in self.r and not self.r[key].isEmpty()]

    def overlay_highlights(self):
        # 弹窗内的描边和分隔线由各自的控件绘制，避免在遮罩上重复显示。
        for key in self.highlights():
            if self.transparent and (key == 'divide' or key in PANEL_TARGETS):
                continue
            yield key

    def cue(self):
        if not self.transparent or 'flyout' in self.r:
            return None
        if self.page in ('functions', 'add', 'clear') and not self.r[self.page].isEmpty():
            button = self.r[self.page]
            return QRect(button.right() + 12, button.center().y() - 15, 94, 30), '← 点击打开'
        return None

    def tip_position(self, width, height):
        r = self.r
        w, h = self.width(), self.height()
        key = self.step['target'].split(',')[0]
        anchor = r.get(key, r['rail'])
        x, y = anchor.right() + 22, anchor.center().y() - height // 2
        if 'popup' in r:
            box = r['popup']
            x, y = box.right() + 22, box.y()
            if x + width > w - 10:
                x = (w - width) // 2
                y = box.bottom() + 18 if box.y() < height + 20 else box.y() - height - 18
        elif self.page == 'overview':
            x, y = (w - width) // 2, int(h * .61)
        elif self.page == 'follow':
            x, y = r['list'].right() + 20, 30
        elif self.page in ('drag', 'double'):
            x, y = w - width - 22, h - height - 30
        elif self.page in ('swap', 'divider', 'panel', 'full'):
            x, y = 18, 18
        elif self.step['chapter'] >= 6:
            x, y = w - width - 22, h - height - 90
        return max(10, min(x, w - width - 10)), max(10, min(y, h - height - 10))

    def paintEvent(self, event):
        if self.transparent:
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.fillRect(self.rect(), QColor(self.bg))
            self.sidebar(p)
            self.wall(p)
            if self.opened:
                self.popup(p)

    def sidebar(self, p):
        r = self.r
        p.fillRect(r['rail'], QColor(self.card))
        p.fillRect(r['list'], QColor(self.soft))
        p.save()
        p.translate(r['notice'].center())
        _draw_bell(p, QColor(self.muted))
        p.restore()
        p.setPen(QPen(QColor(self.muted), 1.4))
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(r['theme'].center(), 7, 7)
        p.setBrush(QColor(self.muted))
        p.drawPie(r['theme'].adjusted(10, 10, -10, -10), 90 * 16, 180 * 16)
        x, w = r['list'].x() + 10, r['list'].width() - 20
        rooms = self.imported if self.page == 'home' else range(6)
        text(p, QRect(x + 4, 9, 60, 32), '关注', self.ink, 17, True, Qt.AlignLeft)
        text(p, QRect(x + 49, 10, 50, 32), f'{min(4, len(rooms))} / {len(rooms)}', self.muted, 12)
        text(p, r['add'], '＋', self.ink, 18)
        text(p, r['add'].translated(28, 0), '···', self.ink, 14, True)
        rounded(p, QRect(x, 52, w, 34), self.card)
        text(p, QRect(x + 12, 52, w - 12, 34), '搜索主播或房间号', self.muted, 12, False, Qt.AlignLeft)
        text(p, QRect(x + 6, 90, w - 12, 29), '全部    直播中', self.muted, 12, False, Qt.AlignLeft)
        text(p, QRect(x, 90, w - 6, 29), '↻    ﹀', self.muted, 15, False, Qt.AlignRight)
        text(p, QRect(x + 6, 119, w - 12, 32), '﹀  默认关注', self.muted, 12, False, Qt.AlignLeft)
        for i, room in enumerate(rooms):
            tile = r[f'room{i}']
            rounded(p, tile, self.card, 12)
            cy = tile.center().y()
            circle(p, x + 27, cy, 17, AVATARS[room])
            name = chr(65 + room)
            text(p, QRect(x + 10, cy - 17, 34, 34), name, 'white', 13, True)
            if room < 4:
                circle(p, x + 39, cy + 12, 6, self.card)
                circle(p, x + 39, cy + 12, 4, '#27bc88')
            text(p, QRect(x + 55, cy - 20, 92, 21), '主播 ' + name, self.ink, 13, False, Qt.AlignLeft)
            text(p, QRect(x + 55, cy + 1, 92, 19), '直播中' if room < 4 else '未开播',
                 self.muted, 11, False, Qt.AlignLeft)
            text(p, QRect(x + w - 32, cy - 15, 26, 30), '···', self.muted, 13, True)

    def streams(self):
        page, ms = self.page, self.ms
        if page == 'home' or (page == 'clear' and ms >= 1270):
            return []
        if page == 'double':
            return [0] if ms >= 1440 else []
        if page == 'add' or (page == 'drag' and ms < 2940):
            return [0]
        if page in ('drag', 'split', 'swap') and not (page == 'swap' and ms >= 2940):
            return [0, 1]
        return [1, 0] if self.split else [0, 1, 2, 3]

    def wall(self, p):
        page, ms = self.page, self.ms
        rooms = self.streams()
        for i in range(1 if self.zoom else 2 if self.split else 6):
            tile = self.r[f'tile{i}']
            x, y, w = tile.x(), tile.y(), tile.width()
            if i >= len(rooms):
                rounded(p, tile, '#12161c')
                text(p, tile, '＋ 添加直播间', '#c5cbd5', 12)
                continue
            if page == 'panel' and i == 1 and ms >= 1270:
                rounded(p, tile, self.card)
                if ms < 3200:
                    caption = '切换为弹幕' if ms < 2290 else '选择弹幕来源  ·  主播 B'
                    rounded(p, tile.adjusted(20, tile.height() // 2 - 22, -20, 22 - tile.height() // 2), self.soft)
                    text(p, tile, caption, self.ink, 14, True)
                else:
                    for j, line in enumerate(['主播 B 的弹幕', '小星    晚上好！', '小海    今天的晚霞好漂亮']):
                        text(p, QRect(x + 18, y + 16 + j * 41, w - 36, 36), line,
                             self.ink if j else self.accent, 14, not j, Qt.AlignLeft)
                continue
            paused = i == 0 and page == 'pause' and ms >= 1270
            muted = i == 0 and page == 'volume' and ms >= 1270
            landscape(p, tile, rooms[i], 1270 if paused else ms)
            circle(p, x + 15, y + 17, 3, '#fb7482')
            text(p, QRect(x + 24, y + 4, 80, 26), '主播 ' + chr(65 + rooms[i]), 'white', 12, False, Qt.AlignLeft)
            if page == 'chat' and i == 0 and ms >= 1270:
                p.save()
                p.setClipRect(tile)
                for j, line in enumerate(['今天的晚霞好漂亮！', '一起看直播']):
                    left = x + w - int(((ms - 1270) / 5 + j * 130) % (w + 195))
                    text(p, QRect(left, y + 74 + 39 * j, 194, 30), line, 'white', 16, True)
                p.restore()
            bar = QRect(x, tile.bottom() - 34, w, 35)
            rounded(p, bar, '#99091120', 8)
            text(p, QRect(x + 7, bar.y(), 50, 35), '▶    ↻' if paused else 'Ⅱ    ↻', 'white', 15)
            if w >= 240:
                text(p, QRect(x + 62, bar.y(), 78, 35), '静音' if muted else '音量  ━●─', 'white', 12)
                text(p, QRect(x + 143, bar.y(), 26, 35), '弹',
                     '#60e4ff' if page == 'chat' and ms >= 1270 else 'white', 13, True)
            text(p, QRect(tile.right() - 35, bar.y(), 32, 35), '⛶', 'white', 15)
            text(p, QRect(tile.right() - 35, y + 3, 32, 28), '×', 'white', 15)
        if self.split and not self.zoom:
            rect = self.r['divide']
            rounded(p, QRect(rect.x() + 2, rect.center().y() - 23, 4, 46), '#8d9aaa', 2)

    def popup(self, p):
        page, ms = self.page, self.ms
        r = self.r
        box = r['popup']
        p.save()
        if page == 'functions':
            progress = ease((ms - 2300) / 480)
            p.setOpacity(progress)
            p.setClipRect(QRect(box.x(), box.y(), int(box.width() * (.35 + .65 * progress)), box.height()))
        rounded(p, box, self.card, 14, '#408493a6')
        mini = page == 'pip' and ms >= 4550
        title = '画中画 · 置顶' if mini else '布局预设' if page == 'split' else self.step['title']
        text(p, QRect(box.x() + 15, box.y() + 9, box.width() - 50, 32),
             title, self.ink, 16, True, Qt.AlignLeft)
        text(p, QRect(box.right() - 39, box.y() + 9, 30, 32), '×', self.muted, 18)
        if mini:
            viewport = r['pick0'].united(r['pick2'])
            for i in range(2):
                landscape(p, QRect(viewport.x() + i * 149, viewport.y(), 145, viewport.height()), i, ms)
            rounded(p, r['pick3'], '#007fae')
            text(p, r['pick3'], '关闭小窗', 'white')
        else:
            for i, label in enumerate(PANELS[self.panel]):
                item = r[f'pick{i}']
                selected = ((page == 'pip' and i < 3 and ms >= (2250, 3000, 3750)[i])
                            or (page == 'split' and i == 0 and ms >= 2510))
                if page == 'add':
                    if i in (1, 2) and ms >= 1300 + i * 450:
                        label = str(10000 + i)
                    if i == 3 and ms >= 3140:
                        label = '已添加 2 个示例直播间'
                primary = i == 3 and page in ('pip', 'add')
                rounded(p, item, '#007fae' if primary else self.soft, 9, self.accent if selected else None)
                text(p, item, ('✓   ' if selected else '') + label, 'white' if primary else
                     self.accent if selected else self.ink, 13, selected)
        p.restore()


class Overlay(QWidget):
    def paintEvent(self, event):
        s = self.parentWidget()
        if s.page == 'home':
            return
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            mask = QPainterPath()
            mask.addRect(QRectF(self.rect()))
            for key in s.overlay_highlights():
                pad = -2 if key in ('rail', 'list', 'wall', 'tile0', 'tile1') else 3
                rect = QRectF(s.r[key]).adjusted(-pad, -pad, pad, pad)
                hole = QPainterPath()
                hole.addRoundedRect(rect, 11, 11)
                mask = mask.subtracted(hole)
                p.setPen(QPen(QColor(s.accent), 2))
                p.setBrush(Qt.NoBrush)
                p.drawPath(hole)
            p.fillPath(mask, QColor(5, 11, 23, 89))
            if cue := s.cue():
                box, caption = cue
                rounded(p, box, '#007fae', 14)
                text(p, box, caption, 'white', 13, True)
            if s.page == 'overview':
                for key, title in zip(('rail', 'list', 'wall'), ['① 功能栏', '② 关注列表', '③ 画面墙']):
                    if key not in s.highlights():
                        continue
                    box = QRect(max(3, s.r[key].center().x() - 48), self.height() // 6, 96, 31)
                    if key == 'list':
                        box.moveLeft(max(103, box.x()))
                    rounded(p, box, '#007fae', 14)
                    text(p, box, title, 'white', 13, True)
            if not s.transparent:
                self.pointer(p, s)

    def pointer(self, p, s):
        ms = s.ms
        if not s.moves or ms > s.moves[-1][0] + 590:
            return
        pos = QPointF(self.width() * .45, self.height() * .42)
        for end, key in s.moves:
            target = QPointF(s.r[key].center())
            if ms < end:
                start = end - 470
                if key == 'functions':
                    start = 1400
                elif key == 'tile1' and end == 2940:
                    start = 1660
                if start > ms and end == s.moves[0][0]:
                    return
                pos += (target - pos) * ease((ms - start) / (end - start))
                break
            pos = target
            if ms - end < 380:
                t = (ms - end) / 380
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(QColor(37, 202, 255, int(245 * (1 - t))), 3))
                p.drawEllipse(pos, 7 + 21 * t, 7 + 21 * t)
        if s.page in ('swap', 'drag') and 1350 <= ms < 2940:
            box = QRectF(pos.x() + 13, pos.y() + 14, 102, 37)
            rounded(p, box, '#007fae')
            text(p, box, '主播 B' if s.page == 'drag' else '主播 A', 'white', 14, True)
        p.translate(pos)
        p.setPen(QPen(QColor('white'), 1.6))
        p.setBrush(QColor('#132333'))
        p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in
                                 [(0, 0), (20, 14), (11, 14), (16, 24), (11, 26), (6, 16), (0, 22)]]))
