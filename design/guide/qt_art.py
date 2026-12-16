"""Qt 导览中的示例直播。所有图形均由本地画笔绘制。"""
from math import sin

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QLinearGradient, QPainterPath, QPen,
                           QPolygonF)


def rounded(p, rect, color, radius=10, border=None):
    p.setBrush(QColor(color) if color else Qt.NoBrush)
    p.setPen(QPen(QColor(border), 1) if border else Qt.NoPen)
    p.drawRoundedRect(QRectF(rect), radius, radius)


def text(p, rect, value, color, size=13, bold=False, align=Qt.AlignCenter):
    font = QFont('Microsoft YaHei UI')
    font.setPixelSize(size)
    font.setBold(bold)
    p.setFont(font)
    p.setPen(QColor(color))
    p.drawText(QRectF(rect), align | Qt.AlignVCenter, value)


def circle(p, x, y, radius, color):
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawEllipse(QPointF(x, y), radius, radius)


def polygon(p, points, color):
    p.setBrush(QColor(color))
    p.setPen(Qt.NoPen)
    p.drawPolygon(QPolygonF([QPointF(x, y) for x, y in points]))


SKIES = [
    ('#28679b', '#a1dadf', '#4f91aa', '#285878', '#153a59'),
    ('#654887', '#ffbc9f', '#ad627a', '#674261', '#322446'),
    ('#1b3955', '#8dc3bc', '#558788', '#29565d', '#193342'),
    ('#393464', '#bab2ee', '#8577ba', '#574e8b', '#29264e'),
]
AVATARS = ['#3688bd', '#cb7875', '#319a8c', '#8863b6', '#bc8e56', '#6081b8']


def landscape(p, rect, index, ms):
    p.save()
    path = QPainterPath()
    path.addRoundedRect(QRectF(rect), 10, 10)
    p.setClipPath(path)
    p.translate(rect.center())
    scale = max(rect.width() / 640, rect.height() / 360)
    p.scale(scale, scale)
    p.translate(-320, -180)
    top, light, far, near, front = SKIES[index]
    sky = QLinearGradient(0, 0, 0, 360)
    for y, color in [(0., top), (.65, light), (1., top)]:
        sky.setColorAt(y, QColor(color))
    p.fillRect(0, 0, 640, 360, sky)
    x = [356, 280, 382, 320][index]
    circle(p, x, 118, 74, '#22fff5ba')
    circle(p, x, 118, 39, '#fff6d0')
    for cx, cy in [(140, 92), (459, 63)]:
        cx += 44 * sin(ms / 5100 + index)
        cloud = QPainterPath(QPointF(cx - 86, cy + 9))
        cloud.cubicTo(cx - 76, cy, cx - 42, cy - 8, cx - 30, cy)
        cloud.cubicTo(cx - 6, cy - 26, cx + 21, cy - 22, cx + 36, cy)
        cloud.quadTo(cx + 63, cy - 1, cx + 78, cy + 9)
        p.fillPath(cloud, QColor('#54ffffff'))
    if index == 1:
        for k in range(28):
            y = 164 + k * 61 % 101
            p.fillRect(k * 24, y, 25, 205, QColor(near))
            for yy in range(y + 6, 329, 13):
                p.fillRect(k * 24 + 4, yy, 5, 2, QColor('#bcffde95'))
                if yy % 3:
                    p.fillRect(k * 24 + 14, yy, 4, 2, QColor('#9affc87a'))
        p.fillRect(0, 313, 640, 48, QColor(front))
        p.fillRect(410, 126, 7, 213, QColor(front))
        p.fillRect(384, 141, 60, 6, QColor(front))
        cable = QPainterPath(QPointF(0, 209))
        cable.quadTo(222, 319, 413, 151)
        cable.quadTo(530, 280, 640, 232)
        p.setPen(QPen(QColor(front), 4))
        p.drawPath(cable)
    else:
        polygon(p, [(0, 178), (70, 130), (108, 159), (202, 94), (289, 171), (330, 144),
                    (392, 191), (482, 130), (544, 159), (606, 106), (640, 122),
                    (640, 221), (0, 221)], far)
        polygon(p, [(156, 126), (202, 94), (238, 126), (205, 112),
                    (194, 119), (188, 111)], '#c6e5f4')
        polygon(p, [(0, 140), (123, 167), (282, 225), (0, 225)], near)
        polygon(p, [(640, 144), (551, 167), (419, 222), (640, 222)], near)
        for i, length in enumerate((65, 40, 82, 55, 120)):
            p.fillRect(QRectF(x - length / 2 + sin(ms / 770 + i) * 7,
                              228 + i * 10, length, 2), QColor('#85fff6d0'))
        polygon(p, [(0, 244), (320, 311), (640, 244), (640, 360), (0, 360)], front)
        for k in range(23):
            a = 12 + k * 28
            y = 316 - abs(a - 320) * .205
            h = 23 + (k * 57 + index * 7) % 57
            polygon(p, [(a, y - h), (a - h * .23, y), (a + h * .23, y)], front)
        if index == 2:
            y = 78 + 7 * sin(ms / 2900)
            circle(p, 296, y, 27, '#ffdb8f')
            polygon(p, [(272, y + 11), (320, y + 11), (304, y + 40), (288, y + 40)], '#ffdb8f')
            p.setBrush(QColor('#e87959'))
            p.drawEllipse(QRectF(284, y - 27, 24, 54))
            p.fillRect(QRectF(290, y + 43, 12, 8), QColor(front))
    p.restore()
