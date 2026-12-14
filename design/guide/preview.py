"""Serve just the offline tour and its existing illustrations on loopback."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parent
FILES = {'/' + name: ROOT / name for name in ('index.html', 'guide.css', 'guide.js', 'steps.js')}
FILES['/'] = FILES['/index.html']
for name in ('蓝灰发助手-DD休闲装Q版小人-v2.png', '蓝灰发助手-DD星夜图标-B站小电视-v1.png',
             '粉发助手-DD星夜贴纸-B站小电视-v1.png', '蓝灰发助手-DD休闲装比耶场景-v2.png'):
    FILES['/character-concepts/' + name] = ROOT.parent / 'character-concepts' / name
FILES['/icon-concepts/app-icon-badge.png'] = ROOT.parent / 'icon-concepts/app-icon-badge.png'


class Preview(BaseHTTPRequestHandler):
    def do_GET(self):
        path = FILES.get(unquote(urlsplit(self.path).path))
        if not path or not path.is_file():
            return self.send_error(404)
        data = path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(data)


if __name__ == '__main__':
    with ThreadingHTTPServer(('127.0.0.1', 18764), Preview) as server:
        print('http://127.0.0.1:18764/', flush=True)
        server.serve_forever()
