"""Чтение проекта: запрос к Claude идёт потоком, с большим запасом ответа. Вместо Claude — местная заглушка."""
import json
import os
import pathlib
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import server  # noqa: E402
sys.path.insert(0, str(HERE))
import test_security  # noqa: E402

try:
    import anthropic  # noqa: F401
except ImportError:
    anthropic = None

SEEN = []


class Stub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        SEEN.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        msg = {"id": "msg_1", "type": "message", "role": "assistant", "model": "m", "content": [], "stop_reason": None,
               "usage": {"input_tokens": 1, "output_tokens": 1}}
        events = [{"type": "message_start", "message": msg},
                  {"type": "content_block_start", "index": 0, "content_block": {"type": "tool_use", "id": "t1", "name": "spec", "input": {}}},
                  {"type": "content_block_delta", "index": 0, "delta": {"type": "input_json_delta", "partial_json": '{"items": []}'}},
                  {"type": "content_block_stop", "index": 0},
                  {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 5}},
                  {"type": "message_stop"}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for e in events:
            self.wfile.write(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n".encode())


@unittest.skipUnless(anthropic, "библиотека anthropic не установлена")
class Stream(unittest.TestCase):
    def test_project_reading_uses_stream(self):
        stub = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        old = {k: os.environ.get(k) for k in ("ANTHROPIC_BASE_URL", "NO_PROXY")}
        os.environ["ANTHROPIC_BASE_URL"], os.environ["NO_PROXY"] = f"http://127.0.0.1:{stub.server_port}", "127.0.0.1"
        try:
            with tempfile.TemporaryDirectory() as d:
                store = server.Store(pathlib.Path(d) / "b.sqlite")
                store.set_meta("ai", {"key": "test"})
                pings = []
                code, res = server.ai_raw(store, {"model": "claude-opus-5-5"}, "s", [{"name": "spec", "input_schema": {"type": "object"}}],
                                          [{"role": "user", "content": "x"}], ping=lambda: pings.append(1))
                store.db.close()
        finally:
            stub.shutdown()
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.assertEqual(code, 200, res)
        self.assertEqual((res["stop_reason"], res["content"][0]["input"]), ("tool_use", {"items": []}))
        self.assertTrue(pings)
        self.assertEqual((SEEN[0]["stream"], SEEN[0]["max_tokens"], SEEN[0]["output_config"]["effort"]), (True, 64000, "high"))


@unittest.skipUnless(anthropic, "библиотека anthropic не установлена")
class ThroughServer(test_security.Base):
    def test_slow_answer_reaches_the_browser(self):
        stub = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
        threading.Thread(target=stub.serve_forever, daemon=True).start()
        old = {k: os.environ.get(k) for k in ("ANTHROPIC_BASE_URL", "NO_PROXY")}
        os.environ["ANTHROPIC_BASE_URL"], os.environ["NO_PROXY"] = f"http://127.0.0.1:{stub.server_port}", "127.0.0.1"
        try:
            self.store.set_meta("ai", {"key": "test"})
            code, res = self.api("api/ai", {"system": "s", "tools": [{"name": "spec", "input_schema": {"type": "object"}}],
                                            "messages": [{"role": "user", "content": "x"}]})[:2]
        finally:
            stub.shutdown()
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.assertEqual((code, res.get("stop_reason")), (200, "tool_use"), res)


if __name__ == "__main__":
    unittest.main()
