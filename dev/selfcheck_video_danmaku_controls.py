"""画面弹幕观看浮层、全屏连续性、完整字形边界的离线回归。"""
import os
from pathlib import Path
import sys
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ["DDM_NO_SAVE"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QPoint, QThread, QThreadPool, QTimer, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QWidget
from ddm import config, theme
from ddm.app import MainWindow
from ddm.danmaku_lifecycle import DanmakuLifecycle
from ddm.widgets import Tile
from selfcheck_video_danmaku import Client, Snapshot
from dev.selfcheck_video_danmaku import wait_comment_raster


def progress(overlay, comment):
    return (overlay.width() - comment.x) / (
        overlay.width() + comment.image.width() / comment.image.devicePixelRatioF())


def check_text_style(overlay):
    overlay.apply_settings(dict(config.DEFAULT_SETTINGS, video_danmaku_scale=False))
    for color in (QColor("#ffffff"), QColor("#ff6699")):
        image = overlay._render_text("对吧，可爱吧？gyp", color).toImage()
        pixels = [image.pixelColor(x, y) for y in range(image.height())
                  for x in range(image.width())]
        assert any(pixel.alpha() > 240 and
                   max(abs(pixel.red() - color.red()), abs(pixel.green() - color.green()),
                       abs(pixel.blue() - color.blue())) < 8 for pixel in pixels), \
            "弹幕必须保留明亮字芯及平台指定的文字颜色"
        assert not any(pixel.alpha() >= 32 and
                       max(abs(pixel.red() - color.red()), abs(pixel.green() - color.green()),
                           abs(pixel.blue() - color.blue())) > 8 for pixel in pixels), \
            "默认弹幕不应带有黑色描边或阴影"
    print("PASS: bright white/colored text retains its color without a black outline or shadow")


def check_outline(overlay):
    class TrackPainter(QPainter):
        calls = 0

        def strokePath(self, *args):
            TrackPainter.calls += 1
            return super().strokePath(*args)

    overlay.apply_settings(dict(config.DEFAULT_SETTINGS, video_danmaku_scale=False,
                                video_danmaku_outline_width=4))
    with patch('ddm.danmaku_raster.QPainter', TrackPainter):
        overlay._render_text('滚动弹幕测试复杂中文描边', QColor('#ffffff'))
    assert TrackPainter.calls == 0, 'Avoid stroking a whole comment as one complex vector path'
    from ddm.danmaku_raster import CommentRaster
    for scale in (1, 1.5, 2, 3):
        renderer = CommentRaster(overlay._font(), 4, scale, 900, {})
        mask = QImage(41, 41, QImage.Format_ARGB32_Premultiplied)
        mask.setDevicePixelRatio(scale)
        mask.fill(Qt.transparent)
        mask.setPixelColor(20, 20, QColor('#ff77bb'))
        renderer._expand_outline(mask)
        radius = round(4 * scale)
        assert mask.pixelColor(20 + radius, 20) == QColor(Qt.black)
        assert mask.pixelColor(20 + radius + 1, 20).alpha() == 0
        assert mask.pixelColor(20, 20 - radius) == QColor(Qt.black)
        assert mask.pixelColor(20 - radius, 20 - radius).alpha() == 0

    emote = QPixmap(24, 24)
    emote.fill(QColor("#28d17c"))
    url = "https://example.invalid/outline-emote.png"
    overlay._images[url] = emote.toImage()
    for runs in ([("描边 gyp", "")], [("描边 gyp", ""), ("[emoji]", url)]):
        counts = []
        for width in (1, 2, 6):
            overlay.apply_settings(dict(config.DEFAULT_SETTINGS, video_danmaku_scale=False,
                                        video_danmaku_outline_width=width))
            image = overlay._render_content("描边 gyp", QColor("#ff77bb"), runs).toImage()
            pixels = [image.pixelColor(x, y) for y in range(image.height())
                      for x in range(image.width())]
            counts.append(sum(p.alpha() > 200 and max(p.red(), p.green(), p.blue()) < 15
                              for p in pixels))
            assert any(p.alpha() > 220 and p.red() > 200 and p.blue() > 150 for p in pixels)
            if len(runs) > 1:
                assert any(p.alpha() > 220 and p.green() > 180 and p.red() < 70 for p in pixels)
            assert all(image.pixelColor(x, y).alpha() == 0
                       for x in range(image.width()) for y in (0, image.height() - 1))
            assert all(image.pixelColor(x, y).alpha() == 0
                       for y in range(image.height()) for x in (0, image.width() - 1))
        assert 0 < counts[0] < counts[1] < counts[2], counts
    emote.fill(QColor(40, 209, 124, 128))
    overlay._images[url] = emote.toImage()
    image = overlay._render_content("描边", QColor("#ff77bb"),
                                    [("描边", ""), ("[emoji]", url)]).toImage()
    greens = [image.pixelColor(x, y) for y in range(image.height())
              for x in range(image.width())
              if image.pixelColor(x, y).green() > 180 and image.pixelColor(x, y).red() < 70]
    alphas = sorted(pixel.alpha() for pixel in greens)
    assert alphas and 125 <= alphas[len(alphas) // 2] <= 130, \
        "描边不能让半透明表情被重复绘制而加深"
    overlay.apply_settings(dict(config.DEFAULT_SETTINGS, video_danmaku_scale=False))
    print("PASS: adjustable black outlines preserve text/emote colors and glyph padding")


def check_raster_failure(app, overlay):
    from ddm import danmaku_raster as raster

    disconnects, errors, notices = [], [], []

    class TrackedHandler(raster.InlineImageHandler):
        def disconnectNotify(self, signal):
            disconnects.append(bytes(signal.name()))
            super().disconnectNotify(signal)

    def notify(message, *, kind):
        notices.append((message, kind, QThread.currentThread()))

    url = 'local-outline-emote'
    emote = QImage(20, 20, QImage.Format_ARGB32_Premultiplied)
    emote.fill(QColor(40, 209, 124, 128))
    overlay._images[url] = emote
    overlay.apply_settings(dict(config.DEFAULT_SETTINGS, video_danmaku_scale=False,
                                video_danmaku_outline_width=3))
    rich = dict(text='弹幕😀[图]', emoticons={'[图]': url})
    with patch.object(raster, 'InlineImageHandler', TrackedHandler), \
            patch.object(overlay.window(), '_show_notice', notify, create=True), \
            patch.object(sys, 'excepthook', lambda kind, *_: errors.append(kind)):
        overlay.clear()
        assert overlay.add_event(rich)
        wait_comment_raster(app, overlay)
        assert overlay.comments and not notices
        assert not disconnects, 'Layout teardown must not call Python while holding the Qt connection lock'
        with patch.object(raster.CommentRaster, '_expand_outline', side_effect=RuntimeError('test')):
            overlay.clear()
            assert overlay.add_event(rich)
            wait_comment_raster(app, overlay)
            assert QThreadPool.globalInstance().waitForDone(3000)
            assert not errors and not disconnects and not overlay._pending_comments

        raster._outline_modules.cache_clear()
        try:
            with patch.dict(sys.modules, cv2=None):
                delivered = []
                for event in (rich, dict(text='后续文字'), rich):
                    overlay.clear()
                    assert overlay.add_event(event)
                    QTimer.singleShot(0, lambda: delivered.append(True))
                    wait_comment_raster(app, overlay)
                    comment, = overlay.comments
                    reference = overlay._comment_renderer()
                    reference.outline = 0
                    assert comment.image.toImage() == reference._render_content(
                        comment.text, comment.color, comment.runs, comment.self_sent)
                assert len(delivered) == 3 and not errors and not disconnects
                assert overlay.settings['video_danmaku_outline_width'] == 3
                (message, kind, thread), = notices
                assert 'cv2' in message and '描边' in message and kind == 'warning' and thread == app.thread()
        finally:
            raster._outline_modules.cache_clear()
            overlay.clear()
    print('PASS: worker cleanup, missing OpenCV, one GUI warning and continued text/emote delivery')


def check_text(app):
    tile = Tile({"room_id": "1", "live": True})
    tile.resize(900, 540)
    tile.show()
    app.processEvents()
    overlay = tile.video_danmaku
    tile.set_video_active(True)
    tile.danmaku_button.setChecked(True)
    try:
        check_text_style(overlay)
        check_outline(overlay)
        check_raster_failure(app, overlay)
        for size in (12, 28, 48, 64):
            overlay.apply_settings(dict(config.DEFAULT_SETTINGS, video_danmaku_size=size,
                                        video_danmaku_scale=False))
            for text in ("虞出 合成大西瓜", "gypjq 吃西瓜", "这是默认字体的完整下沿"):
                overlay.clear()
                assert overlay.add_event({"text": text})
                wait_comment_raster(QApplication.instance(), overlay)
                image = overlay.comments[0].image.toImage()
                points = [(x, y) for y in range(image.height()) for x in range(image.width())
                          if image.pixelColor(x, y).alpha()]
                assert points
                assert min(x for x, y in points) >= 2
                assert min(y for x, y in points) >= 2
                assert max(x for x, y in points) < image.width() - 2
                assert max(y for x, y in points) < image.height() - 2, (size, text)
        overlay.set_paused(True)
        comment = overlay.comments[0]
        comment.x = 80
        before = progress(overlay, comment)
        image_key = comment.image.cacheKey()
        with patch.object(overlay, '_prune_lanes', wraps=overlay._prune_lanes) as prune:
            overlay.apply_settings(dict(overlay.settings, video_danmaku_opacity=25))
            prune.assert_not_called()
        assert overlay.comments == [comment] and comment.image.cacheKey() == image_key
        assert abs(progress(overlay, comment) - before) < 1e-6
        speed = comment.speed
        overlay.apply_settings(dict(overlay.settings, video_danmaku_speed=200))
        assert abs(comment.speed - speed * 2) < 1e-6
        overlay.apply_settings(dict(overlay.settings, video_danmaku_size=32))
        assert comment.image.cacheKey() != image_key
        assert abs(progress(overlay, comment) - before) < 1e-6
        tile.hide()
        tile.resize(1600, 900)
        tile.show()
        app.processEvents()
        assert overlay.comments == [comment] and abs(progress(overlay, comment) - before) < 1e-6, \
            (len(overlay.comments), before, progress(overlay, comment), overlay.size(), comment.x)
        assert not overlay.timer.isActive(), "暂停中的弹幕在缩放或重新显示时仍应暂停"
        tile.set_room({"room_id": "2", "live": True})
        assert not overlay.comments
    finally:
        tile.close()
    print("PASS: default CJK/descenders have padding, live changes retain progress and pixmaps, hide/resize retains paused comments")


def check_controls(app):
    rooms = [{"room_id": str(i), "uname": str(i), "live": True} for i in (1001, 1002)]
    with patch("ddm.app.DanmakuClient", Client), patch("ddm.app.SuperChatSnapshot", Snapshot), \
            patch.object(MainWindow, "start_tile"), \
            patch.object(MainWindow, "refresh_status"), patch.object(MainWindow, "refresh_stats"):
        window = MainWindow(rooms, [dict(room) for room in rooms], layout_id="1x2",
                            state={"plugins_enabled": []})
        window.resize(1200, 760)
        window.show()
        app.processEvents()
        first, second = window.wall.tiles
        try:
            for tile in window.wall.tiles:
                tile.set_video_active(True)
                tile.danmaku_button.setChecked(True)
                assert tile.video_danmaku.add_event({"text": "全屏切换时继续滚动"})
                wait_comment_raster(QApplication.instance(), tile.video_danmaku)
                tile.video_danmaku.set_paused(True)
            overlay = first.video_danmaku
            comment = overlay.comments[0]
            comment.x = 50
            before = progress(overlay, comment)
            QTest.mouseClick(first.danmaku_settings_button, Qt.LeftButton)
            app.processEvents()
            menu = first.danmaku_settings_menu
            assert menu.isVisible() and QApplication.activePopupWidget() is menu
            assert menu.geometry().bottom() < first.danmaku_settings_button.mapToGlobal(QPoint()).y()
            slider = menu.controls["video_danmaku_size"]
            slider.setFocus()
            QTest.keyClick(slider, Qt.Key_Right)
            assert window.settings["video_danmaku_size"] == config.DEFAULT_SETTINGS["video_danmaku_size"] + 1
            with patch.object(window, 'apply_danmaku_settings', wraps=window.apply_danmaku_settings) as refresh:
                for key, value in (("video_danmaku_area", 25), ("video_danmaku_opacity", 45),
                                   ("video_danmaku_speed", 150), ("video_danmaku_size", 28),
                                   ("video_danmaku_outline_width", 2), ("video_danmaku_outline_width", 0)):
                    menu.controls[key].setValue(value)
                    assert window.settings[key] == overlay.settings[key] == value
                    assert second.video_danmaku.settings[key] == value
                    assert second.danmaku_settings_menu.controls[key].value() == value
                    assert window.current_state()['settings'][key] == value
                refresh.assert_not_called()
                first.video_danmaku.superChatSettingsChanged.emit({'super_chat_position': [0.0, 1.0]})
                refresh.assert_called_once_with()
            assert window.current_state()['settings']['super_chat_position'] == [0.0, 1.0]
            assert second.video_danmaku.settings['super_chat_position'] == [0.0, 1.0]
            assert not any(key.startswith('super_chat_') for key in menu.controls)
            assert not hasattr(menu, 'super_chat') and not hasattr(menu, 'color_mode')
            assert not any('SC' in action.text() for action in menu.actions())
            grid = menu.independent.parentWidget().layout()
            assert grid.getItemPosition(grid.indexOf(menu.independent))[0] > grid.getItemPosition(grid.indexOf(menu.scale))[0]
            QTest.mouseClick(menu.scale, Qt.LeftButton, pos=QPoint(8, menu.scale.height() // 2))
            assert window.settings["video_danmaku_scale"] is False
            assert second.video_danmaku.settings["video_danmaku_scale"] is False
            width_slider = menu.controls["video_danmaku_outline_width"]
            assert width_slider.minimum() == 0 and width_slider.isEnabled()
            assert width_slider.value() == 0
            assert not hasattr(menu, "outline"), "描边只保留从零开始的宽度滑条"
            image_key = comment.image.cacheKey()
            for width in (1, 6, 2, 0):
                width_slider.setValue(width)
                assert window.settings["video_danmaku_outline_width"] == width
                assert second.video_danmaku.settings["video_danmaku_outline_width"] == width
                assert window.current_state()["settings"]["video_danmaku_outline_width"] == width
                assert second.danmaku_settings_menu.controls["video_danmaku_outline_width"].value() == width
                assert bool(overlay.outline_width()) == bool(width)
            assert comment.image.cacheKey() != image_key
            assert "video_danmaku_outline" not in window.current_state()["settings"]
            assert overlay.comments == [comment] and abs(progress(overlay, comment) - before) < 1e-6
            assert window._save_timer.isActive()
            assert window.current_state()["settings"]["video_danmaku_opacity"] == 45
            QTest.keyClick(menu, Qt.Key_Escape)
            assert not menu.isVisible()
            QTest.mouseClick(first.danmaku_settings_button, Qt.LeftButton)
            assert menu.labels["video_danmaku_opacity"].text() == "45%"
            # Dragging updates the whole wall, even when another tile owns the menu.
            for key, values in (('video_danmaku_size', (30, 42, 34)), ('video_danmaku_outline_width', (2, 5, 3))):
                slider = menu.controls[key]
                slider.setSliderDown(True)
                visible_height = second.video_danmaku.lane_height()
                with patch.object(overlay, '_render_content', wraps=overlay._render_content) as paint, \
                        patch.object(second.video_danmaku, '_render_content',
                                     wraps=second.video_danmaku._render_content) as peer_paint:
                    for value in values:
                        with patch.object(overlay, '_apply_layered') as layer, \
                                patch.object(overlay, '_resize_comments') as resize:
                            slider.setValue(value)
                            layer.assert_not_called()
                            resize.assert_not_called()
                        for video in (overlay, second.video_danmaku):
                            assert video._comment_resize_timer.interval() > 0, f'Coalesce {key} on all tiles'
                            video._queue_comment_raster()  # A late image callback must not force a repaint.
                            assert video._comment_raster_job is None
                        app.processEvents()
                    if key == 'video_danmaku_outline_width':
                        peer = second.video_danmaku
                        peer.set_paused(False)
                        assert peer.lane_height() == visible_height, 'New messages must use the visible lanes'
                        assert peer.add_event({'text': '拖动期间进场'})
                        assert peer._comment_resize_timer.isActive() and peer._comment_resize_timer.interval() > 0
                        assert [row[2] for row in peer._comment_raster_job.rows] == ['拖动期间进场']
                        wait_comment_raster(app, peer)
                        peer.set_paused(True)
                        assert len(peer.comments) == 2 and peer.lane_height() != visible_height
                    for video in (overlay, second.video_danmaku):
                        wait_comment_raster(app, video)
                        for item in video.comments:
                            assert item.raster_key == video._comment_renderer().key(
                                item.text, item.color, item.runs, item.self_sent)
                    slider.setSliderDown(False)
                    paint.assert_not_called()
                    peer_paint.assert_not_called()
            menu.hide()
            for tile in (first, second):
                video = tile.video_danmaku
                wait_comment_raster(app, video)
                item = video.comments[0]
                assert item.image.toImage() == video._render_content(
                    item.text, item.color, item.runs, item.self_sent).toImage()
            assert abs(progress(overlay, comment) - before) < 1e-6
            with patch.object(window, "open_settings") as advanced:
                menu.actions()[-1].trigger()
                advanced.assert_called_once_with("danmaku")
            def inspect_settings(dialog):
                assert dialog.nav.currentRow() == dialog.PAGE_INDEX['danmaku']
                assert dialog.stack.currentWidget() is dialog.danmaku_page
                assert not dialog.danmaku_page.float_send_bar.isChecked()
                return QDialog.Rejected
            with patch("ddm.app.SettingsDialog.exec", inspect_settings):
                assert window.open_settings("danmaku") is False
            window._on_fullscreen(first)
            app.processEvents()
            assert overlay.comments == [comment] and abs(progress(overlay, comment) - before) < 1e-6
            first.set_fullscreen_controls_hidden(True)
            assert overlay.comments == [comment] and not overlay.timer.isActive()
            first.set_fullscreen_controls_hidden(False)
            QTest.mouseClick(first.danmaku_settings_button, Qt.LeftButton)
            assert menu.isVisible(), "全屏时仍可打开右下角观看设置"
            menu.hide()
            window._exit_fullscreen()
            app.processEvents()
            assert overlay.comments == [comment] and abs(progress(overlay, comment) - before) < 1e-6
        finally:
            window._tray.request_exit()
    # 最窄格子保留输入空间，观看设置可从右键菜单打开；宽格保留齿轮。
    tile = Tile({"room_id": "1", "live": True})
    tile.show()
    try:
        for width in (200, 220, 240, 260, 280, 300, 320, 360, 420, 900):
            tile.resize(width, 540)
            tile.set_recording_state("record")
            tile.set_recording_elapsed("12:34:56")
            app.processEvents()
            controls = [tile.pause_button, tile.volume_button, tile.volume_slider,
                        tile.volume_label, tile.danmaku_button, tile.danmaku_settings_button,
                        tile.recording_button, tile.recording_time, tile.fullscreen_button]
            visible = [w for w in controls if w.isVisible()]
            if width >= 300:
                assert tile.danmaku_settings_button.isVisible()
            else:
                menu = tile.build_menu()
                action = next((a for a in menu.actions() if a.text() == "弹幕观看设置…"), None)
                assert action is not None, "窄格隐藏齿轮后仍需可用的观看设置入口"
                action.trigger()
                # The menu action posts a zero timer. Let native popup events settle.
                QTest.qWait(20)
                assert tile.danmaku_settings_menu.isVisible()
                assert tile.danmaku_settings_menu.controls["video_danmaku_size"].isEnabled()
                tile.danmaku_settings_menu.hide()
                menu.deleteLater()
            assert all(w.x() >= 0 and w.geometry().right() < tile.bottom.width() for w in visible), width
            assert all(a.geometry().right() < b.geometry().left() for a, b in zip(visible, visible[1:])), \
                (width, [w.geometry() for w in visible])
    finally:
        tile.close()
    print("PASS: real popup/keyboard/checkbox, shared settings/save, advanced link, fullscreen continuity and narrow controls")


def check_overlay_mask(app):
    tile = Tile({"room_id": "1", "uname": "Mask regression", "live": True})
    tile.setAttribute(Qt.WA_ShowWithoutActivating)
    tile.move(-10000, -10000)
    tile.resize(900, 540)
    tile.show()
    app.processEvents()
    overlay = tile.video_danmaku
    layer = MagicMock()
    overlay._quick_layer, overlay._quick_group = layer, 1
    overlay._quick_mask_signature = None
    try:
        tile.set_controls_visible(True)
        image = layer.set_group_mask.call_args.args[1]
        origin = tile.controls.pos() - overlay.pos()
        button_point = origin + tile.reload_button.geometry().center()
        scale = image.devicePixelRatioF()
        alpha = lambda image, point: image.pixelColor(round(point.x() * scale),
                                                     round(point.y() * scale)).alpha()
        assert alpha(image, button_point) == 0
        for light in (False, True):
            with patch.object(theme, 'is_light', return_value=light):
                tile._update_quick_danmaku_mask()
                image = layer.set_group_mask.call_args.args[1]
                for widget in (tile.stream_badge, tile.title_badge, tile.reload_button):
                    assert widget.isVisible()
                    edge = 1 if widget is tile.stream_badge else widget.width() - 2
                    corner = overlay.mapFromGlobal(widget.mapToGlobal(QPoint(edge, 1)))
                    center = overlay.mapFromGlobal(widget.mapToGlobal(widget.rect().center()))
                    assert alpha(image, center) == 0
                    assert alpha(image, corner) == 255, ("弹幕应能经过顶部浮标与按钮的透明圆角",
                                                         type(widget).__name__, light)
                title = tile.title_badge
                old_right = overlay.mapFromGlobal(title.mapToGlobal(QPoint(title.width() - 10,
                                                                           title.height() // 2)))
                tile.set_uname_title("A", "")
                short = layer.set_group_mask.call_args.args[1]
                assert alpha(short, old_right) == 255, "标题缩短后弹幕不能沿用旧遮罩"
                tile.set_uname_title("Mask regression", "Changing the title while comments scroll")
                long = layer.set_group_mask.call_args.args[1]
                corner = overlay.mapFromGlobal(title.mapToGlobal(QPoint(title.width() - 2, 1)))
                center = overlay.mapFromGlobal(title.mapToGlobal(title.rect().center()))
                assert alpha(long, corner) == 255
                assert alpha(long, center) == 0
        # Hiding controls does not change the cached video geometry.
        tile.set_controls_visible(False)
        hidden = layer.set_group_mask.call_args.args[1]
        for point in (QPoint(10, 10), QPoint(overlay.width() - 11, 10)):
            assert alpha(hidden, point) == 255, '透明圆角补边不能挖掉12像素方块弹幕'
        assert alpha(hidden, QPoint(0, 0)) == 0, '视频外侧仍应保留圆角裁切'
        assert alpha(hidden, button_point) == 255, ("收起悬浮条后必须恢复弹幕遮罩",
            button_point, overlay.size(), tile.controls.isVisible(),
            overlay._quick_mask_signature, alpha(hidden, button_point))
        for _ in range(3):
            tile.set_controls_visible(True)
            image = layer.set_group_mask.call_args.args[1]
            gap = origin + QPoint(tile.quality_button.geometry().right() + 2,
                                  tile.reload_button.geometry().center().y())
            assert not tile.controls.mask().contains(gap - origin)
            assert alpha(image, gap) == 255, "按钮之间的透明间隙不能裁掉弹幕"
            tile.set_controls_visible(False)
            assert alpha(layer.set_group_mask.call_args.args[1], button_point) == 255
        tile.settings = {'windowed_transparent_controls': True}
        tile.set_uname_title('MMMMMMMM', '')
        tile.set_controls_visible(True)
        image = layer.set_group_mask.call_args.args[1]
        title = tile.title_badge
        title_origin = overlay.mapFromGlobal(title.mapToGlobal(QPoint()))
        material = 255 - theme.VIDEO_CONTROL_BACKING[-1]
        assert alpha(image, title_origin + QPoint(title.width() // 2, 3)) == material
        assert alpha(image, title_origin + QPoint(title.width() - 2, 1)) == 255
        # At least some of the opaque glyph strokes still cover the comments.
        assert min(alpha(image, title_origin + QPoint(x, y))
                   for x in range(10, title.width() - 10) for y in range(5, title.height() - 4)) < material
        tile.set_uname_title('WWWWWWWW', '')
        assert layer.set_group_mask.call_args.args[1] != image, 'Glyph coverage must follow title changes'
        tile.room['live_start_ts'] = 3600
        tile._elapsed_timer.start()
        with patch('ddm.tile_state.time.time', return_value=7200):
            tile._refresh_elapsed()
        assert tile.time_badge.isVisible()
        time_origin = overlay.mapFromGlobal(tile.time_badge.mapToGlobal(QPoint()))
        width = tile.time_badge.width()
        image = layer.set_group_mask.call_args.args[1]
        assert alpha(image, time_origin + QPoint(width // 2, 3)) == 255 - theme.VIDEO_CONTROL_BACKING[-1]
        with patch('ddm.tile_state.time.time', return_value=10800):
            tile._refresh_elapsed()
        assert tile.time_badge.width() == width, 'This check needs equally wide timestamps'
        assert layer.set_group_mask.call_args.args[1] != image, 'Equal-width time changes must refresh the glyph mask'
    finally:
        overlay._quick_layer, overlay._quick_group = None, None
        tile.close()
    print("PASS: hover mask restores after hide and preserves transparent control gaps")


def check_native_transparent_top_controls(app, *, fullscreen=False):
    if app.platformName() != 'windows':
        return
    import ctypes
    from ctypes import wintypes
    from ddm.video_danmaku_quick import QuickDanmakuLayer

    owner = QWidget(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
    owner.setAttribute(Qt.WA_ShowWithoutActivating)
    owner.setGeometry(-10000, -10000, 900, 540)
    owner.settings = {'windowed_transparent_controls': True}
    tile = Tile({'room_id': '1', 'uname': 'Scrolling text', 'live': True}, owner)
    tile.resize(owner.size())
    tile.setProperty('fullscreen', fullscreen)
    owner.show()
    tile.set_video_active(True)
    tile.set_controls_visible(True)
    tile._control_hover_timer.stop()
    layer = QuickDanmakuLayer(tile)
    overlay = tile.video_danmaku
    overlay._quick_requested = True
    overlay.attach_quick_layer(layer)
    group = overlay._quick_group
    tile._update_quick_danmaku_mask()
    try:
        point = tile.reload_button.mapToGlobal(tile.reload_button.rect().center())
        origin = overlay.mapFromGlobal(point)
        texture = QImage(overlay.width(), 24, QImage.Format_ARGB32_Premultiplied)
        texture.fill(Qt.red)
        layer.add(group, texture, 0, origin.y() - 12, texture.width(), texture.height())
        for _ in range(12):
            app.processEvents()
            time.sleep(.01)
        tile._control_hover_timer.stop()
        assert tile.controls.isVisible() and layer.window.isVisible()
        layer.raise_()
        user32 = ctypes.windll.user32
        user32.GetWindow.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetWindow.restype = wintypes.HWND
        button_hwnd = int(tile.controls.winId())
        above = user32.GetWindow(int(layer.window.winId()), 3)  # GW_HWNDPREV
        while above and above != button_hwnd:
            above = user32.GetWindow(above, 3)
        assert above == button_hwnd, 'The native button window must stay above the comments'
        layer_point = tile.mapFromGlobal(point)
        assert layer.window.mask().contains(layer_point), 'The button rectangle must allow comments through'
        frame = layer.window.grabWindow()
        scale = layer.window.devicePixelRatio()
        assert not frame.isNull()
        def frame_alpha(point):
            return frame.pixelColor(round(point.x() * scale), round(point.y() * scale)).alpha()

        button_alpha = frame_alpha(layer_point)
        assert button_alpha > 150
        title = tile.title_badge
        tint_point = tile.mapFromGlobal(title.mapToGlobal(QPoint(title.width() // 2, 3)))
        tint_alpha = frame_alpha(tint_point)
        assert 0 < tint_alpha < button_alpha, ('Quick must render through the title tint',
                                                tint_point, layer_point, tint_alpha, button_alpha)
    finally:
        overlay._quick_layer = overlay._quick_group = None
        # Disconnect render pacing before Qt waits for its render thread.
        layer.window.hide()
        layer.window.close()
        owner.close()
    print(f'PASS: native top buttons stay above live Quick pixels (fullscreen={fullscreen})')


def check_outline_migration(app):
    cases = [({}, 0), ({"video_danmaku_outline_width": 0}, 0),
             ({"video_danmaku_outline_width": 4}, 4),
             ({"video_danmaku_outline": False, "video_danmaku_outline_width": 4}, 0),
             ({"video_danmaku_outline": True, "video_danmaku_outline_width": 3}, 3),
             ({"video_danmaku_outline": True}, 2)]
    with patch("ddm.app.DanmakuClient", Client), patch("ddm.app.SuperChatSnapshot", Snapshot), \
            patch.object(MainWindow, "start_tile"), \
            patch.object(MainWindow, "refresh_status"), patch.object(MainWindow, "refresh_stats"):
        for settings, expected in cases:
            window = MainWindow([], [], state={"plugins_enabled": [], "settings": settings})
            try:
                saved = window.current_state()["settings"]
                assert saved["video_danmaku_outline_width"] == expected, (settings, saved)
                assert "video_danmaku_outline" not in saved
            finally:
                window._tray.request_exit()
                app.processEvents()
    print("PASS: outline settings migrate the legacy toggle and preserve zero on reload")


def check_independent_settings(app):
    rooms = [dict(room_id=str(i), uname=str(i), live=True) for i in (1001, 1002)]
    with patch('ddm.app.DanmakuClient', Client), patch('ddm.app.SuperChatSnapshot', Snapshot), \
            patch.object(MainWindow, 'start_tile'), patch.object(MainWindow, 'refresh_status'), \
            patch.object(MainWindow, 'refresh_stats'):
        window = MainWindow(rooms, [*rooms, {}], layout_id='2x2', state={'plugins_enabled': []})
        window.resize(1100, 760)
        window.show()
        app.processEvents()
        first, second, empty = window.wall.tiles[:3]
        menu = first.danmaku_settings_menu
        try:
            assert first.video_danmaku_overrides is None and not menu.independent.isChecked()
            second.danmaku_settings_menu.controls['video_danmaku_size'].setValue(31)
            menu.independent.click()
            initial = dict(first.video_danmaku_overrides)
            assert initial == {k: window.settings[k] for k in config.VIDEO_DANMAKU_SETTING_KEYS}
            first.set_video_active(True)
            first.danmaku_button.setChecked(True)
            overlay = first.video_danmaku
            assert overlay.add_event({'text': 'Independent text', 'color': '#0000ff'})
            wait_comment_raster(app, overlay)
            overlay.set_paused(True)
            comment = overlay.comments[0]
            comment.x = 80
            before = progress(overlay, comment)
            with patch.object(window, 'apply_danmaku_settings', wraps=window.apply_danmaku_settings) as refresh:
                menu.controls['video_danmaku_area'].setValue(65)
                assert overlay.settings['video_danmaku_area'] == 65
                assert second.video_danmaku.settings['video_danmaku_area'] == initial['video_danmaku_area']
                refresh.assert_not_called()
            local = dict(video_danmaku_size=42, video_danmaku_speed=170,
                         video_danmaku_opacity=33, video_danmaku_area=70,
                         video_danmaku_outline_width=3, video_danmaku_scale=False,
                         video_danmaku_color_mode='custom', video_danmaku_color='#ff0000')
            for key, value in local.items():
                if key in menu.controls:
                    menu.controls[key].setValue(value)
                elif key == 'video_danmaku_scale':
                    menu.scale.click()
                elif key == 'video_danmaku_color_mode':
                    continue  # Selecting the color enables it without a separate mode control.
                else:
                    menu._select_color(QColor(value))
            expected = {**initial, **local}
            assert first.video_danmaku_overrides == expected
            assert {k: window.settings[k] for k in config.VIDEO_DANMAKU_SETTING_KEYS} == initial
            latest = dict(video_danmaku_size=24, video_danmaku_speed=60,
                          video_danmaku_opacity=90, video_danmaku_area=20,
                          video_danmaku_outline_width=1, video_danmaku_scale=True,
                          video_danmaku_color_mode='custom', video_danmaku_color='#0000ff',
                          danmaku_font=theme.danmaku_font_family(), super_chat_opacity=45,
                          super_chat_enabled=False, super_chat_scale=145)
            second._change_video_danmaku_settings(latest)
            assert all(first.video_danmaku.settings[k] == v for k, v in expected.items())
            assert all(second.video_danmaku.settings[k] == v for k, v in latest.items())
            wait_comment_raster(app, overlay)
            assert overlay.comments == [comment] and abs(progress(overlay, comment) - before) < 1e-6
            image = comment.image.toImage()
            assert any(pixel.alpha() > 220 and pixel.red() > 240 and pixel.green() < 10 and pixel.blue() < 10
                       for y in range(image.height()) for x in range(image.width())
                       for pixel in (image.pixelColor(x, y),)), 'Global blue must not repaint an independent red comment'
            assert menu.controls['video_danmaku_size'].value() == 42
            assert first.video_danmaku.settings['super_chat_opacity'] == 45
            assert first.video_danmaku.settings['super_chat_enabled'] is False
            window._on_video_danmaku_settings_changed({'super_chat_scale': 120})
            assert window.settings['super_chat_scale'] == second.video_danmaku.settings['super_chat_scale'] == 120
            assert 'super_chat_scale' not in first.video_danmaku_overrides
            from ddm.ui import ColorDialog
            menu.color_button.click()
            picker = next(p for p in first.findChildren(ColorDialog) if p.isVisible())
            picker.setCurrentColor(QColor('#ee2211'))
            picker.accept()
            expected['video_danmaku_color'] = '#ee2211'
            assert first.video_danmaku_overrides['video_danmaku_color'] == '#ee2211'
            assert window.settings['video_danmaku_color'] == '#0000ff'
            assert second.video_danmaku.settings['video_danmaku_color'] == '#0000ff'
            # Fullscreen and popup reopening must keep the local scope.
            window._on_fullscreen(first)
            app.processEvents()
            menu.open_at(first.danmaku_settings_button, first.video_danmaku.settings)
            assert menu.independent.isChecked()
            menu.controls['video_danmaku_size'].setValue(43)
            menu.hide()
            window._exit_fullscreen()
            app.processEvents()
            expected['video_danmaku_size'] = 43
            assert window.settings['video_danmaku_size'] == 24
            empty.danmaku_settings_menu.independent.click()
            empty.danmaku_settings_menu.controls['video_danmaku_size'].setValue(36)
            saved = window.current_state()
            saved['plugins_enabled'] = []
            assert saved['wall'][0]['video_danmaku_overrides'] == expected
            assert saved['wall'][2]['room_id'] == ''
            assert saved['wall'][2]['video_danmaku_overrides']['video_danmaku_size'] == 36
            # Slot appearance stays at its position when native tiles swap.
            window.players.update({first: MagicMock(), second: MagicMock()})
            assert window._hot_swap(first, second)
            assert window.wall.tiles[0] is second and second.video_danmaku_overrides == expected
            assert first.video_danmaku_overrides is None
            assert second.video_danmaku.settings['video_danmaku_size'] == 43
            second.set_room(dict(room_id='1003', live=True))
            second.set_room(None)
            assert second.video_danmaku_overrides == expected, 'Replacing/clearing a room keeps slot settings'
            second.danmaku_settings_menu.independent.click()
            assert second.video_danmaku_overrides is None
            assert window.current_state()['wall'][0]['video_danmaku_overrides'] is None
            assert all(second.video_danmaku.settings[k] == window.settings[k]
                       for k in config.VIDEO_DANMAKU_SETTING_KEYS)
            second.danmaku_settings_menu.independent.click()
            assert second.video_danmaku_overrides['video_danmaku_size'] == 24
            assert window._save_timer.isActive()
        finally:
            window._tray.request_exit()
        sidebar, wall = config.build_rooms(saved)
        reloaded = MainWindow(sidebar, wall, layout_id='2x2', state=saved)
        try:
            restored, following, restored_empty = reloaded.wall.tiles[:3]
            assert restored.video_danmaku_overrides == expected
            assert following.video_danmaku_overrides is None
            assert restored_empty.video_danmaku_overrides['video_danmaku_size'] == 36
            assert restored.danmaku_settings_menu.independent.isChecked()
            assert restored.video_danmaku.settings['video_danmaku_size'] == 43
            assert not following.danmaku_settings_menu.independent.isChecked()
            assert config.video_danmaku_overrides({'super_chat_scale': 999}) == {
                k: config.DEFAULT_SETTINGS[k] for k in config.VIDEO_DANMAKU_SETTING_KEYS}
        finally:
            reloaded._tray.request_exit()
    print('PASS: per-slot rolling settings, global isolation, SC scope, fullscreen, swap, empty and reload')


def check_recording_subscriptions():
    panes = MagicMock()
    panes.sources.refresh.return_value = False  # No bound panes changed in this recording fixture.
    panes.rendered.return_value = []
    panes.all_panels.return_value = []
    panes.floating = []
    room = {'room_id': '1001', 'live': True}
    tile = SimpleNamespace(room=room, _player_active=True, isVisible=lambda: True,
                           danmaku_button=SimpleNamespace(isChecked=lambda: False))
    normal = SimpleNamespace(room=room, room_id='1001', recording=True, stopping=False)
    clip = SimpleNamespace(room=room, room_id='1001', wants_danmaku=True, recording=False, stopping=False)
    host = SimpleNamespace(_closing=False, plugins=True, settings=dict(config.DEFAULT_SETTINGS),
        _danmaku_room='', _danmaku_clients={},
        wall=SimpleNamespace(tiles=[tile], pane_danmaku=panes, has_danmaku=False,
                             danmaku=object(), sync_sc_placement=MagicMock()),
        recorder=SimpleNamespace(sessions={'original': normal, 'clip': clip}))
    starts = []

    def subscribe(room_id):
        starts.append(room_id)
        host._danmaku_clients[room_id] = object()

    host._ensure_danmaku_client = subscribe
    host._stop_danmaku_client = host._danmaku_clients.pop
    lifecycle = DanmakuLifecycle(host)
    tile._player_active = False
    lifecycle.capture_changed()
    lifecycle.sync_danmaku()
    assert not starts
    clip.recording = True
    lifecycle.capture_changed()
    assert starts == ['1001']
    lifecycle.sync_danmaku()
    assert starts == ['1001']
    tile.danmaku_button.isChecked = lambda: True
    clip.stopping = True
    lifecycle.capture_changed()
    assert '1001' in host._danmaku_clients
    tile.danmaku_button.isChecked = lambda: False
    lifecycle.sync_danmaku()
    assert not host._danmaku_clients
    tile._player_active = True
    lifecycle.sync_danmaku()
    assert not host._danmaku_clients
    host.settings['bili_activity_alerts'] = True
    lifecycle.sync_danmaku()
    assert lifecycle.alerts_only == {'1001'} and starts == ['1001', '1001']
    clip.stopping = False
    room['supports_live_danmaku'] = False
    lifecycle.capture_changed()
    lifecycle.sync_danmaku()
    assert not host._danmaku_clients and not lifecycle.alerts_only
    assert starts == ['1001', '1001']
    print('PASS: active clip recording shares chat subscriptions and keeps native recordings independent')


def main():
    app = QApplication([])
    app.setStyleSheet(theme.qss())
    check_text(app)
    check_controls(app)
    check_overlay_mask(app)
    check_native_transparent_top_controls(app)
    check_native_transparent_top_controls(app, fullscreen=True)
    check_outline_migration(app)
    check_independent_settings(app)
    check_recording_subscriptions()


if __name__ == "__main__":
    main()
