import json
import threading
import unittest
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from http.server import HTTPServer
from queryproof.api import Handler

class APITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Handler)
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def post(self, payload):
        req = Request(self.url+"/v1/verify", json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        with urlopen(req,timeout=3) as response:
            return json.load(response)

    def test_health(self):
        with urlopen(self.url+"/health",timeout=3) as response:
            self.assertEqual(json.load(response)["status"],"ok")

    def test_verify(self):
        report = self.post({"candidate":"SELECT COUNT(amount) FROM orders","reference":"SELECT COUNT(*) FROM orders"})
        self.assertEqual(report["verdict"],"MISMATCH")
        self.assertEqual(report["fixtures_total"],4)

    def test_expanded(self):
        report = self.post({"candidate":"SELECT SUM(amount) FROM orders WHERE lower(status)='paid'",
            "reference":"SELECT SUM(amount) FROM orders WHERE status='paid'", "profile":"expanded"})
        self.assertEqual(report["verdict"],"MISMATCH")
        self.assertEqual(report["fixtures_total"],12)
        self.assertIn(report["isolation"],("linux_resource_limits","wall_clock_only"))

    def test_validation(self):
        for payload in [{}, {"candidate":"SELECT 1","reference":"SELECT 1","ordered":"false"},
                         {"candidate":"SELECT 1","reference":"SELECT 1","profile":"bad"}]:
            with self.assertRaises(HTTPError) as err:
                self.post(payload)
            self.assertEqual(err.exception.code,400)

if __name__ == "__main__":
    unittest.main()
