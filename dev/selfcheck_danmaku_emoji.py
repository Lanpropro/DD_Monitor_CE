"""Offline regression: Bilibili emotes survive parsing and both renderers."""
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("DDM_NO_SAVE", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtCore import QPoint, Qt, QUrl
from PySide6.QtGui import QColor, QFontDatabase, QFontInfo, QFontMetricsF, QPixmap, QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout

from blivedm.models.web import DanmakuMessage
from ddm import theme
from ddm.danmaku import _Handler
from ddm.danmaku_content import content_runs, content_html
from ddm.danmaku_emoticon_preview import DanmakuEmoticonPreview
from ddm.video_danmaku import VideoDanmaku
from ddm.widgets import DanmakuPanel
from dev.selfcheck_video_danmaku import wait_comment_raster


URL = "https://example.invalid/emote.png?a=1&b=2"


def event_for(message):
    events = []
    _Handler(events.append)._on_danmaku(None, message)
    return events[0]


def check_rolling_alignment(families):
    from ddm.danmaku_raster import CommentRaster

    image = QPixmap(40, 40)
    image.fill(QColor("#fc2387"))
    for family in families:
        font = theme.danmaku_font(family, 36)
        for scale in (100, 150, 200):
            renderer = CommentRaster(font, 1, 2, 900, {URL: image.toImage()},
                                     emoticon_scales=(scale, scale))
            for label, url in (("[emoji]", URL), ("😀", "")):
                runs = [("够僵", ""), (label, url)]
                result = renderer._render_content("够僵" + label, QColor("white"), runs, official=True)
                split = round(QFontMetricsF(renderer.font).horizontalAdvance("够僵") + 5)
                dpr = result.devicePixelRatio()

                def bounds(start, end):
                    rows = [y for y in range(result.height()) if any(
                        result.pixelColor(x, y).alpha() > 96 for x in range(start, end))]
                    assert rows
                    return (rows[0] + rows[-1]) / (2 * dpr), (rows[-1] - rows[0] + 1) / dpr

                center, _ = bounds(0, round((split - 2) * dpr))
                icon, height = bounds(round((split + 2) * dpr), result.width())
                assert abs(center - icon) <= 2, (family, scale, label, center, icon)
                if url:
                    assert abs(height - 36 * scale / 100) <= 1, (family, scale, height)


def check_preview_alignment(app):
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    for name in ("seguiemj.ttf", "msyh.ttc", "MiSans-Regular.otf"):
        if (fonts / name).is_file():
            QFontDatabase.addApplicationFont(str(fonts / name))
    families = [family for family in ("Microsoft YaHei UI", "MiSans", "MiSans VF")
                if family in QFontDatabase.families()]
    if not families or "Segoe UI Emoji" not in QFontDatabase.families():
        print("SKIP: Windows chat fonts unavailable for the pixel alignment check")
        return
    check_rolling_alignment(families)
    preview = DanmakuEmoticonPreview()
    preview.resize(500, 340)
    preview.show()
    try:
        for family in families:
            for size, scales in ((17, (150, 200)), (20, (200, 150))):
                preview.apply_style(family, size, emoticon_scales=scales)
                app.processEvents()
                image = preview.body.viewport().grab().toImage()
                dpr = image.devicePixelRatio()
                document = preview.body.document()
                assert QFontInfo(document.defaultFont()).family() == family
                scroll_y = preview.body.verticalScrollBar().value()
                for index in range(3):
                    block = document.findBlockByNumber(index)
                    layout = block.layout()
                    line = layout.lineAt(0)
                    token = [item.fragment() for item in block][-1]
                    token_x = line.cursorToX(token.position() - block.position())[0]
                    split = round((layout.position().x() + token_x) * dpr)
                    bounds = document.documentLayout().blockBoundingRect(block)
                    top = max(0, round((bounds.top() - scroll_y - 7) * dpr))
                    bottom = min(image.height(), round((bounds.bottom() - scroll_y + 5) * dpr))

                    def ink_center(left, right):
                        rows = []
                        for y in range(top, bottom):
                            background = image.pixelColor(image.width() - 3, y).getRgb()[:3]
                            for x in range(left, right):
                                color = image.pixelColor(x, y).getRgb()[:3]
                                if max(abs(a - b) for a, b in zip(color, background)) >= 65:
                                    rows.append(y)
                                    break
                        assert rows, (family, size, index, left, right, top, bottom)
                        return (rows[0] + rows[-1]) / (2 * dpr)

                    text_center = ink_center(split - round(3.5 * size * dpr), split)
                    emoji_center = ink_center(split, split + round(2.3 * size * dpr))
                    assert abs(text_center - emoji_center) <= 1.5, (
                        family, size, scales, index, text_center, emoji_center)
                assert "晚上好！ 😀" in document.toPlainText()
    finally:
        preview.close()
    print("PASS: Unicode emoji and both kinds of image emotes align with chat text:", ", ".join(families))


def main():
    app = QApplication(sys.argv)

    def wait_downloads(owner):
        deadline = time.monotonic() + 5
        while owner.emoticons.pending:
            assert time.monotonic() < deadline
            QTest.qWait(20)

    def wait_raster(overlay):
        deadline = time.monotonic() + 5
        while overlay._comment_raster_job is not None or overlay._comment_resize_timer.isActive():
            assert time.monotonic() < deadline
            QTest.qWait(10)
    app.setStyleSheet(theme.qss())
    check_preview_alignment(app)
    extra = {"emots": {"[emoji]": {"url": URL}, "[bad]": None}}
    text = "前面[emoji]中间[emoji]后面 👨‍👩‍👧‍👦👍🏽 & <tag>"
    for encoded in (extra, json.dumps(extra)):
        message = DanmakuMessage(msg=text, uname="测试", mode_info={"extra": encoded})
        event = event_for(message)
        assert event["emoticons"] == {"[emoji]": URL}
        assert event["bilibili_inline_emoji"]
        assert content_runs(event) == [("前面", ""), ("[emoji]", URL), ("中间", ""),
                                       ("[emoji]", URL), ("后面 👨‍👩‍👧‍👦👍🏽 & <tag>", "")]
    info = [[0, 1, 25, 0xffffff, 0, 0, 0, "", 0, 0, 0, 0, 0, {}, {},
             {"extra": json.dumps(extra)}], text, [1, "测试", 0, 0, 0, 0, 0, ""],
            [], [0, 0, 0, ""], [], 0, 0]
    assert event_for(DanmakuMessage.from_command(info))["emoticons"] == {"[emoji]": URL}
    for malformed in (None, [], "{", "null", '{"emots": []}'):
        event_bad = event_for(DanmakuMessage(msg=text, mode_info={"extra": malformed}))
        assert event_bad["text"] == text and not event_bad["emoticons"]
        assert not event_bad["bilibili_inline_emoji"]
    for encoded in ({"url": URL, "emoticon_unique": "official_13"},
                    json.dumps({"url": URL, "emoticon_unique": "official_13"})):
        single = event_for(DanmakuMessage(msg="[emoji]", dm_type=1, emoticon_options=encoded))
        assert content_runs(single) == [("[emoji]", URL)]
        assert single["dm_type"] == 1 and single["emoticon_unique"] == "official_13"
    assert content_runs({"text": "😀👍🏽👨‍👩‍👧‍👦"}) == [("😀👍🏽👨‍👩‍👧‍👦", "")]

    # Use a non-square image to verify that both renderers preserve its full aspect ratio.
    pixmap = QPixmap(80, 40)
    pixmap.fill(QColor("#fc2387"))
    images = {URL: pixmap.toImage()}
    rendered = content_html(content_runs(event), images, 24)
    assert rendered.count("<img") == 2 and "[emoji]" not in rendered
    assert 'width="48" height="24"' in rendered
    assert "&amp;" in rendered and "&lt;tag&gt;" in rendered
    assert "[emoji]" in content_html(content_runs(event), {}, 24)

    host = QWidget()
    layout = QVBoxLayout(host)
    panel = DanmakuPanel()
    overlay = VideoDanmaku()
    overlay.setMinimumHeight(180)
    overlay.set_native_video(False)
    layout.addWidget(panel)
    layout.addWidget(overlay)
    host.resize(900, 600)
    host.show()
    overlay.apply_settings({"video_danmaku_scale": False, "video_danmaku_size": 28,
                            "video_danmaku_area": 100})
    overlay.set_enabled(True)
    overlay.set_active(True)
    app.processEvents()
    try:
        with patch.object(panel, "_ensure_emoticon"), patch.object(overlay, "_ensure_emoticon"):
            panel.add_event(event)
            assert "[emoji]" in panel.body.toPlainText()
            panel._on_emoticon_loaded(URL, pixmap)
            QTest.qWait(40)
            assert "[emoji]" not in panel.body.toPlainText()
            assert panel.body.toHtml().count("<img") == 2
            assert "👨‍👩‍👧‍👦👍🏽" in panel.body.toPlainText()
            panel.add_event(single)
            assert "[emoji]" not in panel.body.toPlainText()
            resource = panel.body.document().resource(QTextDocument.ImageResource, QUrl(URL))
            assert resource is not None and not resource.isNull()

            panel.clear()
            first, second, late = (f"https://example.invalid/{name}.png"
                                   for name in ("first", "second", "late"))
            panel.add_events({"text": f"message {index}" + ("[a][b]" if index < 18 else ""),
                              "emoticons": {"[a]": first, "[b]": second}}
                             for index in range(90))
            app.processEvents()
            bar = panel.body.verticalScrollBar()
            bar.setValue(bar.maximum() // 2)
            panel._on_user_scroll()
            point = QPoint(5, 6)
            anchor = panel.body.cursorForPosition(point)
            anchor_text = anchor.block().text()
            anchor_y = panel.body.cursorRect(anchor).y()
            with patch.object(panel, "_block_html", wraps=panel._block_html) as format_block:
                panel._on_emoticon_loaded(first, pixmap)
                panel._on_emoticon_loaded(second, pixmap)
                deadline = time.monotonic() + 2
                while panel.document_control._emoticon_refresh.isActive():
                    assert time.monotonic() < deadline
                    QTest.qWait(10)
                assert format_block.call_count == 18, "Each affected block should be rebuilt once"
            assert panel.body.toHtml().count("<img") == 36
            assert panel.body.document().blockCount() == 90
            current = panel.body.cursorForPosition(point)
            assert current.block().text() == anchor_text
            assert abs(panel.body.cursorRect(current).y() - anchor_y) <= 1

            panel.add_event({"text": "[late]", "emoticon": late})
            panel._on_emoticon_loaded(late, pixmap)
            assert panel.document_control._emoticon_refresh.isActive()
            panel.clear()
            panel.add_message("new room", "no old images")
            QTest.qWait(40)
            assert panel.body.toPlainText() == "new room：no old images"
            assert not panel.document_control._emoticon_refresh.isActive()

            assert overlay.add_event(single)
            wait_comment_raster(QApplication.instance(), overlay)
            comment = overlay.comments[0]
            before = comment.image.toImage()
            with patch.object(overlay, '_render_content', side_effect=AssertionError('Emoticon callbacks must not rasterize on GUI')):
                overlay._on_emoticon_loaded(URL, pixmap)
            wait_raster(overlay)
            assert len(overlay.comments) == 1 and comment.image.toImage() != before
            assert comment.image.width() > comment.image.height()
            assert any(comment.image.toImage().pixelColor(x, y).name() == "#fc2387"
                       for x in range(comment.image.width()) for y in range(comment.image.height()))
            loaded_size = comment.image.size()
            overlay.apply_settings(dict(overlay.settings, video_danmaku_size=40))
            assert comment.image.width() > loaded_size.width()
            overlay.clear()
            assert overlay.add_event(event)
            wait_comment_raster(QApplication.instance(), overlay)
            assert overlay.comments[0].runs == content_runs(event)
            overlay.clear()
            overlay._on_emoticon_loaded(URL, pixmap)
            assert not overlay.comments, "Late image loads must not resurrect cleared comments"
            assert overlay.add_event({"text": "😀👍🏽👨‍👩‍👧‍👦"})
            wait_comment_raster(QApplication.instance(), overlay)
            assert not overlay.comments[0].image.isNull()
            overlay.clear()
            overlay.apply_settings(dict(overlay.settings, video_danmaku_size=28))
            assert overlay.add_event(single)
            wait_comment_raster(QApplication.instance(), overlay)
            assert overlay.add_event({"text": "Unicode 😀👍🏽👨‍👩‍👧‍👦"})
            wait_comment_raster(QApplication.instance(), overlay)
            assert overlay.add_event(event)
            wait_comment_raster(QApplication.instance(), overlay)
            for comment in overlay.comments:
                comment.x = 30
            app.processEvents()
            output = Path(__file__).resolve().parent.parent / "work" / "emoji-preview.png"
            output.parent.mkdir(exist_ok=True)
            assert host.grab().save(str(output))

            overlay.clear()
            inline = {"text": "[emoji]", "emoticons": {"[emoji]": URL}}
            sticker = {"text": "[emoji]", "emoticon": URL}
            dog = event_for(DanmakuMessage(msg="[dog]", mode_info={"extra": {"emots": {"[dog]": {"url": URL}}}}))
            panel.clear()
            panel.add_events((sticker, inline, dog))
            panel.apply_style("", 20, emoticon_scales=(50, 150))
            assert panel.body.toHtml().count('width="20"') == 2
            assert panel.body.toHtml().count('width="60"') == 1
            overlay.apply_settings(dict(overlay.settings, danmaku_emoticon_scales_linked=False))
            assert overlay.add_event(inline) and overlay.add_event(dog)
            wait_comment_raster(app, overlay)
            inline_comment, dog_comment = overlay.comments
            default_size = inline_comment.image.size()
            image = overlay._comment_renderer()._render_content(sticker["text"], QColor("white"),
                                                                 content_runs(sticker))
            assert dog_comment.image.size() == image.size() == default_size
            sticker_rows = sum(any(image.pixelColor(x, y).name() == "#fc2387"
                                   for x in range(image.width())) for y in range(image.height()))
            assert abs(sticker_rows / image.devicePixelRatio() - overlay.font_pixels()) <= 1
            lane_height = overlay.lane_height()
            overlay.apply_settings(dict(overlay.settings, danmaku_official_emoticon_scale=150))
            larger_size = dog_comment.image.size()
            assert larger_size.width() > default_size.width()
            assert inline_comment.image.size() == default_size
            assert overlay.lane_height() > lane_height
            overlay.apply_settings(dict(overlay.settings, danmaku_emoticon_scale=50))
            assert inline_comment.image.width() < default_size.width()
            image = overlay._comment_renderer()._render_content(sticker["text"], QColor("white"),
                                                                 content_runs(sticker))
            assert image.size() == inline_comment.image.size()
            assert dog_comment.image.size() == larger_size
            overlay.clear()
            assert overlay.add_event(single)
            overlay.apply_settings(dict(overlay.settings, danmaku_official_emoticon_scale=100))
            wait_comment_raster(app, overlay)
            assert overlay.comments[0].image.size() == default_size

            unicode_text = "A😀👍🏽👨‍👩‍👧‍👦🇭🇰1️⃣☀️☀︎B"
            unicode_runs = content_runs({"text": unicode_text})
            markup = content_html(unicode_runs, {}, 24, emoji_pixels=36)
            assert markup.count('font-size:36px') == 1
            assert '>😀👍🏽👨‍👩‍👧‍👦🇭🇰1️⃣☀️</span>☀︎B' in markup
            overlay.clear()
            assert overlay.add_event({"text": unicode_text})
            wait_comment_raster(app, overlay)
            unicode_comment = overlay.comments[0]
            original_size = unicode_comment.image.size()
            overlay.apply_settings(dict(overlay.settings, danmaku_emoticon_scale=80))
            assert unicode_comment.image.size() == original_size
            overlay.apply_settings(dict(overlay.settings, danmaku_official_emoticon_scale=175))
            assert unicode_comment.image.width() > original_size.width()
            overlay.apply_settings(dict(overlay.settings, danmaku_emoticon_scale=200,
                                        danmaku_official_emoticon_scale=200))
            mixed_text = "A[emoji]😀"
            mixed_runs = content_runs({"text": mixed_text, "emoticons": {"[emoji]": URL}})
            mixed_image = overlay._comment_renderer()._render_content(mixed_text, QColor("white"), mixed_runs)
            assert mixed_image.height() / mixed_image.devicePixelRatio() <= overlay.lane_height()
            overlay.apply_settings(dict(overlay.settings, danmaku_emoticon_scale=400,
                                        danmaku_official_emoticon_scale=75, danmaku_emoticon_scales_linked=True))
            renderer = overlay._comment_renderer()
            assert renderer._image_heights == (112, 112)
            assert overlay.settings["danmaku_official_emoticon_scale"] == 75
            overlay.apply_settings(dict(overlay.settings, danmaku_emoticon_scales_linked=False))
            assert overlay._comment_renderer()._image_heights == (112, 21)
            overlay.apply_settings(dict(overlay.settings, video_danmaku_area=40,
                                        danmaku_emoticon_scales_linked=True))
            renderer = overlay._comment_renderer()
            assert overlay.lane_count() >= 1
            assert overlay.lane_height() <= overlay.height() * 40 // 100
            assert renderer._image_heights[0] == renderer._image_heights[1] < 112
        # Exercise both real worker paths without network, including retry after failure.
        failed = "https://example.invalid/retry.png"
        for result in (None, pixmap.toImage()):
            with patch("ddm.images.load_chat_image", return_value=result):
                overlay._ensure_emoticon(failed)
                panel._ensure_emoticon(failed)
                wait_downloads(overlay)
                wait_downloads(panel.document_control)
                assert (failed in overlay._images) == (result is not None)
                assert (failed in panel._images) == (result is not None)
    finally:
        host.close()
    print("PASS: parser, Unicode, inline/single emotes, fallback, HTML escaping, both views, resize and clear")


if __name__ == "__main__":
    main()
