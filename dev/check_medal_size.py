"""Render the chat panel and check medal size, alignment and image resolution."""
import argparse
import os
from pathlib import Path
import sys
from unittest.mock import patch

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import QColor, QTextCharFormat, QTextDocument
from PySide6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DDM_NO_SAVE', '1')

from ddm import theme
from ddm.danmaku_format import _medal_chip
from ddm.danmaku_widgets import DanmakuPanel


MEDALS = (
    ('笨奶笨', '29', '#399bd2'),
    ('不醒9', '15', '#184f48'),
    ('不醒91', '5', '#f5c542'),
    ('茶水间', '1000', '#122a74'),
    ('非常长的粉丝牌名字', '31', ''),
)
NAME_COLOR = '#00a1d6'
MESSAGE_COLOR = '#e6e9ee'


def bounds(image, color, *, left=0, top=0, bottom=None):
    target = QColor(color)
    hits = []
    for y in range(top, image.height() if bottom is None else min(bottom, image.height())):
        for x in range(left, image.width()):
            pixel = image.pixelColor(x, y)
            if all(abs(a - b) <= 8 for a, b in zip(pixel.getRgb()[:3], target.getRgb()[:3])):
                hits.append((x, y))
    assert hits, color
    return (min(x for x, _ in hits), min(y for _, y in hits),
            max(x for x, _ in hits), max(y for _, y in hits))


def check_bilibili_palette(panel):
    from types import SimpleNamespace

    from blivedm.models.web import DanmakuMessage
    from ddm.danmaku import _Handler

    raw_medal = {
        'name': '新版粉丝牌', 'level': 23, 'is_light': 1,
        'v2_medal_color_start': '#F02030C0',
        'v2_medal_color_end': '#3050F0C0',
        'v2_medal_color_border': '#FFFF00',
        'v2_medal_color_text': '#E0FFD0',
    }
    info = [[0, 1, 25, 0xffffff, 0, 0, 0, "", 0, 0, 0, 0, 0, {}, {},
             {'user': {'medal': raw_medal}}], '配色测试',
            [1, '测试', 0, 0, 0, 0, 0, ''],
            [9, '旧牌', '', 1, 0x185f48, ''], [0, 0, 0, ''], [], 0, 0]
    events = []
    handler = _Handler(events.append)
    client = SimpleNamespace(uid=0)
    handler._on_danmaku(client, DanmakuMessage.from_command(info))
    medal = events[-1]['medal']
    assert (medal['name'], medal['level']) == ('新版粉丝牌', '23'), medal
    before = set(panel._images)
    panel.add_event(events[-1])
    key, = set(panel._images) - before
    image = panel._images[key].toImage()
    y = image.height() // 3
    left, right = image.pixelColor(image.width() // 12, y), image.pixelColor(image.width() * 11 // 12, y)
    assert left.red() > left.blue() and right.blue() > right.red(), (left, right)
    assert 190 <= left.alpha() < 255, left
    assert image.pixelColor(0, 0).alpha() == 0
    middle_top = image.pixelColor(image.width() // 2, 0)
    assert middle_top.green() > middle_top.blue(), middle_top
    assert any(image.pixelColor(x, y).green() > 200 and image.pixelColor(x, y).blue() > 150
               for x in range(8, image.width() - 8) for y in range(2, image.height() - 2))

    raw_medal['v2_medal_color_end'] = '#35FFA0C0'
    handler._on_danmaku(client, DanmakuMessage.from_command(info))
    panel.add_event(events[-1])
    second, = set(panel._images) - before - {key}
    assert panel._images[second].toImage() != image

    raw_medal.clear()
    raw_medal.update(name='默认配色', level=1, is_light=1)
    handler._on_danmaku(client, DanmakuMessage.from_command(info))
    before = set(panel._images)
    panel.add_event(events[-1])
    neutral, = set(panel._images) - before
    image = panel._images[neutral].toImage()
    fill = image.pixelColor(image.width() // 12, image.height() // 3)
    assert fill.red() < fill.green() < fill.blue() and fill.alpha() < 255, fill

    for not_displayed in (dict(raw_medal, is_light=0), dict(raw_medal, is_light='0'), None, {}):
        info[0][15]['user']['medal'] = not_displayed
        handler._on_danmaku(client, DanmakuMessage.from_command(info))
        assert events[-1]['medal'] == {}, not_displayed
        panel.add_event(events[-1])
        assert set(panel._images) == before | {neutral}

    # A low level alone is not a reason to hide a server-selected medal.
    info[0][15]['user']['medal'] = dict(raw_medal, ruid=999999, is_light=1)
    handler._on_danmaku(client, DanmakuMessage.from_command(info))
    assert events[-1]['medal']['level'] == '1'

    del info[0][15]['user']['medal']
    handler._on_danmaku(client, DanmakuMessage.from_command(info))
    assert events[-1]['medal'] == {}
    del info[0][15]['user']
    handler._on_danmaku(client, DanmakuMessage.from_command(info))
    assert events[-1]['medal'] == {'name': '旧牌', 'level': '9', 'color': '#185f48'}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--snapshot', type=Path)
    args = parser.parse_args()
    app = QApplication([])
    theme.apply('dark')
    panel = DanmakuPanel()
    panel.setAttribute(Qt.WA_ShowWithoutActivating)
    panel.setWindowFlag(Qt.WindowDoesNotAcceptFocus)
    panel.move(-10000, -10000)
    panel.resize(520, 280)
    panel.show()
    panel.apply_style('', 17)
    for name, level, color in MEDALS:
        panel.add_event({'uname': '新事旧', 'color': NAME_COLOR, 'text': '发言测试',
                         'medal': {'name': name, 'level': level, 'color': color}})
    app.processEvents()
    shot = panel.body.viewport().grab()
    image, dpr = shot.toImage(), shot.devicePixelRatioF()
    document = panel.body.document()
    block = document.firstBlock()
    rectangles = [bounds(image, color or '#c792ea') for _, _, color in MEDALS]
    widths = [right - left + 1 for left, _, right, _ in rectangles]
    heights = [bottom - top + 1 for _, top, _, bottom in rectangles]
    assert widths[0] < widths[3] and widths[1] < widths[4], widths
    assert max(heights) - min(heights) <= 1, heights
    for (_, _, color), (_, top, right, bottom) in zip(MEDALS, rectangles, strict=True):
        midpoint = (top + bottom) / 2
        padding = round(10 * dpr)
        for ink in (NAME_COLOR, MESSAGE_COLOR):
            _, ink_top, _, ink_bottom = bounds(image, ink, left=right + 1,
                                              top=max(0, top - padding), bottom=bottom + padding)
            difference = abs(midpoint - (ink_top + ink_bottom) / 2)
            assert difference <= 3 * dpr, (color, ink, difference / dpr)
        fmt = block.begin().fragment().charFormat().toImageFormat()
        assert fmt.verticalAlignment() == QTextCharFormat.AlignMiddle
        badge = document.resource(QTextDocument.ImageResource, QUrl(fmt.name()))
        assert badge.devicePixelRatioF() == dpr
        assert abs(badge.width() - fmt.width() * dpr) <= 1
        assert abs(badge.height() - fmt.height() * dpr) <= 1
        block = block.next()
    original = panel._images['medal:不醒9|15|#184f48']
    other = _medal_chip('不醒91', '5', '#184f48', 17, font_family=panel._font_family, dpr=dpr)
    assert original.toImage() != other.toImage(), 'A name ending in a digit must be distinct from its level'
    for size in (13, 20):
        def chip(name, level):
            return _medal_chip(name, level, '#399bd2', size, font_family=panel._font_family, dpr=dpr)

        reference = chip('笨奶笨', '29').deviceIndependentSize()
        assert 3 < reference.width() / reference.height() < 4, reference
        assert chip('绿冻', '29').width() < chip('笨奶笨', '29').width()
        assert chip('笨奶笨', '').width() < chip('笨奶笨', '9').width() < chip('笨奶笨', '29').width()
        assert chip('很长很长的牌名甲', '31').toImage() == chip('很长很长的牌名乙', '31').toImage()
        assert chip('很长很长的牌名甲', '31').toImage() != chip('很长很长的牌名甲', '32').toImage()
    medal_count = len(panel._images)
    new_dpr = 2 if dpr != 2 else 1.5
    with patch.object(panel.body.viewport(), 'devicePixelRatioF', return_value=new_dpr):
        app.sendEvent(panel, QEvent(QEvent.DevicePixelRatioChange))
        app.processEvents()
        for url, badge in panel._images.items():
            assert badge.devicePixelRatioF() == new_dpr
            assert document.resource(QTextDocument.ImageResource, QUrl(url)).devicePixelRatioF() == new_dpr
    assert len(panel._images) == medal_count and document.blockCount() == len(MEDALS)
    check_bilibili_palette(panel)
    if args.snapshot is not None:
        app.processEvents()
        assert panel.grab().save(str(args.snapshot))
    panel.close()
    print(f'PASS: compact, content-sized fan medals with distinct levels and DPI-matched text at {dpr:g}×')


if __name__ == '__main__':
    main()
