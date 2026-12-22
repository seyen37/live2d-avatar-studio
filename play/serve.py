"""只給本機用的靜態伺服器：python serve.py [埠號]"""
import sys
import webbrowser
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


class Handler(SimpleHTTPRequestHandler):
    # Windows 登錄檔可能把 .js 對應成 text/plain，瀏覽器會拒絕載入，所以寫死
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript", ".mjs": "text/javascript", ".wasm": "application/wasm",
        ".json": "application/json", ".webmanifest": "application/manifest+json", ".css": "text/css",
    }

    def log_message(self, *args):
        pass


port = int(sys.argv[1]) if len(sys.argv) > 1 else 5180
server = ThreadingHTTPServer(("127.0.0.1", port), partial(Handler, directory=str(Path(__file__).resolve().parent)))
url = f"http://localhost:{port}/"
print(f"teacher04 網頁版：{url}\n關掉這個視窗就會停止。")
webbrowser.open(url)
server.serve_forever()
