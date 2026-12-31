import os
from unittest import TestCase
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sentinel.access import protect


class AccessTests(TestCase):
    def test_authentication(self):
        for key in ("", "x"*48):
            api = FastAPI()
            api.get("/live")(lambda: True)
            api.get("/")(lambda: True)
            with patch.dict(os.environ, SENTINEL_PASSWORD=key):
                protect(api)
            c = TestClient(api)
            self.assertEqual(c.get("/live").status_code, 200)
            self.assertEqual(c.get("/").status_code, 401)
            self.assertEqual(c.get("/",auth=("reviewer","incorrect")).status_code,401)
            self.assertEqual(c.get("/",auth=("reviewer",key)).status_code,200 if key else 401)
            if key:
                self.assertEqual(c.post("/",json={},auth=("reviewer",key),headers={"Sec-Fetch-Site":"cross-site"}).status_code,403)
