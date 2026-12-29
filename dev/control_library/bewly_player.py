"""Local media and player chrome for the BewlyCat control studies."""
from math import ceil
from pathlib import Path

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QMovie, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QButtonGroup, QGraphicsOpacityEffect, QLabel, QWidget

from ddm import motion, theme
from ddm.playback_badges import ASSETS_DIR
from .bewly_buttons import ButtonOutline, GroupedAction, WatchLater
from .bewly_media import landscape, picture
from .bewly_motion import Action, BLUE, blend, foreground, move, secondary, timing, tween, ui_font
from .bewly_parts import icon, label


class LoadingIcon(QLabel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(46, 46)
        movie = QMovie(str(Path(ASSETS_DIR)/'loading.gif'), parent=self)
        self.setMovie(movie)
        if motion.enabled():
            movie.start()
        else:
            movie.jumpToFrame(0)

    def paintEvent(self, event):
        # Keep the original frame until the final device-pixel transform.
        with QPainter(self) as p:
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.setRenderHint(QPainter.Antialiasing)
            box = QRectF(self.rect())
            center = p.deviceTransform().map(box.center())
            pixel = QPointF(ceil(center.x()-.5), ceil(center.y()-.5))
            box.translate((pixel-center)/p.device().devicePixelRatioF())
            p.drawImage(box, self.movie().currentImage())


class Preview(QWidget):
    """Recreate the silent local clip and the throttled preview seek without a player."""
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
        self.playback = QTimer(self, interval=33, timerType=Qt.PreciseTimer)
        self.playback.timeout.connect(self.advance)
        self.last_seek = QElapsedTimer()
        # Like timeout + requestAnimationFrame, sample the latest target on the
        # first animation tick after the interval. The progress bar stays live.
        self.seek = QVariantAnimation(self)
        self.seek.setDuration(120)
        self.seek.finished.connect(self.apply_seek)
        self.displayed = 0.
        self.watch = None
        if card:
            self.watch = WatchLater(self, 324, 4)
            self.setCursor(Qt.SizeHorCursor)

    def showEvent(self, event):
        if motion.enabled() and (not self.watch or self.position < self.duration):
            self.clock.start()
            self.playback.start()

    def frame_time(self):
        current = self.displayed if self.dragging else self.position
        if self.clock.isValid():
            current += self.clock.elapsed()/1000
        return min(current, self.duration) if self.watch else current % self.duration

    def advance(self):
        if self.watch and self.frame_time() >= self.duration:
            self.playback.stop()
            self.clock.invalidate()
            if self.dragging:
                self.displayed = self.duration
            else:
                self.position = self.duration
        self.update()

    def source_rect(self, seconds):
        # The eight-second reference clip zooms in by .05% per 30 fps frame.
        frame = min(239, int(seconds*30))
        scale = 1+frame*.0005
        w, h = self.image.width()/scale, self.image.height()/scale
        # The reference video is 4:2:0, with even crop origins.
        return QRectF(2*int((self.image.width()-w)/4), 2*int((self.image.height()-h)/4), int(w), int(h))

    def hideEvent(self, event):
        self.position = self.frame_time()
        self.seek.stop()
        self.last_seek.invalidate()
        self.playback.stop()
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
            self.start = self.frame_time()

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
        seek = self.start + delta.x()/self.width()*min(self.duration, 30.)
        self.position = max(0., min(self.duration, seek))
        elapsed = self.last_seek.elapsed() if self.last_seek.isValid() else self.seek.duration()
        if elapsed >= self.seek.duration():
            self.apply_seek()
        elif self.seek.state() == self.seek.State.Stopped:
            self.seek.start()
            self.seek.setCurrentTime(elapsed)
        self.update()

    def apply_seek(self):
        self.seek.stop()
        if self.dragging:
            self.displayed = self.position
            self.last_seek.start()
            if self.clock.isValid():
                self.clock.restart()
        self.update()

    def cancel(self):
        self.seek.stop()
        self.last_seek.invalidate()
        self.origin = None
        if self.dragging and self.clock.isValid():
            self.clock.restart()
        self.dragging = False
        self.update()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.origin is not None:
            self.cancel()

    def paintEvent(self, event):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.Antialiasing)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            dpr = self.devicePixelRatioF()
            bottom = int(self.height()*dpr+.5)/dpr
            area = QRectF(0, 0, self.width(), bottom)
            if self.watch:
                p.drawPixmap(area, self.image, QRectF(self.image.rect()))
                path = QPainterPath()
                path.addRoundedRect(area, 12, 12)
                p.setClipPath(path)
            p.drawPixmap(area, self.image, self.source_rect(self.frame_time()))
            if self.watch:
                p.setClipping(False)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(BLUE))
                p.drawRoundedRect(QRectF(12, bottom-2, 336*.32, 2), 1, 1)
                self.watch.paint_overlay(p, self.width())
            if self.dragging:
                p.setPen(Qt.NoPen)
                bar = QRectF(8, bottom-12 if self.watch else 190.5, 344, 4)
                path = QPainterPath()
                path.addRoundedRect(bar, 2, 2)
                p.fillPath(path, QColor(255, 255, 255, 89))
                p.setClipPath(path)
                scale = self.position/self.duration
                bar.setWidth(bar.width()*scale)
                p.setBrush(QColor(BLUE))
                if self.watch:
                    p.drawRoundedRect(bar, 2*scale, 2)
                else:
                    p.drawRect(bar)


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
        self.icon = LoadingIcon(self.cover)
        self.icon.move(197, 137)
        status = label(self.cover, '正在切换视频…', (255, 141, 100, 18), 13, 'rgba(255,255,255,224)', QFont.Medium)
        self.title = label(self.cover, self.titles[0], (255, 163, 100, 16), 12, 'rgba(255,255,255,153)')
        for line in (status, self.title):
            font = line.font()
            font.setHintingPreference(QFont.PreferFullHinting)
            line.setFont(font)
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
        super().__init__(title, kind='circle' if circle else 'button')
        self.setParent(parent)
        self.setFixedSize(*rect[2:])
        self.move(*rect[:2])
        self.circle = circle
        self.shortcut = shortcut
        self.setAccessibleName(title)
        ButtonOutline(self, 14 if circle else 8)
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
                p.drawText(QRectF(self.rect()).adjusted(35.5, .5, -6, .5), Qt.AlignVCenter, self.text())
                if self.shortcut:
                    key = QRectF(self.width()-50.5, 9, 36, 16)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor('#26868694' if light else '#1a808093'))
                    p.drawRoundedRect(key, 4, 4)
                    p.setPen(ink)
                    p.drawText(key, Qt.AlignCenter, 'Esc')


class PictureWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setFixedSize(480, 270)
        self.image = landscape(640, 360)
        self.external = WindowButton(self, '在新标签页打开', (230, 15, 139, 34))
        self.exit = WindowButton(self, '关闭', (376, 15, 74, 34))
        self.trigger = Action('画中画')
        self.trigger.setParent(self)
        self.trigger.hide()
        self.external.clicked.connect(lambda: self.toggle(False))
        self.exit.clicked.connect(lambda: self.toggle(False))
        self.trigger.clicked.connect(lambda: self.toggle(True))

    def toggle(self, on):
        self.external.setVisible(on)
        self.exit.setVisible(on)
        self.trigger.setVisible(not on)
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


class WideTab(GroupedAction):
    def __init__(self, parent, name, i):
        super().__init__(name, kind='wide', ms=0)
        self.setParent(parent)
        self.setFixedSize(round((i+1)*359/3)-round(i*359/3), 42)
        self.move(round(i*359/3), 0)
        self.setCheckable(True)
        ButtonOutline(self)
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
        row = QWidget(self)
        row.setGeometry(0, 49, 359, 42)
        self.tabs = QButtonGroup(self)
        for i, name in enumerate(('评论', '弹幕', '选集')):
            self.tabs.addButton(WideTab(row, name, i), i)
        self.tabs.button(0).setChecked(True)
        self.trigger = Action('宽屏模式')
        self.trigger.setParent(self)
        self.trigger.hide()
        self.exit.clicked.connect(lambda: self.toggle(False))
        self.trigger.clicked.connect(lambda: self.toggle(True))

    def toggle(self, visible):
        for button in self.tabs.buttons()+[self.exit]:
            button.setVisible(visible)
        self.trigger.setVisible(not visible)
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
