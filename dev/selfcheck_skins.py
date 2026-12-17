"""Local skin persistence, media playback, ownership and non-interference."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import time
from unittest.mock import Mock, patch
from contextlib import ExitStack
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DDM_NO_SAVE'] = '1'
platform._wmi_query = lambda *a: (_ for _ in ()).throw(OSError('Isolated skin test'))
from PySide6.QtCore import QCoreApplication, QEvent, QMimeData, QPoint, QPointF, QRect, Qt, QUrl
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QFontDatabase, QImage, QLinearGradient, QPaintEvent, QPainter, QRegion
from PySide6.QtMultimedia import QMediaPlayer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea, QWidget
from ddm.continuous_corners import source_stylesheet
from ddm import app as module, config, motion, theme
from ddm.dialogs import SettingsDialog
from ddm.plugins import PluginManager, read_manifest
from ddm.player import TilePlayer
from ddm.recording import ffmpeg_path
from ddm.skins import import_asset, validate_asset
from ddm.skin_settings import PartSettings, SkinSettings, SkinAssetDropArea
from dev.selfcheck_tile_fullscreen import SilentPoller


def check_tile_backdrop_repaint():
    from types import SimpleNamespace
    from ddm import continuous_corners
    from ddm.skin_background import BackgroundLayer
    from ddm.wall_widgets import WallGrid

    app = QApplication([])
    theme.apply('dark')
    app.setStyleSheet(theme.qss())
    theme.set_skin_active(True)
    root = QWidget(None, Qt.Window | Qt.WindowDoesNotAcceptFocus)
    root.setAttribute(Qt.WA_ShowWithoutActivating)
    root.move(-17000, -17000)
    root.resize(1000, 700)
    layer = BackgroundLayer(root, root)
    root.skin_controller = SimpleNamespace(layer=layer)
    layer.image = QImage(300, 150, QImage.Format_RGB32)
    gradient = QLinearGradient(0, 0, 300, 150)
    gradient.setColorAt(0, QColor('#d0965c'))
    gradient.setColorAt(1, QColor('#619bd2'))
    with QPainter(layer.image) as brush:
        brush.fillRect(layer.image.rect(), gradient)
    layer.show()
    rooms = [{'room_id': '1001'}, {}, {}, {}, {'room_id': '1002', 'live': False}, {}]
    wall = WallGrid(rooms, 'corner', root)
    wall.setGeometry(QRect(20, 15, 960, 675))
    root.show()
    QTest.qWait(40)
    try:
        baseline = root.grab().toImage()
        wallpaper = layer.grab().toImage()
        scale = baseline.devicePixelRatio()
        for tile in wall.tiles[3:5]:
            pos = tile.mapTo(root, QPoint())
            left, top = round(pos.x() * scale), round(pos.y() * scale)
            frame = baseline.copy(left, top, round(tile.width() * scale), round(tile.height() * scale))
            frame.setDevicePixelRatio(scale)
            clip = QRegion(QRect(20, 20, 120, 70))
            x, y = round(65 * scale), round(45 * scale)
            expected = frame.pixelColor(x, y)
            underlying = wallpaper.pixelColor(left + x, top + y)
            tint = theme.qcolor(theme.BG).getRgb()[:3]
            for result, base, color in zip(expected.getRgb()[:3], underlying.getRgb()[:3], tint):
                assert abs(result - round(base * .16 + color * .84)) <= 2
            untouched = frame.pixelColor(round(165 * scale), y)

            class TilePainter(QPainter):
                def __init__(self, widget):
                    assert widget is tile
                    super().__init__(frame)
                    self.setClipRegion(clip)

            with patch.object(continuous_corners, 'QPainter', TilePainter):
                for _ in range(3):
                    continuous_corners._filter.eventFilter(tile, QPaintEvent(clip))
                    actual = frame.pixelColor(x, y)
                    assert max(abs(a - b) for a, b in zip(actual.getRgb(), expected.getRgb())) <= 1, (
                        tile.property('empty'), expected.getRgb(), actual.getRgb())
                    assert frame.pixelColor(round(165 * scale), y) == untouched
    finally:
        root.close()
        theme.set_skin_active(False)
    print('PASS: clipped repaints preserve the wallpaper and tint for empty and offline 1+5 tiles')


def check_builtin_only_parts():
    from ddm.skin_parts import configure, resolve_values

    personal = {'buttons.settings': {'builtin': True}, 'layout_menu': {}}
    package = {'buttons.settings': {'light': {'background': '#abcdef'}}}
    with patch.object(theme, 'apply') as refresh:
        try:
            configure({}, personal)
            configure(package, personal)
            refresh.assert_not_called()
            assert resolve_values('buttons.settings', True, personal) == {}

            configure(package, {})
            refresh.assert_called_once_with(theme.mode())
            assert resolve_values('buttons.settings', True, {}) == {'background': '#abcdef'}
            refresh.reset_mock()
            configure(package, personal)
            refresh.assert_called_once_with(theme.mode())
            refresh.reset_mock()
            configure({}, {})
            refresh.assert_not_called()
        finally:
            configure({}, {})


def check_frame_conversion(app):
    import threading
    from types import SimpleNamespace
    from ddm.skins import BackgroundLayer
    root = QWidget()
    root.show()
    layer = BackgroundLayer(root, root)
    layer.path = 'fixture.mp4'
    layer.player = SimpleNamespace(source=lambda: QUrl('file:///fixture.mp4'))
    entered, release = threading.Event(), threading.Event()
    threads = []
    image = QImage(32, 32, QImage.Format_RGB32)
    image.fill(QColor('#426cdb'))
    def convert():
        threads.append(threading.get_ident())
        entered.set()
        release.wait(2)
        return image
    frame = SimpleNamespace(isValid=lambda: True, toImage=convert)
    try:
        layer._frame(frame)
        assert entered.wait(1) and layer._frame_pending
        for _ in range(50):
            layer._frame(frame)
        assert len(threads) == 1 and threads[0] != threading.get_ident(), '转换必须在后台且不能堆积任务'
        layer._generation += 1
        release.set()
        layer._frame_pool.waitForDone()
        app.processEvents()
        assert layer.image is None and not layer._frame_pending, '过期转换结果不能覆盖新源'
        entered.clear()
        release.clear()
        layer._frame(frame)
        assert entered.wait(1)
        newest = image.copy()
        newest.fill(QColor('#905010'))
        dropped = SimpleNamespace(isValid=lambda: True, toImage=Mock())
        layer._frame(dropped)
        layer._frame(SimpleNamespace(isValid=lambda: True, toImage=lambda: newest))
        release.set()
        layer._frame_pool.waitForDone()
        app.processEvents()
        assert layer.image == image
        wait_for(lambda: layer.image == newest and not layer._frame_pending)
        dropped.toImage.assert_not_called()

        layer.image = None
        layer.video_enabled = False
        layer.player.pause = Mock()
        layer._frame(frame)
        layer.player.pause.assert_called_once()
        assert layer.image is None, 'Static playback must pause before conversion completes'
        wait_for(lambda: layer.image == image)
    finally:
        release.set()
        layer._frame_pool.waitForDone()
        layer.player = None
        root.close()


def check_compat_background(app):
    from types import SimpleNamespace
    from ddm.skins import BackgroundLayer
    root = QWidget()
    root.resize(160, 100)
    root.sidebar = SimpleNamespace(scroll=QScrollArea(root), drag_session=SimpleNamespace(active=False))
    layer = BackgroundLayer(root, root)
    root.show()
    layer.show()
    app.processEvents()
    layer.path = 'fixture.mp4'
    layer.player = SimpleNamespace(source=lambda: QUrl('file:///fixture.mp4'))
    image = QImage(200, 100, QImage.Format_RGB32)
    image.fill(QColor('red'))
    frame = SimpleNamespace(isValid=lambda: True, toImage=lambda: image)
    try:
        layer._frame(frame)
        wait_for(lambda: layer.image is not None)
        assert layer._prepared is not None
        assert layer._prepared.size() == root.size() * root.devicePixelRatioF()
        assert layer.image == image, 'Preview needs the original without a second mask'
        cached = layer.grab().toImage()
        layer.mask = 0
        assert layer.grab().toImage() != cached, 'Mask changes must invalidate the cached composite'
        layer.mask = 35
        assert layer.grab().toImage() == cached
        now = time.perf_counter()
        assert layer._frame_rate(now) == 30
        root.sidebar.scroll.verticalScrollBar().setRange(0, 100)
        root.sidebar.scroll.verticalScrollBar().setValue(1)
        assert layer._frame_rate(now) == 15
        root.sidebar.drag_session.active = True
        assert layer._frame_rate(now) == 10
        root.sidebar.drag_session.active = False
        assert layer._frame_rate(now + .2) == 10 and layer._frame_rate(now + .4) == 30
        root._interactive_resize = True
        layer._frame(frame)
        assert not layer._frame_pending and layer._latest_frame is not None
        root._interactive_resize = False
        root._local_settings_dialog = object()
        assert layer._frame_rate(now) == 0
        root._local_settings_dialog = None
        assert layer._frame_rate(now + .1) == 0
        assert layer._frame_rate(now + .5) == 30
        skipped = SimpleNamespace(isValid=lambda: True, toImage=Mock())
        layer._frame(skipped)
        latest = image.copy()
        latest.fill(QColor('blue'))
        layer._frame(SimpleNamespace(isValid=lambda: True, toImage=lambda: latest))
        wait_for(lambda: layer.image == latest)
        skipped.toImage.assert_not_called()
        layer._layout_changed()
        assert layer._frame_rate(time.perf_counter()) == 10
        layer.player = None
        layer.load('')
        assert layer._prepared is None and layer._latest_frame is None and not layer._frame_timer.isActive()
    finally:
        layer._frame_pool.waitForDone()
        layer.player = None
        root.close()


def check_wallpaper_load(app):
    from types import SimpleNamespace
    from ddm.skins import BackgroundLayer
    from ddm.host_mcp import background_state
    root = QWidget()
    root.resize(320, 180)
    layer = BackgroundLayer(root, root)
    root.skin_controller = SimpleNamespace(layer=layer)
    root.show()
    layer.show()
    app.processEvents()
    layer.path = 'fixture.mp4'
    layer.player = SimpleNamespace(source=lambda: QUrl('file:///fixture.mp4'),
                                   play=Mock(), pause=Mock(), isPlaying=lambda: True)
    core = Mock()
    live = SimpleNamespace(player=core, play_session='a', state='playing', paused=False)
    root.players = {0: live}
    image = QImage(200, 100, QImage.Format_RGB32)
    image.fill(QColor('red'))
    frame = SimpleNamespace(isValid=lambda: True, toImage=lambda: image)
    try:
        layer._visibility()
        load = layer._load
        assert load.timer.isActive()
        layer._frame(frame)
        wait_for(lambda: layer.image is not None)
        assert load.drops() == 0
        observers = dict(call.args for call in core.observe_property.call_args_list)
        display = observers['frame-drop-count']
        display('frame-drop-count', 300)
        assert load.drops() == 0
        display('frame-drop-count', 305)
        assert load.drops() == 5 and load.drops() == 0
        display('frame-drop-count', 1)
        assert load.drops() == 0
        live.play_session = 'b'
        display('frame-drop-count', 500)
        assert load.drops() == 0
        assert core.unobserve_property.call_count == 2
        load.sample(35, 0, 0)
        load.sample(20, 0, 0)
        assert load.level == 0, 'One slow second should not cause a quality change'
        load.sample(20, 0, 6)
        load.sample(20, 0, 6)
        assert load.level == 1 and layer._frame_rate(time.perf_counter()) == 15
        load.sample(60, 4, 0)
        assert load.level == 2 and layer._frame_rate(time.perf_counter()) == 8
        layer._frame(frame)
        wait_for(lambda: layer._prepared.width() == round(160 * layer.devicePixelRatioF()))
        assert layer.grab().toImage().pixelColor(1, 1).red() > 100
        held = layer.image
        load.sample(20, 0, 0)
        load.sample(20, 0, 25)
        assert load.level == 2, 'A single spike must not freeze the wallpaper'
        load.sample(20, 0, 25)
        assert load.level == 3 and background_state(root)['load_paused']
        layer.player.pause.assert_called_once()
        skipped = SimpleNamespace(isValid=lambda: True, toImage=Mock())
        layer._frame(skipped)
        skipped.toImage.assert_not_called()
        assert layer.image is held and load.timer.isActive()
        layer.player.play.reset_mock()
        for _ in range(4):
            load.sample(21, 0, 0)
        assert load.level == 3
        load.sample(21, 0, 0)
        layer.player.play.assert_called_once()
        assert load.level == 2
        for _ in range(10):
            load.sample(21, 0, 0)
        assert load.level == 0
        layer.mask = 100
        layer._visibility()
        assert not load.timer.isActive() and core.unobserve_property.call_count == 4
        layer.mask = 35
        layer.video_enabled = False
        layer._visibility()
        assert not load.timer.isActive()
    finally:
        layer._frame_pool.waitForDone()
        layer.player = None
        root.close()


def check_wallpaper_damage(app):
    from types import SimpleNamespace
    from ddm.skins import BackgroundLayer
    root = QWidget()
    root.resize(240, 160)
    layer = BackgroundLayer(root, root)
    cover = QWidget(root)
    cover.setAttribute(Qt.WA_OpaquePaintEvent)
    cover.setGeometry(40, 20, 120, 100)
    cover.setMask(QRegion(cover.rect()) - QRegion(0, 0, 12, 12))
    root.show()
    layer.show()
    app.processEvents()
    layer.path = 'fixture.mp4'
    layer.player = SimpleNamespace(source=lambda: QUrl('file:///fixture.mp4'))
    image = QImage(200, 100, QImage.Format_RGB32)
    image.fill(QColor('red'))
    frame = SimpleNamespace(isValid=lambda: True, toImage=lambda: image)
    try:
        visible = QRegion(layer.rect()) - cover.mask().translated(cover.pos())
        assert layer.visibleRegion() == visible
        with patch.object(layer, 'update', wraps=layer.update) as update:
            layer._frame(frame)
            wait_for(lambda: layer.image is not None)
            update.assert_called_with(visible)
            assert layer._prepared_for[1] == visible
        # A video may move before another frame arrives. Its old footprint must
        # expose the same masked image, including at fractional display scaling.
        cover.hide()
        app.processEvents()
        revealed = layer.grab().toImage()
        scale = layer.devicePixelRatioF()
        assert revealed.pixelColor(round(90*scale), round(60*scale)) == revealed.pixelColor(1, 1)
        cover.clearMask()
        cover.setGeometry(root.rect())
        cover.show()
        app.processEvents()
        assert layer.visibleRegion().isEmpty()
        layer._last_frame = 0  # Exercise occlusion independently of rate limiting.
        skipped = SimpleNamespace(isValid=lambda: True, toImage=Mock())
        layer._frame(skipped)
        assert not layer._frame_pending and not layer._awaiting_paint
        skipped.toImage.assert_not_called()
        green = image.copy()
        green.fill(QColor('green'))
        layer.frameReady.connect(lambda: None)
        layer._frame(SimpleNamespace(isValid=lambda: True, toImage=lambda: green))
        wait_for(lambda: layer.image == green)
        assert layer._prepared is None and not layer._awaiting_paint
        cover.hide()
        blue = image.copy()
        blue.fill(QColor('blue'))
        layer._frame(SimpleNamespace(isValid=lambda: True, toImage=lambda: blue))
        wait_for(lambda: layer.image == blue)
        assert layer.grab().toImage().pixelColor(1, 1) != revealed.pixelColor(1, 1)
    finally:
        layer._frame_pool.waitForDone()
        layer.player = None
        root.close()


def check_fullscreen_background(app):
    from types import SimpleNamespace
    from PySide6.QtCore import QRect
    from ddm.skins import BackgroundLayer
    root = QWidget()
    root.resize(300, 180)
    layer = BackgroundLayer(root, root)
    tile = QWidget(root)
    tile.setGeometry(50, 30, 120, 100)
    tile.video = QWidget(tile)
    tile.video.setGeometry(4, 4, 110, 75)
    output = QRect(5, 5, 80, 60)
    tile.video.exposed_player_rect = lambda: output
    tile.video.setMask(QRegion(QRect(10, 0, 80, 70)))
    root.show()
    app.processEvents()
    tile._player_active = True
    player = SimpleNamespace(_bound_hwnd=int(tile.video.winId()))
    root.players = {tile: player}
    root.wall = SimpleNamespace(fullscreen_tile=None)
    assert not layer._covered_by_video()
    root.wall.fullscreen_tile = tile
    assert not layer._covered_by_video(), 'A partially covered wall still needs its background'
    tile.setGeometry(root.rect())
    tile.video.setGeometry(tile.rect())
    tile.video.exposed_player_rect = tile.video.rect
    assert not layer._covered_by_video(), 'The masked area leaves the wallpaper exposed'
    tile.video.clearMask()
    assert layer._covered_by_video()
    for field in ('hidden', 'inactive', 'detached'):
        tile.setVisible(field != 'hidden')
        tile._player_active = field != 'inactive'
        player._bound_hwnd = 0 if field == 'detached' else int(tile.video.winId())
        assert not layer._covered_by_video(), field
    player._bound_hwnd = int(tile.video.winId())
    layer.player = SimpleNamespace(source=lambda: QUrl('file:///fixture.mp4'))
    layer.path = 'fixture.mp4'
    read = []
    def convert():
        read.append(True)
        return QImage(2, 2, QImage.Format_RGB32)
    frame = SimpleNamespace(isValid=lambda: True, toImage=convert)
    layer._frame(frame)
    assert not layer._frame_pending and not read, 'A fully covered wallpaper must skip conversion'
    layer.frameReady.connect(lambda: None)
    layer._awaiting_paint = True
    stale = SimpleNamespace(isValid=lambda: True, toImage=Mock())
    layer._latest_frame = (layer._generation, stale)
    layer._frame(frame)
    layer._frame_pool.waitForDone()
    app.processEvents()
    assert read, 'The settings preview still needs frames when the video covers the wall'
    assert not layer._frame_pending
    stale.toImage.assert_not_called()
    layer.player = None
    root.close()


def check_parts(app):
    from ddm.skin_parts import validate_parts, values_for, part_for, icon_path
    from ddm.skin_settings import PartSettings
    from ddm.online_ui import ResultNotice
    from PySide6.QtWidgets import QMenu

    def check_scene_background(bar):
        backdrop = QColor('#d123a7')
        image = QImage(bar.size(), QImage.Format_ARGB32_Premultiplied)
        image.fill(backdrop)
        bar.render(image, QPoint(), QRegion(), QWidget.DrawChildren)
        for point in (QPoint(0, 0), QPoint(bar.width() - 1, bar.height() - 1)):
            assert image.pixelColor(point) == backdrop, 'Scene tab strip must expose the page background'

    with tempfile.TemporaryDirectory() as directory, ExitStack() as stack:
        root = Path(directory)
        stack.enter_context(patch.object(config, 'REPO', directory))
        for method in ('start_tile', 'refresh_status', 'refresh_stats', 'refresh_account',
                       'sync_danmaku', 'load_avatars_for', 'load_room_avatars',
                       'load_cached_covers', 'load_cached_avatars', '_check_startup_update'):
            stack.enter_context(patch.object(module.MainWindow, method))
        image = QImage(32, 32, QImage.Format_RGB32)
        image.fill(QColor('#ff8800'))
        source = root/'icon.png'
        image.save(str(source))
        managed = Path(import_asset(source)).relative_to('utils/skins').as_posix()
        parts = {'controls': {'background': '#114455', 'radius': 8},
                 'folders': {'background': '#223366', 'icon': 'icon.png'},
                 'buttons.pause': {'icon': 'icon.png', 'paused': {'icon': 'icon.png'}},
                 'buttons.volume': {'icon': 'icon.png'},
                 'settings': {'background': '#334455'}, 'settings.navigation': {'background': '#223344'},
                 'settings.content': {'background': '#445566'}, 'sidebar': {'background': '#123456'},
                 'menus': {'background': '#225544'}, 'notices': {'background': '#551155'},
                 'dialogs': {'background': '#445522'}}
        from ddm.skin_parts import _validate_image
        _validate_image.cache_clear()
        with patch('ddm.skins.validate_asset', wraps=validate_asset) as decode:
            validate_parts(parts, root)
            validate_parts(parts, root)
            assert decode.call_count == 1, 'unchanged icons must not be decoded again on every mask adjustment'
        for invalid in ({'tile': {'background': '#ffffff'}}, {'controls': {'image': '../icon.png'}},
                        {'controls': {'icon': str(source)}}, {'controls': {'radius': 900}},
                        {'controls': {'background': 'red; border: none'}},
                        {'sidebar': {'foreground': '#ffffff'}}):
            try:
                validate_parts(invalid, root)
            except ValueError:
                pass
            else:
                raise AssertionError(invalid)
        window = module.MainWindow([{'room_id': '1001', 'uname': 'fixture', 'live': False}],
            [], layout_id='1x1', state={'plugins_enabled': [], 'settings': {'auto_update': False}})
        window.resize(1200, 800)
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        window.move(-10000, -10000)
        window.show()
        app.processEvents()
        tile = window.wall.tiles[0]
        folder_id = window.sidebar.create_folder('fixture')
        folder_button = window.sidebar._folder_buttons[folder_id]
        window.set_skin({'skin_background': 'utils/skins/' + managed})
        background = window.skin_controller.layer.path
        untouched = [source_stylesheet(tile.video.styleSheet()), source_stylesheet(tile.stream_badge.styleSheet()), source_stylesheet(tile.title_badge.styleSheet()),
                     source_stylesheet(window.sidebar._items[0].styleSheet())]
        handle = int(tile.video.winId())
        manifest = dict(id='test_parts', name='Parts fixture', description='Offline skin', version='1.0',
                        skin={'version': 2, 'parts': parts})
        archive = root/'pack.zip'
        with zipfile.ZipFile(archive, 'w') as package:
            package.writestr('test_parts/plugin.json', json.dumps(manifest))
            package.writestr('test_parts/plugin.py', 'from ddm.plugins import Plugin\nplugin = Plugin()\n')
            package.write(source, 'test_parts/icon.png')
        manager = PluginManager(window, str(root/'plugins'), enabled=[])
        manager.install_zip(str(archive))
        manager.load()
        window.plugins = manager
        window.refresh_skin()
        try:
            assert window.skin_controller.override['version'] == 2
            assert window.skin_controller.layer.path == background, 'parts-only pack must preserve the personal background'
            assert '#ff114455' in source_stylesheet(tile.bottom.styleSheet())
            assert '#ff123456' in source_stylesheet(window.sidebar.styleSheet())
            assert icon_path(tile.pause_button).endswith('icon.png')
            folder_button.grab()
            folder = window.sidebar.get_folder(folder_id)
            folder['icon'] = {'type': 'builtin', 'name': 'heart', 'color': 'pink'}
            folder_button.refresh_theme()
            individual = folder_button.icon().pixmap(18, 18).toImage()
            theme.apply(theme.mode())
            assert folder_button.icon().pixmap(18, 18).toImage() == individual, 'individual folder icons win over the package'
            folder.pop('icon')
            folder_button.refresh_theme()
            assert not part_for(tile.reload_button), 'top controls are excluded'
            icon_image = tile.pause_button.grab().toImage()
            assert any(icon_image.pixelColor(x, y) == QColor('#ff8800')
                       for x in range(icon_image.width()) for y in range(icon_image.height()))
            tile.volume_button.set_state(False, 40, 4)
            tile.volume_button.grab()
            assert tile.volume_button.audio_channel == 4
            dialog = SettingsDialog(window.settings, window.shortcuts, window, plugin_manager=manager)
            dialog.setAttribute(Qt.WA_ShowWithoutActivating)
            dialog.move(-10000, -10000)
            dialog.show()
            app.processEvents()
            assert '#ff334455' in source_stylesheet(dialog.styleSheet())
            assert '#ff223344' in source_stylesheet(dialog.nav.styleSheet())
            assert '#ff445566' in source_stylesheet(dialog.stack.styleSheet())
            menu = QMenu(window)
            menu.addAction('fixture')
            menu.ensurePolished()
            assert '#ff225544' in source_stylesheet(menu.styleSheet())
            notice = ResultNotice(window)
            notice.grab()
            controls = dialog.appearance_page.skin_settings
            dialog.nav.setCurrentRow(1)
            app.processEvents()
            assert controls.choose.isEnabled() and controls.parts_button.isEnabled()
            assert controls.parts_button.isHidden()
            assert not any(button.isVisible() and '跟随美化包' in button.text()
                           for button in dialog.appearance_page.findChildren(QPushButton))
            appearance = dialog.appearance_page
            embedded = appearance.parts_editor
            assert embedded.isVisible() and embedded.embedded and not embedded.isWindow()
            assert embedded.apply_button.isHidden() and embedded.close_button.isHidden()
            for width, columns in ((1200, 2), (760, 1)):
                dialog.resize(width, 800)
                for _ in range(8):
                    app.processEvents()
                assert embedded.sections.columns == columns
                preview_card = embedded.sections.section('preview')
                controls_card = embedded.sections.section('controls')
                if columns == 2:
                    assert preview_card.y() == controls_card.y()
                    assert preview_card.geometry().right() < controls_card.x()
                else:
                    assert preview_card.geometry().bottom() < controls_card.y()
                assert appearance.scroll.horizontalScrollBar().maximum() == 0
                assert embedded.background_controls.isVisible()
            assert embedded.introduction.text() == '点击预览图中的彩框编辑样式。'
            forbidden = ('背景皮肤', '颜色模式', '当前：', '立即生效并保存', '主界面入口：', '切换不重连直播')
            assert not any(label.isVisible() and not embedded.isAncestorOf(label) and
                           any(text in label.text() for text in forbidden)
                           for label in appearance.findChildren(QLabel))
            dialog.nav.setCurrentRow(0)
            editor = PartSettings(window, dialog, professional=True)
            editor.setAttribute(Qt.WA_ShowWithoutActivating)
            editor.move(-10000, -10000)
            editor.show()
            app.processEvents()
            assert editor.part.currentData() == 'background'
            assert editor.preview.selected == 'background' and editor.scenes.currentIndex() == 0
            assert editor.background_controls.isVisible() and editor.parameter_box.isHidden()
            assert editor.introduction.text() == '点击左侧预览图中可修改部分 在下方自定义修改'
            assert editor.selection_title.text() == '软件整体背景'
            assert editor.page_title.y() < editor.introduction.y()
            output = ROOT/'work/appearance-delivery'
            output.mkdir(parents=True, exist_ok=True)
            editor.grab().save(str(output/'parts-editor-default.png'))
            original_mask = editor.background_controls.mask_slider.value()
            editor.background_controls.mask_slider.setValue(44)
            assert controls.values() == editor.background_controls.values(), 'Outer settings must retain edits made in the preview page'
            editor.background_controls.mask_slider.setValue(original_mask)
            from ddm.skin_parts import PARTS
            clicked = []
            editor.preview.partSelected.connect(clicked.append)
            for part in (*PARTS, 'background'):
                editor.part.setCurrentIndex(editor.part.findData(part))
                app.processEvents()
                editor.preview.grab()
                QTest.mouseClick(editor.preview, Qt.LeftButton, pos=editor.preview.point_for(part))
                assert clicked[-1] == part and editor.part.currentData() == part
                assert editor.page_title.text() == '界面美化'
                assert editor.introduction.text() == '点击左侧预览图中可修改部分 在下方自定义修改'
            assert editor.background_controls.isVisible() and editor.parameter_box.isHidden()
            editor.part.setCurrentIndex(editor.part.findData('sidebar'))
            editor.preview.grab()
            scale, offset = editor.preview._transform()
            for rect in editor.preview.protected:
                point = (rect.center()*scale+offset).toPoint()
                assert not editor.preview.part_at(point), 'cards and video must not be editable hotspots'
            # Live drafts change the miniature, not global styling or saved settings.
            editor.part.setCurrentIndex(editor.part.findData('controls'))
            before = editor.preview.grab().toImage()
            old_settings = window.current_state()['settings']['skin_parts']
            editor.fields['background'][0].setChecked(True)
            editor.fields['background'][1].setText('#72A9C1')
            assert editor.preview._values('controls')['background'] == '#72A9C1'
            assert editor.preview.grab().toImage() != before
            assert values_for('controls')['background'] == '#114455'
            assert window.current_state()['settings']['skin_parts'] == old_settings
            editor.fields['background'][1].setText('#')
            with patch.object(window, 'set_skin_parts') as apply:
                editor.apply_part()
                apply.assert_not_called()
            assert editor.preview._values('controls')['background'] == '#72A9C1'
            editor.fields['background'][1].setText('#72A9C1')
            editor.part.setCurrentIndex(editor.part.findData('folders'))
            editor.fields['radius'][0].setChecked(True)
            editor.fields['radius'][1].setValue(20)
            editor.part.setCurrentIndex(editor.part.findData('controls'))
            assert editor.fields['background'][1].text() == '#72A9C1'
            with patch.object(config, 'save') as save:
                QTest.mouseClick(editor.apply_button, Qt.LeftButton)
                assert save.called
            assert values_for('controls')['background'] == '#72A9C1'
            assert values_for('folders')['radius'] == 20
            window.set_skin_parts({})
            editor.load_part()
            output = ROOT/'work/appearance-delivery'
            output.mkdir(parents=True, exist_ok=True)
            window.grab().save(str(output/'parts-main-test.png'))
            dialog.grab().save(str(output/'parts-settings-test.png'))
            editor.grab().save(str(output/'parts-editor-test.png'))
            # The custom layout popup shares menu styling, while its thumbnails keep their content.
            window.save_room_preset('美化验收组合')
            window.sidebar.open_layout_picker()
            picker = window.sidebar._picker
            picker.set_group('直播间组合')
            app.processEvents()
            assert part_for(picker) == 'layout_menu' and '#ff225544' in source_stylesheet(picker.styleSheet())
            assert part_for(picker.presets_page.save_button) == 'buttons'
            management = picker.findChildren(QPushButton, 'PresetManageButton')
            assert management and part_for(management[0]) == 'buttons'
            card = next(iter(picker.presets_page.cards.values()))
            assert not part_for(card), 'Combination thumbnails are not generic skinnable buttons'
            original_icon = card.icon().cacheKey()
            window.set_skin_parts({'buttons': {'icon': managed}})
            app.processEvents()
            assert icon_path(management[0]).endswith(managed)
            assert not icon_path(card) and card.icon().cacheKey() == original_icon
            capture = management[0].grab().toImage()
            assert any(capture.pixelColor(x, y) == QColor('#ff8800')
                       for x in range(capture.width()) for y in range(capture.height())), 'Management button must paint the custom icon'
            assert int(tile.video.winId()) == handle
            window.set_skin_parts({})
            # Busy or bright wallpaper cannot show through label/selection plates.
            picker.set_group('普通布局')
            for mode in ('dark', 'light'):
                theme.apply(mode)
                samples = []
                for color in ('#000000', '#ffffff'):
                    background_source = root / ('layout-' + color[1:] + '.png')
                    backdrop = QImage(32, 32, QImage.Format_RGB32)
                    backdrop.fill(QColor(color))
                    backdrop.save(str(background_source))
                    relative = Path(import_asset(background_source)).relative_to('utils/skins').as_posix()
                    window.set_skin_parts({'layout_menu': {'image': relative}})
                    app.processEvents()
                    capture = picker.grab().toImage()
                    dpr = capture.devicePixelRatio()
                    selected = next(card for card in picker._cards['普通布局'] if card.isChecked())
                    heading = picker._sections['普通布局'][0]
                    tab = picker._tabs['普通布局']
                    pixels = []
                    for control in (selected, heading, tab):
                        point = control.mapTo(picker, QPoint(control.width()-10, 8))
                        pixels.append(capture.pixelColor(round(point.x()*dpr), round(point.y()*dpr)))
                    samples.append(pixels)
                assert samples[0] == samples[1], 'Wallpaper must not bleed through selected cards, headings or tabs'
                assert all(pixel.alpha() == 255 for pixel in samples[0])
                picker.grab().save(str(output/f'layout-wallpaper-readable-{mode}.png'))
            theme.apply('dark')
            window.set_skin_parts({})
            # Restore the miniature editor as the default entry, preserving saved artwork.
            window.set_skin_parts({'layout_menu': {'image': managed},
                                   'settings': {'radius': 13, 'foreground': '#abcdef'}})
            before = window.current_state()['settings']['skin_parts']
            def inspect_preview(page):
                from ddm.skin_preview import BASIC_PARTS, GROUPS, group_color
                assert page.preview.accessibleName() == '可点击的界面分区预览'
                assert page.scenes.count() == 3
                assert window.settings['skin_parts'] == before
                page.setAttribute(Qt.WA_ShowWithoutActivating)
                page.move(-10000, -10000)
                page.show()
                app.processEvents()
                assert {page.part.itemData(i) for i in range(page.part.count())} == BASIC_PARTS
                assert set(page.group_labels) == set(GROUPS)
                for mode in ('dark', 'light'):
                    theme.apply(mode)
                    assert len({group_color(group, theme.is_light()).name() for group in GROUPS}) == 4
                    for part in BASIC_PARTS:
                        page._select_part(part)
                        app.processEvents()
                        page.preview.grab()
                        assert {key for key, _rect in page.preview.regions} <= BASIC_PARTS
                        point = page.preview.point_for(part)
                        QTest.mouseClick(page.preview, Qt.LeftButton, pos=point)
                        assert page.part.currentData() == part
                        check_scene_background(page.scenes)
                        if part != 'background':
                            visible = {key for key, (check, _edit) in page.fields.items() if check.isVisible()}
                            assert not visible, 'Simple artwork imports have no enable checkbox'
                            key = 'icon' if part.startswith('buttons.') else 'image'
                            assert page.asset_buttons[key].isVisible()
                            assert page.fields[key][1].isHidden()
                            assert page.reset_button.isHidden()
                            assert page.builtin_button.width() == page.asset_buttons[key].width()
                            assert page.asset_buttons[key].mapTo(page, QPoint()).x() == page.selection_title.mapTo(page, QPoint()).x()
                            assert page.builtin_button.mapTo(page, QPoint()).y() < page.status.mapTo(page, QPoint()).y()
                            if part in ('settings', 'layout_menu'):
                                assert page.asset_status.text().startswith('当前：')
                    for index, part in enumerate(('background', 'settings', 'layout_menu')):
                        page.scenes.setCurrentIndex((index + 1) % 3)
                        page.scenes.setCurrentIndex(index)
                        app.processEvents()
                        assert page.part.currentData() == part
                        page.grab().save(str(output/f'parts-basic-{part}-{mode}.png'))
                theme.apply('dark')
                page._select_part('settings')
                original_render = SettingsDialog.render
                def change_scene_while_rendering(widget, *args):
                    original_render(widget, *args)
                    page._select_part('layout_menu')
                with patch.object(SettingsDialog, 'render', change_scene_while_rendering):
                    page.preview.capture_interface(window)
                assert page.preview.scene == 'popups'
                settings_image = page.preview.interface_images['settings']
                layout_image = page.preview.interface_images['popups']
                assert settings_image.toImage() != layout_image.toImage()
                assert page.preview.interface_image.cacheKey() == layout_image.cacheKey()
                page._select_part('settings')
                assert page.preview.interface_image.cacheKey() != layout_image.cacheKey()
                row = dialog.nav.currentRow()
                with patch('ddm.dialogs.PluginSettingsPage', side_effect=AssertionError('Preview must not create plugin workers')), \
                        patch('ddm.online_ui.AppUpdatePage', side_effect=AssertionError('Preview must not create the updater')), \
                        patch.object(config, 'save') as save:
                    page._update_preview()
                    save.assert_not_called()
                assert dialog.nav.currentRow() == row, 'Preview must not navigate the live settings dialog'
                assert page.preview.interface_image and not page.preview.interface_image.isNull()
                rendered = page.preview.interface_image.toImage()
                mime = QMimeData()
                mime.setUrls([QUrl.fromLocalFile(str(source))])
                area = page.asset_buttons['image']
                enter = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                area.dragEnterEvent(enter)
                assert enter.isAccepted() and area.property('dragging')
                drop = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                area.dropEvent(drop)
                assert drop.isAccepted() and not area.property('dragging')
                assert page.fields['image'][0].isChecked()
                assert page.preview.interface_image.toImage() != rendered, 'Real settings controls must preview the imported draft'
                assert window.settings['skin_parts'] == before, 'Import remains a draft until Apply'
                assert isinstance(page.background_controls.choose, SkinAssetDropArea)
                assert all(isinstance(button, SkinAssetDropArea) for button in page.asset_buttons.values())
                for urls in ([QUrl('https://example.invalid/image.png')],
                             [QUrl.fromLocalFile(str(source)), QUrl.fromLocalFile(str(source))]):
                    mime.setUrls(urls)
                    event = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                    area.dragEnterEvent(event)
                    assert not event.isAccepted()
                video = source.with_suffix('.mp4')
                video.write_bytes(b'fixture')
                mime.setUrls([QUrl.fromLocalFile(str(video))])
                event = QDragEnterEvent(QPoint(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                area.dragEnterEvent(event)
                assert not event.isAccepted(), 'Part backgrounds accept only static images'
                page.background_controls.choose.dragEnterEvent(event)
                assert event.isAccepted(), 'Whole-window backgrounds also accept video'
                page.background_controls.choose.dragLeaveEvent(event)
                for width, height in ((1100, 700), (950, 520)):
                    page.resize(width, height)
                    app.processEvents()
                    assert page.apply_button.isVisible() and page.close_button.isVisible()
                    assert page.apply_button.mapTo(page, QPoint()).y() > page.height() - page.apply_button.height() - 30
                    assert abs(page.apply_button.mapTo(page, QPoint()).y() - page.close_button.mapTo(page, QPoint()).y()) <= 2
                    assert not any(isinstance(parent, QScrollArea) for parent in
                                   (page.apply_button.parentWidget(), page.close_button.parentWidget()))
                page.resize(1100, 700)
                with patch('ddm.skin_settings.QFileDialog.getOpenFileName', return_value=(str(source), '')):
                    page._choose('image')
                page.apply_part()
                assert page.result() == PartSettings.Accepted and page.isHidden(), 'Apply must save and close'
                page.show()
                page._import_part_asset('image', str(source))
                with patch.object(window, 'set_skin_parts', side_effect=ValueError('Fixture save failure')):
                    page.apply_part()
                assert page.isVisible() and 'Fixture save failure' in page.status.text(), 'Save failures must keep the editor open'
                assert window.settings['skin_parts']['settings']['radius'] == 13
                assert window.settings['skin_parts']['settings']['foreground'] == '#abcdef'
                assert values_for('settings.navigation')['background'] == '#00000000'
                assert values_for('settings.content')['background'] == '#00000000'
                capture = dialog.grab().toImage()
                point = dialog.nav.mapTo(dialog, QPoint(5, 5))
                dpr = capture.devicePixelRatio()
                assert capture.pixelColor(round(point.x()*dpr), round(point.y()*dpr)) == QColor('#ff8800')
                page.reset_part()
                assert 'image' not in values_for('settings') and window.settings['skin_parts']['settings']['radius'] == 13
                assert page.builtin_button.isVisible() and page.builtin_button.text() == '恢复默认背景'
                QTest.mouseClick(page.builtin_button, Qt.LeftButton)
                assert values_for('settings').get('background') is None, 'Restore default must skip the package wallpaper/background'
                assert window.settings['skin_parts']['settings']['radius'] == 13
                page.reset_part()
                assert values_for('settings')['background'] == '#334455', 'Follow pack must clear the builtin marker'
                assert not any('专业美化' in button.text() for button in page.findChildren(QPushButton))
                assert not hasattr(page, 'open_professional'), 'Professional editor has no user entry point'
                for part, field in (('layout_menu', 'image'), ('buttons.pause', 'icon')):
                    saved_parts = window.current_state()['settings']['skin_parts']
                    page._select_part(part)
                    mime.setUrls([QUrl.fromLocalFile(str(source))])
                    drop = QDropEvent(QPointF(10, 10), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
                    page.asset_buttons[field].dropEvent(drop)
                    assert drop.isAccepted() and page.fields[field][0].isChecked()
                    assert page.fields[field][1].text()
                    assert page.builtin_button.isVisible()
                    QTest.mouseClick(page.builtin_button, Qt.LeftButton)
                    assert not values_for(part).get(field)
                    page.reset_part()
                    window.set_skin_parts(saved_parts)
                    page.load_part()
                page._drafts.clear()
                page._select_part('background')
                page.preview.grab()
                scale, offset = page.preview._transform()
                # Sidebar and playback bars are context only; their old entry points are gone.
                for rect in page.preview.protected:
                    assert not page.preview.part_at((rect.center()*scale+offset).toPoint())
                page._select_part('controls')
                assert page.part.currentData() == 'background'
                page.close()
                return PartSettings.Rejected
            with patch.object(PartSettings, 'exec', inspect_preview):
                controls._edit_parts()
            assert window.settings['skin_parts'] == before
            # Inline drafts are committed by the existing settings footer only.
            for action in ('save', 'cancel', 'fail'):
                inline_dialog = SettingsDialog(window.settings, window.shortcuts, window)
                inline_dialog.setAttribute(Qt.WA_ShowWithoutActivating)
                inline_dialog.move(-10000, -10000)
                inline_dialog.resize(720, 645)
                inline_dialog.show()
                with patch.object(PartSettings, 'exec', side_effect=AssertionError('Appearance must not open another dialog')):
                    inline_dialog.nav.setCurrentRow(1)
                    app.processEvents()
                    inline = inline_dialog.appearance_page.parts_editor
                    assert inline.parentWidget().isAncestorOf(inline) and not inline.isWindow()
                    assert inline.preview.mapTo(inline, QPoint()).y() < inline.selection_title.mapTo(inline, QPoint()).y()
                    sizes = ((720, 645), (660, 520), (720, 645)) if action == 'save' else ((720, 645),)
                    for width, height in sizes:
                        inline_dialog.resize(width, height)
                        for part in ('background', 'settings', 'layout_menu', 'background'):
                            inline._select_part(part)
                            app.processEvents()
                            scroll = inline_dialog.appearance_page.scroll.verticalScrollBar()
                            scroll.setValue(min(100, scroll.maximum()))
                            capture = inline_dialog.grab()
                            app.processEvents()
                            bottom = inline.preview.mapTo(inline, QPoint(0, inline.preview.height())).y()
                            if action == 'save':
                                check_scene_background(inline.scenes)
                            labels = list(inline.group_labels.values())
                            assert all(label.mapTo(inline, QPoint()).y() >= bottom for label in labels), (
                                f'Legend overlaps {part} preview at {width}x{height}')
                            legend_bottom = max(label.mapTo(inline, QPoint(0, label.height())).y()
                                                for label in labels)
                            assert inline.selection_title.mapTo(inline, QPoint()).y() >= legend_bottom
                            if action == 'save' and (width, height) == (720, 645):
                                name = {'background': 'preview', 'settings': 'settings',
                                        'layout_menu': 'layout'}[part]
                                capture.save(str(output/f'appearance-inline-{name}.png'))
                    scroll.setValue(0)
                    if action == 'save':
                        inline_dialog.appearance_page.scroll.ensureWidgetVisible(inline.background_controls.choose)
                        app.processEvents()
                        assert inline_dialog.confirm_button.isVisible()
                        inline_dialog.grab().save(str(output/'appearance-inline-controls.png'))
                    inline._select_part('settings')
                    inline._import_part_asset('image', str(source))
                    draft = inline.fields['image'][1].text()
                    assert window.settings['skin_parts'] == before and inline._drafts
                    if action == 'save':
                        inline_dialog.nav.setCurrentRow(0)
                        QTest.mouseClick(inline_dialog.confirm_button, Qt.LeftButton)
                        assert inline_dialog.result() == SettingsDialog.Accepted and inline_dialog.isHidden()
                        assert window.settings['skin_parts']['settings']['image'] == draft
                        window.set_skin_parts(before)
                    elif action == 'cancel':
                        QTest.keyClick(inline, Qt.Key_Escape)
                        assert inline_dialog.isHidden(), 'Escape must close settings, not hide just the embedded editor'
                        assert window.settings['skin_parts'] == before
                    else:
                        with patch.object(window, 'set_skin_parts', side_effect=ValueError('Inline save failure')):
                            inline_dialog.nav.setCurrentRow(0)
                            QTest.mouseClick(inline_dialog.confirm_button, Qt.LeftButton)
                        assert inline_dialog.isVisible() and inline_dialog.nav.currentRow() == 1
                        assert 'Inline save failure' in inline.status.text()
                        inline_dialog.reject()
                inline_dialog.deleteLater()
                app.processEvents()
            for part in ('background', 'settings', 'layout_menu'):
                clean = PartSettings(window, dialog)
                clean.setAttribute(Qt.WA_ShowWithoutActivating)
                clean.move(-10000, -10000)
                clean._select_part(part)
                clean.show()
                app.processEvents()
                assert not clean._drafts
                with patch.object(window, 'set_skin_parts') as save:
                    QTest.mouseClick(clean.apply_button, Qt.LeftButton)
                    save.assert_not_called()
                assert clean.result() == PartSettings.Accepted and clean.isHidden(), part
                clean.deleteLater()
            # A missing saved asset previously blocked both rendering and no-op Apply.
            window.settings['skin_parts'] = {'buttons.pause': {'icon': 'missing-old-file.png'}}
            broken = PartSettings(window, dialog)
            broken.setAttribute(Qt.WA_ShowWithoutActivating)
            broken.move(-10000, -10000)
            for part in ('settings', 'layout_menu'):
                broken._select_part(part)
                assert broken.preview.interface_image and not broken.preview.interface_image.isNull()
                broken.show()
                app.processEvents()
                with patch.object(window, 'set_skin_parts') as save:
                    QTest.mouseClick(broken.apply_button, Qt.LeftButton)
                    save.assert_not_called()
                assert broken.isHidden() and broken.result() == PartSettings.Accepted
            broken._import_part_asset('image', str(source))
            broken.show()
            QTest.mouseClick(broken.apply_button, Qt.LeftButton)
            assert broken.isVisible(), 'Changed artwork must not be discarded just because another saved asset is invalid'
            broken.close()
            broken.deleteLater()
            window.settings['skin_parts'] = before
            assert 'image' not in values_for('menus') and Path(values_for('layout_menu')['image']).is_file()
            window.set_skin_parts({})
            picker.close()
            editor.part.setCurrentIndex(editor.part.findData('controls'))
            check, edit = editor.fields['background']
            check.setChecked(True)
            edit.setText('#abcdef')
            with patch.object(config, 'save') as save:
                editor.apply_part()
                assert save.called
            assert values_for('controls')['background'] == '#abcdef'
            assert window.current_state()['settings']['skin_parts']['controls']['background'] == '#abcdef'
            with patch('ddm.skin_settings.QFileDialog.getOpenFileName', return_value=(str(source), '')):
                editor._choose('image')
            assert editor.fields['image'][0].isChecked()
            relative = editor.fields['image'][1].text()
            assert (root/'utils/skins'/relative).is_file()
            editor.apply_part()
            source.unlink()
            assert Path(values_for('controls')['image']).is_file(), 'imported art must survive source removal'
            painted = tile.bottom.grab().toImage()
            assert painted.pixelColor(painted.width()//2, painted.height()//2) == QColor('#ff8800')
            window.set_skin_parts({'buttons.pause': {'icon': managed}, 'controls': {'light': {'background': '#fedcba'}}})
            for mode in ('light', 'dark'):
                theme.apply(mode)
                assert values_for('controls')['background'] == ('#fedcba' if mode == 'light' else '#114455')
            window.set_skin_parts({'buttons.pause': {'icon': managed}, 'controls': {'background': '#abcdef'}})
            theme.apply('light')
            assert values_for('controls')['background'] == '#abcdef'
            theme.apply('dark')
            editor.reset_part()
            assert values_for('controls')['background'] == '#114455'
            editor.use_builtin()
            assert not values_for('controls')
            assert 'skinPart="controls"' not in source_stylesheet(tile.bottom.styleSheet())
            editor.reset_part()
            assert values_for('controls')['background'] == '#114455'
            assert [source_stylesheet(tile.video.styleSheet()), source_stylesheet(tile.stream_badge.styleSheet()), source_stylesheet(tile.title_badge.styleSheet()),
                    source_stylesheet(window.sidebar._items[0].styleSheet())] == untouched
            manager.enabled.clear()
            window.refresh_skin()
            assert 'skinPart="controls"' not in source_stylesheet(tile.bottom.styleSheet())
            assert icon_path(tile.pause_button), 'personal icon survives package disable'
            window.set_skin_parts({})
            assert not icon_path(tile.pause_button)
            assert int(tile.video.winId()) == handle
            # Activation takes over backgrounds once; subsequent personal edits survive refresh/restart.
            custom_parts = {'settings': {'image': managed, 'builtin': True, 'radius': 13,
                                         'dark': {'image': managed}},
                            'layout_menu': {'image': managed, 'builtin': True},
                            'controls': {'background': '#abcdef'}}
            window.set_skin_parts(custom_parts)
            window.set_skin({'skin_background_override': True, 'skin_mask_override': True})
            plugin = manager.plugins[0]
            plugin.skin['background'] = 'icon.png'
            plugin.skin['parts']['settings']['image'] = 'icon.png'
            plugin.skin['parts']['layout_menu'] = {'image': 'icon.png'}
            manager.enabled.add('test_parts')
            window.refresh_skin()
            assert window.skin_controller.layer.path == str(root/'plugins/test_parts/icon.png')
            assert not window.settings['skin_background_override']
            assert not window.settings['skin_mask_override']
            for part in ('settings', 'layout_menu'):
                assert values_for(part)['image'] == str(root/'plugins/test_parts/icon.png')
                assert 'builtin' not in window.settings['skin_parts'][part]
            assert window.settings['skin_parts']['settings']['radius'] == 13
            assert values_for('controls')['background'] == '#abcdef'
            window.set_skin_parts(custom_parts)
            window.set_skin({'skin_background_override': True})
            # Recreate the controller's initial ownership state without changing persisted settings.
            window.skin_controller.override = None
            window.refresh_skin()
            assert window.settings['skin_background_override']
            assert values_for('settings')['image'] == str(root/'utils/skins'/managed)
            assert values_for('layout_menu')['image'] == str(root/'utils/skins'/managed)
            controls.sync()
            assert controls.choose.isEnabled() and window.skin_controller.layer.path
            controls.mask_slider.setValue(60)
            assert window.skin_controller.layer.path and window.skin_controller.layer.mask == 60
            controls.reset()
            assert not window.skin_controller.layer.path
            manager.enabled.clear()
            window.refresh_skin()
            manager.enabled.add('test_parts')
            window.refresh_skin()
            assert window.skin_controller.layer.path and window.skin_controller.layer.mask == 35
            manager.enabled.clear()
            window.refresh_skin()
            editor.close()
            dialog.close()
        finally:
            window.close()
            from ddm.skin_parts import configure
            configure({}, {})
    print('PASS: parts ZIP, clickable scenes/all hotspots, protected areas, draft previews/persistence, styling, icons, inheritance, reset and stable HWND')


def write_demo():
    """Build a harmless ordinary plugin ZIP with generated, non-user artwork."""
    from PySide6.QtGui import QLinearGradient, QPainter, QPainterPath, QPen
    from PySide6.QtCore import QRectF
    output = ROOT/'work/appearance-delivery/skin_parts_demo.zip'
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        image = QImage(1280, 720, QImage.Format_RGB32)
        painter = QPainter(image)
        gradient = QLinearGradient(0, 0, 1280, 720)
        gradient.setColorAt(0, QColor('#172B45'))
        gradient.setColorAt(1, QColor('#4A657A'))
        painter.fillRect(image.rect(), gradient)
        painter.end()
        image.save(str(folder/'background.png'))
        for name in ('pause', 'play', 'volume', 'muted', 'folder'):
            icon = QImage(48, 48, QImage.Format_ARGB32)
            icon.fill(Qt.transparent)
            painter = QPainter(icon)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor('#7DE0DD'), 3))
            painter.setBrush(QColor('#7DE0DD'))
            if name == 'pause':
                for x in (14, 28):
                    painter.drawRoundedRect(QRectF(x, 10, 6, 28), 2, 2)
            elif name == 'play':
                path = QPainterPath()
                path.moveTo(15, 9)
                path.lineTo(37, 24)
                path.lineTo(15, 39)
                path.closeSubpath()
                painter.drawPath(path)
            elif name == 'folder':
                painter.setBrush(Qt.NoBrush)
                painter.drawRoundedRect(QRectF(6, 15, 36, 25), 4, 4)
                painter.drawLine(9, 15, 9, 9)
                painter.drawLine(9, 9, 23, 9)
                painter.drawLine(23, 9, 29, 15)
            else:
                path = QPainterPath()
                path.moveTo(8, 19)
                path.lineTo(15, 19)
                path.lineTo(24, 11)
                path.lineTo(24, 37)
                path.lineTo(15, 29)
                path.lineTo(8, 29)
                path.closeSubpath()
                painter.drawPath(path)
                if name == 'muted':
                    painter.drawLine(31, 18, 41, 30)
                    painter.drawLine(41, 18, 31, 30)
                else:
                    painter.setBrush(Qt.NoBrush)
                    painter.drawArc(20, 11, 22, 26, -70*16, 140*16)
            painter.end()
            icon.save(str(folder/(name+'.png')))
        parts = {
            'sidebar': {'background': '#DA203346'},
            'folders': {'background': '#AA2D465C', 'foreground': '#E7F1F8', 'radius': 10,
                        'border_color': '#667D9AAF', 'border_width': 1, 'icon': 'folder.png'},
            'controls': {'background': '#D0142D35', 'radius': 9},
            'settings': {'background': '#1F3045'},
            'settings.navigation': {'background': '#17283B', 'checked': {'background': '#325A76'}},
            'settings.content': {'background': '#253950'},
            'menus': {'background': '#253950', 'foreground': '#E7F1F8', 'radius': 8},
            'dialogs': {'background': '#253950'},
            'notices': {'background': '#253950', 'foreground': '#E7F1F8', 'radius': 12},
            'buttons': {'background': '#354F68', 'foreground': '#E7F1F8', 'radius': 8,
                        'hover': {'background': '#48738C'}, 'pressed': {'background': '#294357'},
                        'checked': {'background': '#26767E'}, 'disabled': {'background': '#303D4A'}},
            'buttons.pause': {'icon': 'pause.png', 'paused': {'icon': 'play.png'}},
            'buttons.volume': {'icon': 'volume.png', 'muted': {'icon': 'muted.png'}},
        }
        for part, color in {'sidebar': '#DAE6F1F7', 'folders': '#DAE2EEF4', 'controls': '#D0DDEFF2',
                'settings': '#ECF3F8', 'settings.navigation': '#DEE9F1', 'settings.content': '#F5F8FB',
                'menus': '#ECF3F8', 'dialogs': '#ECF3F8', 'notices': '#ECF3F8', 'buttons': '#D8E7EF'}.items():
            parts[part]['light'] = {'background': color}
            if part in ('folders', 'menus', 'notices', 'buttons'):
                parts[part]['light']['foreground'] = '#233C4F'
        for state in ('hover', 'pressed', 'checked'):
            parts['buttons'][state]['foreground'] = '#FFFFFF'
        manifest = dict(id='skin_parts_demo', name='分区美化测试包', description='逐项测试分区、图标和个人覆盖',
                        version='1.0.0', skin={'version': 2, 'background': 'background.png', 'mask': 25, 'parts': parts})
        with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as package:
            package.writestr('skin_parts_demo/plugin.json', json.dumps(manifest, ensure_ascii=False, indent=2))
            package.writestr('skin_parts_demo/plugin.py', 'from ddm.plugins import Plugin\nplugin = Plugin()\n')
            for path in folder.iterdir():
                package.write(path, 'skin_parts_demo/'+path.name)
    print('Demo:', output)


def wait_for(predicate):
    deadline = time.monotonic() + 10
    while not predicate() and time.monotonic() < deadline:
        QTest.qWait(20)
    assert predicate(), 'Skin operation did not finish'


def check_wallpaper_resolution():
    from PySide6.QtCore import QSize
    from ddm.skin_video_gpu import _output_size, _render_limit

    for percent, limit in ((9, 720), (10, 1080), (29, 1080), (30, 1440), (59, 1440), (60, 0)):
        region = QRegion(0, 0, 4, 100) | QRegion(100 - percent + 4, 0, percent - 4, 100)
        assert _render_limit(region, QSize(100, 100)) == limit
    assert _output_size(QSize(3840, 2160), 1080) == QSize(1920, 1080)
    assert _output_size(QSize(2160, 3840), 720) == QSize(720, 1280)
    assert _output_size(QSize(800, 600), 1080) == QSize(800, 600)
    assert _output_size(QSize(3840, 2160), 0) == QSize(3840, 2160)


def check_gpu_visibility(window, gpu):
    player = gpu.player
    chain = player.display_swapchain
    assert chain and player.video_sync == 'audio'
    native = gpu.size() * gpu.devicePixelRatioF()
    with patch('ddm.skin_video_gpu._render_limit', return_value=0) as limit:
        gpu.sync()
        assert gpu.surface == (native, native)
        limit.return_value = 720
        gpu.sync()
        assert gpu.settle.isActive() and gpu.surface == (native, native)
        limit.return_value = 0
        gpu.sync()
        assert not gpu.settle.isActive()
        limit.return_value = 720
        gpu.sync()
        wait_for(lambda: gpu.limit == 720 and player.osd_dimensions['h'] <= 720)
        assert gpu.surface[1].width() <= 1280
        limit.return_value = 0
        gpu.sync()
        assert gpu.surface == (native, native)
        wait_for(lambda: player.osd_dimensions['w'] == native.width())
        assert player.display_swapchain == chain
    with patch.object(gpu.scene.dll, 'wallpaper_covered', return_value=True):
        with patch.dict(window.settings, danmaku_obs_capture=False):
            gpu.check_player()
            assert gpu.isHidden() and player.pause
        with patch.dict(window.settings, danmaku_obs_capture=True):
            gpu.check_player()
            assert gpu.isVisible() and not player.pause
    with patch.object(window.wall, 'isVisible', return_value=False), \
            patch.object(window.sidebar, 'isVisible', return_value=False):
        gpu.sync()
        assert gpu.isHidden() and player.pause
    gpu.sync()
    assert gpu.isVisible() and not player.pause


def main():
    config.DEFAULT_SETTINGS["close_behavior"] = "exit"
    app = QApplication([])
    QFontDatabase.addApplicationFont('C:/Windows/Fonts/msyh.ttc')
    check_frame_conversion(app)
    check_compat_background(app)
    check_wallpaper_damage(app)
    check_wallpaper_load(app)
    check_wallpaper_resolution()
    check_fullscreen_background(app)
    if '--playback-only' not in sys.argv:
        check_builtin_only_parts()
        check_parts(app)
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    if '--make-demo' in sys.argv:
        write_demo()
        return
    if '--parts-only' in sys.argv:
        return
    module.StatusPoller = module.StatsPoller = SilentPoller
    with tempfile.TemporaryDirectory() as directory, patch.object(config, 'REPO', directory), \
            patch.object(module.MainWindow, '_check_startup_update'):
        folder = Path(directory)
        image = QImage(160, 90, QImage.Format_RGB32)
        image.fill(QColor('#E95C93'))
        source = folder / 'background.png'
        assert image.save(str(source))
        original = source.read_bytes()
        path = import_asset(source)
        assert (folder/path).read_bytes() == original and source.read_bytes() == original
        assert not list((folder/'utils/skins').glob('*.part'))
        try:
            import_asset(source, cancelled=lambda: True)
        except ValueError:
            pass
        else:
            raise AssertionError('Cancelled imports must not commit an asset')
        assert not list((folder/'utils/skins').glob('*.part'))
        bad = folder / 'bad.png'
        bad.write_text('invalid')
        try:
            validate_asset(bad)
        except ValueError:
            pass
        else:
            raise AssertionError('Corrupt images must be rejected')
        with patch('PySide6.QtCore.QTimer.singleShot'):
            window = module.MainWindow([], [], layout_id='1x1',
                state={'plugins_enabled': [], 'settings': {'auto_update': False}})
        window.setAttribute(Qt.WA_ShowWithoutActivating)
        window.move(-10000, -10000)
        window.resize(1280, 800)
        window.show()
        QTest.qWait(20)
        layer = window.skin_controller.layer
        assert layer.player is None, 'Default/image skins must not create a video decoder'
        default_controls = SkinSettings(window.settings, window.skin_controller, window)
        assert not hasattr(default_controls, 'sidebar_toggle'), 'Sidebar coverage is always enabled'
        assert default_controls.video_toggle.isHidden() and default_controls.values()['skin_video_enabled']
        assert default_controls.video_mode_row.isHidden()
        assert default_controls.values()['skin_video_mode'] == 'compat'
        modes = SkinSettings({'skin_background': 'demo.mp4', 'skin_video_mode': 'unknown'})
        assert not modes.video_mode_row.isHidden() and modes.video_mode.value() == 'compat'
        changes = []
        modes.changed.connect(changes.append)
        for mode in ('eco', 'smooth', 'compat'):
            modes.video_mode.buttons[mode].click()
            assert changes[-1]['skin_video_mode'] == mode
            assert modes.values()['skin_video_mode'] == mode
        modes.video_toggle.click()
        assert not modes.video_mode.isEnabled()
        modes.deleteLater()
        default_controls.deleteLater()
        hwnd = int(window.wall.tiles[0].video.winId())
        with patch.object(motion, 'enabled', return_value=False), patch.object(config, 'save') as save:
            window.set_skin({'skin_background': path, 'skin_mask': 35})
            assert save.call_args.args[0]['settings']['skin_background'] == path
            source.unlink()
            assert layer.image is not None and not layer.image.isNull()
            original_background = layer.image.copy()
            for mode in ('dark', 'light', 'dark', 'light'):
                window.set_appearance(mode)
                window.set_skin({'skin_mask': 0})
                samples = []
                for background in ('#FF0000', '#0000FF'):
                    layer.image.fill(QColor(background))
                    layer.update()
                    QTest.qWait(20)
                    video = window.wall.tiles[0].video
                    root = window.centralWidget()
                    point = video.mapTo(root, QPoint(20, video.height()//2))
                    frame = root.grab().toImage()
                    scale = frame.devicePixelRatio()
                    samples.append(frame.pixelColor(round(point.x()*scale),
                        round(point.y()*scale)).getRgb()[:3])
                difference = max(abs(a-b) for a, b in zip(*samples))
                assert difference >= 20, (mode, samples, 'The actual background must show through empty tiles')
            layer.image = original_background
            window.set_skin({'skin_mask': 35})
            window.set_appearance('light')
            QTest.qWait(30)
            assert window.sidebar.property('skinBackground') == 'light', 'Background must cover the sidebar by default'
            live_video = folder/'live.mp4'
            subprocess.run([ffmpeg_path(), '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                '-i', 'color=c=blue:size=320x180:rate=15', '-t', '20', '-c:v', 'libx264',
                '-pix_fmt', 'yuv420p', str(live_video)], check=True)
            tile = window.wall.tiles[0]
            live = TilePlayer(tile.video, window, silent=True)
            window.players[tile] = live
            live.play(str(live_video))
            tile.set_video_active(True)
            wait_for(lambda: live._prop("time-pos", 0) > 0)
            live_time = live._prop("time-pos", 0)
            with patch('PySide6.QtCore.QTimer.singleShot'), patch('ddm.online.load_plugin_cache', return_value=None):
                dialog = SettingsDialog(window.settings, window.shortcuts, window)
            dialog.nav.setCurrentRow(1)
            dialog.setAttribute(Qt.WA_ShowWithoutActivating)
            dialog.move(-10000, -10000)
            dialog.show()
            controls = dialog.appearance_page.skin_settings
            assert controls.choose.isEnabled()
            assert not hasattr(controls, 'sidebar_toggle')
            QTest.qWait(30)
            assert window.sidebar.property('skinBackground') == 'light'
            assert controls.values()['skin_sidebar']
            assert window.settings['skin_background'] == path and layer.mask == 35
            window.set_appearance('dark')
            assert window.sidebar.property('skinBackground') == 'dark'
            window.set_appearance('light')
            assert window.sidebar.property('skinBackground') == 'light'
            next_source = folder / 'next.png'
            image.fill(QColor('#426CDB'))
            image.save(str(next_source))
            controls.import_file(str(next_source))
            wait_for(lambda: controls.job is None)
            custom = controls.path
            assert window.settings['skin_background'] == custom
            assert layer.image.pixelColor(0, 0) == QColor('#426CDB')
            controls.mask_slider.setValue(50)
            assert layer.mask == 50 and window.settings['skin_mask'] == 50
            assert controls.mask_slider.maximum() == 100
            controls.mask_slider.setValue(100)
            assert layer.mask == 100 and window.settings['skin_mask'] == 100
            assert layer.grab().toImage().pixelColor(10, 10) == theme.qcolor(theme.BG)
            controls.mask_slider.setValue(50)
            # Install through the existing ZIP API; it only executes after load.
            archive = folder / 'skin.zip'
            manifest = dict(id='test_skin', name='Test skin', description='Offline fixture', version='1.0',
                skin={'background': 'assets/background.png', 'mask': 100})
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('test_skin/plugin.json', json.dumps(manifest))
                package.writestr('test_skin/plugin.py', 'from ddm.plugins import Plugin\nplugin = Plugin()\n')
                package.writestr('test_skin/assets/background.png', original)
            manager = PluginManager(window, str(folder/'plugins'), enabled=[])
            manager.install_zip(str(archive))
            manifest['skin']['mask'] = 20
            installed_manifest = folder/'plugins/test_skin/plugin.json'
            installed_manifest.write_text(json.dumps(manifest), encoding='utf-8')
            assert manager.active_skin() is None
            manager.load()
            window.plugins = manager
            window.refresh_skin()
            assert window.skin_controller.override['owner'] == 'test_skin'
            assert not controls.choose.isEnabled() and not controls.mask_slider.isEnabled()
            assert not controls.video_toggle.isEnabled()
            assert controls.values()['skin_sidebar'], 'Plugin ownership must preserve the user preference'
            assert controls.mask_slider.value() == 20 and controls.values()['skin_mask'] == 50
            assert layer.mask == 20 and layer.image.pixelColor(0, 0) == QColor('#E95C93')
            window.set_skin({'skin_background': '', 'skin_mask': 0})
            assert window.settings['skin_background'] == custom
            manager.enabled.clear()
            window.refresh_skin()
            assert controls.choose.isEnabled() and layer.mask == 50
            assert controls.mask_slider.value() == 50
            assert controls.values()['skin_sidebar']
            assert window.sidebar.property('skinBackground') == 'light'
            assert layer.image.pixelColor(0, 0) == QColor('#426CDB')
            manager.enabled.add('test_skin')
            window.refresh_skin()
            # Removing the active package must restore the saved custom background.
            manager.remove_plugin('test_skin')
            assert window.skin_controller.override is None and controls.choose.isEnabled()
            assert layer.image.pixelColor(0, 0) == QColor('#426CDB')
            # Reject a package asset that escapes its installed directory.
            escaping = folder / 'escape'
            escaping.mkdir()
            manifest.update(id='escape', skin={'background': '../background.png'})
            (escaping/'plugin.json').write_text(json.dumps(manifest), encoding='utf-8')
            try:
                read_manifest(str(escaping), 'escape')
            except ValueError:
                pass
            else:
                raise AssertionError('Escaping skin asset paths must be rejected')
            assert int(window.wall.tiles[0].video.winId()) == hwnd
            output = ROOT/'work/appearance-delivery'
            output.mkdir(parents=True, exist_ok=True)
            window.grab().save(str(output/'skin-light.png'))
            dialog.grab().save(str(output/'skin-settings.png'))
            controls.reset()
            assert window.settings['skin_sidebar'] and window.sidebar.property('skinBackground') is None
            window.set_skin({'skin_background': custom, 'skin_mask': 50, 'skin_sidebar': True})
            dialog.reject()
            # Exercise the new slots while the real libmpv player is running.
            audio = (tile.muted, tile.volume, tile.audio_channel)
            with patch.object(window, 'start_tile') as restart, patch.object(window.recorder, 'stop') as stop:
                for color in ('#345678', '#456789'):
                    window.set_skin_parts({'controls': {'background': color},
                                           'buttons.pause': {'icon': Path(custom).name}})
                    tile.pause_button.grab()
                    QTest.qWait(40)
                window.set_skin_parts({})
                restart.assert_not_called()
                stop.assert_not_called()
            assert (tile.muted, tile.volume, tile.audio_channel) == audio
            assert window.players[tile] is live and int(tile.video.winId()) == hwnd
            video = folder/'background.mp4'
            subprocess.run([ffmpeg_path(), '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                '-i', 'testsrc2=size=320x180:rate=15', '-f', 'lavfi',
                '-i', 'sine=frequency=440:sample_rate=44100', '-t', '1', '-c:v', 'libx264', '-c:a', 'aac',
                '-vf', r'drawbox=color=red:t=fill:enable=eq(n\,0)',
                '-pix_fmt', 'yuv420p', str(video)], check=True)
            video_path = import_asset(video)
            video_editor = PartSettings(window)
            video_editor.setAttribute(Qt.WA_ShowWithoutActivating)
            video_editor.move(-10000, -10000)
            video_editor.show()
            app.processEvents()
            window.set_skin({'skin_background': video_path, 'skin_mask': 35})
            wait_for(lambda: layer.image is not None)
            assert video_editor.preview.background is layer.image
            before_frame = video_editor.preview.background.copy()
            before_preview = video_editor.preview.grab().toImage()
            player = layer.player
            wait_for(lambda: video_editor.preview.background != before_frame)
            assert video_editor.preview.grab().toImage() != before_preview, 'Video frames must animate in the miniature'
            assert layer.player is player and not video_editor.findChildren(QMediaPlayer), 'Preview must reuse the existing decoder'
            assert layer.player.audioOutput() is None and layer.player.loops() == QMediaPlayer.Infinite
            assert layer.player.playbackState() == QMediaPlayer.PlayingState
            from ddm.host_mcp import background_state
            snapshot = background_state(window)
            assert snapshot['renderer'] == 'qt' and snapshot['playing'] and snapshot['mode'] == 'compat'
            assert snapshot['frame_px'] == [320, 180] and video.name not in str(snapshot)
            video_controls = video_editor.background_controls
            gallery = video_controls.gallery
            item = next(gallery.item(i) for i in range(gallery.count())
                        if gallery.item(i).data(Qt.UserRole) == video_path)
            wait_for(lambda: item.data(Qt.UserRole + 2) is not None)
            cover = item.data(Qt.UserRole + 2).toImage()
            assert cover.width() <= 288 and cover.height() <= 180
            for point in (cover.rect().center(), QPoint(10, 10)):
                color = cover.pixelColor(point)
                assert color.red() > 240 and color.green() < 15 and color.blue() < 15
            assert item.isSelected() and item.data(Qt.UserRole + 1) == '视频'
            assert video_controls.video_toggle.isVisible() and video_controls.video_toggle.isChecked()
            wait_for(lambda: layer.player.position() >= 350)
            late_frame = layer.image.copy()
            video_controls.video_toggle.setChecked(False)
            wait_for(lambda: layer.image is not None and layer.player.playbackState() == QMediaPlayer.PausedState)
            assert background_state(window)['renderer'] == 'static'
            first_frame = layer.image.copy()
            assert first_frame != late_frame and layer.player.position() < 200, 'Static mode must decode the beginning, not freeze the current frame'
            assert not window.settings['skin_video_enabled'] and not video_controls.values()['skin_video_enabled']
            assert not save.call_args.args[0]['settings']['skin_video_enabled']
            QTest.qWait(250)
            assert layer.image == first_frame and video_editor.preview.background == first_frame
            window.set_skin({'skin_mask': 45})
            assert layer.image == first_frame and layer.player.playbackState() == QMediaPlayer.PausedState
            window.hide()
            window.show()
            QTest.qWait(60)
            assert layer.player.playbackState() == QMediaPlayer.PausedState and layer.image == first_frame
            # Loading saved video settings starts at the same first frame.
            old_sink = layer.sink
            old_frame = old_sink.videoFrame()
            layer.load('')
            window.refresh_skin()
            pending = layer.image
            old_sink.videoFrameChanged.emit(old_frame)
            assert layer.image is pending, 'Queued frames from an old sink must not overwrite a new source'
            wait_for(lambda: layer.image is not None and layer.player.playbackState() == QMediaPlayer.PausedState)
            assert layer.image == first_frame and not video_controls.video_toggle.isChecked(), (
                layer.image.format(), first_frame.format(), layer.player.position(),
                video_controls.video_toggle.isChecked(), layer.image.size(), first_frame.size())
            video_controls.video_toggle.setChecked(True)
            wait_for(lambda: layer.image is not None and layer.player.playbackState() == QMediaPlayer.PlayingState)
            video_controls.video_toggle.setChecked(False)
            wait_for(lambda: layer.image is not None and layer.player.playbackState() == QMediaPlayer.PausedState)
            assert layer.image == first_frame, 'Toggling off repeatedly must select the same starting frame'
            video_controls.import_file(str(video))
            wait_for(lambda: video_controls.job is None)
            wait_for(lambda: layer.image is not None and layer.player.playbackState() == QMediaPlayer.PlayingState)
            assert video_controls.video_toggle.isChecked() and window.settings['skin_video_enabled'], 'New videos start enabled'
            window.set_skin({'skin_mask': 100})
            wait_for(lambda: layer.player.playbackState() == QMediaPlayer.PausedState)
            frame = layer.image
            QTest.qWait(150)
            assert layer.image is frame, 'Fully masked video must skip frame conversion'
            assert video_editor.preview.background is frame
            assert layer.grab().toImage().pixelColor(10, 10) == theme.qcolor(theme.BG)
            window.set_skin({'skin_mask': 35})
            wait_for(lambda: layer.player.playbackState() == QMediaPlayer.PlayingState)
            QTest.qWait(1400)
            assert layer.player.playbackState() == QMediaPlayer.PlayingState, 'Background must loop'
            assert live._prop("time-pos", 0) > live_time and not live._prop("pause", False), 'Skin changes must leave live playback running'
            assert window.players[tile] is live and int(tile.video.winId()) == hwnd
            window.hide()
            QTest.qWait(30)
            assert layer.player.playbackState() == QMediaPlayer.PausedState
            window.show()
            wait_for(lambda: layer.player.playbackState() == QMediaPlayer.PlayingState)
            if '--gpu' in sys.argv:
                import ctypes
                from ddm.skin_video_gpu import VideoWallpaper
                for mode in ('eco', 'smooth'):
                    video_controls.video_mode.buttons[mode].click()
                    wait_for(lambda: layer.gpu is not None and layer.gpu.isVisible())
                    gpu = layer.gpu
                    assert save.call_args.args[0]['settings']['skin_video_mode'] == mode
                    assert layer.image is not None and layer.player.source().isEmpty()
                    assert gpu.player.mute
                    check_gpu_visibility(window, gpu)
                    snapshot = background_state(window)
                    assert snapshot['renderer'] == 'dcomp' and snapshot['mode'] == mode
                    assert snapshot['output_px'] == list(gpu.surface[1].toTuple())
                    assert not ctypes.windll.user32.IsWindowEnabled(int(gpu.winId()))
                    assert gpu.mask().contains(window.sidebar.mapTo(gpu.parentWidget(), window.sidebar.rect().center()))
                    assert not gpu.mask().contains(tile.mapTo(gpu.parentWidget(), tile.rect().center()))
                    window.set_skin({'skin_mask': 100})
                    wait_for(lambda: gpu.isHidden() and gpu.player.pause)
                    window.set_skin({'skin_mask': 35})
                    wait_for(lambda: gpu.isVisible() and not gpu.player.pause)
                    window.hide()
                    wait_for(lambda: gpu.isHidden() and gpu.player.pause)
                    window.show()
                    wait_for(lambda: gpu.isVisible() and not gpu.player.pause)
                    assert window.players[tile] is live and int(tile.video.winId()) == hwnd
                layer.fallback(OSError('device removed'))
                wait_for(lambda: layer.player.isPlaying())
                assert gpu.player is None and layer.gpu is None and layer.gpu_error
                snapshot = background_state(window)
                assert snapshot['renderer'] == 'qt' and snapshot['fallback'] and snapshot['mode'] == 'smooth'
                with patch.object(VideoWallpaper, 'start', side_effect=OSError('no GPU')) as start:
                    window.set_skin({'skin_video_mode': 'eco'})
                    wait_for(lambda: layer.gpu_error and layer.player.isPlaying())
                    QTest.qWait(150)
                    start.assert_called_once()
                window.set_skin({'skin_video_mode': 'compat'})
                wait_for(lambda: layer.image is not None and layer.player.isPlaying())
                assert layer.gpu is None and not layer.gpu_error
            invalid_video = folder/'invalid.mp4'
            invalid_video.write_bytes(b'not a video')
            window.set_skin({'skin_background': import_asset(invalid_video), 'skin_mask': 35})
            wait_for(lambda: bool(window.skin_controller.error))
            assert layer.image is None and not layer.player.isPlaying()
            window.set_skin({'skin_background': window.settings['skin_background'], 'skin_mask': 40})
            assert window.skin_controller.error, 'Changing the mask must not hide a decoder error'
            window.set_skin({'skin_background': '', 'skin_mask': 35})
            assert video_editor.preview.background is None
            video_editor.close()
            assert layer.player.playbackState() == QMediaPlayer.StoppedState
            assert not theme._skin_active and window.sidebar.property('skinBackground') is None
            missing = 'utils/skins/missing.png'
            window.set_skin({'skin_background': missing, 'skin_mask': 35})
            assert window.skin_controller.error and layer.image is None
            window.set_skin({'skin_background': '', 'skin_mask': 35})
            window.close()
        # Saved relative asset paths survive window reconstruction.
        with patch.object(config, 'CONFIG_PATH', str(folder/'saved-state.json')), patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
            config.save({'version': config.STATE_VERSION, 'plugins_enabled': [], 'settings': {'skin_background': custom, 'skin_mask': 50, 'skin_sidebar': True, 'auto_update': False}})
            persisted = config.load()
        with patch('PySide6.QtCore.QTimer.singleShot'):
            restored = module.MainWindow([], [], state=persisted)
        assert restored.skin_controller.layer.image.pixelColor(0, 0) == QColor('#426CDB')
        assert restored.settings['skin_sidebar']
        assert restored.sidebar.property('skinBackground') == ('light' if theme.is_light() else 'dark')
        restored.close()
        theme.set_skin_active(False)
    print('PASS: copied/persisted image, default sidebar coverage, asynchronous import, translucent panels, plugin ownership, path validation, muted video/first-frame mode, pause/resume and stable video HWND')


if __name__ == '__main__':
    from dev.selfcheck_mpv import mta_lifetime
    with mta_lifetime():
        try:
            if '--tile-repaint' in sys.argv:
                check_tile_backdrop_repaint()
            else:
                main()
        finally:
            app = QApplication.instance()
            if app is not None:
                app.shutdown()
