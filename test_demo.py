import json
import socket
from types import SimpleNamespace
import unittest
from http.client import HTTPConnection
from train import train
from serve import Handler, predict


class Demo(unittest.TestCase):
    def test_training(self):
        model = train()
        self.assertEqual(model, train())
        self.assertLess(model["mae"], 2)
        self.assertEqual(predict(model, {"rps": 100})["workers"], 7)
        for x in [-1, True, "1", None, 1001, float("nan"), float("inf")]:
            with self.assertRaises(ValueError):
                predict(model, {"rps": x})

    def test_http(self):
        server = SimpleNamespace(model=train())
        for path, body, status in [("/health", None, 200), ("/predict", '{"rps":100}', 200),
                                   ("/predict", "{", 400), ("/predict", '{"rps":-1}', 400)]:
            client, peer = socket.socketpair()
            with client, peer:
                conn = HTTPConnection("localhost")
                conn.sock = client
                conn.request("POST" if body else "GET", path, body)
                Handler(peer, ("127.0.0.1", 0), server)
                response = conn.getresponse()
                self.assertEqual(response.status, status)
                data = json.loads(response.read())
                if status == 200:
                    self.assertEqual(data["model"], server.model["id"])
                    if body:
                        self.assertEqual(data["workers"], 7)
