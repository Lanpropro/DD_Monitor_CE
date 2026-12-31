"""本体/插件下载的瞬时 SSL/流中断重试与取消、校验边界。"""
import hashlib
from pathlib import Path
import sys
import tempfile
from unittest.mock import Mock, patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ddm import online
from ddm.download_progress import DownloadSample, progress_text


class Response:
    def __init__(self, chunks, failure=None, status_error=None):
        self.chunks, self.failure, self.status_error = chunks, failure, status_error
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.closed = True

    def raise_for_status(self):
        if self.status_error:
            raise self.status_error

    def iter_content(self, size):
        yield from self.chunks
        if self.failure:
            raise self.failure


def expect_error(kind, operation):
    try:
        operation()
    except kind:
        return
    raise AssertionError(f'expected {kind.__name__}')


def real_redirect_retry():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    import threading
    payload = b'local download probe'
    redirects, assets = [], []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            if self.path == '/release':
                redirects.append(self.path)
                self.send_response(302)
                self.send_header('Location', f'/asset?attempt={len(redirects)}')
                self.send_header('Content-Length', '0')
                self.end_headers()
            else:
                assets.append(self.path)
                if len(assets) == 1:
                    self.close_connection = True
                    return
                self.send_response(200)
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        with tempfile.TemporaryDirectory(prefix='ddm-redirect-retry-') as directory, online.session() as client:
            client.trust_env = False
            offer = {'url': f'http://127.0.0.1:{server.server_port}/release',
                     'size': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
            path = online.download(offer, Path(directory) / 'probe.zip', client)
            assert Path(path).read_bytes() == payload
            assert len(redirects) == 2 and assets == ['/asset?attempt=1', '/asset?attempt=2']
    finally:
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)


def app_mirror_checks():
    payload = b'1234567890'
    name = 'DDMonitorCE-v1.1.4-exe.zip'
    github = f'https://github.com/{online.APP_REPOSITORY}/releases/download/v1.1.4/'
    gateway = 'https://ddmonitor.top/dl/'
    cdn = 'https://edge.ctcontents.com/file?temporary=not-for-logs'
    offer = dict(url=github + name, name=name, size=len(payload), sha256=hashlib.sha256(payload).hexdigest())

    def redirect(url=cdn):
        response = Response([])
        response.status_code = 307
        response.headers = {'Location': url}
        return response

    def mirror(data, start=0):
        response = Response([data])
        response.status_code = 206 if start else 200
        response.headers = {'Content-Length': str(len(data))}
        if start:
            response.headers['Content-Range'] = f'bytes {start}-9/10'
        return response

    with tempfile.TemporaryDirectory() as directory, patch.object(online.time, 'sleep'):
        target = Path(directory) / 'app.zip'
        client = Mock()

        def fetch(responses, asset=offer, **options):
            client.reset_mock()
            client.get.side_effect = responses
            online.download(asset, target, client, **options)
            assert target.read_bytes() == payload
            assert not target.with_suffix('.zip.part').exists()
            return [c.args[0] for c in client.get.call_args_list]

        assert fetch([Response([payload])]) == [offer['url']]
        preferred = dict(offer, _prefer_mirror=True)
        states = []
        sample = DownloadSample(report=states.append)
        assert fetch([redirect(), mirror(payload)], preferred, progress=sample) == [gateway + name, cdn]
        assert states[0]['received'] == 0 and {state['source'] for state in states} == {'城通'}
        assert '城通' in progress_text(states[0])
        missing = Response([])
        missing.status_code = 404
        for replies, urls in (([missing], [gateway + name]),
                              ([redirect(), mirror(b'x' * len(payload))], [gateway + name, cdn])):
            states.clear()
            assert fetch([*replies, online.requests.ConnectTimeout(), Response([payload])],
                         preferred, progress=sample) == [*urls, offer['url'], offer['url']]
            assert states[-1]['source'] == 'GitHub'
        expect_error(InterruptedError, lambda: fetch([redirect()], preferred,
                                                     cancelled=lambda: client.get.call_count == 1))
        assert [call.args[0] for call in client.get.call_args_list] == [gateway + name]
        assert target.read_bytes() == payload and not target.with_suffix('.zip.part').exists()

        for filename in (name, 'DDMonitorCE-v1.1.3-r0-to-v1.1.4-r0-delta.zip'):
            asset = dict(offer, url=github + filename, name=filename)
            for error in (online.requests.ConnectTimeout(), online.requests.HTTPError()):
                assert fetch([error, redirect(), mirror(payload)], asset) == [
                    asset['url'], gateway + filename, cdn]
        assert fetch([Response([b'bad']), redirect(), mirror(payload)])[-1] == cdn
        interrupted = Response([payload[:4]], failure=online.requests.ConnectionError())
        assert fetch([interrupted, redirect(), mirror(payload[4:], 4)])[-1] == cdn
        assert client.get.call_args.kwargs['headers']['Range'] == 'bytes=4-'

        clock = [0.]

        def slow():
            yield payload[:2]
            clock[0] += 10
            yield payload[2:4]
            yield payload[4:]

        with patch('ddm.verified_download.time.monotonic', side_effect=lambda: clock[0]):
            primary, other = Response(slow()), mirror(payload[4:], 4)
            states = []
            sample = DownloadSample(lambda: clock[0], report=states.append)
            assert fetch([primary, redirect(), other], progress=sample) == [offer['url'], gateway + name, cdn]
            assert states[0]['source'] == 'GitHub'
            switched = next(state for state in states if state['source'] == '城通')
            assert switched['received'] == 4 and switched['speed'] == 0 and '城通' in progress_text(switched)
            assert client.get.call_args.kwargs['headers']['Range'] == 'bytes=4-'
            assert primary.closed and other.closed
            missing_mapping = Response([])
            missing_mapping.status_code = 404
            for missing in (missing_mapping, online.requests.HTTPError(), redirect(offer['url']),
                            redirect('https://edge.ctfile.com.invalid/file'), redirect('http://edge.ctfile.com/file')):
                assert fetch([Response(slow()), missing]) == [offer['url'], gateway + name]
            html = mirror(b'not a zip!')
            html.headers['Content-Type'] = 'text/html'
            for invalid in (html, mirror(b'wrong', 5), mirror(b'short')):
                assert fetch([Response(slow()), redirect(), invalid])[-1] == cdn
                assert invalid.closed
            assert fetch([Response(slow()), redirect(), mirror(payload)])[-1] == cdn
            assert fetch([Response(slow()), redirect(), mirror(b'x'*6, 4), Response([payload])])[-1] == offer['url']
            plugin = offer['url'].replace(online.APP_REPOSITORY, online.PLUGIN_REPOSITORY)
            assert fetch([Response(slow())], dict(offer, url=plugin)) == [plugin]

            def fast():
                clock[0] += 10
                yield b'a' * (512 * 1024 * 10)
                yield b'!'
            data = b'a' * (512 * 1024 * 10) + b'!'
            client.reset_mock()
            client.get.side_effect = [Response(fast())]
            online.download(dict(offer, size=len(data), sha256=hashlib.sha256(data).hexdigest()), target, client)
            assert target.read_bytes() == data and client.get.call_count == 1
            target.write_bytes(payload)
            deadline = clock[0] + 10
            expect_error(InterruptedError, lambda: fetch([Response(slow())], cancelled=lambda: clock[0] >= deadline))
            assert client.get.call_count == 1

        def gateway_cancel():
            return client.get.call_count == 2

        expect_error(InterruptedError, lambda: fetch([online.requests.Timeout(), redirect()], cancelled=gateway_cancel))
        assert client.get.call_count == 2
        expect_error(ValueError, lambda: fetch([Response([b'bad']), redirect(), mirror(b'x'*10), Response([b'bad'])]))
        assert not target.with_suffix('.zip.part').exists() and target.read_bytes() == payload
        failed = online.requests.ConnectionError()
        expect_error(online.requests.ConnectionError, lambda: fetch([failed, failed, failed, failed]))
        assert client.get.call_count == 4
        assert target.read_bytes() == payload and not target.with_suffix('.zip.part').exists()


def main():
    app_mirror_checks()
    payload = b'verified release bytes'
    with tempfile.TemporaryDirectory(prefix='ddm-download-retry-') as directory, \
            patch.object(online.time, 'sleep', return_value=None):
        target = Path(directory) / 'download.zip'
        partial = target.with_suffix('.zip.part')
        for repository in (online.APP_REPOSITORY, online.PLUGIN_REPOSITORY):
            offer = {'url': f'https://github.com/{repository}/releases/download/v1/package.zip',
                     'size': len(payload), 'sha256': hashlib.sha256(payload).hexdigest()}
            for error in (online.requests.exceptions.SSLError('SSL: UNEXPECTED_EOF_WHILE_READING'),
                          online.requests.exceptions.ConnectTimeout('timeout'),
                          online.requests.exceptions.ReadTimeout('timeout')):
                response = Response([payload])
                client = Mock()
                client.get.side_effect = [error, response]
                progress = []
                online.download(offer, target, client, progress=lambda *value: progress.append(value))
                assert target.read_bytes() == payload and not partial.exists() and response.closed
                assert client.get.call_count == 2
                assert all(call.args == (offer['url'],) and 'verify' not in call.kwargs
                           for call in client.get.call_args_list)
                assert progress.count((0, len(payload))) == 2 and progress[-1] == (len(payload), len(payload))
            # 中途断流后从头写入，不能拼接上次的数据或沿用旧摘要。
            interrupted = Response([payload[:7]], online.requests.exceptions.ChunkedEncodingError('EOF'))
            final = Response([payload])
            client = Mock()
            client.get.side_effect = [interrupted, final]
            online.download(offer, target, client)
            assert interrupted.closed and final.closed and target.read_bytes() == payload
            # 连续失败最多请求三次，旧目标文件不受影响。
            client = Mock()
            client.get.side_effect = online.requests.ConnectionError('offline')
            expect_error(online.requests.ConnectionError, lambda: online.download(offer, target, client))
            assert client.get.call_count == 3 and not partial.exists() and target.read_bytes() == payload
            # 校验失败和 HTTP 状态错误不当成短暂连接故障重试。
            for response, kind in ((Response([b'x' * len(payload)]), ValueError),
                                   (Response([], status_error=online.requests.HTTPError('403')), online.requests.HTTPError)):
                client = Mock()
                client.get.return_value = response
                expect_error(kind, lambda: online.download(offer, target, client))
                assert client.get.call_count == 1 and not partial.exists() and target.read_bytes() == payload
            # 重试等待期间可取消，不发送下一次请求。
            cancelled = [False]
            client = Mock()
            client.get.side_effect = online.requests.exceptions.SSLError('EOF')
            with patch.object(online.time, 'sleep', side_effect=lambda _: cancelled.__setitem__(0, True)):
                expect_error(InterruptedError, lambda: online.download(offer, target, client, cancelled=lambda: cancelled[0]))
            assert client.get.call_count == 1 and not partial.exists()
            client = Mock()
            expect_error(InterruptedError, lambda: online.download(offer, target, client, cancelled=lambda: True))
            client.get.assert_not_called()
    real_redirect_retry()
    print('PASS: app ZIP mirror failover, slow recovery, range validation, cancellation and source progress')
    print('PASS: app/plugin SSL and timeout retry, fresh redirect, interrupted stream restart, bounded failure, integrity and cancellable delay')


if __name__ == '__main__':
    main()
