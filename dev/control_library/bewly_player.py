"""Local media and player chrome for the BewlyCat control studies."""
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QMovie, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QButtonGroup, QGraphicsOpacityEffect, QLabel, QWidget

from ddm import motion, theme
from ddm.playback_badges import ASSETS_DIR
from .bewly_buttons import WatchLater
from .bewly_media import landscape, picture
from .bewly_motion import Action, BLUE, blend, foreground, move, secondary, timing, tween, ui_font
from .bewly_parts import icon, label


def loading_icon(parent=None):
    image = QLabel(parent)
    image.setFixedSize(46, 46)
    movie = QMovie(str(Path(ASSETS_DIR)/'loading.gif'), parent=image)
    movie.setScaledSize(image.size())
    image.setMovie(movie)
    if motion.enabled():
        movie.start()
    else:
        movie.jumpToFrame(0)
    return image


class Preview(QWidget):
    """The short local clip has one still frame. Scrubbing changes its running position."""
    def __init__(self, card):
        super().__init__()
        self.setFixedSize(360, 203)
        self.setAccessibleName('视频卡预览' if card else '动态视频预览')
        self.setMouseTracking(True)
        self.image = landscape(640, 360)
        self.origin = None
        self.dragging = False
        self.duration = 8.
        self.position = 0.
        self.clock = QElapsedTimer()
        self.watch = None
        if card:
            self.watch = WatchLater(self, 324, 4)

    def showEvent(self, event):
        self.clock.start()

    def hideEvent(self, event):
        self.origin = None
        self.dragging = False
        self.clock.invalidate()

    def enterEvent(self, event):
        if self.watch:
            move(self.watch.reveal, 1)

    def leaveEvent(self, event):
        if self.watch:
            move(self.watch.reveal, 0)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.origin = event.position()
            if self.clock.isValid():
                self.position = (self.position+self.clock.elapsed()/1000) % self.duration
            self.start = self.position
            self.clock.invalidate()

    def mouseMoveEvent(self, event):
        if self.origin is None:
            return
        delta = event.position()-self.origin
        if not self.dragging:
            if abs(delta.x()) < 18:
                return
            if abs(delta.x()) <= abs(delta.y()):
                self.cancel()
                return
            self.dragging = True
            self.setCursor(Qt.SizeHorCursor)
        seek = self.start + delta.x()/self.width()*min(self.duration, 30.)
        self.position = max(0., min(self.duration, seek))
        self.update()

    def cancel(self):
        self.origin = None
        self.dragging = False
        self.clock.start()
        self.unsetCursor()
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.cancel()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            picture(p, QRectF(0, 0, 360, 202.5), self.image)
            if self.watch:
                p.fillRect(QRectF(12, 200.5, 336*.32, 2), QColor(BLUE))
                self.watch.paint_overlay(p, self.width())
            if self.dragging:
                p.setPen(Qt.NoPen)
                bar = QRectF(8, 190.5, 344, 4)
                path = QPainterPath()
                path.addRoundedRect(bar, 2, 2)
                p.fillPath(path, QColor(255, 255, 255, 89))
                p.setClipPath(path)
                bar.setWidth(bar.width()*self.position/self.duration)
                p.setBrush(QColor(BLUE))
                p.drawRoundedRect(bar, 2 if self.watch else 0, 2 if self.watch else 0)


class Immersive(QWidget):
    """Model the parent feed's cover and ready message. No player or web page is launched."""
    titles = ('日落之前', '穿越山脊', '傍晚的歌')

    def __init__(self):
        super().__init__()
        self.setFixedSize(540, 320)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('沉浸模式')
        self.index = 0
        self.image = landscape(640, 360)
        self.cover = QWidget(self)
        self.cover.setGeometry(self.rect())
        self.cover.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.cover.setAttribute(Qt.WA_StyledBackground)
        self.cover.setObjectName('feedCover')
        self.cover.setStyleSheet('QWidget#feedCover{background:#0f1115;}')
        self.icon = loading_icon(self.cover)
        self.icon.move(197, 137)
        label(self.cover, '正在切换视频…', (255, 141, 100, 18), 13, 'rgba(255,255,255,224)', QFont.Medium)
        self.title = label(self.cover, self.titles[0], (255, 163, 100, 16), 12, 'rgba(255,255,255,153)')
        self.opacity = QGraphicsOpacityEffect(self.cover)
        self.cover.setGraphicsEffect(self.opacity)
        self.fade = tween(self, 200, lambda t: self.opacity.setOpacity(1.-t), delay=33)
        self.fade.finished.connect(self.cover.hide)
        self.ready = QTimer(self)
        self.ready.setSingleShot(True)
        self.ready.setInterval(1100)
        self.ready.timeout.connect(self.show_frame)

    def showEvent(self, event):
        if self.cover.isVisible():
            self.begin()

    def hideEvent(self, event):
        self.ready.stop()
        self.icon.movie().setPaused(True)

    def begin(self):
        self.fade.stop()
        self.opacity.setOpacity(1.)
        self.title.setText(self.titles[self.index])
        self.cover.show()
        if motion.enabled():
            self.icon.movie().start()
            self.icon.movie().setPaused(False)
        self.ready.start()

    def show_frame(self):
        self.ready.stop()
        self.icon.movie().setPaused(True)
        self.fade.start()

    def switch(self, step):
        target = self.index+step
        if 0 <= target < len(self.titles):
            self.index = target
            self.begin()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Up, Qt.Key_PageUp, Qt.Key_W):
            self.switch(-1)
        elif event.key() in (Qt.Key_Down, Qt.Key_PageDown, Qt.Key_S):
            self.switch(1)
        else:
            super().keyPressEvent(event)

    def wheelEvent(self, event):
        if self.cover.isHidden() and event.angleDelta().y():
            self.switch(-1 if event.angleDelta().y() > 0 else 1)
        event.accept()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor('#0f1115'))
            picture(p, QRectF(0, 0, 540, 303.75), self.image)


class WindowButton(Action):
    def __init__(self, parent, title, rect, *, circle=False, shortcut=False):
        super().__init__(title)
        self.setParent(parent)
        self.setFixedSize(*rect[2:])
        self.move(*rect[:2])
        self.circle = circle
        self.shortcut = shortcut
        self.setAccessibleName(title)
        self.setFocusPolicy(Qt.TabFocus)
        if circle:
            self.hover.setEasingCurve(timing('ease'))

    def mouseMoveEvent(self, event):
        # Keep the pressed transform until release, including a drag outside.
        if not self.isDown():
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.isDown() and not self.rect().contains(event.position().toPoint()):
            self.setDown(False)
            move(self.press, 0)
        else:
            super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            light = theme.is_light()
            hot = self.hover.currentValue()
            p.setPen(Qt.NoPen)
            if self.circle:
                bg = ('#f1f2f3', '#e3e5e7') if light else ('#1a808093', '#33828291')
                p.setBrush(blend(*bg, hot))
                p.drawEllipse(self.rect())
                ink = blend('#61666d' if light else secondary(), foreground(), hot)
                p.setPen(QPen(ink, 2, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(10, 10, 18, 18)
                p.drawLine(10, 18, 18, 10)
            else:
                mid = QRectF(self.rect()).center()
                p.translate(mid)
                k = 1-.05*self.press.currentValue()
                p.scale(k, k)
                p.translate(-mid)
                bg = ('#ffffff', '#d9d9d9') if light else ('#35383d', '#3e4146')
                p.setBrush(QColor('#e5484d') if self.primary else blend(*bg, hot))
                p.drawRoundedRect(self.rect(), 8, 8)
                ink = QColor('white' if self.primary else foreground())
                external = self.width() > 100 and not self.shortcut
                icon(p, 'mingcute:external-link-line' if external else 'mingcute:close-line', 20, 17, 15.6, ink)
                p.setFont(ui_font(13, QFont.DemiBold))
                p.setPen(ink)
                p.drawText(self.rect().adjusted(35, 0, -6, 0), Qt.AlignVCenter, self.text())
                if self.shortcut:
                    key = QRectF(self.width()-50.5, 9, 36, 16)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor('#26868694' if light else '#1a808093'))
                    p.drawRoundedRect(key, 4, 4)
                    p.setPen(ink)
                    p.drawText(key, Qt.AlignCenter, 'Esc')
            if self.hasFocus():
                p.setPen(QPen(QColor(BLUE), 2))
                p.setBrush(Qt.NoBrush)
                radius = 14 if self.circle else 8
                p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), radius, radius)


class PictureWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(480, 270)
        self.image = landscape(640, 360)
        self.external = WindowButton(self, '在新标签页打开', (230, 15, 139, 34))
        self.exit = WindowButton(self, '关闭', (377, 15, 74, 34))
        self.reopen = Action('画中画')
        self.reopen.setParent(self)
        self.reopen.adjustSize()
        self.reopen.move((480-self.reopen.width())//2, 118)
        self.reopen.hide()
        self.external.clicked.connect(lambda: self.toggle(False))
        self.exit.clicked.connect(lambda: self.toggle(False))
        self.reopen.clicked.connect(lambda: self.toggle(True))

    def toggle(self, on):
        self.external.setVisible(on)
        self.exit.setVisible(on)
        self.reopen.setVisible(not on)
        self.update()

    def paintEvent(self, event):
        if self.external.isHidden():
            return
        with QPainter(self) as p:
            p.fillRect(self.rect(), Qt.black)
            picture(p, QRectF(0, 0, 465, 261.56), self.image)
            p.fillRect(465, 0, 15, 270, QColor('#fcfcfc'))
            p.setRenderHint(QPainter.Antialiasing)
            for y, way in ((8, -1), (262, 1)):
                p.setPen(Qt.NoPen)
                p.setBrush(QColor('#8b8b8b'))
                p.drawPolygon(QPolygonF([QPointF(472.5, y+way*3), QPointF(468, y-way*2), QPointF(477, y-way*2)]))


class WideTab(Action):
    def __init__(self, parent, name, i):
        super().__init__(name, ms=0)
        self.setParent(parent)
        self.setFixedSize(round((i+1)*359/3)-round(i*359/3), 42)
        self.move(round(i*359/3), 49)
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setAccessibleName(name)

    def paintEvent(self, event):
        with QPainter(self) as p:
            active = self.isChecked()
            p.setFont(ui_font(14, QFont.DemiBold if active else QFont.Normal))
            ink = '#61666d' if theme.is_light() else secondary()
            p.setPen(QColor(BLUE if active else ink))
            p.drawText(self.rect(), Qt.AlignCenter, self.text())
            if active:
                p.setRenderHint(QPainter.Antialiasing)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(BLUE))
                p.drawRoundedRect(QRectF(self.width()/2-12, 39, 24, 6), 3, 3)


class Widescreen(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(359, 91)
        self.exit = WindowButton(self, '退出', (323, 8, 28, 28), circle=True)
        self.tabs = QButtonGroup(self)
        for i, name in enumerate(('评论', '弹幕', '选集')):
            self.tabs.addButton(WideTab(self, name, i), i)
        self.tabs.button(0).setChecked(True)
        self.reopen = Action('宽屏模式')
        self.reopen.setParent(self)
        self.reopen.adjustSize()
        self.reopen.move((359-self.reopen.width())//2, 28)
        self.reopen.hide()
        self.exit.clicked.connect(lambda: self.toggle(False))
        self.reopen.clicked.connect(lambda: self.toggle(True))

    def toggle(self, visible):
        for button in self.tabs.buttons()+[self.exit]:
            button.setVisible(visible)
        self.reopen.setVisible(not visible)
        self.update()

    def paintEvent(self, event):
        if self.exit.isHidden():
            return
        with QPainter(self) as p:
            p.fillRect(self.rect(), QColor('#ffffff' if theme.is_light() else '#2f3237'))
            for y in (48, 90):
                p.fillRect(0, y, self.width(), 1, QColor('#e3e5e7' if theme.is_light() else '#383a42'))


def player(n):
    if n in (81, 89):
        return Preview(n == 89)
    if n in (83, 84):
        from .bewly_loudness import PlayerFrame
        return PlayerFrame(n == 84)
    return {80: PictureWindow, 82: Immersive, 85: Widescreen}[n]()
