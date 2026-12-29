"""后台检查常规设置顺序、隐藏选项保留和固定开启的卡死检测。"""
import gc
import os
from pathlib import Path
import sys
import tempfile
import weakref
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["DDM_NO_SAVE"] = "1"
os.environ["QT_QPA_PLATFORM"] = "offscreen"
from PySide6.QtWidgets import QApplication, QLabel, QCheckBox
from PySide6.QtCore import QCoreApplication, QEvent, SIGNAL
from ddm import app as app_module, config
from ddm.dialogs import CodecSettingsPanel, GeneralSettingsPage, SettingsDialog
from dev.selfcheck_tile_fullscreen import SilentPoller


def close_window(window):
    window.close()
    window.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def check_bilibili_logo():
    from ddm.settings_autosave_apply import apply_changes

    page = GeneralSettingsPage({'sidebar_bilibili_logo': False})
    assert page.following.section('preview').isAncestorOf(page.bilibili_logo)
    assert page.plugin_controls() == {}
    assert not page.bilibili_logo.isChecked()
    page.reset()
    assert page.values()['sidebar_bilibili_logo'] is True

    rooms = [{'room_id': '1001', 'uname': 'B站', 'live': True},
             {'room_id': 'douyu:2002', 'uname': '斗鱼'}]
    with patch.object(app_module.QTimer, 'singleShot'):
        window = app_module.MainWindow(rooms[:1], [], state={
            'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}})
    try:
        bili, = window.sidebar.items()
        assert not bili.platform_badge.isHidden(), 'Bilibili-only follows show the logo by default'
        assert not bili.platform_badge.pixmap().isNull()
        apply_changes(window, {'settings': {'sidebar_bilibili_logo': False}})
        assert bili.platform_badge.isHidden()
        apply_changes(window, {'settings': {'sidebar_bilibili_logo': True}})
        assert not bili.platform_badge.isHidden()
        apply_changes(window, {'settings': {'sidebar_platform_logos': False}})
        assert bili.platform_badge.isHidden()
        apply_changes(window, {'settings': {'sidebar_platform_logos': True}})
        assert not bili.platform_badge.isHidden()

        assert window.sidebar.add_room(rooms[1])
        bili, douyu = window.sidebar.items()
        assert bili.platform_badge.property('showPlatform') is True
        assert douyu.platform_badge.property('showPlatform') is True
        apply_changes(window, {'settings': {'sidebar_bilibili_logo': False}})
        assert bili.platform_badge.property('showPlatform') is False
        assert douyu.platform_badge.property('showPlatform') is True
        assert window.current_state()['settings']['sidebar_bilibili_logo'] is False
    finally:
        close_window(window)
        page.deleteLater()


def check_bili_viewing_report(app):
    key = 'bili_viewing_report'
    scope_key = 'bili_viewing_scope'
    limit_key = 'bili_viewing_stop_at_limit'
    dialog = SettingsDialog({}, {}, preview=True)
    try:
        page = dialog.general_page
        toggle = page.bili_viewing_report
        section = page.sections.section('viewing')
        assert section.isAncestorOf(toggle)
        assert section.grid.getItemPosition(section.grid.indexOf(toggle))[0] == 0
        assert section.grid.getItemPosition(section.grid.indexOf(page.bili_viewing_scope))[0] == 1
        assert toggle.accessibleName() == 'B站亲密度任务'
        limit = page.bili_viewing_stop_at_limit
        assert section.isAncestorOf(limit) and limit.isChecked() and not limit.isHidden()
        assert limit.accessibleName() == '自动停止上报'
        assert page.values()[key] is False
        assert page.values()[scope_key] == 'main'
        requests = []
        dialog.auto_save.requested.connect(requests.append)
        dialog.auto_save.start()
        limit.click()
        page.bili_viewing_scope.buttons['all'].click()
        toggle.click()
        dialog.auto_save.flush()
        assert requests[-1]['settings'] == {key: True, scope_key: 'all', limit_key: False}
        dialog.auto_save.acknowledge()
        options = page.viewing_options
        assert not options.isHidden()
        options.order.setCurrentIndex(options.order.findData('remaining'))
        assert '剩余轮数' in options.hint.text()
        assert page.values()['bili_viewing_order'] == 'remaining'
        options.order.setCurrentIndex(options.order.findData('frequent'))
        options.strategy.buttons['round'].click()
        from ddm.settings_viewing import PriorityDialog
        medal_requests = []
        dialog.medalsRequested.connect(medal_requests.append)

        def choose(picker):
            from PySide6.QtCore import Qt
            cards = picker.picker
            def matches():
                return [card.room_id for row in cards.model.rows if isinstance(row, list) for card in row]

            assert len(medal_requests) == 1 and not matches()
            assert not picker.save.isEnabled() and not picker.listing.count()
            dialog.medalsReady.emit('stale', {'103': True}, '')
            assert not matches()
            dialog.medalsReady.emit(medal_requests[0], {}, '请先登录 B 站')
            assert '登录' in cards.empty.text() and not picker.save.isEnabled()
            cards.medal.setCurrentIndex(cards.medal.findData('lit'))
            assert len(medal_requests) == 2
            dialog.medalsReady.emit(medal_requests[1], {'101': False, '102': True}, '')
            assert matches() == ['102'] and picker.save.isEnabled()
            cards.medal.setCurrentIndex(cards.medal.findData('unlit'))
            assert matches() == ['101']
            cards.medal.setCurrentIndex(0)
            assert matches() == ['101', '102']
            picker.add('103')
            assert not picker.priority
            cards.live_only.setChecked(True)
            assert matches() == ['101']
            cards.search.setText('Beta')
            assert not matches()
            cards.live_only.setChecked(False)
            assert matches() == ['102'] and len(medal_requests) == 2
            cards.search.clear()
            picker.picker.selected.emit('101')
            assert matches() == ['102']
            assert picker.listing.item(0).data(Qt.UserRole) == '101'
            assert 'Alpha' in picker.listing.item(0).text()
            assert not picker.up.isEnabled() and not picker.down.isEnabled()
            assert all(not b.text() and b.accessibleName() and b.toolTip()
                       for b in (picker.up, picker.down, picker.remove))
            picker.picker.selected.emit('102')
            picker.add('101')
            picker.add('other:1')
            picker.up.click()
            assert picker.priority == ['102', '101']
            picker.remove.click()
            assert picker.priority == ['101']
            return True
        options.rooms = {'101': {'name': 'Alpha', 'live': True}, '102': {'name': 'Beta'},
                         '103': {'name': 'Gamma'}, 'other:1': {}}
        saved = PriorityDialog(options.rooms, ['101', '103', '102'])
        try:
            saved.picker.load()
            saved.picker.receive_medals(saved.picker.pending, {'101': False, '102': True}, '')
            assert saved.listing.count() == 2
            assert '未点亮' in saved.listing.item(0).text() and '已点亮' in saved.listing.item(1).text()
            saved.down.click()
            assert saved.priority == ['102', '103', '101']
            saved.remove.click()
            assert saved.priority == ['102', '103']
        finally:
            close_window(saved)
        with patch.object(PriorityDialog, 'exec', choose):
            options.edit.click()
        dialog.auto_save.flush()
        assert requests[-1]['settings'] == {'bili_viewing_order': 'frequent',
                                             'bili_viewing_strategy': 'round',
                                             'bili_viewing_priority': ['101']}
        page.reset()
        assert options.isHidden() and not options.priority
        assert limit.isChecked() and page.values()[limit_key] is True
        assert options.order.currentData() == 'wall' and options.strategy.value() == 'single'
        assert page.values()[key] is False
        assert page.values()[scope_key] == 'main'
    finally:
        dialog.auto_save.stop()
        dialog.close()
        dialog.deleteLater()

    with tempfile.TemporaryDirectory(prefix='ddm-bili-viewing-') as directory, \
            patch.object(config, 'CONFIG_PATH', str(Path(directory) / 'config.json')), \
            patch.dict(os.environ, {'DDM_NO_SAVE': ''}), \
            patch.object(app_module.QTimer, 'singleShot'):
        state = {'version': config.STATE_VERSION, 'plugins_enabled': [],
                 'settings': {'close_behavior': 'exit', key: True, scope_key: 'all'}}
        config.save(state, raise_errors=True)
        window = app_module.MainWindow([], [], layout_id='1x1', state=config.load())
        try:
            assert window.bili_viewing.timer.isActive()
            assert window.bili_viewing.scope == 'all'
            assert window.settings[limit_key] is True
            window._remote_settings_saved({'settings': {limit_key: False}})
            assert window.bili_viewing.timer.isActive()
            assert config.load()['settings'][limit_key] is False
            assert window.bili_intimacy.timer.isActive()
            window._remote_settings_saved({'settings': {key: False, scope_key: 'main'}})
            assert not window.bili_viewing.timer.isActive()
            assert not window.bili_intimacy.timer.isActive()
            assert config.load()['settings'][key] is False
            assert config.load()['settings'][scope_key] == 'main'
        finally:
            close_window(window)
            app.processEvents()


def check_folder_collapse_mode(app):
    from ddm.ui import SegmentedControl
    from ddm.settings_autosave_apply import apply_changes
    assert config.DEFAULT_SETTINGS['folder_collapse_mode'] == 'all'
    for initial, expected in (({}, 'all'), ({'folder_collapse_mode': 'previous'}, 'previous'),
                              ({'folder_collapse_mode': 'unknown'}, 'all')):
        page = GeneralSettingsPage(initial)
        combo = page.folder_collapse_mode
        assert isinstance(combo, SegmentedControl)
        assert page.following.section('following').isAncestorOf(combo)
        assert combo.accessibleName() == '全部展开后的收起方式'
        assert list(combo.buttons) == ['all', 'previous']
        from PySide6.QtWidgets import QComboBox
        assert not combo.findChildren(QComboBox), 'Collapse modes are inline choices, not a dropdown'
        label = next(label for label in page.findChildren(QLabel) if label.text() == combo.accessibleName())
        grid = page.following.section('following').grid
        assert grid.getItemPosition(grid.indexOf(label))[0] == grid.getItemPosition(grid.indexOf(combo))[0]
        assert [button.text() for button in combo.buttons.values()] == ['全部收起', '恢复原状']
        assert page.values()['folder_collapse_mode'] == expected
        assert page.folder_collapse_hint.isHidden() == (expected != 'previous')
        combo.buttons['previous'].click()
        assert page.values()['folder_collapse_mode'] == 'previous'
        assert not page.folder_collapse_hint.isHidden()
        assert '仅收起本次全部展开前已收起的文件夹' in page.folder_collapse_hint.text()
        combo.buttons['all'].click()
        assert page.folder_collapse_hint.isHidden()
        combo.buttons['previous'].click()
        page.reset()
        assert page.values()['folder_collapse_mode'] == 'all'
        assert page.folder_collapse_hint.isHidden()
        page.deleteLater()
    # The generic settings delta includes the segment buttons without worker-specific state.
    dialog = SettingsDialog({'folder_collapse_mode': 'all'}, {}, preview=True)
    try:
        requests = []
        dialog.auto_save.requested.connect(requests.append)
        dialog.auto_save.start()
        combo = dialog.general_page.folder_collapse_mode
        combo.buttons['previous'].click()
        dialog.auto_save.flush()
        assert requests[-1]['settings'] == {'folder_collapse_mode': 'previous'}
        assert dialog.settings()['folder_collapse_mode'] == 'previous'
    finally:
        dialog.auto_save.stop()
        dialog.close()
        dialog.deleteLater()
    with tempfile.TemporaryDirectory(prefix='ddm-folder-mode-') as directory:
        path = str(Path(directory) / 'config.json')
        with patch.object(config, 'CONFIG_PATH', path), patch.dict(os.environ, {'DDM_NO_SAVE': ''}):
            config.save({'version': 'fixture', 'settings': {'folder_collapse_mode': 'previous'}},
                        raise_errors=True)
            assert config.load()['settings']['folder_collapse_mode'] == 'previous'
    with patch('ddm.app.QTimer.singleShot', lambda *args: None), \
            patch.object(app_module, 'StatusPoller', SilentPoller), \
            patch.object(app_module, 'StatsPoller', SilentPoller), \
            patch.object(config, 'save') as saved:
        window = app_module.MainWindow([], [], layout_id='1x1', state={'plugins_enabled': [],
            'settings': {'folder_collapse_mode': 'previous', 'auto_update': False,
                         'close_behavior': 'exit'}})
        try:
            assert window.sidebar.folder_collapse_mode == 'previous', 'Apply the persisted choice at startup'
            window._remote_settings_saved({'settings': {'folder_collapse_mode': 'all'}})
            assert window.sidebar.folder_collapse_mode == 'all'
            assert window.current_state()['settings']['folder_collapse_mode'] == 'all'
            assert saved.call_args.args[0]['settings']['folder_collapse_mode'] == 'all'
            apply_changes(window, {'settings': {'folder_collapse_mode': 'previous'}})
            assert window.sidebar.folder_collapse_mode == 'previous'
            assert saved.call_args.args[0]['settings']['folder_collapse_mode'] == 'previous'
        finally:
            close_window(window)
            app.processEvents()
    print('PASS: folder collapse choice, following section, reset, autosave delta, temporary persistence, startup and remote apply')


def check_wall_toggle(key, section_key, *, default=True):
    dialog = SettingsDialog({}, {}, preview=True)
    try:
        requests = []
        dialog.auto_save.requested.connect(requests.append)
        dialog.auto_save.start()
        page = dialog.general_page
        toggle = page._checks[key]
        assert toggle.isChecked() is default
        dialog.nav.setCurrentRow(dialog.PAGE_INDEX['wall'])
        section = page.wall.sections.section(section_key)
        assert section.isAncestorOf(toggle)
        label = next(label for label in section.findChildren(QLabel) if label.buddy() is toggle)
        dialog.show()
        for width, height in ((1000, 720), (1440, 900)):
            dialog.resize(width, height)
            QApplication.processEvents()
            assert section.rect().contains(label.geometry()) and section.rect().contains(toggle.geometry())
            assert label.geometry().right() < toggle.geometry().left()
        toggle.click()
        dialog.auto_save.flush()
        assert requests[-1]['settings'] == {key: not default}
        reopened = GeneralSettingsPage(dialog.settings())
        assert reopened._checks[key].isChecked() is not default
        reopened.reset()
        assert reopened.values()[key] is default
        reopened.deleteLater()
    finally:
        dialog.auto_save.stop()
        close_window(dialog)


def check_entry_quality(app):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from ddm.settings_autosave_apply import apply_changes

    defaults = {'entry_quality': 'platform', 'main_entry_quality': 0, 'secondary_entry_quality': 720}
    dialog = SettingsDialog({'auto_quality': False}, {}, preview=True)
    changed = {'auto_quality': True, 'entry_quality': 1080, 'main_entry_quality': 'inherit',
               'secondary_entry_quality': 480}
    try:
        requests = []
        dialog.auto_save.requested.connect(requests.append)
        dialog.auto_save.start()
        page = dialog.general_page
        combos = page.entry_quality_controls
        dialog.nav.setCurrentRow(dialog.PAGE_INDEX['playback'])
        card = page.playback.sections.section('entry_quality')
        hint = next(label for label in card.findChildren(QLabel) if label.objectName() == 'SettingsHint')
        assert '双击加入' in hint.text()
        assert '支持自动画质的平台会按网络情况调档' in hint.text()
        assert {key: combo.currentData() for key, combo in combos.items()} == defaults
        assert combos['entry_quality'].currentText() == '使用平台默认画质'
        assert combos['entry_quality'].isEnabled() and not combos['main_entry_quality'].isEnabled()
        page.split_entry_quality.click()
        for key, combo in combos.items():
            assert combo.isEnabled() and card.isAncestorOf(combo)
            assert combo.itemText(combo.findData('platform')) == '使用平台默认画质'
            combo.setCurrentIndex(combo.findData(changed[key]))
        dialog.auto_save.flush()
        assert requests[-1]['settings'] == changed
        dialog.show()
        for width, height in ((1000, 720), (1440, 900)):
            dialog.resize(width, height)
            app.processEvents()
            assert card.rect().contains(hint.geometry())
            assert hint.height() >= hint.heightForWidth(hint.width())
            for combo in combos.values():
                label = next(label for label in card.findChildren(QLabel) if label.buddy() is combo)
                assert label.geometry().right() < combo.geometry().left()
                assert card.rect().contains(combo.geometry())
        page.reset()
        assert page.split_entry_quality.isChecked()
        assert {key: combo.currentData() for key, combo in combos.items()} == defaults
    finally:
        dialog.auto_save.stop()
        close_window(dialog)

    rooms = [dict(room_id=str(number), uname=f'主播 {number}', live=False) for number in (1001, 1002, 1003)]
    state = {'plugins_enabled': [], 'settings': {'close_behavior': 'exit'}}
    with patch.object(app_module.QTimer, 'singleShot'), \
            patch.object(app_module, 'StatusPoller', SilentPoller), \
            patch.object(app_module, 'StatsPoller', SilentPoller):
        window = app_module.MainWindow(rooms, rooms[:2], layout_id='two_rows', state=state)
    try:
        original = {tile.room['room_id']: tile for tile in window.wall.tiles if tile.room.get('room_id')}
        original['1001'].set_quality(80)
        original['1002'].set_quality(400)
        apply_changes(window, {'settings': changed})
        assert window.current_state()['settings'].items() >= changed.items()
        window._on_layout_changed('2x2')
        assert {rid: window._tile_of(rid).quality for rid in original} == {'1001': 80, '1002': 400}
        target = next(tile for tile in window.wall.tiles if not tile.room.get('room_id'))
        window.wall.roomDropped.emit(target, '1003')
        assert target.room['_entry_pending_height'] == 1080
        item = next(item for item in window.sidebar.items() if item.room['room_id'] == '1003')
        window._clear_tile_room(target)
        QTest.mouseDClick(item, Qt.LeftButton)
        assert window._tile_of('1003') is target
        assert target.room.get('_entry_pending_height') == 1080
        window._clear_tile_room(target)
        window._on_layout_changed('main3')
        apply_changes(window, {'settings': dict(changed, entry_quality=0, main_entry_quality=0,
                                                secondary_entry_quality=0)})
        QTest.mouseDClick(item, Qt.LeftButton)
        assert window._tile_of('1003').room.get('_entry_pending_height') == 0
        assert '_entry_pending_height' not in item.room
    finally:
        close_window(window)
    print('PASS: entry quality defaults, role toggle, settings autosave, sizing, new drop and layout preservation')


def check_keep_screen_awake(app):
    key = 'keep_screen_awake'
    assert config.DEFAULT_SETTINGS[key] is False
    dialog = SettingsDialog({}, {}, preview=True)
    try:
        requests = []
        dialog.auto_save.requested.connect(requests.append)
        dialog.auto_save.start()
        page = dialog.general_page
        toggle = page._checks[key]
        assert toggle.isEnabled() == (sys.platform == 'win32')
        assert not toggle.isChecked()
        toggle.setChecked(True)
        dialog.auto_save.flush()
        assert requests[-1]['settings'] == {key: True}
        assert dialog.settings()[key] is True
        page.reset()
        assert page.values()[key] is False
    finally:
        dialog.auto_save.stop()
        dialog.close()
        dialog.deleteLater()

    with tempfile.TemporaryDirectory(prefix='ddm-screen-awake-') as directory, \
            patch.object(config, 'CONFIG_PATH', str(Path(directory) / 'config.json')), \
            patch.dict(os.environ, {'DDM_NO_SAVE': ''}), \
            patch('ddm.app.QTimer.singleShot', lambda *args: None), \
            patch.object(app_module, 'StatusPoller', SilentPoller), \
            patch.object(app_module, 'StatsPoller', SilentPoller), \
            patch.object(app_module, 'ScreenAwake') as screen_awake:
        state = {'plugins_enabled': [], 'settings': {'auto_update': False, 'close_behavior': 'exit'}}
        window = app_module.MainWindow([], [], layout_id='1x1', state=state)
        awake = screen_awake.return_value
        try:
            awake.set_enabled.assert_called_once_with(False)
            window._remote_settings_saved({'settings': {key: True}})
            awake.set_enabled.assert_called_with(True)
            assert config.load()['settings'][key] is True
            window._remote_settings_saved({'settings': {key: False}})
            awake.set_enabled.assert_called_with(False)
            assert config.load()['settings'][key] is False
            window._remote_settings_saved({'settings': {key: True}})
        finally:
            close_window(window)
            app.processEvents()
        awake.set_enabled.assert_called_with(False)

        awake.reset_mock()
        reopened = app_module.MainWindow([], [], layout_id='1x1', state=config.load())
        try:
            awake.set_enabled.assert_called_once_with(True)
        finally:
            close_window(reopened)
            app.processEvents()
        awake.set_enabled.assert_called_with(False)
    print('PASS: screen awake default, reset, autosave, remote apply, startup and exit')


def check_volume_page_lifetime():
    """The volume signal must not retain its parent page until cyclic GC."""
    gc_was_enabled = gc.isenabled()
    gc.disable()
    try:
        page = GeneralSettingsPage({"default_volume": 21})
        for volume in (0, 17, 100):
            page.volume_slider.setValue(volume)
            assert page.volume_label.text() == str(volume)
            assert page.values()["default_volume"] == volume
        page_ref = weakref.ref(page)
        del page
        assert page_ref() is None, "Volume callback retains the settings page"
    finally:
        if gc_was_enabled:
            gc.enable()


def check_volume_normalization(app):
    """Saved settings update current players and are inherited by later playback."""
    with patch('ddm.app.QTimer.singleShot', lambda *args: None):
        window = app_module.MainWindow([], [], layout_id='1x1', state={'plugins_enabled': [],
            'settings': {'auto_update': False, 'close_behavior': 'exit'}})
    try:
        tile = window.wall.tiles[0]
        tile.set_room({'room_id': '1', 'uname': 'Fixture'})
        with patch.object(app_module.TilePlayer, 'play') as play:
            window._play_on(tile, 'http://127.0.0.1:9/test', 250, 'app')
            player = window.players[tile]
            assert player.volume_normalization is False
            player.player = Mock()
            player.set_audio_channel(3)
            play.reset_mock()
            from ddm.audio_normalization import preset_curve
            curve = preset_curve('spotify')
            window._remote_settings_saved({'settings': {'volume_normalization': True,
                                                        'volume_normalization_curve': curve}})
            assert player.volume_normalization is True
            assert player.normalization_curve == curve
            assert 'ddm_meter' in player.player.af and 'pan=' in player.player.af
            assert window.current_state()['settings']['volume_normalization'] is True
            play.assert_not_called()
            window._remote_settings_saved({'settings': {'volume_normalization': False}})
            assert 'ddm_meter' not in player.player.af and 'pan=' in player.player.af
            # A newly created player also inherits the saved switch before playback.
            window._stop_tile(tile)
            window.settings['volume_normalization'] = True
            window._play_on(tile, 'http://127.0.0.1:9/test', 250, 'app')
            assert window.players[tile].volume_normalization is True
            assert window.players[tile].normalization_curve == curve
    finally:
        close_window(window)
        app.processEvents()


def check_settings_lifetime(app):
    with patch('ddm.app.QTimer.singleShot', lambda *args: None):
        window = app_module.MainWindow([], [], layout_id='1x1', state={'plugins_enabled': []})
    try:
        layer = window.skin_controller.layer
        receivers = layer.receivers(SIGNAL('frameReady()'))
        for result in (SettingsDialog.Rejected, SettingsDialog.Accepted, SettingsDialog.Rejected):
            def execute(dialog):
                dialog.nav.setCurrentRow(1)
                dialog.done(result)
                return result
            with patch.object(SettingsDialog, 'exec', execute):
                assert window.open_settings() == (result == SettingsDialog.Accepted)
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            app.processEvents()
            assert not window.findChildren(SettingsDialog), '关闭设置后必须释放整棵页面控件'
            assert layer.receivers(SIGNAL('frameReady()')) == receivers, '不能累积后台预览更新连接'
    finally:
        close_window(window)


def check_codecs(app):
    expected = ("auto", "d3d11va-copy", "none", "d3d11va", "dxva2")
    assert tuple(config.DECODE_LABELS) == expected
    assert config.DEFAULT_SETTINGS["bili_codec"] == "avc"
    assert config.codec_settings({})["bili_codec"] == "avc"
    basic = CodecSettingsPanel({})
    events = []
    basic.changed.connect(events.append)
    assert basic.values() == {"bili_codec": "avc", "decode_mode": "auto"}
    assert basic.bili_codec.accessibleName() == "直播源格式"
    assert "AV1（仅B站）" in basic.bili_codec.itemText(basic.bili_codec.findData("av1"))
    assert any(label.text() == "直播源格式" for label in basic.findChildren(QLabel))
    assert basic.decode_mode.count() == 5
    assert tuple(basic.decode_mode.itemData(i) for i in range(5)) == expected
    assert not hasattr(basic, "advanced_decode") and not events
    basic.decode_mode.setCurrentIndex(basic.decode_mode.findData("dxva2"))
    assert basic.values()["decode_mode"] == "dxva2"
    basic.decode_mode.setCurrentIndex(basic.decode_mode.findData("auto"))
    assert basic.decode_mode.count() == 5 and len(events) == 2
    for mode in expected:
        saved = {"bili_codec": "av1", "decode_mode": mode}
        restored = CodecSettingsPanel(config.codec_settings(saved))
        assert restored.values() == saved
        assert restored.decode_mode.count() == 5
    inherited = CodecSettingsPanel({}, defaults={"bili_codec": "avc", "decode_mode": "dxva2"})
    inherited.changed.connect(events.append)
    assert inherited.decode_mode.count() == 6
    assert inherited.values() == {} and "颜色" in inherited.decode_hint.text()
    inherited.set_defaults({"bili_codec": "av1", "decode_mode": "auto"})
    assert inherited.values() == {} and len(events) == 2
    assert "多窗" in inherited.decode_hint.text()
    assert config.codec_settings({"hw_decode": False})["decode_mode"] == "none"
    assert config.codec_overrides({"bili_codec": "bad", "decode_mode": "none", "x": 1}) == {
        "decode_mode": "none"}
    assert config.codec_overrides(None) == {}
    assert config.codec_overrides({"decode_mode": "d3d11va-copy"}) == {
        "decode_mode": "d3d11va-copy"}
    compatibility = CodecSettingsPanel({"bili_codec": "avc", "decode_mode": "d3d11va-copy"})
    assert compatibility.values()["decode_mode"] == "d3d11va-copy"
    compatibility_page = GeneralSettingsPage(compatibility.values())
    assert "兼容硬解" in compatibility_page.codec_editor.decode_control.currentText()
    panel = CodecSettingsPanel({"bili_codec": "av1", "decode_mode": "none"})
    assert panel.values() == {"bili_codec": "av1", "decode_mode": "none"}
    page = GeneralSettingsPage(panel.values())
    assert page._checks['sidebar_platform_logos'].isHidden(), 'Bilibili-only settings must not show a platform-logo switch'
    assert page.codec_editor.values() == panel.values()
    with patch("ddm.dialogs.CodecSettingsDialog") as mocked:
        assert not page.codec_editor.isHidden()
        page.codec_editor.source_buttons['hevc'].click()
        page.codec_editor.decode_control.setCurrentIndex(page.codec_editor.decode_control.findData('d3d11va'))
        mocked.assert_not_called()
    assert not page.codec_editor.isHidden()
    assert page.values()['bili_codec'] == 'hevc'
    assert page.values()['decode_mode'] == 'd3d11va'
    rooms = [{"room_id": str(1001 + i), "uname": f"测试{i}", "live": True}
             for i in range(3)]
    settings = {"bili_codec": "av1", "recording_enabled": False,
                "recording_replay_enabled": False, "preview_on_hover": False,
                "danmaku_enabled": False, "auto_quality": False}
    with patch("ddm.app.QTimer.singleShot", lambda *args: None), \
            patch.object(app_module.MainWindow, "sync_danmaku"), \
            patch.object(app_module.MainWindow, "refresh_status"), \
            patch.object(app_module.MainWindow, "refresh_stats"), \
            patch.object(app_module.StreamResolver, "start"):
        window = app_module.MainWindow(rooms, [dict(room) for room in rooms], layout_id="1x3",
            state={"plugins_enabled": [], "settings": settings})
        window.show()
        app.processEvents()
        first, other, plugin_tile = window.wall.tiles[:3]
        plugin = SimpleNamespace(kind="huya")
        with patch.object(window.plugins, "platform_for", side_effect=lambda rid:
                          plugin if rid == "1003" else None):
            try:
                with patch.object(window, "start_tile") as restart:
                    window._set_tile_codecs(first, {"bili_codec": "hevc", "decode_mode": "none"})
                    restart.assert_called_once_with(first)
                    assert other.codec_overrides == {}
                    restart.reset_mock()
                    window._set_tile_codecs(first, first.codec_overrides)
                    restart.assert_not_called()
                assert window.media_options(first) == ("hwdec=no",)
                assert window.media_options(other) == ()
                window.start_tile(first)
                assert window._resolvers[first].codec == "hevc"
                window.start_tile(other)
                assert window._resolvers[other].codec == "av1"
                assert "等待新流" in window._codec_status(first)
                window._resolvers.clear()
                with patch.object(app_module.TilePlayer, "play") as play:
                    window._play_on(first, "http://127.0.0.1:9/test", 250, "app")
                    assert play.call_args.kwargs["options"] == ("hwdec=no",)
                player = window.players[first]
                player.decode_mode = "none"
                assert "H.264" in window._codec_status(first)
                assert "首选 HEVC" in window._codec_status(first)
                first.codec_overrides["decode_mode"] = "d3d11va"
                assert "故障回退" in window._codec_status(first)
                player.decode_mode = "auto"
                first.codec_overrides["decode_mode"] = "auto"
                assert "实际：等待首帧" in window._codec_status(first)
                first.codec_overrides["decode_mode"] = "none"
                menu = first.build_menu()
                try:
                    assert any("当前窗口编解码设置" in action.text() for action in menu.actions())
                    next(action for action in menu.actions()
                         if "当前窗口编解码设置" in action.text()).trigger()
                finally:
                    menu.deleteLater()
                    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
                dialog = window._codec_dialogs[first]
                assert dialog.isVisible() and dialog._status_timer.isActive()
                window._open_tile_codecs(first)
                assert window._codec_dialogs[first] is dialog
                window._open_tile_codecs(plugin_tile)
                plugin_controls = window._codec_dialogs[plugin_tile].controls
                assert plugin_controls.bili_codec.isEnabled()
                assert "HEVC、H.264" in plugin_controls.hint.text()
                window._codec_dialogs[plugin_tile].close()
                with patch.object(window, "start_tile") as restart, \
                        patch.object(app_module, "SettingsDialog") as global_dialog:
                    global_dialog.Accepted = int(SettingsDialog.DialogCode.Accepted)
                    global_dialog.return_value.exec.return_value = int(SettingsDialog.DialogCode.Accepted)
                    global_dialog.return_value.settings.return_value = {"bili_codec": "avc"}
                    global_dialog.return_value.shortcuts.return_value = {}
                    global_dialog.return_value.enabled_plugins.return_value = []
                    global_dialog.return_value.restart_requested = False
                    global_dialog.return_value.update_page.install_requested = False
                    global_dialog.return_value._loaded_pages = {}
                    window.open_settings()
                    assert [call.args[0] for call in restart.call_args_list] == [other, plugin_tile], \
                        "全局格式变化应重连所有跟随窗口，保留独立设置"
                    assert "H.264" in dialog.controls.bili_codec.itemText(0)
                    restart.reset_mock()
                    global_dialog.return_value.settings.return_value = {"bili_codec": "av1"}
                    window.open_settings()
                    assert [call.args[0] for call in restart.call_args_list] == [other, plugin_tile]
                    assert "AV1（仅B站）" in dialog.controls.bili_codec.itemText(0)
                    restart.reset_mock()
                    global_dialog.return_value.settings.return_value = {"decode_mode": "dxva2"}
                    window.open_settings()
                    assert [call.args[0] for call in restart.call_args_list] == [other, plugin_tile], \
                        "全局解码变化应影响跟随的所有平台，保留独立窗口"
                first.set_paused(True)
                with patch.object(window, "start_tile") as restart:
                    dialog.controls.decode_mode.setCurrentIndex(
                        dialog.controls.decode_mode.findData("d3d11va"))
                    restart.assert_not_called()
                    assert first.codec_reconnect_pending
                    assert "恢复播放" in window._codec_status(first)
                    window._on_pause_toggled(first.room)
                    restart.assert_called_once_with(first)
                first.codec_reconnect_pending = False
                with patch.object(window, "start_tile") as restart:
                    dialog._reset_inheritance()
                    restart.assert_called_once_with(first)
                    assert first.codec_overrides == {}
                window._set_tile_codecs(first, {"bili_codec": "hevc"})
                first.set_room(dict(rooms[1]))
                assert first.codec_overrides == {"bili_codec": "hevc"}, "换台保留单窗设置"
                saved = window.current_state()
                _, restored = config.build_rooms(saved)
                assert restored[0]["codec_overrides"] == {"bili_codec": "hevc"}
                first.set_room(None)
                _, restored = config.build_rooms(window.current_state())
                assert restored[0]["codec_overrides"] == {"bili_codec": "hevc"}
                dialog.close()
                assert not dialog._status_timer.isActive() and first not in window._codec_dialogs
            finally:
                close_window(window)
                app.processEvents()


def main():
    app = QApplication([])
    if '--folder-mode-only' in sys.argv:
        check_folder_collapse_mode(app)
        check_bili_viewing_report(app)
        return
    if '--entry-quality-only' in sys.argv:
        check_entry_quality(app)
        return
    check_keep_screen_awake(app)
    if '--screen-awake-only' in sys.argv:
        return
    check_entry_quality(app)
    check_wall_toggle('show_custom_grid_drag_dashes', 'custom')
    check_wall_toggle('in_tile_replacement', 'exchange')
    check_wall_toggle('follow_dropped_room', 'exchange', default=False)
    check_bili_viewing_report(app)
    assert config.DEFAULT_SETTINGS['video_fit'] is False
    fit_page = GeneralSettingsPage({})
    fit = fit_page._checks['video_fit']
    assert fit_page.wall.sections.section('display').isAncestorOf(fit)
    assert fit_page.values()['video_fit'] is False
    fit.click()
    assert fit_page.values()['video_fit'] is True
    reopened_fit_page = GeneralSettingsPage(fit_page.values())
    assert reopened_fit_page._checks['video_fit'].isChecked()
    fit_page.reset()
    assert fit_page.values()['video_fit'] is False
    assert config.DEFAULT_VOLUME == config.DEFAULT_SETTINGS['default_volume'] == 40
    assert GeneralSettingsPage({}).values()['default_volume'] == 40
    assert config.DEFAULT_SETTINGS['volume_normalization'] is False
    assert GeneralSettingsPage({}).values()['bili_live_catchup'] is False
    catchup_page = GeneralSettingsPage({'bili_live_catchup': True})
    catchup = catchup_page._checks['bili_live_catchup']
    label = next(label for label in catchup_page.findChildren(QLabel) if label.buddy() is catchup)
    assert label.text() == 'B 站直播默认开启自动追帧'
    assert '跨重启保存' in label.toolTip()
    assert label.toolTip() == catchup.toolTip()
    assert catchup_page.values()['bili_live_catchup'] is True
    catchup.click()
    assert catchup_page.values()['bili_live_catchup'] is False
    catchup.click()
    catchup_page.reset()
    assert catchup_page.values()['bili_live_catchup'] is False
    assert GeneralSettingsPage({}).values()['volume_normalization'] is False
    normalization_page = GeneralSettingsPage({'volume_normalization': True})
    assert normalization_page.values()['volume_normalization'] is True
    normalization_page.reset()
    assert normalization_page.values()['volume_normalization'] is False
    from ddm.player import TilePlayer
    from PySide6.QtWidgets import QWidget
    player = TilePlayer(QWidget())
    assert player.volume == 40
    player.release()
    page = GeneralSettingsPage({"auto_quality": False, "sidebar_card_mode": False,
                                "freeze_watch": False, "default_volume": 21})
    grid = page.layout().itemAt(1).layout()
    labels = {label.text() for label in page.findChildren(QLabel)}
    labels.update(box.text() or box.accessibleName() for box in page._checks.values())
    anchor = page._checks['sidebar_platform_logos']
    assert grid.indexOf(anchor) >= 0, 'Keep the released plugin insertion anchor'
    assert page.codec_editor.accessibleName() == '编解码设置'
    assert set([
        "关注列表刷新间隔", "新建格子初始静音", "全屏时独享声音", "交换时声音跟随主播",
        "音量均衡（减小直播间音量差异）",
        "自动切换紧凑列表", "自动切换数量", "紧凑关注卡片显示背景图（Banner／封面）",
        "关注栏直播预览", "显示关注栏平台 Logo",
        "格子初始音量"]).issubset(labels)
    assert page.layout().itemAt(0).layout().count() == 1
    assert {"auto_quality", "freeze_watch", "sidebar_card_mode"}.isdisjoint(page._checks)
    values = page.values()
    assert values["auto_quality"] is False and values["sidebar_card_mode"] is False
    assert values["freeze_watch"] is True and values["default_volume"] == 21
    page._checks["sidebar_platform_logos"].setChecked(False)
    page._checks['sidebar_compact_background'].setChecked(False)
    assert page.values()['sidebar_compact_background'] is False
    assert page.values()["sidebar_platform_logos"] is False
    # 直播编码跟着解码方式走：两档都是「B 站这一路怎么播」的选择。
    assert values["bili_codec"] == config.DEFAULT_SETTINGS["bili_codec"]
    page._checks["sidebar_auto_compact"].setChecked(False)
    assert not page.compact_threshold_spin.isEnabled()
    page.reset()
    assert page.compact_threshold_spin.isEnabled()
    from ddm.audio_normalization import normalize_curve
    expected = dict(config.DEFAULT_SETTINGS, volume_normalization_curve=normalize_curve())
    assert all(page.values()[key] == expected[key] for key in page.values())
    app_module.StatusPoller = app_module.StatsPoller = SilentPoller
    with patch("ddm.app.QTimer.singleShot", lambda *args: None):
        window = app_module.MainWindow([], [], state={"plugins_enabled": [],
            "settings": {"freeze_watch": False, "auto_update": False}})
    assert window.settings["freeze_watch"] is True, "Old setting disabled always-on detection"
    assert window.settings['default_volume'] == 40
    assert all(tile.volume == 40 for tile in window.wall.tiles), 'First-launch slots must start at 40'
    close_window(window)
    app.processEvents()
    for default_volume in (40, 0, 100):
        state = {'plugins_enabled': [], 'settings': {
            'default_volume': default_volume, 'auto_update': False}}
        with patch('ddm.app.QTimer.singleShot', lambda *args: None):
            window = app_module.MainWindow([], [], layout_id='1x1', state=state)
        try:
            first = window.wall.tiles[0]
            assert first.volume == default_volume, 'Startup empty slots must use the configured default volume'
            first.set_volume(17)
            window.settings['default_volume'] = 23
            window._on_layout_changed('2x2')
            assert [tile.volume for tile in window.wall.tiles] == [17, 23, 23, 23]
            assert all(tile.volume_slider.value() == tile.volume
                       and tile.volume_label.text() == str(tile.volume) for tile in window.wall.tiles)
            window.wall.tiles[1].set_room({'room_id': '1', 'uname': 'Fixture'})
            assert window.wall.tiles[1].volume == 23, 'Replacing a room must preserve slot volume'
            saved = window.current_state()
            _, wall = config.build_rooms(saved)
            assert [room['volume'] for room in wall] == [17, 23, 23, 23]
        finally:
            close_window(window)
    state = {'plugins_enabled': [], 'settings': {'default_volume': 40, 'auto_update': False},
             'wall': [{'room_id': '1', 'volume': 42}, {'room_id': '2', 'volume': 0},
                      {'room_id': '3'}, {'room_id': ''}, {'room_id': '', 'volume': 17}]}
    rooms, wall = config.build_rooms(state)
    assert [room['volume'] for room in wall] == [42, 0, 40, 40, 17], 'Only missing values should inherit the default'
    with patch('ddm.app.QTimer.singleShot', lambda *args: None):
        window = app_module.MainWindow(rooms, wall, layout_id='corner', state=state)
    try:
        assert [tile.volume for tile in window.wall.tiles] == [42, 0, 40, 40, 17, 40]
    finally:
        close_window(window)
    check_volume_page_lifetime()
    check_volume_normalization(app)
    check_settings_lifetime(app)
    check_codecs(app)
    check_bilibili_logo()
    print("PASS: unified codec settings, per-window overrides, general settings and default volumes")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="ddm-settings-plugins-") as directory, \
            patch("ddm.plugins.DEFAULT_PLUGINS_DIR", directory):
        main()
