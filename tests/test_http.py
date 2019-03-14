import json
from threading import Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import unittest

from volab.server import LabServer


class ApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = LabServer(0, None)
        cls.origin = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=3)

    def get(self, route):
        with urlopen(self.origin + route, timeout=5) as response:
            return json.load(response)

    def submit(self, body):
        request = Request(self.origin + "/api/simulate", data=body,
                          headers={"Content-Type": "application/json"})
        with urlopen(request, timeout=5) as response:
            return json.load(response)

    def test_workspace_normal_entrypoint(self):
        with urlopen(self.origin + "/", timeout=5) as response:
            self.assertIn(b"Volatility Lab", response.read())
        self.assertEqual(self.get("/api/health")["profile"], "simulation-only")
        self.assertEqual(len(self.get("/api/chain")["surface"]["slices"]), 2)
        self.assertEqual(self.submit(b'{"scenario":"am-debit"}')["pnl_cents"], 262670)

    def test_invalid_then_recover(self):
        for payload in (b'{"scenario":"bad"}', b'{"scenario":"spy-put","fee_cents":NaN}',
                        b'{"scenario":"spy-put","scenario":"am-debit"}'):
            with self.subTest(payload=payload), self.assertRaises(HTTPError) as error:
                self.submit(payload)
            self.assertEqual(error.exception.code, 422)
            error.exception.close()
        self.assertEqual(self.submit(b'{"scenario":"spy-put","settle":false}')["pnl_cents"], None)


if __name__ == "__main__":
    unittest.main()
