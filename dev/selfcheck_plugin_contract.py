"""插件装载、事件、平台注册与卸载契约；只使用临时插件和内存设置。"""
from pathlib import Path
import json
import re
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import plugins as api
from ddm import plugin_updates


SOURCE = '''from ddm.plugins import Plugin, Platform
class DemoPlatform(Platform):
    kind = 'smoke'
    label = '测试平台'
    def matches(self, room_id):
        return room_id.startswith('smoke:')
class Demo(Plugin):
    name = '测试插件'
    def on_load(self, context):
        self.events = []
        context.register_platform(DemoPlatform())
    def on_event(self, event, payload):
        self.events.append((event, payload))
    def on_unload(self):
        self.unloaded = True
plugin = Demo()
'''


class PluginContractTests(unittest.TestCase):
    def test_failing_handler_and_unsubscribe_during_dispatch(self):
        manager = api.PluginManager()
        plugin = api.Plugin()
        plugin.context = ctx = api.PluginContext(manager, 'test')
        manager.plugins = [plugin]
        calls = []
        def first(event, data):
            ctx.unsubscribe(token)
            raise ValueError('bad handler')
        ctx.subscribe(api.EVENT_SETTINGS, first)
        token = ctx.subscribe(api.EVENT_SETTINGS, lambda *_: calls.append('removed'))
        ctx.subscribe(api.EVENT_SETTINGS, lambda *_: calls.append('last'))
        with patch('ddm.plugins.traceback.print_exc') as report:
            manager.settings_changed({'appearance_mode'})
        report.assert_called_once()
        self.assertEqual(calls, ['last'])
        manager.unload()

    def test_owned_subscriptions_filter_room_and_isolate_callbacks(self):
        manager = api.PluginManager()
        a, b = api.Plugin(), api.Plugin()
        a.context = ctx = api.PluginContext(manager, 'a')
        b.context = api.PluginContext(manager, 'b')
        manager.plugins = [a, b]
        a.on_event, b.on_event = Mock(), Mock()
        self.assertGreaterEqual(ctx.api_version, 1)
        self.assertTrue(ctx.supports('events'))
        self.assertFalse(ctx.supports('unknown'))
        with self.assertRaises(ValueError):
            ctx.subscribe('unknown', print)
        calls = []
        def receive(event, data):
            calls.append(data.pop('room_id'))
        token = ctx.subscribe(api.EVENT_DANMAKU, receive, room_id='1')
        self.assertEqual(ctx.subscribe(api.EVENT_DANMAKU, receive, room_id='1'), token)
        self.assertFalse(b.context.unsubscribe(token))
        manager.emit(api.EVENT_DANMAKU, room_id='2')
        manager.emit(api.EVENT_DANMAKU, room_id='1')
        self.assertEqual(calls, ['1'])
        a.on_event.assert_not_called()
        b.on_event.assert_called_with(api.EVENT_DANMAKU, {'room_id': '1'})
        self.assertTrue(ctx.unsubscribe(token))
        manager.emit(api.EVENT_DANMAKU, room_id='1')
        self.assertEqual(calls, ['1'])
        manager.settings_changed({'appearance_mode', 'api_key', 'recording_dir'})
        b.on_event.assert_called_with('settings.changed', {'keys': ('appearance_mode',)})
        manager.unload()
        self.assertFalse(ctx.supports('events'))
        self.assertFalse(ctx.unsubscribe(token))

    def test_export_only_selected_segments_and_reject_evicted_parts(self):
        from ddm.recording_memory_buffer import ReplayBuffer
        from io import BytesIO
        ring = ReplayBuffer(60, 1024)
        for i in range(3):
            ring.open_part(i)
            ring.append(i, bytes([i]))
            ring.finish_part(i)
            ring.describe(i, i, i+1)
        with self.assertRaises(RuntimeError):
            ring.begin_export(60, numbers=(0, 4))
        snapshot = ring.begin_export(60, numbers=(1,))
        output = BytesIO()
        snapshot.write_to(output)
        snapshot.close()
        self.assertEqual(output.getvalue(), bytes([1]))

    def test_room_subscriptions_share_clients_filter_history_and_publish_deltas(self):
        host = SimpleNamespace(settings={}, _closing=False, _danmaku_clients={}, _danmaku_status={},
                               wall=SimpleNamespace(tiles=[]), sync_danmaku=Mock())
        data = [dict(room_id='1', live=True, live_start_ts=100, cookie='secret'),
                dict(room_id='abc:2', live_known=False, title='room')]
        host.sidebar = SimpleNamespace(rooms=lambda: data, folder_state=lambda: [])
        manager = host.plugins = api.PluginManager(host)
        a, b = api.Plugin(), api.Plugin()
        manager.plugins = [a, b]
        a.context, b.context = (api.PluginContext(manager, name) for name in ('a', 'b'))
        first, second = a.context.rooms, b.context.rooms
        calls = []
        a.context.subscribe('room.changed', lambda event, row: calls.append(row), room_id='1')
        self.assertIsNone(first.info('abc:2')['live'])
        self.assertNotIn('cookie', first.info('1'))
        first.watch('1', stats=True)
        second.watch('1')
        self.assertEqual(host.sync_danmaku.call_count, 1)
        feed = manager._room_feed
        feed.update_stats({'1': {'online': 40, 'token': 'private'}})
        feed.update_stats({'1': {'online': 40}})
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]['room']['online'], 40)
        for i in range(65):
            feed.record('1', dict(text=str(i), kind='gift', token='secret'))
        self.assertEqual(len(first.recent('1')), 50)
        self.assertNotIn('token', second.recent('1')[0])
        feed.record('1', dict(text='hide', kind='danmaku'))
        host.settings['danmaku_block_words'] = ['hide']
        self.assertNotIn('hide', [row['text'] for row in first.recent('1')])
        first.unwatch('1')
        self.assertEqual(feed.wanted(), {'1'})
        self.assertEqual(first.recent('1'), ())
        second.unwatch('1')
        self.assertFalse(feed.history)
        self.assertEqual(host.sync_danmaku.call_count, 2)
        first.watch('98', chat=False, stats=True)
        feed.refresh(status={'98': dict(live=True, uname='sample', area='games')})
        self.assertTrue(first.info('98')['live'])
        self.assertFalse(first.info('98')['followed'])
        self.assertEqual(len(first.follows()), 2)
        for i in range(100, 131):
            first.watch(str(i), chat=False, stats=True)
        with self.assertRaises(RuntimeError):
            first.watch('132')
        first.unwatch('98')
        self.assertIsNone(first.info('98'))
        manager.unload()

    def test_caption_editor_receives_only_current_interpreter_model_paths(self):
        settings = dict(setup_directory="D:/models", api_key_dpapi="private",
                        options=dict(model_dir="D:/asr", python="D:/runtime", local_model="D:/mt.gguf",
                                     local_server="D:/llama-server.exe", endpoint="private", model="api"))
        manager = SimpleNamespace(plugin_settings={"live_translate": settings}, _unloaded=False, _contexts=set())
        editor = api.PluginContext(manager, "ddcut_replay")
        self.assertEqual(api.PluginContext(manager, "demo").live_translation_model_paths(), {})
        paths = editor.live_translation_model_paths()
        self.assertEqual(paths, dict(setup_directory="D:/models", model_dir="D:/asr", python="D:/runtime",
                                     local_model="D:/mt.gguf", local_server="D:/llama-server.exe"))
        paths["python"] = "other"
        self.assertEqual(settings["options"]["python"], "D:/runtime")
        settings["options"] = {"model_dir": " D:/new ", "python": [], "local_server": "bad\x00path"}
        self.assertEqual(editor.live_translation_model_paths(), dict(setup_directory="D:/models", model_dir="D:/new"))
        editor._active = False
        self.assertEqual(editor.live_translation_model_paths(), {})

    def test_settings_presentation_is_a_normalized_snapshot_of_display_preferences(self):
        settings = dict(settings_glass_enabled=True, settings_glass_opacity=40,
                        settings_no_shadows=True, settings_wheel_speed=4,
                        settings_card_layout='horizontal', recording_dir='private')
        manager = SimpleNamespace(window=SimpleNamespace(settings=settings), _unloaded=False, _contexts=set())
        context = api.PluginContext(manager, 'smoke')
        result = context.settings_presentation()
        self.assertEqual(result['settings_glass_opacity'], 40)
        self.assertEqual(result['settings_wheel_speed'], 4)
        self.assertTrue(result['settings_glass_enabled'])
        self.assertTrue(result['settings_no_shadows'])
        self.assertNotIn('settings_card_layout', result)
        self.assertNotIn('recording_dir', result)
        result['settings_glass_opacity'] = 100
        self.assertEqual(settings['settings_glass_opacity'], 40)
        settings['settings_wheel_speed'] = 0
        self.assertEqual(context.settings_presentation()['settings_wheel_speed'], 1)

    def test_follow_sidebar_can_only_be_collapsed_by_active_workspace(self):
        sidebar = SimpleNamespace(set_collapsed=Mock())
        manager = SimpleNamespace(window=SimpleNamespace(sidebar=sidebar), _unloaded=False,
                                  _contexts=set(), _workspace_pages=None)
        context = api.PluginContext(manager, 'smoke')
        self.assertFalse(context.collapse_workspace_follow())
        manager._workspace_pages = SimpleNamespace(active=('other', object(), False))
        self.assertFalse(context.collapse_workspace_follow())
        sidebar.set_collapsed.assert_not_called()
        manager._workspace_pages.active = ('smoke', object(), False)
        self.assertTrue(context.collapse_workspace_follow())
        sidebar.set_collapsed.assert_called_once_with(True, animate=False)
        manager.window = SimpleNamespace()
        self.assertFalse(context.collapse_workspace_follow())
        context._active = False
        with self.assertRaises(RuntimeError):
            context.collapse_workspace_follow()

    def test_documented_recording_example_preserves_all_headers(self):
        reference = (Path(__file__).resolve().parents[1] / 'docs/plugins.md').read_text(encoding='utf-8')
        example = next(block for block in re.findall(r'```python\n(.*?)```', reference, re.S)
                       if block.startswith('import subprocess\n'))
        namespace = {'api': api}
        exec(compile(example, 'docs/plugins.md', 'exec'), namespace)
        source = api.StreamSource('smoke:42', 'https://example.test/live',
                                  headers={'Referer': 'https://example.test/', 'User-Agent': 'fixture'})
        with patch('subprocess.Popen') as launch:
            namespace['on_event'](None, api.EVENT_STARTED, {})
            launch.assert_not_called()
            namespace['on_event'](None, api.EVENT_STREAM_RESOLVED, {'source': source})
        launch.assert_called_once()
        arguments = launch.call_args.args[0]
        self.assertEqual(arguments.count('-headers'), 1)
        self.assertEqual(arguments[arguments.index('-headers') + 1],
                         'Referer: https://example.test/\r\nUser-Agent: fixture\r\n')
        self.assertEqual(arguments[-1], 'smoke_42.flv')

    def test_update_checks_skip_icons_and_keep_installed_versions(self):
        from ddm.update_offers import plugin_update_offers
        with tempfile.TemporaryDirectory() as folder:
            item = Path(folder, 'fixture')
            item.mkdir()
            (item / 'plugin.py').touch()
            (item / 'plugin.json').write_text(json.dumps(dict(
                id='fixture', name='A', version='1.0', description='Test', icon='icon.png')))
            manager = api.PluginManager(plugins_dir=folder, enabled=[])
            offer = dict(id='fixture', version='2.0', available=True)
            with patch('ddm.plugin_packages.package_icon', return_value='icon') as icon:
                self.assertEqual(plugin_update_offers(manager, [offer]), [offer])
                icon.assert_not_called()
                self.assertEqual(manager.catalog()[0]['icon_png'], 'icon')
                icon.assert_called_once()
            with patch.object(manager, 'catalog') as scan:
                self.assertEqual(plugin_update_offers(manager, []), [])
                scan.assert_not_called()

    def test_plugin_import_failure_is_anonymous_and_does_not_disable_other_plugins(self):
        from ddm import startup_timing as timing
        with tempfile.TemporaryDirectory() as folder:
            for name, code in [('a_private', 'import PRIVATE_UNKNOWN_MODULE'),
                               ('b_private', 'from ddm.plugins import Plugin; plugin = Plugin()')]:
                target = Path(folder, name)
                target.mkdir()
                (target / 'plugin.py').write_text(code)
                self.addCleanup(sys.modules.pop, 'ddm_plugin_' + name, None)
            manager = api.PluginManager(plugins_dir=folder)
            self.addCleanup(manager.unload)
            with self.assertLogs('ddm.output', level='INFO') as lines, patch('traceback.print_exc'):
                timing.begin()
                timing.start_details()
                try:
                    timing.phase('plugins')
                    manager.load()
                finally:
                    timing.finish()
                    timing.stop_details()
            self.assertEqual(len(manager.plugins), 1)
            self.assertEqual(len(manager.skipped), 1)
            self.assertNotIn('ddm_plugin_a_private', sys.modules)
            output = str(lines.output)
            self.assertIn('plugin_failure=1 phase=import error=missing dependency=other', output)
            self.assertNotIn('private', output.lower())

    def test_manual_import_and_loading_do_not_enforce_store_version_gate(self):
        with tempfile.TemporaryDirectory(prefix='ddm-contract-') as directory:
            root = Path(directory)
            manifest = dict(id='version_probe', name='版本契约', description='fixture',
                            version='1.0', min_app_version='999.0')
            archive = root / 'plugin.zip'
            with zipfile.ZipFile(archive, 'w') as package:
                package.writestr('version_probe/plugin.json', json.dumps(manifest))
                package.writestr('version_probe/plugin.py', SOURCE)
            manager = api.PluginManager(plugins_dir=str(root / 'installed'))
            try:
                manager.install_zip(str(archive))
                self.assertNotIn('ddm_plugin_version_probe', sys.modules)
                self.assertEqual(manager.catalog()[0]['status'], '待重启')
                with self.assertRaises(ValueError):
                    manager.install_zip(str(archive))
                with self.assertRaisesRegex(ValueError, '999.0'):
                    plugin_updates.check_compatibility(manifest)
                manager.load()
                self.assertEqual(len(manager.plugins), 1)
                self.assertIn('smoke', manager.platforms)
            finally:
                manager.unload()

    def test_warmup_only_imports_bundled_dependencies_for_selected_plugins(self):
        import threading
        from ddm import plugin_startup
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ('chzzk_live', 'douyu_live', 'huya_live', 'twitch_live', 'other'):
                entry = root / name / 'plugin.py'
                entry.parent.mkdir()
                entry.write_text("raise RuntimeError('must stay on GUI thread')", encoding='utf8')
            (root / '.uninstall' / 'huya_live').mkdir(parents=True)
            (root / '.updates' / 'twitch_live').mkdir(parents=True)
            calls = []

            def record(name):
                calls.append((name, threading.get_ident()))

            with patch.object(plugin_startup, 'import_module', side_effect=record):
                self.assertIsNone(plugin_startup.warm_dependencies(folder, []))
                self.assertIsNone(plugin_startup.warm_dependencies(folder, ['other']))
                worker = plugin_startup.warm_dependencies(
                    folder, ['chzzk_live', 'huya_live', 'twitch_live', 'youtube_live', 'other'])
                worker.join(3)
                self.assertFalse(worker.is_alive())
                self.assertEqual([name for name, _ in calls if name != 'streamlink'], ['streamlink.plugins.chzzk'])
                self.assertTrue(all(tid != threading.get_ident() for _, tid in calls))
                calls.clear()
                (root / 'domestic_live').mkdir()
                (root / 'domestic_live' / 'plugin.py').touch()
                plugin_startup.warm_dependencies(folder, None).join(3)
                names = [name for name, _ in calls]
                self.assertEqual(names.count('streamlink.plugins.douyu'), 1)
                self.assertIn('streamlink.plugins.chzzk', names)
                self.assertNotIn('streamlink.plugins.twitch', names)

    def test_failed_prewarm_leaves_no_orphan_streamlink_children(self):
        from ddm import plugin_startup
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules):
            for name in tuple(sys.modules):
                if name == 'streamlink' or name.startswith('streamlink.'):
                    del sys.modules[name]
            for key in ('chzzk_live', 'douyu_live'):
                path = Path(folder) / key / 'plugin.py'
                path.parent.mkdir()
                path.touch()
            attempts = []

            def fail_once(name):
                attempts.append(name)
                sys.modules['streamlink.utils'] = SimpleNamespace()
                raise ImportError('PRIVATE', name='streamlink.session.http')

            with patch.object(plugin_startup, 'import_module', side_effect=fail_once):
                plugin_startup.warm_dependencies(folder, None).join(3)
            self.assertFalse('streamlink.utils' in sys.modules)
            self.assertEqual(len(attempts), 1)
            prior = sys.modules['streamlink.utils'] = object()
            with patch.object(plugin_startup, 'import_module', side_effect=ImportError()):
                plugin_startup.warm_dependencies(folder, None).join(3)
            self.assertIs(sys.modules['streamlink.utils'], prior)

    def test_first_provider_gets_clean_root_without_replaying_plugin(self):
        from ddm import plugin_startup
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules):
            sys.modules.pop('streamlink', None)
            sys.modules.pop('streamlink.utils', None)
            entry = Path(folder) / 'plugin.py'
            entry.write_text('import sys\nassert "streamlink.utils" not in sys.modules\n'
                             'from ddm.plugins import Plugin\nplugin = Plugin()\n', encoding='utf8')
            manager = api.PluginManager(plugins_dir=folder)
            self.addCleanup(manager.unload)
            self.addCleanup(sys.modules.pop, 'ddm_plugin_chzzk_live', None)

            def fail(name):
                sys.modules['streamlink.utils'] = SimpleNamespace()
                raise ImportError('PRIVATE', name='streamlink.session.http')

            with patch.object(plugin_startup, 'import_module', side_effect=fail) as load:
                self.assertIsNotNone(manager._load_module('chzzk_live', str(entry)))
                load.assert_called_once_with('streamlink')
                sys.modules['streamlink'] = object()
                plugin_startup.prepare_provider('huya_live')
                self.assertEqual(load.call_count, 1)

    def test_plugin_warmup_failure_does_not_replace_normal_import_or_registration(self):
        from ddm import plugin_startup
        with tempfile.TemporaryDirectory() as folder:
            entry = Path(folder) / 'huya_live' / 'plugin.py'
            entry.parent.mkdir()
            entry.write_text('import threading\nfrom ddm.plugins import Plugin\n'
                             'assert threading.current_thread() is threading.main_thread()\n'
                             'plugin = Plugin()\n', encoding='utf8')
            manager = api.PluginManager(plugins_dir=folder)
            self.addCleanup(manager.unload)
            with patch.object(plugin_startup, 'import_module', side_effect=ImportError('unavailable')) as load:
                plugin_startup.warm_dependencies(folder, None).join(3)
                self.assertEqual(load.call_count, 1)
                self.assertIn(load.call_args.args[0], ('streamlink', 'streamlink.plugins.huya'))
            self.assertEqual(manager.plugins, [])
            self.assertNotIn('ddm_plugin_huya_live', sys.modules)
            self.addCleanup(sys.modules.pop, 'ddm_plugin_huya_live', None)
            manager.load()
            self.assertEqual([plugin.name for plugin in manager.plugins], ['huya_live'])
            self.assertEqual(manager.skipped, [])

    def test_temporary_plugin_load_event_registration_and_unload(self):
        with tempfile.TemporaryDirectory(prefix='ddm-contract-') as directory:
            root = Path(directory)
            for name, source in (('smoke', SOURCE), ('broken', 'raise RuntimeError("fixture")'),
                                 ('_template', 'raise AssertionError("must not load")')):
                folder = root / name
                folder.mkdir()
                (folder / 'plugin.py').write_text(source, encoding='utf-8')
            manager = api.PluginManager(plugins_dir=directory, enabled=['smoke', 'broken'])
            try:
                from ddm import startup_timing
                with self.assertLogs('ddm.output', level='INFO') as captured:
                    startup_timing.begin()
                    try:
                        startup_timing.phase('plugins')
                        manager.load()
                    finally:
                        startup_timing.finish()
                reports = [line for line in captured.output if '[启动插件]' in line]
                self.assertEqual(len(reports), 2)
                self.assertNotRegex(str(reports), 'broken|smoke|测试插件')
                self.assertEqual(len(manager.plugins), 1)
                plugin = manager.plugins[0]
                self.assertEqual(plugin.name, '测试插件')
                self.assertEqual({name for name, _ in manager.skipped}, {'broken'})
                self.assertIn('smoke', manager.platforms)
                with self.assertRaises(ValueError):
                    manager.register_platform('duplicate', manager.platforms['smoke'])
                manager.emit(api.EVENT_STARTED, fixture=True)
                self.assertEqual(plugin.events, [(api.EVENT_STARTED, {'fixture': True})])
                self.assertEqual({item['id'] for item in manager.catalog()}, {'smoke', 'broken'})
            finally:
                manager.unload()
            self.assertTrue(plugin.unloaded)


if __name__ == '__main__':
    unittest.main()
