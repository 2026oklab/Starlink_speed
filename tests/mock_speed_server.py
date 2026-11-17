"""Local stand-in for the Cloudflare speed endpoints, for dry runs without
internet:  python tests/mock_speed_server.py 8765
then run with  --config tests/mock_config.json
"""
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

RATE = float(os.environ.get("MOCK_MBPS", "80")) * 1e6 / 8  # bytes/s per connection
BLOCK = os.urandom(65536)


class H(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_GET(self):
        u = urlparse(self.path)
        n = int(parse_qs(u.query).get("bytes", ["0"])[0])
        self.send_response(200)
        self.send_header("Content-Length", str(n))
        self.send_header("cf-ray", "mock-LOC")
        self.end_headers()
        sent, t0 = 0, time.time()
        try:
            while sent < n:
                k = min(len(BLOCK), n - sent)
                self.wfile.write(BLOCK[:k])
                sent += k
                ahead = sent / RATE - (time.time() - t0)
                if ahead > 0:
                    time.sleep(ahead)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        got, t0 = 0, time.time()
        while got < n:
            d = self.rfile.read(min(65536, n - got))
            if not d:
                break
            got += len(d)
            ahead = got / (RATE / 4) - (time.time() - t0)  # upload slower
            if ahead > 0:
                time.sleep(ahead)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.send_header("cf-ray", "mock-LOC")
        self.end_headers()


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
