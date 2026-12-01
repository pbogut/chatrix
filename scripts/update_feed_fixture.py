import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


class ReleaseFeed:
    def __init__(self, cleanup, release_site, tag):
        self.tag = tag
        self.requests = []
        feed = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                assert self.path == "/latest" and self.headers.get("Authorization") is None
                tag = feed.tag
                feed.requests.append(tag)
                if tag is None:
                    self.send_error(503)
                    return
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"tag_name": tag, "html_url": release_site + "/releases/" + tag}).encode())

        server = cleanup.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), Handler))
        Thread(target=server.serve_forever, daemon=True).start()
        cleanup.callback(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/latest"
