"""Compile and exercise the independent Windows collector on temporary fixtures only."""
import hashlib
import json
import os
import random
import runpy
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
import zipfile
import zlib


ROOT = Path(__file__).resolve().parents[1]


class FollowReportTests(unittest.TestCase):
    def setUp(self):
        import shutil
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.script = self.base / 'follow_report.py'
        shutil.copyfile(ROOT / 'tools/diagnostics/follow_report.py', self.script)
        self.home = self.base / 'DDMonitorCE'
        self.logs = self.base / '迁移后的数据' / 'logs'
        self.logs.mkdir(parents=True)
        self.log = self.logs / 'ddm-2026-12-27.log'
        self.key = 'af' * 8
        locations = self.home / 'locations'
        locations.mkdir(parents=True)
        (locations / (self.key + '.json')).write_text(
            json.dumps(dict(root=str(self.logs.parent), pending=dict(target='PRIVATE'))), encoding='utf8')

    def report(self, *args):
        import sys
        previous = set(self.base.glob('DDM-Follow-*.txt'))
        env = dict(os.environ, LOCALAPPDATA=str(self.base), TEMP=str(self.base),
                   HTTPS_PROXY='http://PRIVATE:SECRET@localhost:12345')
        result = subprocess.run([sys.executable, '-I', str(self.script), *args], cwd=self.base,
                                input=b'', env=env, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        report, = set(self.base.glob('DDM-Follow-*.txt')) - previous
        text = report.read_text(encoding='utf-8-sig')
        for secret in ('PRIVATE', 'SECRET', str(self.base), self.key, '1234567890', 'https://', '迁移后的数据'):
            self.assertNotIn(secret, text)
        return text

    def test_legacy_rotated_cross_midnight_and_challenge(self):
        first = '2026-12-27 23:59:59,002 WARNING ddm.bili: [关注导入] '
        Path(str(self.log)+'.1').write_text(
            first+'B 站关注列表第 24 页 异常=ReadTimeout 尝试=2\n'+
            first+'B 站直播间信息 暂停=HTTP 412\n', encoding='utf8')
        self.log.write_text('2026-12-28 00:01:00,123 WARNING ddm.bili: [关注导入] B 站直播间信息第 1 批 暂停=HTTP 412\n'
                            '2026-12-28 00:02:10,321 WARNING ddm.bili_request_policy: [B站网页验证] '
                            '首次触发时间=2026-12-28T00:02:10 分组=following 接口=/x/relation/followings\n'
                            +first+'B 站关注列表第 2 页 异常=PRIVATE 尝试=1\n'
                            +first+'B 站直播间信息第 1 批 暂停=HTTP 412 Cookie=PRIVATE\n'
                            +'2026-12-28 00:02:11,321 INFO ddm.output: https://PRIVATE/SECRET\n', encoding='utf8')
        text = self.report()
        self.assertLess(text.index('23:59:59'), text.index('00:01:00'))
        for term in ('第 24 页', 'ReadTimeout', '第 1 批', 'HTTP 412', '网页验证', '来源未记录', '无批号'):
            self.assertIn(term, text)

    def test_streamlink_lowercase_levels_across_two_sources(self):
        other = self.home / 'data' / ('b' * 16) / 'logs'
        other.mkdir(parents=True)
        for folder in (other, self.logs):
            for day in range(1, 14):
                (folder / f'ddm-2026-12-{day:02d}.log').touch()
            (folder / self.log.name).write_text(
                '2026-12-27 19:00:00,000 info ddm.bili_follow_trace: [关注诊断] event=begin follows=0 queried=0 rooms=0\n'
                '2026-12-27 19:00:01,000 info ddm.bili_follow_trace: [关注诊断] stage=batch n=1 size=100 try=1 '
                'source=response http=412 code=na type=html voucher=0 retry=-1 wait=60 ms=75 result=paused limit=HTTP412 active=1\n'
                '2026-12-27 19:00:02,000 warning ddm.bili: [关注导入] B 站直播间信息第 1 批 暂停=HTTP 412\n'
                '2026-12-27 19:00:03,000 warning ddm.bili_request_policy: [B站网页验证] '
                '首次触发时间=2026-12-27T19:00:03 分组=following 接口=/x/relation/followings\n'
                '2026-12-27 19:00:04,000 warning ddm.bili: [关注导入] B 站直播间信息第 2 批 暂停=HTTP 412 PRIVATE\n',
                encoding='utf8')
        text = self.report()
        for expected in ('读取日志 28 份，命中 2 个来源', '开始读取', '收到 HTTP 412', '来源未记录', '首次触发网页验证'):
            self.assertIn(expected, text)
        self.assertNotIn('第 2 批', text)

    def test_trace_source_and_recovery(self):
        def row(t, detail):
            return f'2026-12-27 18:{t},000 INFO ddm.bili_follow_trace: [关注诊断] {detail}\n'
        self.log.write_text(row('00:00', 'event=begin follows=0 queried=0 rooms=0')
            + row('00:10', 'stage=batch n=1 size=100 try=1 source=response http=412 code=na type=html '
                  'voucher=0 retry=-1 wait=60 ms=350 result=paused limit=HTTP412 active=3')
            + row('01:10', 'stage=preflight n=0 size=0 try=1 source=local http=0 code=na type=unknown '
                  'voucher=0 retry=-1 wait=20 ms=0 result=paused limit=HTTP412')
            + row('02:00', 'event=success follows=1186 queried=1186 rooms=1080')
            + row('02:10', 'stage=batch n=1 size=100 try=1 source=response http=412 code=na type=html '
                  'voucher=0 retry=-1 wait=60 ms=350 result=PRIVATE limit=HTTP412'), encoding='utf8')
        text = self.report(self.logs)
        for term in ('收到 HTTP 412', '本地拦截', '读取完成', '1186', '1080', 'html', '350 ms', '默认', '在途 3'):
            self.assertIn(term, text)

    def test_summary_separates_network_and_non_import_activity(self):
        prefix = '2026-12-27 18:10:00,200 INFO ddm.bili_follow_trace: [关注诊断] '
        self.log.write_text(prefix+'event=begin follows=0 queried=0 rooms=0\n'
            + prefix+'stage=page n=24 size=50 try=2 source=network http=0 code=na type=unknown '
              'voucher=0 retry=-1 wait=0 ms=108 result=ProxyError limit=na active=1\n'
            + prefix+'event=failed follows=1150 queried=0 rooms=0\n'
            + prefix+'stage=background n=0 size=100 try=1 source=response http=412 code=na type=html '
              'voucher=0 retry=-1 wait=60 ms=350 result=paused limit=HTTP412 active=1\n'
            + '2026-12-27 18:15:00,000 WARNING ddm.bili_request_policy: [B站网页验证] '
              '首次触发时间=2026-12-27T18:15:00 分组=other 接口=/PRIVATE\n', encoding='utf8')
        text = self.report()
        self.assertIn('代理连接异常', text)
        self.assertIn('其他接口', text)
        self.assertNotIn('导入期间实际收到 HTTP 412', text)
        self.assertIn('读取失败', text)

    def test_no_data_invalid_location_and_separate_profiles(self):
        other = self.home / 'data' / self.key / 'logs'
        other.mkdir(parents=True)
        line = '2026-12-27 00:02:10,321 WARNING ddm.bili: [关注导入] B 站关注列表第 3 页 暂停=HTTP 429\n'
        (other / self.log.name).write_text(line, encoding='utf8')
        (self.home / 'locations' / ('b'*16 + '.json')).write_text('[]', encoding='utf8')
        self.assertIn('未找到', self.report())
        self.assertIn('HTTP 429', self.report(other))
        self.log.write_bytes(b'\xffPRIVATE\n' + b'A' * 60000 + b'\n')
        self.assertIn('未找到', self.report(self.log))
        self.assertEqual(len(self.log.read_bytes()), 60010)


class FollowProbeTests(unittest.TestCase):
    UID = 2094031249
    ROOM = 22748536

    def reply(self, data, *, code=0, status=200):
        import requests
        response = requests.Response()
        response.status_code = status
        response.headers['Content-Type'] = 'application/json'
        response.headers['Set-Cookie'] = 'sid=PRIVATE'
        if status == 302:
            response.headers['Location'] = 'https://PRIVATE.invalid/'
        response._content = json.dumps(dict(code=code, data=data, message='SECRET')).encode()
        response._content_consumed = True
        return response

    def setUp(self):
        import sys
        from unittest.mock import patch
        with patch.object(sys, 'path', [str(ROOT / 'tools/diagnostics'), *sys.path]):
            self.script = runpy.run_path(str(ROOT / 'tools/diagnostics/follow_probe.py'))

    def probe(self, *responses, json_only=False):
        from unittest.mock import call, patch
        with (patch('requests.Session.send', autospec=True, side_effect=responses) as send,
              patch('requests.utils.get_netrc_auth', side_effect=AssertionError),
              patch('requests.sessions.get_netrc_auth', side_effect=AssertionError),
              patch.dict(os.environ, NO_PROXY='api.live.bilibili.com'),
              patch('time.sleep') as sleep):
            report = self.script['diagnose'](json_only=json_only)
        self.assertEqual(send.call_count, len(responses))
        self.assertEqual(len({id(c.args[0]) for c in send.call_args_list}), len(responses))
        self.assertEqual(sleep.call_args_list, [call(2)] * (len(responses) - 1))
        for c in send.call_args_list:
            self.assertIs(c.kwargs['allow_redirects'], False)
            self.assertTrue(c.kwargs['verify'])
            self.assertNotIn('Cookie', c.args[1].headers)
            self.assertNotIn('Authorization', c.args[1].headers)
        for value in ('PRIVATE', 'SECRET', '12345678'):
            self.assertNotIn(value, report)
        return report, [c.args[1] for c in send.call_args_list]

    def test_three_independent_anonymous_requests(self):
        room = {str(self.UID): dict(room_id=self.ROOM, uname='PRIVATE')}
        report, (lookup, raw, typed) = self.probe(self.reply(dict(roomid=self.ROOM, roomStatus=1)),
                                                 self.reply(room), self.reply(room))
        self.assertIn('通过 3/3', report)
        base = 'https://api.live.bilibili.com/room/v1/Room/'
        self.assertEqual((lookup.method, lookup.url), ('GET', base + f'getRoomInfoOld?mid={self.UID}'))
        for request in (raw, typed):
            self.assertEqual((request.method, request.url), ('POST', base + 'get_status_info_by_uids'))
            self.assertEqual(json.loads(request.body), {'uids': [self.UID]})
        self.assertNotIn('Content-Type', raw.headers)
        self.assertEqual(typed.headers['Content-Type'], 'application/json')
        self.assertEqual(raw.body.encode('utf-8'), typed.body)

    def test_v2_only_sends_the_same_json_as_v1_step_three(self):
        room = {str(self.UID): dict(room_id=self.ROOM, live_status=0, face='PRIVATE')}
        _, original = self.probe(self.reply(dict(roomid=self.ROOM)), self.reply(room), self.reply(room))
        report, (req,) = self.probe(self.reply(room), json_only=True)
        for field in ('method', 'url', 'headers', 'body'):
            self.assertEqual(getattr(req, field), getattr(original[2], field))
        for text in ('2.0', '通过 1/1', 'Content-Type application/json', '房间匹配', '直播状态字段 有', '头像地址 有'):
            self.assertIn(text, report)
        self.assertNotIn('getRoomInfoOld', report)

    def test_v2_reports_failure_without_retry_or_follow_up(self):
        import requests
        limited = self.reply({}, status=412)
        limited.headers.update({'Content-Type': 'text/html', 'Retry-After': 'PRIVATE'})
        limited._content = b'<html>SECRET</html>'
        for response, expected in ((limited, 'HTTP 412'), (self.reply({}, status=429), 'HTTP 429'),
                                   (self.reply({}, status=302), '重定向'), (self.reply({}, code=-352), '限制'),
                                   (self.reply(dict(v_voucher='PRIVATE')), '要求网页验证'),
                                   (self.reply({}), '房间不匹配'), (requests.Timeout('SECRET'), '请求超时')):
            with self.subTest(expected=expected):
                report, (req,) = self.probe(response, json_only=True)
                self.assertEqual(req.headers['Content-Type'], 'application/json')
                self.assertIn(expected, report)
                self.assertIn('通过 0/1', report)
                self.assertNotIn('跳过', report)

    def test_v2_double_click_entry_saves_report_on_network_failure(self):
        import sys
        import requests
        from unittest.mock import patch
        folder = ROOT / 'tools/diagnostics'
        with (tempfile.TemporaryDirectory() as tmp, patch.object(Path, 'home', return_value=Path(tmp)),
              patch.object(sys, 'path', [str(folder), *sys.path]),
              patch.object(sys, 'executable', str(Path(tmp) / '检测V2.exe')),
              patch.object(sys, 'frozen', True, create=True),
              patch.dict(os.environ, DDM_NO_SAVE='1', NO_PROXY='api.live.bilibili.com'),
              patch('requests.Session.send', side_effect=requests.ConnectionError('PRIVATE')) as send):
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(folder / 'follow_probe_v2.py'), run_name='__main__')
            self.assertEqual(result.exception.code, 0)
            send.assert_called_once()
            path, = Path(tmp).glob('DDM-Bili-Probe-V2-*.txt')
            report = path.read_text('utf-8-sig')
            self.assertIn('网络连接失败', report)
            self.assertNotIn('PRIVATE', report)

    def test_stop_after_first_failed_post(self):
        import requests
        for failure, label in ((self.reply({}, status=412), 'HTTP 412'),
                               (self.reply(dict(v_voucher='PRIVATE')), '验证票据'),
                               (self.reply({str(self.UID): dict(room_id=12345678)}), '房间不匹配'),
                               (requests.exceptions.SSLError('PRIVATE'), 'TLS')):
            with self.subTest(label=label):
                report, _ = self.probe(self.reply(dict(roomid=self.ROOM, roomStatus=1)), failure)
                for expected in ('通过 1/3', '跳过', label):
                    self.assertIn(expected, report)

    def test_redirect_or_business_error_stops_before_post(self):
        for status, code in ((302, 0), (200, -412), (200, -352), (200, -509), (200, 1)):
            with self.subTest(status=status, code=code):
                report, _ = self.probe(self.reply(dict(roomid=self.ROOM, roomStatus=1), code=code, status=status))
                self.assertIn('跳过', report)

    def test_html_limit_and_retry_after_are_sanitized(self):
        response = self.reply({}, status=412)
        response.headers.update({'Content-Type': 'text/html; charset=utf-8', 'Retry-After': '60'})
        response._content = b'<html>SECRET</html>'
        report, _ = self.probe(self.reply(dict(roomid=self.ROOM)), response)
        for text in ('HTTP 412', '类型 HTML', 'Retry-After 60 秒', '未完成两种 POST'):
            self.assertIn(text, report)

    def test_save_next_to_exe_and_outside_temporary_extraction(self):
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.object(Path, 'home', return_value=Path(tmp)):
            home = Path(tmp)
            for folder in ('桌面工具', 'Desktop', 'Temp'):
                (home / folder).mkdir()
            with patch.dict(os.environ, TEMP=str(home / 'Temp')):
                save = self.script['save_report']
                path = save('报告', home / '桌面工具')
                self.assertEqual(path.parent, home / '桌面工具')
                self.assertTrue(path.name.startswith('DDM-Bili-Probe-'))
                self.assertEqual(path.read_text('utf-8-sig'), '报告')
                self.assertEqual(save('报告', home / 'Temp').parent, home / 'Desktop')
                self.assertEqual(save('报告', home / 'missing').parent, home / 'Desktop')


@unittest.skipUnless(os.name == 'nt', 'Windows .NET Framework diagnostic tool')
class DiagnosticTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='ddm-diagnostic-tests-')
        cls.addClassCleanup(cls.temp.cleanup)
        cls.base = Path(cls.temp.name)
        cls.compiler = Path(os.environ['SystemRoot']) / 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
        cls.driver = cls.base / 'test.exe'
        cls.compile(cls.driver, [ROOT / 'tools/diagnostics/Collector.cs', ROOT / 'tools/diagnostics/NativeDependencies.cs', ROOT / 'tools/diagnostics/Program.cs', ROOT / 'dev/diagnostics_tests.cs'])

    def cli(self, include=False):
        target = self.base / 'collector-cli.exe'
        if not target.exists():
            self.compile(target, [ROOT / 'tools/diagnostics/Collector.cs', ROOT / 'tools/diagnostics/NativeDependencies.cs',
                ROOT / 'tools/diagnostics/Program.cs'], gui=True)
        request = self.case / 'request.json'
        request.write_text(json.dumps({'root': str(self.app), 'destination': str(self.output),
            'description': 'fixture', 'include_native_dumps': include}), encoding='utf-8')
        result = subprocess.run([str(target), '--collect-json', str(request)], capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        events = [json.loads(line) for line in result.stdout.decode('utf-8-sig').splitlines()]
        self.assertEqual(events[-1]['kind'], 'result')
        self.assertTrue(any(row['kind'] == 'progress' for row in events))
        self.assertEqual(list(self.output.glob('*.part')), [])
        return Path(events[-1]['path'])

    def test_startup_probe_limits_export_to_current_launch_and_preserves_early_exit(self):
        # No user program, existing profile or desktop interaction. Exercise the distributed EXE.
        tools = self.case / 'collector'
        subprocess.run(['powershell.exe', '-NoProfile', '-File', str(ROOT / 'dev/build_diagnostics.ps1'),
                        '-OutDir', str(tools), '-Startup'], check=True, timeout=90, stdout=subprocess.PIPE)
        with zipfile.ZipFile(tools / 'DDM-Startup-v1.5.4.zip') as archive:
            self.assertEqual(set(archive.namelist()), {'DDM-Startup.exe', '使用说明.txt'})
            archive.extractall(self.case)
        exe = self.app / 'DD监控室CE.exe'
        fixture = self.case / 'fixture.cs'
        fixture.write_text(r'''
using System;
using System.IO;
using System.Text;
class Fixture {
    static int Main() {
        string root = Environment.GetEnvironmentVariable("LOCALAPPDATA");
        if (Environment.GetEnvironmentVariable("DDM_STARTUP_PROBE") != null) return 99;
        File.AppendAllText(Path.Combine(root, "launches"), "1");
        var date = DateTime.Now;
        string prefix = date.ToString("yyyy-MM-dd HH:mm:ss,fff") + " INFO ddm.output: ";
        string file = Path.Combine(root, "private", "logs", "ddm-" + date.ToString("yyyy-MM-dd") + ".log");
        File.AppendAllLines(file, new string[] {
            prefix + "PRIVATE_TOKEN",
            prefix + "[取流] PRIVATE_ROOM 通道=PRIVATE",
            prefix + "[首窗] response_start offset_ms=4500",
            prefix + "[首窗] first_paint_ms=48 surface_count=400 repeat_count=52 surface_ms=314.5 max_ms=9.0",
            prefix + "[首窗] event=UpdateRequest target=MainWindow at_ms=61 duration_ms=315.2 paints=56 paint_ms=87.2",
            prefix + "[首窗] event=Other target=Other at_ms=9 duration_ms=30.1 paints=0 paint_ms=0.0",
            prefix + "[首窗] job=room_status start_ms=10023 elapsed_ms=15.2 cpu_ms=0.0",
            prefix + "[首窗] job=drag_prepare start_ms=8436 elapsed_ms=127.0 cpu_ms=15.6",
            prefix + "[首窗] job=show_call start_ms=4211 elapsed_ms=790.1 cpu_ms=78.1",
            prefix + "[首窗] event=UpdateRequest target=PRIVATE at_ms=61 duration_ms=315.2 paints=56 paint_ms=87.2",
            prefix + "[首窗] event=PRIVATE target=MainWindow at_ms=61 duration_ms=315.2 paints=56 paint_ms=87.2",
            prefix + "[首窗] first_paint_ms=48 surface_count=400 repeat_count=52 surface_ms=314.5 max_ms=9.0 PRIVATE",
            prefix + "[首窗] first_paint_ms=1234567890 surface_count=400 repeat_count=52 surface_ms=314.5 max_ms=9.0",
            prefix + "[首窗] checkpoint=sidebar_rows offset_ms=912",
            prefix + "[首窗] plugin=11 import_cpu_ms=34.1",
            prefix + "[首窗] job=audio_query start_ms=5033 elapsed_ms=401.1 cpu_ms=3.7",
            prefix + "[首窗] heartbeat=idle ticks=9 max_ms=907.0 over50=4 over250=2",
            prefix + "[首窗] gap=scroll at_ms=51 duration_ms=330.0 hits=3 samples=7 stack=player:219>app:971",
            prefix + "[首窗] axis=vertical bursts=2 changes=98 active_ms=808 max_gap_ms=66",
            prefix + "[首窗] response_end duration_ms=750 wheels=0 first_wheel_ms=-1 first_move_ms=-1",
            prefix + "[首窗] job=PRIVATE start_ms=5033 elapsed_ms=401.1 cpu_ms=3.7",
            prefix + "[首窗] gap=idle at_ms=1 duration_ms=44 hits=1 samples=1 stack=secret:45",
            prefix + "[首窗] response_end duration_ms=75 wheels=1 first_wheel_ms=3 first_move_ms=3 PRIVATE",
            prefix + "[首窗] plugin=33 import_cpu_ms=3",
            prefix + "[插件] 跳过 PRIVATE_PLUGIN：装载失败：PRIVATE_PATH",
            prefix + "[插件] 跳过 PRIVATE_PLUGIN：配置里没有启用",
            prefix + "[首窗] plugin_failure=3 phase=import error=missing dependency=streamlink",
            prefix + "[首窗] plugin_failure=3 phase=load error=missing dependency=PRIVATE",
            prefix + "[首窗] pulse_gap start_ms=116 elapsed_ms=522.1 cpu_ms=18.2",
            prefix + "[首窗] checkpoint=sidebar_done offset_ms=110",
            prefix + "[首窗] preload selected=6 failed=1 cleared=12 elapsed_ms=229.6",
            prefix + "[首窗] import_issue=0 error=import source=streamlink partial=1 orphan=1 utils=0",
            prefix + "[首窗] import_issue=1 error=import source=PRIVATE partial=1 orphan=1 utils=0",
            prefix + "[首窗] dispatch start_ms=520 wakes=12 blocks=13 wheels=2 changes=1",
            prefix + "[首窗] sidebar_input wheels=2 changes=1 first_wheel_ms=88 first_move_ms=94 max_gap_ms=0",
            prefix + "[首窗] sidebar_input wheels=2 changes=1 first_wheel_ms=88 first_move_ms=94 max_gap_ms=0 PRIVATE",
            prefix + "[首窗] pulse_gap start_ms=116 elapsed_ms=522.1 cpu_ms=18.2 PRIVATE",
            prefix + "[首窗] job=plugin_check start_ms=2500 elapsed_ms=0.1 cpu_ms=0.0",
            prefix + "[启动] 日志已开启",
            prefix + "关注房间 13 个，画面墙 4 个格子 PRIVATE_ROOM",
            prefix.Replace("INFO", "warning") + "[插件] 3 个插件 PRIVATE_PLUGIN",
            prefix + "[方向] 横屏 PRIVATE_TITLE",
            prefix + "[启动插件] index=1 import_ms=20.1 load_ms=1.5 controls_ms=358.9 calls=16",
            prefix + "[启动插件] index=2 import_ms=20.1 load_ms=1.5 controls_ms=358.9 calls=16 PRIVATE",
            prefix + "[启动插件] index=PRIVATE import_ms=20.1 load_ms=1.5 controls_ms=358.9 calls=0",
            prefix + "[启动插件] index=33 import_ms=1 load_ms=2 controls_ms=3 calls=0",
            prefix + "[启动采样] stage=sidebar_rows elapsed_ms=904 at=sidebar_item:86",
            prefix.Replace("INFO", "Info") + "[启动采样] stage=show elapsed_ms=1234 at=external",
            prefix.Replace("INFO", "debug") + "[启动采样] stage=show elapsed_ms=999 at=external",
            prefix + "[启动采样] stage=show elapsed_ms=1234 at=C:/PRIVATE/ddm/app.py:29",
            prefix.Replace("INFO", "info") + "[启动分段] total_ms=3000.7 wall_ms/thread_cpu_ms paths=50.1/15.6 sidebar_rows=900.7/875.0",
            prefix + "[启动分段] total_ms=3.0 wall_ms/thread_cpu_ms show=8/1 PRIVATE",
            prefix + "[启动分段] total_ms=4.0 wall_ms/thread_cpu_ms PRIVATE=8/1",
            prefix + "[启动] 配置加载 38 ms | 房间占位 6 ms | 界面构建 125 ms | 窗口显示 200 ms",
            "2001-01-01 00:00:00,000 INFO ddm.output: [插件] 999 个插件",
            prefix + "[插件] PRIVATE_CONTENT 777 个插件"
        }, Encoding.UTF8);
        return 23;
    }
}''', encoding='utf-8-sig')
        subprocess.run([str(self.compiler), '/nologo', '/target:winexe', '/out:' + str(exe),
                        str(fixture)], check=True, timeout=30)
        env = dict(os.environ, LOCALAPPDATA=str(self.case), TEMP=str(self.case), TMP=str(self.case))
        def run(answer):
            return subprocess.run([str(self.case / 'DDM-Startup.exe')], cwd=self.case, env=env,
                                  input=f'{exe}\n{answer}\n'.encode(), capture_output=True, timeout=20)
        self.assertNotEqual(run('1').returncode, 0)
        (self.app / '_internal').mkdir()
        self.put('ddm-build.json', '{"version":"1.1.4","platform":"windows-x64"}')
        self.assertNotEqual(run('0').returncode, 0)
        self.assertFalse((self.case / 'launches').exists())
        data = self.case / 'private'
        (data / 'logs').mkdir(parents=True)
        identity = hashlib.sha256(str(self.app.resolve()).lower().encode()).hexdigest()[:16]
        location = self.case / 'DDMonitorCE' / 'locations' / (identity + '.json')
        location.parent.mkdir(parents=True)
        location.write_text(json.dumps({'root': str(data), 'pending': {'pid': 123}}), encoding='utf8')
        from datetime import datetime
        log = data / 'logs' / datetime.now().strftime('ddm-%Y-%m-%d.log')
        log.write_text('PRIVATE_HISTORY\n', encoding='utf8')
        env['DDM_STARTUP_PROBE'] = '1.5'  # A stale parent setting must not re-enable Qt hooks.
        self.assertEqual(run('1').returncode, 0)
        self.assertEqual((self.case / 'launches').read_text(), '1')
        report, = self.case.glob('DDM-startup-*.txt')
        text = report.read_text(encoding='utf-8-sig')
        for expected in ('startup_probe=1.5.4 ', 'mode=external', 'stream_log', 'process_exit=23', 'main_response_not_observed', 'rooms=13 tiles=4',
                         'plugins=3', 'orientation', 'log_open', 'migration_pending=True',
                         'startup_sample stage=sidebar_rows elapsed_ms=904 at=sidebar_item:86',
                         'startup_sample stage=show elapsed_ms=1234 at=external',
                         'startup_phases total_ms=3000.7 wall_ms/thread_cpu_ms paths=50.1/15.6 sidebar_rows=900.7/875.0',
                         'config_ms=38 rooms_ms=6 ui_ms=125 show_total_ms=200'):
            self.assertIn(expected, text)
        self.assertEqual(text.count('startup_detail '), 22)
        self.assertIn('import_issue=0 error=import source=streamlink partial=1 orphan=1 utils=0', text)
        self.assertIn('sidebar_input wheels=2 changes=1', text)
        self.assertNotIn('sidebar_input_incomplete', text)
        self.assertIn('dispatch start_ms=520 wakes=12 blocks=13', text)
        self.assertIn('plugin_skipped reason=disabled', text)
        self.assertIn('plugin_skipped reason=import', text)
        self.assertIn('plugin_failure=3 phase=import error=missing dependency=streamlink', text)
        self.assertIn('pulse_gap start_ms=116 elapsed_ms=522.1 cpu_ms=18.2', text)
        self.assertIn('job=plugin_check start_ms=2500', text)
        self.assertEqual(text.count('startup_detail event='), 2)
        self.assertIn('first_paint_ms=48 surface_count=400 repeat_count=52', text)
        self.assertIn('target=MainWindow at_ms=61 duration_ms=315.2 paints=56 paint_ms=87.2', text)
        self.assertIn('startup_detail gap=scroll at_ms=51 duration_ms=330.0 hits=3 samples=7 stack=player:219>app:971', text)
        self.assertNotIn('secret', text)
        self.assertNotIn('response_end_not_observed', text)
        self.assertEqual(text.count('startup_phases'), 1)
        self.assertEqual(text.count('startup_sample'), 2)
        self.assertEqual(text.count('startup_plugin '), 1)
        self.assertIn('startup_plugin index=1 import_ms=20.1 load_ms=1.5 controls_ms=358.9 calls=16', text)
        self.assertNotIn('after_ready_checks=', text)
        self.assertNotIn('external_window_end', text)
        self.assertNotIn('response_end_not_observed', text)
        for private in ('PRIVATE', 'plugins=999', '777 个插件', str(self.case), self.app.name, 'ddm.output'):
            self.assertNotIn(private, text)

    def test_external_probe_tracks_recovery_and_filters_watchdog(self):
        exe = self.app / 'DD监控室CE.exe'
        (self.app / '_internal').mkdir()
        self.put('ddm-build.json', '{"version":"1.1.5","platform":"windows-x64"}')
        (self.app / 'logs').mkdir()
        fixture = self.case / 'window.cs'
        fixture.write_text(r'''
using System;
using System.IO;
using System.Windows.Forms;
class Fixture : Form {
    [System.Runtime.InteropServices.DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();
    protected override bool ShowWithoutActivation { get { return true; } }
    static void Main() {
        if (Environment.GetEnvironmentVariable("DDM_STARTUP_PROBE") != null) return;
        var form = new Fixture { Text = "DD监控室CE", StartPosition = FormStartPosition.Manual,
            Left = -30000, Top = -30000, FormBorderStyle = FormBorderStyle.FixedToolWindow };
        // An unowned input indicator can precede the real window in .NET's search.
        var overlay = new Fixture { Text = "DD监控室CE PRIVATE", TopMost = true,
            StartPosition = FormStartPosition.Manual, Left = -30000, Top = -30000,
            Width = 50, Height = 50, FormBorderStyle = FormBorderStyle.None };
        form.Shown += delegate { overlay.Show(); };
        var timer = new Timer { Interval = 1200 };
        timer.Tick += delegate {
            timer.Stop();
            var date = DateTime.Now;
            File.WriteAllText("logs/ddm-" + date.ToString("yyyy-MM-dd") + ".log",
                date.ToString("yyyy-MM-dd HH:mm:ss,fff") + " INFO ddm.output: [首窗] checkpoint=sidebar_done offset_ms=700\n");
            string file = "logs/ddm-crash-" + System.Diagnostics.Process.GetCurrentProcess().Id + ".log";
            File.WriteAllLines(file, new string[] {
                "[卡死] 界面 4.0 秒没有响应，下面是所有线程此刻的调用栈",
                "Thread 0x00000000 (most recent call first):",
                "  File \"ddm/player.py\", line 99 in PRIVATE",
                "Thread 0x" + GetCurrentThreadId().ToString("x8") + " (most recent call first):",
                "  File \"C:\\PRIVATE\\ddm\\mpv.py\", line 123 in PRIVATE",
                "  File \"ddm/PRIVATE.py\", line 1 in PRIVATE",
                "  File \"ddm/app.py\", line 45 in PRIVATE",
                "[卡死] 调用栈结束",
                "  File \"ddm/player.py\", line 88 in PRIVATE" });
            System.Threading.Thread.Sleep(900);
            var end = new Timer { Interval = 800 };
            end.Tick += delegate { end.Stop(); form.Close(); };
            end.Start();
        };
        timer.Start();
        Application.Run(form);
    }
}''', encoding='utf-8-sig')
        probe = self.case / 'probe.exe'
        for target, source, kind in ((exe, fixture, 'winexe'),
                                     (probe, ROOT / 'tools/diagnostics/StartupProbe.cs', 'exe')):
            subprocess.run([str(self.compiler), '/nologo', '/target:' + kind, '/out:' + str(target),
                            '/reference:System.Windows.Forms.dll', '/reference:System.Web.Extensions.dll',
                            str(source)], check=True, timeout=30)
        env = dict(os.environ, LOCALAPPDATA=str(self.case), TEMP=str(self.case), TMP=str(self.case))
        subprocess.run([str(probe)], input=f'{exe}\n1\n'.encode(), env=env, capture_output=True,
                       timeout=15, check=True)
        report, = self.case.glob('DDM-startup-*.txt')
        text = report.read_text(encoding='utf-8-sig')
        for expected in ('main_window_fallback', 'main_responding', 'responding=False', 'watchdog_stall',
                         'watchdog_ui=mpv:123>app:45', 'process_exit=0', 'later_checks=',
                         'first_five_start_ms=', 'sidebar_input_incomplete', 'miss_ui_cpu_ms='):
            self.assertIn(expected, text)
        for forbidden in ('PRIVATE', 'player:', 'external_window_end', 'response_end_not_observed'):
            self.assertNotIn(forbidden, text)
        self.assertIn('responding=True', text.split('responding=False')[-1])
        self.assertRegex(text, r'wait_chain(?: state=\w+ object=\w+ cycle=\w+ requested_ms=\d+ elapsed_ms=\d+|_unavailable|_incomplete)')

    def test_native_text_is_redacted_and_dumps_excluded_by_default(self):
        self.put('logs/native-crash-12-abcdef.json', '{"exception_code":"0xc0000005","cookie":"PRIVATE_NATIVE"}')
        self.put('logs/qt-lifecycle-12.jsonl', '{"stage":"construct.request","object":"12:1"}')
        self.put('logs/settings-crash-34.log', 'fixture settings thread stack')
        self.put('logs/native-crash-12-abcdef.dmp', 'PRIVATE_MEMORY')
        self.put('logs/native-crash-12-abcdef.json.part', 'PRIVATE_PARTIAL')
        self.put('logs/unknown.json', 'PRIVATE_UNKNOWN')
        with zipfile.ZipFile(self.cli()) as archive:
            self.assertIn('logs/native-crash-12-abcdef.json', archive.namelist())
            self.assertIn('logs/qt-lifecycle-12.jsonl', archive.namelist())
            text = b' '.join(archive.read(name) for name in archive.namelist())
            for private in (b'PRIVATE_NATIVE', b'PRIVATE_MEMORY', b'PRIVATE_PARTIAL', b'PRIVATE_UNKNOWN'):
                self.assertNotIn(private, text)
            report = json.loads(archive.read('native-crashes.json'))
            self.assertFalse(report['dump_export_requested'])
            self.assertEqual(report['dumps'], [])

    def test_native_dump_export_requires_explicit_choice(self):
        self.put('logs/native-crash-12-abcdef.dmp', 'PRIVATE_MEMORY_EXPLICIT')
        self.put('logs/arbitrary.dmp', 'PRIVATE_OTHER_MEMORY')
        with zipfile.ZipFile(self.cli(include=True)) as archive:
            self.assertEqual(archive.read('native/native-crash-12-abcdef.dmp'), b'PRIVATE_MEMORY_EXPLICIT')
            self.assertNotIn('native/arbitrary.dmp', archive.namelist())
            report = json.loads(archive.read('native-crashes.json'))
            self.assertTrue(report['dump_export_requested'])

    def test_fatal_process_evidence_survives_newer_launch_logs(self):
        report = 'logs/native-crash-12-abcdef.json'
        lifecycle = 'logs/qt-lifecycle-12.jsonl'
        stack = 'logs/ddm-crash-12.log'
        self.put(report, json.dumps({'pid': 12, 'tid': 34, 'at_unix_ms': 1794977105650,
                                     'access_type': 'read', 'access_address': '0x0000000000000000'}))
        self.put(lifecycle, '{"pid":12,"thread":34,"kind":"AvatarLoader","source":"video-emoticon"}')
        self.put(stack, 'fixture Python stack')
        for path in (report, lifecycle, stack):
            os.utime(self.app / path, (100000, 100000))
        for pid in range(100, 130):
            self.put(f'logs/qt-lifecycle-{pid}.jsonl', '{"stage":"construct.request"}')
        with zipfile.ZipFile(self.cli()) as archive:
            evidence = json.loads(archive.read('native-crashes.json'))['files']
            self.assertEqual(len(evidence), 24)
            self.assertTrue({report, lifecycle, stack}.issubset(evidence))
            self.assertEqual(json.loads(archive.read(report))['at_unix_ms'], 1794977105650)
            self.assertEqual(json.loads(archive.read(report))['access_type'], 'read')
            self.assertEqual(json.loads(archive.read(report))['access_address'], '0x0000000000000000')
            self.assertEqual(json.loads(archive.read(lifecycle))['source'], 'video-emoticon')
            self.assertEqual(archive.read(stack), b'fixture Python stack')

    @classmethod
    def compile(cls, target, sources, gui=False):
        references = ['System.Management', 'System.Web.Extensions', 'System.IO.Compression',
                      'System.IO.Compression.FileSystem', 'System.Windows.Forms', 'System.Drawing']
        command = [str(cls.compiler), '/nologo', '/utf8output', '/platform:anycpu',
                   '/target:' + ('winexe' if gui else 'exe'), '/out:' + str(target)]
        command += ['/reference:' + name + '.dll' for name in references]
        if not gui:
            command += ['/main:DiagnosticsTests']
        command += list(map(str, sources))
        command += [str(ROOT / 'tools/diagnostics/OnDemand.cs'), str(ROOT / 'tools/diagnostics/CommandLine.cs')]
        result = subprocess.run(command, capture_output=True, timeout=40)
        if result.returncode:
            raise AssertionError(result.stdout.decode('utf-8', errors='replace') + result.stderr.decode('utf-8', errors='replace'))

    def setUp(self):
        self.case = Path(tempfile.mkdtemp(dir=self.base, prefix='case-'))
        self.app = self.case / '软件 测试目录'
        self.output = self.case / '输出'
        self.app.mkdir()
        self.output.mkdir()
        (self.app / 'main.py').write_text('# fake application; must never be executed\nraise RuntimeError()', encoding='utf-8')

    def put(self, name, value):
        path = self.app / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value, encoding='utf-8')

    def collect(self, success=True, output=None, reproduction='尚未确认', images=()):
        result = subprocess.run([str(self.driver), str(self.app), str(output or self.output), reproduction, *map(str, images)],
                                capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0 if success else 1, result.stderr)
        if success:
            files = list(self.output.glob('*.zip'))
            self.assertEqual(len(files), 1)
            with zipfile.ZipFile(files[0]) as archive:
                return {name: archive.read(name) if name.startswith('attachments/') else archive.read(name).decode('utf-8')
                        for name in archive.namelist()}

    def image_fixture(self):
        def chunk(kind, data):
            return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
        path = self.case / 'private-image-name.png'
        path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', 2, 2, 8, 2, 0, 0, 0))
                         + chunk(b'tEXt', b'Comment\0NEVER_KEEP_IMAGE_METADATA')
                         + chunk(b'IDAT', zlib.compress((b'\0' + b'\xff\0\0' * 2) * 2)) + chunk(b'IEND', b''))
        return path

    def test_independent_user_data_folder_is_used_for_config_plugins_and_logs(self):
        location_file = runpy.run_path(str(ROOT / 'ddm/data_paths.py'))['location_file']
        data = self.case / '用户数据'
        (data / 'utils').mkdir(parents=True)
        (data / 'utils/config.json').write_text('{"settings":{"default_volume":37}}', encoding='utf-8')
        self.put('utils/config.json', '{"settings":{"default_volume":12}}')
        (data / 'logs').mkdir()
        (data / 'logs/ddm-2026-10-29.log').write_text('external data log', encoding='utf-8')
        plugin = data / 'plugins_user/test_plugin'
        plugin.mkdir(parents=True)
        (plugin / 'plugin.json').write_text('{"version":"9.9"}', encoding='utf-8')
        home = self.case / 'user-home'
        location = location_file(self.app, home)
        location.parent.mkdir(parents=True)
        location.write_text(json.dumps({'root': str(data)}), encoding='utf-8')
        result = subprocess.run([str(self.driver), '--data-location', str(self.app), str(self.output), str(home)],
                                capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(next(self.output.glob('*.zip'))) as archive:
            self.assertEqual(json.loads(archive.read('config/current.json'))['settings']['default_volume'], 37)
            self.assertIn(b'external data log', archive.read('logs/ddm-2026-10-29.log'))
            self.assertIn(b'9.9', archive.read('plugins.json'))

    def test_rotated_and_crash_logs_are_included_with_platform_summary(self):
        self.put('logs/ddm-crash.log', 'fixture native crash')
        self.put('logs/ddm-2026-10-29.log.1', '[平台诊断] 阶段=source_request fixture rotated')
        self.put('logs/ddm.log', 'fixture PR61 compatible')
        self.put('logs/unrelated.log.1', 'PRIVATE_UNRELATED')
        entries = self.collect()
        self.assertIn('fixture native crash', entries['logs/ddm-crash.log'])
        self.assertIn('fixture rotated', entries['logs/ddm-2026-10-29.log.1'])
        self.assertIn('fixture PR61 compatible', entries['logs/ddm.log'])
        self.assertIn('source_request', entries['platform-diagnostics.json'])
        self.assertNotIn('PRIVATE_UNRELATED', str(entries))

    def test_specialized_logs_include_only_unresolved_capture_types_and_summarize_sessions(self):
        self.put('logs/folder-motion.jsonl', json.dumps({'phase': 'folder-motion', 'session': 'fixture',
            'frames': [{'rows': [{'rect': [0, 120, 200, 70]}]}]}) + '\n')
        self.put('logs/notice-close.jsonl.1', '{"stage":"button:clicked","session":"notice-fixture"}\n')
        self.put('logs/danmaku-motion.jsonl', '{"stage":"sample","cookie":"PRIVATE_TRACE_SECRET"}\n'
                 '{"stage":"sample","session":"motion-fixture"}\n{"unfinished":')
        for name in ('control-swap', 'wall-replacement', 'sc-paint', 'unrelated'):
            self.put('logs/' + name + '.jsonl', 'DO_NOT_COLLECT_FIXED_OR_UNKNOWN')
        self.put('logs/sc-paint/source-left.png', 'DO_NOT_COLLECT_SC_IMAGE')
        self.put('ddm-build.json', '{"version":"fixture","source_commit":"0123456789abcdef", "diagnostics_protocol":1}')
        entries = self.collect()
        report = json.loads(entries['specialized-diagnostics.json'])
        self.assertEqual(report['status'], 'observed')
        files = {row['log']: row for row in report['files']}
        self.assertEqual(files['logs/folder-motion.jsonl']['stages'], {'folder-motion': 1})
        self.assertEqual(files['logs/notice-close.jsonl.1']['sessions'], ['notice-fixture'])
        self.assertGreater(files['logs/danmaku-motion.jsonl']['incomplete_lines'], 0)
        self.assertNotIn('PRIVATE_TRACE_SECRET', str(entries))
        self.assertNotIn('DO_NOT_COLLECT', str(entries))
        build = json.loads(entries['software.json'])['ddm-build.json']
        self.assertEqual(build['source_commit'], '0123456789abcdef')
        self.assertEqual(build['diagnostics_protocol'], 1)

    def test_missing_specialized_logs_do_not_claim_normality(self):
        entries = self.collect()
        report = json.loads(entries['specialized-diagnostics.json'])
        self.assertEqual(report['status'], 'not_recorded')
        self.assertEqual(report['files'], [])

    def test_settings_traces_include_close_evidence_without_desktop_titles_or_typed_keys(self):
        self.put('logs/settings-scroll-123.jsonl', '{"stage":"qt-wheel","pid":123,"angle":120}\n')
        self.put('logs/settings-performance-456.jsonl.1', '{"phase":"first-paint","pid":456}\n')
        self.put('logs/settings-performance-other.jsonl', 'PRIVATE_UNRELATED')
        events = [
            {'kind': 'settings_gone', 't': '19:42:13.669', 'settingsHwnd': '0x42', 'isWindow': False,
             'leftDownAtGone': False, 'escWithin2s': False, 'lastInputAgeMs': 585, 'fgTitle': 'PRIVATE_TITLE'},
            {'kind': 'mouseup', 'settingsOpen': True, 'x': 1977, 'y': 225, 'targetTitle': 'PRIVATE_WINDOW'},
            {'kind': 'keydown', 'settingsOpen': True, 'vk': '0x1B', 'key': 'PRIVATE_ESC_LABEL'},
            {'kind': 'keydown', 'settingsOpen': True, 'vk': 65, 'key': 'PRIVATE_TYPED_KEY'},
            {'kind': 'mousedown', 'settingsOpen': False, 'x': 9999},
        ]
        self.put('logs/settings-capture.jsonl', '\n'.join(json.dumps(row) for row in events))
        entries = self.collect()
        files = {row['log']: row for row in json.loads(entries['specialized-diagnostics.json'])['files']}
        self.assertEqual(json.loads(entries['problem.json'])['tool_version'], '1.4')
        self.assertEqual(files['logs/settings-scroll-123.jsonl']['stages'], {'qt-wheel': 1})
        self.assertEqual(files['logs/settings-performance-456.jsonl.1']['stages'], {'first-paint': 1})
        self.assertEqual(files['logs/settings-capture.jsonl']['stages'], {'settings_gone': 1, 'mouseup': 1, 'keydown': 1})
        gone, mouse, key = map(json.loads, entries['logs/settings-capture.jsonl'].splitlines())
        self.assertEqual((gone['lastInputAgeMs'], gone['settingsHwnd'], gone['isWindow']), (585, '0x42', False))
        self.assertEqual(gone['t'], '19:42:13.669')
        self.assertEqual((mouse['x'], mouse['y'], key['vk']), (1977, 225, 27))
        self.assertNotIn('PRIVATE_', str(entries))
        self.assertNotIn('9999', entries['logs/settings-capture.jsonl'])

    def test_folder_model_evidence_is_summarized_as_observation_not_a_root_cause(self):
        rows = [{'phase': 'folder-motion', 'schema': 2,
                 'evidence_after': {'in_transition': moving, 'mismatches': 2}}
                for moving in (True, False)]
        self.put('logs/folder-motion.jsonl', '\n'.join(json.dumps(row) for row in rows))
        report = json.loads(self.collect()['specialized-diagnostics.json'])
        observed = report['files'][0]
        self.assertEqual(observed['folder_evidence_records'], 2)
        self.assertEqual(observed['settled_layout_mismatch_records'], 1)
        self.assertIn('不能证明根因', report['note'])
        self.assertIn('Paint为事件派发', report['note'])

    def test_specialized_log_count_and_tail_are_bounded(self):
        names = ('folder-motion', 'responsiveness', 'notice-close', 'danmaku-motion', 'drag-windows')
        for name in names:
            for suffix in ('', '.1', '.2', '.3', '.4', '.5'):
                self.put('logs/' + name + '.jsonl' + suffix, '{"phase":"fixture"}\n')
        self.put('logs/diagnostic-session.jsonl', 'DO_NOT_KEEP_OLD_HEAD\n' + ' ' * (2 * 1024 * 1024)
                 + '\n{"stage":"session-start","mode":"folders","run":"last"}\n')
        entries = self.collect()
        report = json.loads(entries['specialized-diagnostics.json'])
        self.assertEqual(len(report['files']), 24)
        self.assertNotIn('DO_NOT_KEEP_OLD_HEAD', str(entries))
        self.assertIn('session-start', entries['logs/diagnostic-session.jsonl'])

    def test_recording_logs_are_bounded_redacted_and_keep_expiry_evidence(self):
        folder = self.case / 'recordings'
        parts = folder / '.ddm-parts'
        parts.mkdir(parents=True)
        self.put('utils/config.json', json.dumps({'settings': {'recording_dir': str(folder)}}))
        for index in range(7):
            path = parts / f'private-streamer_{index}.log'
            path.write_text('X' * (2 * 1024 * 1024 + 10) +
                '\nHTTP error 403 Forbidden\nhttps://cdn.test/live.flv?expires=1793320572&sign=PRIVATE_SIGN\n'
                'Cookie: PRIVATE_COOKIE\n', encoding='utf-8')
            os.utime(path, (index + 1000, index + 1000))
        (parts / 'video.mkv').write_text('NEVER_READ_VIDEO', encoding='utf-8')
        entries = self.collect()
        logs = [v for k, v in entries.items() if k.startswith('recording/')]
        self.assertEqual(len(logs), 5)
        self.assertTrue(all(len(v.encode('utf-8')) <= 2 * 1024 * 1024 for v in logs))
        combined = str(entries)
        for secret in ('PRIVATE_SIGN', 'PRIVATE_COOKIE', 'NEVER_READ_VIDEO', 'private-streamer'):
            self.assertNotIn(secret, combined)
        report = json.loads(entries['recording-diagnostics.json'])
        self.assertEqual(report['status'], 'observed')
        self.assertTrue(all(v['http_403'] for v in report['files']))
        self.assertEqual(report['files'][0]['expires_unix_seconds'], ['1793320572'])

    def test_missing_recording_directory_does_not_break_diagnostics(self):
        self.put('utils/config.json', json.dumps({'settings': {'recording_dir': str(self.case / 'missing')}}))
        entries = self.collect()
        self.assertEqual(json.loads(entries['recording-diagnostics.json'])['status'], 'missing')

    def test_linked_recording_log_directory_is_not_followed(self):
        folder = self.case / 'recordings'
        folder.mkdir()
        outside = self.case / 'unrelated'
        outside.mkdir()
        (outside / 'private.log').write_text('NEVER_FOLLOW_RECORDING_LINK', encoding='utf-8')
        result = subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(folder / '.ddm-parts'), str(outside)],
                                capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.put('utils/config.json', json.dumps({'settings': {'recording_dir': str(folder)}}))
        entries = self.collect()
        self.assertNotIn('NEVER_FOLLOW_RECORDING_LINK', str(entries))
        self.assertEqual(json.loads(entries['recording-diagnostics.json'])['status'], 'unavailable')

    def test_platform_diagnostics_summarize_redacted_existing_logs(self):
        self.put('logs/ddm-2026-10-26.log', '\n'.join([
            '[插件 domestic_live] [Issue13-test3] 阶段=page_response HTTP=200 类型=text/html',
            '[插件 domestic_live] [Issue13-test3] 阶段=player_error 类别=HTTP_403',
            '[画质档位] huya:199300: 原画(10000)',
            '[取流失败] 连接失败',
            '[取流失败] token=PRIVATE_DIAGNOSTIC_TOKEN https://cdn.test/live?secret=PRIVATE_URL',
            'unrelated line']))
        entries = self.collect()
        report = json.loads(entries['platform-diagnostics.json'])
        self.assertEqual(report['status'], 'observed')
        self.assertEqual(report['counts'], {'page_response': 1, 'player_error': 1,
                                           'source_ready': 1, 'failure_summary': 1})
        self.assertEqual(len(report['events']), 4)
        self.assertEqual(report['events'][0]['line'], 1)
        self.assertNotIn('PRIVATE_DIAGNOSTIC_TOKEN', entries['platform-diagnostics.json'])
        self.assertNotIn('PRIVATE_URL', entries['platform-diagnostics.json'])
        self.assertIn('platform-diagnostics.json', entries['诊断摘要.txt'])

    def test_huya_transport_and_cdn_recovery_are_included(self):
        self.put('logs/ddm-2026-10-27.log', '\n'.join([
            '[平台诊断] 阶段=playback_session 房间=huya:123 会话=fixture 路径=hls_relay CDN=cdn.test',
            '[平台诊断] 阶段=hls_request 房间=huya:123 会话=fixture resource=media status=403 local=False',
            '[平台诊断] 阶段=hls_request 房间=huya:123 会话=fixture status=503 local=True error=refresh_required',
            '[插件 domestic_live] [平台诊断] 阶段=source_rejected 房间=huya:123 CDN=cdn.test',
            '[插件 domestic_live] [平台诊断] 阶段=source_selected 房间=huya:123 CDN=next.test']))
        report = json.loads(self.collect()['platform-diagnostics.json'])
        self.assertEqual(report['counts'], {'playback_session': 1, 'hls_request': 2,
                                           'source_rejected': 1, 'source_selected': 1})
        self.assertIn('local=True', report['events'][2]['text'])

    def test_platform_diagnostics_missing_logs_do_not_claim_success(self):
        entries = self.collect()
        report = json.loads(entries['platform-diagnostics.json'])
        self.assertEqual(report['status'], 'not_recorded')
        self.assertEqual(report['events'], [])

    def test_platform_summary_keeps_latest_day_when_old_logs_fill_limit(self):
        self.put('logs/ddm-2026-10-25.log', '\n'.join(
            '[画质档位] huya:1001: old-' + str(i) for i in range(1100)))
        self.put('logs/ddm-2026-10-26.log',
                 '[插件 domestic_live] [平台诊断] 阶段=player_error 类别=HTTP_403')
        entries = self.collect()
        report = json.loads(entries['platform-diagnostics.json'])
        self.assertEqual(len(report['events']), 1000)
        self.assertEqual(report['events'][-1]['log'], 'logs/ddm-2026-10-26.log')
        self.assertEqual(report['events'][-1]['stage'], 'player_error')
        self.assertEqual(report['counts']['source_ready'], 1100)

    def native_fixture(self, dependency='kernel32.dll', symbol='GetCurrentProcessId', x64=True):
        """Minimal inert PE DLL: no entry point, one import, no application code."""
        data = bytearray(0x800)
        data[:2] = b'MZ'
        struct.pack_into('<I', data, 60, 0x80)
        data[0x80:0x84] = b'PE\0\0'
        optional_size = 240 if x64 else 224
        struct.pack_into('<HHIIIHH', data, 0x84, 0x8664 if x64 else 0x14c, 1, 0, 0, 0, optional_size, 0x2022)
        optional = 0x98
        struct.pack_into('<H', data, optional, 0x20b if x64 else 0x10b)
        struct.pack_into('<Q' if x64 else '<I', data, optional + (24 if x64 else 28), 0x180000000 if x64 else 0x10000000)
        struct.pack_into('<II', data, optional + 32, 0x1000, 0x200)
        struct.pack_into('<HH', data, optional + 40, 6, 0)
        struct.pack_into('<HH', data, optional + 48, 6, 0)
        struct.pack_into('<II', data, optional + 56, 0x2000, 0x200)
        struct.pack_into('<H', data, optional + 68, 3)
        directory = optional + (112 if x64 else 96)
        struct.pack_into('<I', data, directory - 4, 16)
        struct.pack_into('<II', data, directory + 8, 0x1000, 40)
        struct.pack_into('<II', data, directory + 40, 0x1400, 12)
        struct.pack_into('<IIHH', data, 0x600, 0x1000, 12, 0, 0)
        section = optional + optional_size
        data[section:section + 8] = b'.rdata\0\0'
        struct.pack_into('<IIII', data, section + 8, 0x600, 0x1000, 0x600, 0x200)
        struct.pack_into('<I', data, section + 36, 0xc0000040)
        struct.pack_into('<IIIII', data, 0x200, 0x1200, 0, 0, 0x1100, 0x1240)
        encoded = dependency.encode('ascii') + b'\0'
        data[0x300:0x300 + len(encoded)] = encoded
        struct.pack_into('<Q' if x64 else '<I', data, 0x400, 0x1300)
        struct.pack_into('<Q' if x64 else '<I', data, 0x440, 0x1300)
        encoded = symbol.encode('ascii') + b'\0'
        data[0x502:0x502 + len(encoded)] = encoded
        dll = self.app / '_internal/libmpv-2.dll'
        dll.parent.mkdir(exist_ok=True)
        dll.write_bytes(data)
        return dll

    def native_check(self, mode='--native-probe'):
        result = subprocess.run([str(self.driver), mode, str(self.app)], capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        return json.loads(result.stdout.decode('utf-8-sig'))

    def test_native_missing_library_and_invalid_pe_are_reported(self):
        self.assertEqual(self.native_check()['status'], 'not_present')
        self.put('_internal/libmpv-2.dll', 'not a DLL')
        self.assertEqual(self.native_check()['status'], 'invalid_pe')

    def test_native_missing_dependency_has_error_and_summary(self):
        dll = self.native_fixture(dependency='DDM_fixture_missing_913bed.dll')
        before = dll.read_bytes()
        entries = self.collect()
        report = json.loads(entries['native-dependencies.json'])
        self.assertEqual(report['status'], 'load_failed')
        self.assertEqual(report['win32_error'], 126)
        self.assertEqual(report['dependencies'][0]['status'], 'load_failed')
        self.assertIn('DDM_fixture_missing_913bed.dll', entries['诊断摘要.txt'])
        self.assertNotIn(str(self.app), entries['native-dependencies.json'])
        self.assertEqual(dll.read_bytes(), before)

    def test_native_missing_export_and_architecture_mismatch(self):
        self.native_fixture(symbol='DDM_fixture_missing_export_913bed')
        report = self.native_check()
        self.assertEqual(report['status'], 'load_failed')
        self.assertEqual(report['dependencies'][0]['missing_exports'], ['DDM_fixture_missing_export_913bed'])
        self.native_fixture(x64=False)
        self.assertEqual(self.native_check()['status'], 'architecture_mismatch')

    def test_native_success_and_timeout_still_allow_collection(self):
        self.native_fixture()
        report = self.native_check()
        self.assertEqual(report['status'], 'loaded')
        self.assertEqual(report['dependencies'][0]['status'], 'loaded')
        self.assertEqual(self.native_check('--native-timeout')['status'], 'timeout')
        entries = self.collect()
        self.assertEqual(json.loads(entries['native-dependencies.json'])['status'], 'loaded')

    def test_native_initialization_hang_is_terminated_in_child(self):
        dll = self.native_fixture()
        data = bytearray(dll.read_bytes())
        struct.pack_into('<I', data, 0x98 + 16, 0x1500)
        struct.pack_into('<I', data, 0x98 + 240 + 36, 0xe0000040)
        data[0x700:0x702] = b'\xeb\xfe'  # DllMain deliberately loops inside the child.
        dll.write_bytes(data)
        self.assertEqual(self.native_check('--native-short')['status'], 'timeout')
        self.assertEqual(dll.read_bytes(), bytes(data))

    def test_windowed_native_helper_outputs_json_without_console(self):
        self.native_fixture()
        executable = self.case / 'windowed.exe'
        self.compile(executable, [ROOT / 'tools/diagnostics/Collector.cs',
                                 ROOT / 'tools/diagnostics/NativeDependencies.cs',
                                 ROOT / 'tools/diagnostics/Program.cs'], gui=True)
        result = subprocess.run([str(executable), '--native-probe', str(self.app)], capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout.decode('utf-8'))['status'], 'loaded')

    def test_reproduction_and_reencoded_image_are_exported_without_original_metadata(self):
        image = self.image_fixture()
        original = image.read_bytes()
        entries = self.collect(reproduction='概率触发', images=[image])
        problem = json.loads(entries['problem.json'])
        self.assertEqual(problem['reproducibility'], '概率触发')
        self.assertEqual(problem['attachments'], ['attachments/image-01.png'])
        exported = entries['attachments/image-01.png']
        self.assertTrue(exported.startswith(b'\x89PNG'))
        self.assertNotIn(b'NEVER_KEEP_IMAGE_METADATA', exported)
        self.assertNotIn('private-image-name', entries['problem.json'])
        self.assertEqual(original, image.read_bytes())
        self.assertIn('概率触发', entries['诊断摘要.txt'])

    def test_larger_images_fit_new_limits_and_combined_limit_still_applies(self):
        def chunk(kind, data):
            return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
        width, height = 3000, 2000
        pixels = random.Random(42).randbytes(width * height * 3)
        rows = b''.join(b'\0' + pixels[row * width * 3:(row + 1) * width * 3] for row in range(height))
        png = (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', width, height, 8, 2, 0, 0, 0))
               + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))
        self.assertGreater(len(png), 10 * 1024 * 1024)
        self.assertLess(len(png), 20 * 1024 * 1024)
        images = [self.case / f'noise-{index}.png' for index in range(3)]
        for image in images:
            image.write_bytes(png)
        entries = self.collect(images=images[:2])
        total = sum(len(data) for name, data in entries.items() if name.startswith('attachments/'))
        self.assertGreater(total, 25 * 1024 * 1024)
        self.assertLess(total, 50 * 1024 * 1024)
        self.collect(success=False, images=images)
        self.assertEqual(len(list(self.output.glob('*.zip'))), 1)

    def test_thumbnail_file_drop_duplicate_removal_and_export(self):
        image = self.image_fixture()
        invalid = self.case / 'not-image.txt'
        invalid.write_text('not an image', encoding='utf-8')
        second = self.case / 'second.png'
        second.write_bytes(image.read_bytes())
        result = subprocess.run([str(self.driver), '--gallery', str(image), str(invalid), str(second),
                                 str(self.app), str(self.output)], capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(next(self.output.glob('*.zip'))) as archive:
            problem = json.loads(archive.read('problem.json'))
            self.assertEqual(problem['attachments'], ['attachments/image-01.png'])
            self.assertTrue(archive.read(problem['attachments'][0]).startswith(b'\x89PNG'))

    def test_invalid_or_excessive_images_do_not_produce_partial_archive(self):
        image = self.image_fixture()
        self.collect(success=False, images=[image] * 6)
        self.collect(success=False, images=[self.case / 'missing.png'])
        image.write_bytes(b'not an image')
        self.collect(success=False, images=[image])
        image.write_bytes(b'X' * (20 * 1024 * 1024 + 1))
        self.collect(success=False, images=[image])
        self.collect(success=False, reproduction='invalid')
        self.assertEqual(list(self.output.iterdir()), [])

    def test_discovery_validates_deduplicates_and_preserves_multiple_candidates(self):
        portable = self.case / 'portable'
        portable.mkdir()
        (portable / 'DD监控室CE-v0.5.exe').write_bytes(b'fixture')
        invalid = self.case / 'unrelated'
        invalid.mkdir()
        (invalid / 'unrelated.exe').write_bytes(b'fixture')
        result = subprocess.run([str(self.driver), '--discover', str(self.app), str(self.app / 'main.py'),
                                 str(portable), str(invalid), str(self.case / 'missing')], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        found = json.loads(result.stdout.decode('utf-8'))
        self.assertEqual(found, [str(self.app), str(portable)])

    def test_nearby_results_finds_extracted_releases_without_scanning_unrelated_trees(self):
        tool = self.case / 'work/diagnostics-preview'
        tool.mkdir(parents=True)
        expected = []
        for relative in ('results/release-v0.5.2-final/DD监控室CE', 'result/DDMonitorCE'):
            app = self.case / relative
            app.mkdir(parents=True)
            (app / 'DD监控室CE.exe').write_bytes(b'fixture')
            expected.append(str(app))
        for relative in ('other/private/DDMonitorCE', 'results/cache/DDMonitorCE'):
            hidden = self.case / relative
            hidden.mkdir(parents=True)
            (hidden / 'DD监控室CE.exe').write_bytes(b'fixture')
        for initial in (str(tool), str(tool) + os.sep):
            result = subprocess.run([str(self.driver), '--nearby', initial], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(set(json.loads(result.stdout.decode('utf-8'))), set(expected))

    def test_shared_dark_scrollbar_scrolls_clamps_and_resets(self):
        result = subprocess.run([str(self.driver), '--scroll'], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'scroll passed', result.stdout)

    def test_feedback_guidance_fits_minimum_window_size(self):
        arguments = [os.environ['DDM_DIAGNOSTICS_STANDALONE_IMAGE']] if os.environ.get('DDM_DIAGNOSTICS_STANDALONE_IMAGE') else []
        result = subprocess.run([str(self.driver), '--layout', str(self.app), *arguments], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'layout passed', result.stdout)

    def test_external_snapshot_keeps_late_sidebar_after_300_native_children(self):
        result = subprocess.run([str(self.driver), '--external-windows'], capture_output=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stdout.decode('utf-8', errors='replace'))
        snapshot = json.loads(result.stdout)
        self.assertGreaterEqual(len(snapshot['windows']), 303)
        self.assertFalse(snapshot['truncated'])
        self.assertEqual(snapshot['traversal'], 'breadth-first')
        self.assertEqual(snapshot['window_limit'], 4096)
        self.assertFalse(snapshot['internal_state_available'])

    def test_user_tool_only_offers_afterward_collection(self):
        result = subprocess.run([str(self.driver), '--afterward-guidance', str(self.app)], capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b'afterward guidance passed', result.stdout)

    def test_collects_version_configuration_plugins_and_only_selected_logs(self):
        self.put('ddm-build.json', '\ufeff' + json.dumps({'version': '0.5.2', 'platform': 'windows-x64'}))
        self.put('RELEASE-v0.5.2.md', '# 0.5.2 更新\n敏感正文不收集')
        self.put('ddm-program-inventory.json', json.dumps({'version': '0.5.2', 'files': ['main.py', 'missing.dll', '../outside.txt']}))
        config = {'settings': {'decode_mode': 'auto', 'recording_dir': r'C:\Users\private-person\Videos'},
                  'rooms': [{'room_id': '123', 'name': '测试主播'}], 'plugins_enabled': ['test_plugin'],
                  'plugins': {'test_plugin': {'unusual_credential': 'private-plugin-987'}},
                  'nested': {'access_token': 'private-token-123', 'password': 'private-pass-456'}}
        self.put('utils/config.json', json.dumps(config, ensure_ascii=False))
        self.put('utils/config.json.bak', json.dumps({'settings': {'cookie': 'backup-secret-789'}}))
        self.put('utils/accounts/login.json', 'NEVER_READ_ACCOUNT')
        self.put('plugins_user/test_plugin/plugin.json', json.dumps({'id': 'test_plugin', 'version': '1.2.3', 'secret': 'NEVER_COPY_MANIFEST'}))
        self.put('logs/ddm-2026-10-26.log', 'Traceback\nQt render failed 0xC0000005\nCookie: hidden-cookie\n'
                 'note private-plugin-987 private-token-123 backup-secret-789\n'
                 'url https://example.com/live?sign=NEVER_KEEP_QUERY\nC:\\Users\\private-person\\app\\main.py\n')
        self.put('logs/chat.log', 'NEVER_READ_CHAT')
        self.put('plugins_user/_danmaku_log/123.log', 'NEVER_READ_DANMAKU')
        before = {str(p.relative_to(self.app)): hashlib.sha256(p.read_bytes()).digest()
                  for p in self.app.rglob('*') if p.is_file()}
        entries = self.collect()
        text = '\n'.join(entries.values())
        for private in ('private-plugin-987', 'private-token-123', 'private-pass-456', 'backup-secret-789',
                        'private-person', 'hidden-cookie', 'NEVER_', 'sign='):
            self.assertNotIn(private, text)
        data = json.loads(entries['config/current.json'])
        self.assertEqual(data['settings']['decode_mode'], 'auto')
        self.assertEqual(data['rooms'][0]['room_id'], '123')
        self.assertEqual(data['plugins_enabled'], ['test_plugin'])
        self.assertIn('0xC0000005', text)
        software = json.loads(entries['software.json'])
        self.assertEqual(software['ddm-build.json']['version'], '0.5.2')
        self.assertEqual(software['inventory_missing'], ['missing.dll'])
        main = next(row for row in software['files'] if row['file'] == 'main.py')
        self.assertEqual(main['sha256'], hashlib.sha256((self.app / 'main.py').read_bytes()).hexdigest())
        self.assertEqual(json.loads(entries['plugins.json']), [{'id': 'test_plugin', 'version': '1.2.3'}])
        after = {str(p.relative_to(self.app)): hashlib.sha256(p.read_bytes()).digest()
                 for p in self.app.rglob('*') if p.is_file()}
        self.assertEqual(before, after)

    def test_corrupt_config_and_missing_logs_still_produce_package_without_raw_content(self):
        self.put('utils/config.json', '{broken: "NEVER_INCLUDE_INVALID_RAW"')
        self.put('ddm-build.json', '{broken metadata')
        entries = self.collect()
        self.assertEqual(json.loads(entries['config/current.json'])['status'], 'unreadable_or_invalid')
        self.assertNotIn('NEVER_INCLUDE_INVALID_RAW', '\n'.join(entries.values()))
        self.assertTrue(json.loads(entries['collection.json'])['warnings'])
        self.assertIn('system.json', entries)

    def test_oversized_config_and_log_limits(self):
        self.put('utils/config.json', 'X' * (8 * 1024 * 1024 + 1))
        for index in range(7):
            self.put(f'logs/ddm-2026-10-{index + 10:02}.log', 'X' * (2 * 1024 * 1024 + 10))
        entries = self.collect()
        logs = [text for name, text in entries.items() if name.startswith('logs/')]
        self.assertEqual(len(logs), 5)
        self.assertTrue(all(len(text) <= 2 * 1024 * 1024 for text in logs))
        self.assertIn('文件过大', entries['collection.json'])

    def test_linked_config_directory_is_skipped(self):
        outside = self.case / 'private'
        outside.mkdir()
        (outside / 'config.json').write_text('{"private":"NEVER_FOLLOW_LINK"}', encoding='utf-8')
        # Directory junctions do not require symlink privileges on Windows.
        result = subprocess.run(['cmd.exe', '/c', 'mklink', '/J', str(self.app / 'utils'), str(outside)], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        entries = self.collect()
        self.assertNotIn('NEVER_FOLLOW_LINK', '\n'.join(entries.values()))
        self.assertIn('跳过链接', entries['collection.json'])

    def test_invalid_software_directory_and_unwritable_destination(self):
        (self.app / 'main.py').unlink()
        self.collect(success=False)
        self.put('main.py', '# fixture')
        blocked = self.case / 'not-a-directory'
        blocked.write_text('preserve', encoding='utf-8')
        self.collect(success=False, output=blocked)
        self.assertEqual(blocked.read_text(encoding='utf-8'), 'preserve')
        self.assertEqual(list(self.output.iterdir()), [])

    def test_gui_compiles_without_qt_or_python_and_has_windows_subsystem(self):
        executable = self.base / 'DDMonitorDiagnostics.exe'
        self.compile(executable, [ROOT / 'tools/diagnostics/Collector.cs', ROOT / 'tools/diagnostics/NativeDependencies.cs', ROOT / 'tools/diagnostics/Program.cs'], gui=True)
        image = executable.read_bytes()
        pe = int.from_bytes(image[0x3c:0x40], 'little')
        subsystem = int.from_bytes(image[pe + 24 + 68:pe + 24 + 70], 'little')
        self.assertEqual(subsystem, 2)  # IMAGE_SUBSYSTEM_WINDOWS_GUI
        self.assertNotIn(b'PySide6', image)

    def test_gui_optional_exit_preserves_generated_package(self):
        result = subprocess.run([str(self.driver), '--auto-exit', str(self.app), str(self.output)],
                                capture_output=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(b'auto-exit passed', result.stdout)

    def test_standalone_and_installer_use_the_same_independent_executable(self):
        standalone, bundle = self.case / 'standalone', self.case / 'bundle'
        for output, arguments in ((standalone, []), (bundle, ['-NoZip'])):
            result = subprocess.run(['powershell', '-NoProfile', '-File', str(ROOT / 'dev/build_diagnostics.ps1'),
                                     '-OutDir', str(output), *arguments], capture_output=True, timeout=40)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with zipfile.ZipFile(standalone / 'DDMonitorDiagnostics-v1.4.zip') as archive:
            self.assertEqual(set(archive.namelist()), {'DDMonitorDiagnostics.exe', '诊断工具说明.md'})
            for name in archive.namelist():
                self.assertEqual(archive.read(name), (standalone / name).read_bytes())
        self.assertEqual(set(p.name for p in bundle.iterdir()), {'DDMonitorDiagnostics.exe', '诊断工具说明.md'})
        metadata = runpy.run_path(str(ROOT / 'dev/build_setup.py'))
        version = metadata['VERSION']
        files = {metadata['DISPLAY_NAME'] + '.exe': b'fake app', 'ffmpeg.exe': b'fake recorder',
                 '_internal/libmpv-2.dll': b'fake runtime',
                 'ddm-build.json': json.dumps({'version': version, 'update_protocol': 1, 'platform': 'windows-x64'}).encode()}
        for name, data in files.items():
            target = bundle / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        selected = metadata['payload_files'](bundle)
        self.assertIn('DDMonitorDiagnostics.exe', selected)
        self.assertIn('诊断工具说明.md', selected)
        self.assertFalse(any(name.endswith('.zip') for name in selected))


if __name__ == '__main__':
    unittest.main()
