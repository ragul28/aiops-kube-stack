import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def predict(model, data):
    if not isinstance(data, dict) or set(data) != {"rps"}:
        raise ValueError
    x = data["rps"]
    if type(x) not in (int, float) or not 0 <= x <= 1000:
        raise ValueError
    return {"workers": round(model["bias"] + model["slope"] * x), "model": model["id"]}


class Handler(BaseHTTPRequestHandler):
    def reply(self, code, data):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self.reply(200, {"model": self.server.model["id"]})
        self.reply(404, {"error": "unknown path"})

    def do_POST(self):
        if self.path != "/predict":
            return self.reply(404, {"error": "unknown path"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 1024:
                raise ValueError
            result = predict(self.server.model, json.loads(self.rfile.read(size)))
        except (ValueError, RecursionError):
            return self.reply(400, {"error": "send JSON with numeric rps from 0 to 1000"})
        self.reply(200, result)


if __name__ == "__main__":
    with ThreadingHTTPServer((os.getenv("HOST", "127.0.0.1"), 8080), Handler) as server:
        server.model = json.loads(Path("model.json").read_text())
        server.serve_forever()
