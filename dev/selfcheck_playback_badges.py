"""Offline playback badge state, painting and ownership checks; no player or network."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QMovie, QPainter
from PySide6.QtWidgets import QApplication, QWidget
from ddm import theme
from ddm.playback_badges import StreamBadge, TimeBadge, TitleBadge, LoadingIndicator, PauseIndicator


class PlaybackBadgeTests(unittest.TestCase):
    def test_standalone_import_and_legacy_exports(self):
        import subprocess
        result = subprocess.run([sys.executable, '-c',
            "import sys; import ddm.playback_badges; "
            "assert not {'ddm.widgets', 'ddm.player', 'ddm.app'} & sys.modules.keys()"],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        from ddm import playback_badges, widgets
        for name in ('StreamBadge', 'TimeBadge', 'TitleBadge', 'LoadingIndicator', 'LoadingLabel',
                     'BADGE_HEIGHT', 'HOLE_SIZE', 'HOLE_MARGIN', 'ASSETS_DIR', '_badge_font'):
            self.assertIs(getattr(widgets, name), getattr(playback_badges, name))

    def setUp(self):
        self.owner = QWidget()
        self.addCleanup(self.owner.close)
        self.addCleanup(self.owner.deleteLater)

    def test_live_offline_and_compact_states(self):
        badge = StreamBadge(self.owner)
        badge.set_state(True, '123456 viewers')
        full = badge.width()
        self.assertEqual(badge.full_width(), full)
        badge.set_compact(True)
        self.assertLess(badge.width(), full)
        badge.set_compact(False)
        self.assertEqual(badge.width(), full)
        badge.set_offline()
        self.assertEqual(badge._text(), '已下播')
        badge.set_state(False)
        self.assertEqual(badge._text(), '未开播')
        self.assertFalse(badge.offline)
        self.assertIs(badge.parent(), self.owner)

    def test_title_and_time_fit_and_paint_in_both_themes(self):
        title, clock = TitleBadge(self.owner), TimeBadge(self.owner)
        title.set_max_width(180)
        title.set_text('很长的主播名字' * 4, '直播间标题' * 20)
        self.assertLessEqual(title.width(), 180)
        self.assertLess(len(title._name_text), len(title.uname))
        clock.set_text('123:45:56')
        self.assertEqual(clock.text, '123:45:56')
        for mode in ('dark', 'light'):
            theme.apply(mode)
            for badge in (title, clock, StreamBadge(self.owner)):
                for scale in (1, 1.5, 2):
                    image = QImage(round(badge.width() * scale), round(badge.height() * scale),
                                   QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(scale)
                    image.fill(Qt.transparent)
                    painter = QPainter(image)
                    badge.paint_badge(painter)
                    painter.end()
                    self.assertGreater(image.pixelColor(image.width() // 2, image.height() // 2).alpha(), 0)
                    self.assertEqual(image.pixelColor(0, 0).alpha(), 0)

    def test_top_badge_tints_follow_controls_and_emphasize_title(self):
        stream, title, clock = StreamBadge(self.owner), TitleBadge(self.owner), TimeBadge(self.owner)
        stream.set_state(True, '294')
        title.set_text('主播', '直播标题')
        clock.set_text('0:12:03')
        for mode in ('dark', 'light'):
            theme.apply(mode)
            for transparent in (True, False, True):
                for badge in (stream, title, clock):
                    badge.setProperty('transparentPlaybackBadge', transparent)
                    image = QImage(badge.size(), QImage.Format_ARGB32_Premultiplied)
                    image.fill(Qt.transparent)
                    with QPainter(image) as painter:
                        badge._render_badge(painter)
                    tint = image.pixelColor(image.width() // 2, 3)
                    alpha = 150 if badge is title else theme.VIDEO_CONTROL_BACKING[3]
                    self.assertEqual(tint.alpha(), alpha if transparent else 255)
                    self.assertEqual(image.pixelColor(0, 0).alpha(), 0)

    def test_native_title_uses_only_layered_upload_and_keeps_snapshots(self):
        from unittest.mock import patch
        from PySide6.QtTest import QTest
        from ddm.tile_widgets import Tile

        if QApplication.platformName() != 'windows':
            self.skipTest('Windows per-pixel alpha')
        self.owner.setWindowFlags(Qt.Tool | Qt.FramelessWindowHint | Qt.WindowDoesNotAcceptFocus)
        self.owner.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner.setGeometry(-10000, -10000, 620, 340)
        self.owner.settings = {'windowed_transparent_controls': True}
        tile = Tile({'room_id': '1001', 'live': False, 'uname': 'Offline room',
                     'title': 'Previous title'}, self.owner)
        tile.resize(self.owner.size())
        self.owner.show()
        tile.set_controls_visible(True)
        tile._control_hover_timer.stop()
        badge = tile.title_badge
        self.assertTrue(badge.property('transparentPlaybackBadge'))
        self.assertTrue(tile.cover.isVisible())
        self.assertTrue(badge.isVisible())
        QTest.qWait(25)

        rail = tile.info_rail
        handle = rail.internalWinId()
        self.assertTrue(handle)
        backing_paints = []
        render = badge._render_badge

        def observe(painter):
            if painter.paintEngine().paintDevice() is rail.backingStore().paintDevice():
                backing_paints.append(type(badge).__name__)
            render(painter)

        def check_upload(part):
            rail._alpha_uploaded = False
            with patch.object(rail, '_copy_layered_pixels', wraps=rail._copy_layered_pixels) as upload:
                part.repaint()
                QTest.qWait(20)
            self.assertTrue(rail._alpha_uploaded, type(part).__name__)
            self.assertEqual(rail.internalWinId(), handle)
            self.assertEqual(rail._layered_hwnd, handle)
            self.assertIs(part.parentWidget(), rail)
            # Check the section in the actual shared bitmap as well as its own grab.
            image = upload.call_args.args[0]
            scale = image.devicePixelRatio()
            left, right = round(part.x() * scale), round((part.x() + part.width()) * scale)
            self.assertEqual(image.pixelColor((left + right) // 2, round((part.y() + 3) * scale)).alpha(),
                             theme.VIDEO_CONTROL_BACKING[3])
            y = round((part.y() + part.height() / 2) * scale)
            self.assertTrue(any(image.pixelColor(x, y).alpha() > theme.VIDEO_CONTROL_BACKING[3]
                                for x in range(left, right)))

        with patch.object(badge, '_render_badge', side_effect=observe):
            for active, name, new in ((False, '主播A', '未开播时更新标题'),
                                      (True, '主播B', '直播中更新标题'),
                                      (False, '主播B', '短标题')):
                tile.set_live(active, '532' if active else '')
                tile.set_video_active(active)
                self.assertEqual(tile.cover.isVisible(), not active)
                tile.set_uname_title(name, new)
                self.assertTrue(badge.isVisible())
                check_upload(badge)
                image = badge.grab().toImage()
                self.assertTrue(image.hasAlphaChannel())
                self.assertEqual(image.pixelColor(image.width() - 1, 0).alpha(), 0)
                self.assertTrue(any(image.pixelColor(x, image.height() // 2).alpha() > 118
                                    for x in range(image.width())))
        tile.room['live_start_ts'] = 3600
        tile.set_live(True, '294')
        tile.set_video_active(True)
        with patch('ddm.tile_state.time.time', return_value=4323):
            tile.start_elapsed_timer()
        tile.set_controls_visible(True)
        tile._control_hover_timer.stop()
        for badge in (tile.stream_badge, tile.time_badge):
            self.assertTrue(badge.isVisible(), type(badge).__name__)
            self.assertTrue(badge.property('transparentPlaybackBadge'))
            render = badge._render_badge
            with patch.object(badge, '_render_badge', side_effect=observe):
                for viewers, elapsed in (('294', '0:12:03'), ('272', '0:12:04')):
                    tile.stream_badge.set_state(True, viewers)
                    tile.time_badge.set_text(elapsed)
                    check_upload(badge)
                    image = badge.grab().toImage()
                    self.assertEqual(image.pixelColor(0, 0).alpha(),
                                     0 if badge is tile.time_badge else theme.VIDEO_CONTROL_BACKING[3])
                    self.assertEqual(image.pixelColor(image.width() // 2, 3).alpha(),
                                     theme.VIDEO_CONTROL_BACKING[3])
        self.assertEqual(backing_paints, [])
        for part in rail.sections:
            self.assertFalse(part.testAttribute(Qt.WA_NativeWindow))
            self.assertFalse(part.internalWinId())

    def test_loading_movie_and_text_only_keep_owner_and_stop(self):
        for icon in (True, False):
            badge = LoadingIndicator(self.owner, text='连接中…', icon=icon)
            self.assertIs(badge.parent(), self.owner)
            badge.start()
            self.assertFalse(badge.isHidden())
            if icon:
                self.assertTrue(badge._movie.isValid(), 'Bundled loading.gif must resolve after extraction')
                self.assertEqual(badge._movie.state(), QMovie.Running)
            else:
                self.assertIsNone(badge._movie)
            badge.stop()
            self.assertTrue(badge.isHidden())
            if icon:
                self.assertEqual(badge._movie.state(), QMovie.NotRunning)

    def test_loading_feedback_can_show_two_lines_and_restore_connection_text(self):
        badge = LoadingIndicator(self.owner)
        original = badge.natural_size()
        badge.start()
        badge.set_text('断流，10 秒后重连（第 2 次）\n网络连接异常，请检查网络或代理')
        self.assertGreaterEqual(badge.natural_size().height(), original.height())
        self.assertGreaterEqual(badge._text.height(), 2 * badge._text.fontMetrics().height())
        self.assertEqual(badge._movie.state(), QMovie.Running)
        badge.set_presentation_scale(.6)
        self.assertEqual(badge.height(), round(badge.natural_size().height() * .6))
        badge.set_text('连接中…')
        badge.set_presentation_scale(1)
        self.assertEqual(badge.natural_size(), original)
        badge.stop()

    def test_ad_wait_replaces_connection_and_clears_on_room_change(self):
        from PySide6.QtCore import QSize
        from ddm.tile_widgets import Tile

        theme.apply('dark')
        tile = Tile({'room_id': 'tencent_video:1', 'platform': 'tencent_video', 'live': True}, self.owner)
        tile.resize(390, 226)
        tile.set_status('连接中…', detail='较长的连接诊断提示' * 10)
        badge = tile.spinner
        self.assertEqual(badge._movie.state(), QMovie.Running)
        tile.state_control.set_ad_waiting(True)
        self.assertEqual(badge.size(), QSize(128, 46))
        self.assertLessEqual(abs(badge.geometry().center().x() - tile.video.geometry().center().x()), 2)
        self.assertEqual(badge._movie.state(), QMovie.NotRunning)
        self.assertFalse(badge._ad_icon.isNull())
        for mode in ('dark', 'light'):
            theme.apply(mode)
            image = QImage(badge.size(), QImage.Format_ARGB32_Premultiplied)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            badge._render_badge(painter)
            painter.end()
            self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
            self.assertGreater(image.pixelColor(28, 23).alpha(), 205)

        tile.state_control.set_ad_waiting(False)
        self.assertEqual(badge._movie.state(), QMovie.Running)
        self.assertGreater(badge.natural_size().width(), 128)
        tile.state_control.set_ad_waiting(True)
        tile.set_room(None)
        self.assertFalse(badge.ad_waiting)
        self.assertTrue(badge.isHidden())

    def test_ad_countdown_fits_both_lines_and_clears_after_wait_or_room_change(self):
        from PySide6.QtGui import QFontMetrics
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': 'tencent_video:1', 'platform': 'tencent_video', 'live': True}, self.owner)
        tile.resize(390, 226)
        badge = tile.spinner
        state = tile.state_control
        state.set_ad_waiting(True)
        unknown = badge.natural_size()
        state.set_ad_remaining(100)
        counted = badge.natural_size()
        self.assertGreater(counted.width(), unknown.width())
        self.assertEqual(counted.height(), unknown.height())
        for seconds in (100, 18, 9, 0):
            state.set_ad_remaining(seconds)
            self.assertTrue(badge.ad_waiting)
            self.assertEqual(badge.ad_remaining, seconds)
            self.assertEqual(badge._ad_detail_text(), f'其实是广告 · 剩 {seconds} 秒')
            self.assertEqual(badge.natural_size(), counted)
            metrics = QFontMetrics(badge._ad_detail_font())
            self.assertLessEqual(metrics.horizontalAdvance(badge._ad_detail_text()), counted.width() - 68)
            self.assertLessEqual(abs(badge.geometry().center().x() - tile.video.geometry().center().x()), 2)
        for scale in (.6, 1, 1.5):
            badge.set_presentation_scale(scale)
            self.assertEqual(badge.width(), round(counted.width() * scale))
            self.assertEqual(badge.height(), round(counted.height() * scale))
        state.set_ad_remaining(None)
        self.assertEqual(badge._ad_detail_text(), '其实是广告')
        self.assertEqual(badge.natural_size(), unknown)
        state.set_ad_remaining(7)
        state.set_ad_waiting(False)
        state.set_ad_remaining(6)
        self.assertIsNone(badge.ad_remaining)
        state.set_ad_waiting(True)
        self.assertEqual(badge.natural_size(), unknown)
        state.set_ad_remaining(25)
        tile.set_room(None)
        self.assertFalse(badge.ad_waiting)
        self.assertIsNone(badge.ad_remaining)

    def test_pause_indicator_is_static_accessible_and_mouse_transparent(self):
        from PySide6.QtWidgets import QLabel
        badge = PauseIndicator(self.owner)
        self.assertEqual(badge.accessibleName(), '已暂停')
        self.assertTrue(badge.testAttribute(Qt.WA_TransparentForMouseEvents))
        self.assertEqual(badge.findChildren(QLabel), [])
        badge.start()
        self.assertFalse(badge.isHidden())
        for mode in ('dark', 'light'):
            theme.apply(mode)
            for dpi in (1, 1.5, 2):
                image = QImage(round(48 * dpi), round(48 * dpi), QImage.Format_ARGB32_Premultiplied)
                image.setDevicePixelRatio(dpi)
                image.fill(Qt.transparent)
                painter = QPainter(image)
                badge._render_badge(painter)
                painter.end()
                self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                self.assertGreater(image.pixelColor(round(18 * dpi), round(24 * dpi)).alpha(), 0)
        badge.stop()
        self.assertTrue(badge.isHidden())

    def test_current_ad_plays_only_after_click_and_follows_the_tile(self):
        from unittest.mock import patch
        from PySide6.QtMultimedia import QMediaPlayer
        from PySide6.QtTest import QTest
        from ddm.tile_widgets import Tile

        tile = Tile({'room_id': 'tencent_video:1', 'platform': 'tencent_video', 'live': True}, self.owner)
        tile.resize(390, 226)
        state = tile.state_control
        source = {'url': 'https://media.invalid/ad1.mp4', 'position': 2.5}
        state.set_ad_media(source)
        self.assertIsNone(state.ad_preview)
        state.set_ad_waiting(True)
        state.set_ad_media({'url': 'file:///private', 'position': 1})
        self.assertIsNone(state.ad_preview)
        with patch.object(QMediaPlayer, 'setSource') as loaded, patch.object(QMediaPlayer, 'play'), \
                patch.object(QMediaPlayer, 'isSeekable', return_value=True), \
                patch.object(QMediaPlayer, 'setPosition') as seek:
            state.set_ad_media(source)
            preview = state.ad_preview
            self.assertIsNone(preview.player)
            self.assertFalse(preview.button.isHidden())
            self.assertEqual(preview.button.text(), '正常播放')
            self.assertLessEqual(preview.button.height(), 26)
            self.assertLessEqual(preview.button.width(), 70)
            self.assertGreaterEqual(preview.button.width(), preview.button.fontMetrics().horizontalAdvance('正常播放') + 16)
            loaded.assert_not_called()
            self.assertGreater(preview.button.y(), tile.spinner.geometry().bottom())
            self.assertTrue(tile.video.geometry().contains(preview.button.geometry()))
            QTest.mouseClick(preview.button, Qt.LeftButton)
            player = preview.player
            self.assertIsNotNone(player)
            self.assertTrue(preview.audio.isMuted())
            player.mediaStatusChanged.emit(QMediaPlayer.LoadedMedia)
            seek.assert_called_once_with(2500)
            state.set_ad_media(dict(source, position=3.5))
            self.assertIs(preview.player, player)
            self.assertEqual(loaded.call_count, 1)
            state.set_volume(25)
            self.assertAlmostEqual(preview.audio.volume(), .25)
            self.assertFalse(preview.audio.isMuted())
            state.set_muted(True)
            self.assertTrue(preview.audio.isMuted())
            state.set_ad_media(dict(source, url='https://media.invalid/ad2.mp4', position=0))
            self.assertIsNot(preview.player, player)
            self.assertEqual(loaded.call_count, 2)
            state.set_ad_media(None)
            self.assertIsNone(preview.player)
            self.assertTrue(preview.button.isHidden())
            state.set_ad_media(source)
            self.assertEqual(loaded.call_count, 3)
            tile.set_room(None)
            self.assertIsNone(state.ad_preview)
            self.assertIsNone(preview.player)
            self.assertTrue(preview.button.isHidden())

    def test_loading_uniform_scale_keeps_animation_and_restores_normal_size(self):
        for icon in (True, False):
            badge = LoadingIndicator(self.owner, icon=icon)
            badge.start()
            normal = badge.size()
            self.assertEqual(normal, badge.natural_size())
            badge.set_presentation_scale(.75)
            self.assertEqual(badge.width(), round(normal.width() * .75))
            self.assertEqual(badge.height(), round(normal.height() * .75))
            badge.start()
            self.assertEqual(badge._presentation_scale, .75)
            badge.adjustSize()
            self.assertEqual(badge.size(), badge.sizeHint())
            self.assertEqual(badge.width(), round(normal.width() * .75))
            if icon:
                self.assertEqual(badge._movie.state(), QMovie.Running)
                self.assertEqual(badge._movie.scaledSize().width(), round(32 * .75 * badge.devicePixelRatioF()))
            for mode in ('dark', 'light'):
                theme.apply(mode)
                self.assertEqual(badge._presentation_scale, .75)
                for dpi in (1, 1.5, 2):
                    image = QImage(round(badge.width() * dpi), round(badge.height() * dpi), QImage.Format_ARGB32_Premultiplied)
                    image.setDevicePixelRatio(dpi)
                    image.fill(Qt.transparent)
                    painter = QPainter(image)
                    badge._render_badge(painter)
                    painter.end()
                    self.assertEqual(image.pixelColor(0, 0).alpha(), 0)
                    self.assertGreater(image.pixelColor(image.width() // 2, image.height() // 2).alpha(), 0)
            badge.set_presentation_scale(1)
            self.assertEqual(badge.size(), badge.natural_size())
            self.assertEqual(badge._icon.size().width() if icon else 32, 32)
            badge.stop()


if __name__ == '__main__':
    app = QApplication.instance() or QApplication([])
    unittest.main()
