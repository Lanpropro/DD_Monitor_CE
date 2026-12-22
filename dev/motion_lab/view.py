"""Qt preview viewport. Both lanes are driven by one elapsed-time clock."""
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QGraphicsView, QGraphicsScene, QFrame

from .samples import Sample
from .catalog import progress


class View(QGraphicsView):
    def __init__(self, lane):
        super().__init__()
        self.lane = lane
        self.setScene(QGraphicsScene(self))
        self.setFrameShape(QFrame.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setRenderHint(QPainter.Antialiasing)
        self.setRenderHint(QPainter.SmoothPixmapTransform)
        self.setSceneRect(QRectF(0, 0, 420, 320))
        self.setMinimumSize(190, 236)
        self.setAlignment(Qt.AlignCenter)
        self.setInteractive(False)
        self.sample = None
        self.light = False

    def build(self, key, light, source=None):
        self.light = light
        self.scene().clear()
        self.sample = Sample(key, light, source)
        self.scene().addWidget(self.sample)
        self.sample.show()
        self.fit()

    def fit(self):
        if not self.sample:
            return
        self.resetTransform()
        w, h = self.viewport().width(), self.viewport().height()
        small = self.sample.scene in ('switch','segment','refresh','palette','stepper','follow','plus',
                                      'press','picker','reload','cache')
        zoom = min(2.6, w / 265, h / 120) if small else min(1.45, w / 424, (h-64) / 320)
        self.scale(max(.2, zoom), max(.2, zoom))
        self.centerOn(210, 160)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()

    def seek(self, v, elapsed, reverse):
        self.sample.seek(progress(self.sample.scene, v, elapsed, reverse), v)

    def drawBackground(self, p, rect):
        p.save()
        p.resetTransform()
        bounds = self.viewport().rect()
        fill = QLinearGradient(0, 0, bounds.width(), bounds.height())
        fill.setColorAt(0, QColor('#edf4fc' if self.light else '#112036'))
        fill.setColorAt(1, QColor('#dae7f8' if self.light else '#192f50'))
        p.fillRect(bounds, fill)
        p.setPen(QPen(QColor(115, 155, 204, 67), 1.3))
        for x in range(12, bounds.width(), 22):
            for y in range(12, bounds.height(), 22):
                p.drawPoint(QPointF(x,y))
        p.restore()

    def drawForeground(self, p, rect):
        p.save()
        p.resetTransform()
        p.setPen(QColor('#235190' if self.light else '#adcdfc'))
        p.drawText(18, 29, self.lane)
        p.restore()
