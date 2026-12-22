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

    def post(self, payload, route="/v1/verify"):
        req = Request(self.url+route, json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        with urlopen(req,timeout=25) as response:
            return json.load(response)

    def test_health(self):
        with urlopen(self.url+"/health",timeout=25) as response:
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

    def test_plan(self):
        r=self.post({"candidate":"SELECT id FROM orders","reference":"SELECT id FROM orders"},"/v1/plan")
        self.assertEqual(r["candidate"]["status"],"OK")
    def test_batch(self):
        r=self.post({"tasks":[{"id":"n","reference":"SELECT COUNT(*) FROM orders"}],
                     "submissions":[{"task_id":"n","model":"control","candidate":"SELECT COUNT(1) FROM orders"}]},"/v1/batch")
        self.assertEqual(r["models"][0]["agreed"],1)
    def test_validation(self):
        for payload in [{}, {"candidate":"SELECT 1","reference":"SELECT 1","ordered":"false"},
                         {"candidate":"SELECT 1","reference":"SELECT 1","profile":"bad"}]:
            with self.assertRaises(HTTPError) as err:
                self.post(payload)
            self.assertEqual(err.exception.code,400)

if __name__ == "__main__":
    unittest.main()
