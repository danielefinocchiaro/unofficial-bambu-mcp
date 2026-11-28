"""Bambu Lab account tools against a local stand-in for the cloud API: nothing here reaches Bambu Lab."""
import json
import os
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from unofficial_bambu_mcp import cloud, presets, studio
from unofficial_bambu_mcp import server as s

TOKEN = "token-for-tests"
SPOOLS = [
    {"id": 7, "createType": "ams", "filamentVendor": "Bambu Lab", "filamentType": "PLA", "filamentName": "PLA Basic",
     "filamentId": "GFA00", "color": "#FFFFFFFF", "colors": ["#FFFFFFFF"], "netWeight": 640, "totalNetWeight": 1000,
     "note": "", "status": 0, "inPrinter": True, "deviceName": "My P1S", "amsId": 1, "slotId": "2", "depleted": False,
     "displayName": None},
    {"id": 8, "createType": "manual", "filamentVendor": "Generic", "filamentType": "TPU", "filamentName": "TPU",
     "filamentId": "GFU99", "color": "#77167E", "colors": None, "netWeight": 1000, "totalNetWeight": 1000,
     "note": "shelf 2", "status": 0},
    {"id": 9, "createType": "ams", "filamentVendor": "Bambu Lab", "filamentType": "PLA", "filamentName": "PLA Basic",
     "filamentId": "GFA00", "color": "#123456FF", "colors": ["#123456FF"], "netWeight": 0, "totalNetWeight": 1000,
     "note": None, "status": 0, "inPrinter": False, "amsId": None, "slotId": "", "depleted": True,
     "displayName": "the blue one"},
    {"id": 10, "createType": "ams", "filamentVendor": "Bambu Lab", "filamentType": "PLA", "filamentName": "PLA Basic",
     "filamentId": "GFA00", "color": "00AE42FF", "colors": ["00AE42FF"], "netWeight": 930, "totalNetWeight": 1000,
     "colorType": 0},                                                   # just added by the AMS: no '#'
]


class FakeCloud(BaseHTTPRequestHandler):
    seen = []
    accept = TOKEN
    total = None

    def log_message(self, *a):
        pass

    def _send(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        FakeCloud.seen.append((self.path, body, dict(self.headers)))
        if self.path == "/v1/user-service/user/sendemail/code":
            return self._send(200, {})
        if self.path == "/v1/user-service/user/login":
            answers = {"123456": (200, {"accessToken": TOKEN, "refreshToken": "r", "expiresIn": 7776000}),
                       "000000": (400, {"code": 2}), "111111": (400, {"code": 1})}
            return self._send(*answers.get(body.get("code"), (400, {"code": 2})))
        self._send(404, {})

    def do_GET(self):
        FakeCloud.seen.append((self.path, None, dict(self.headers)))
        if self.path != cloud.SPOOLS:
            return self._send(404, {})
        if self.headers.get("Authorization") != f"Bearer {FakeCloud.accept}":
            return self._send(401, {})
        self._send(200, {"hits": SPOOLS, "total": FakeCloud.total or len(SPOOLS)})


@pytest.fixture
def fake_cloud(tmp_path, monkeypatch):
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeCloud)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setitem(cloud.HOSTS, "global", f"http://127.0.0.1:{srv.server_address[1]}")
    monkeypatch.setattr(cloud, "TOKEN_FILE", str(tmp_path / "cfg" / "cloud.json"))
    monkeypatch.delenv("BAMBU_CLOUD_TOKEN", raising=False)
    monkeypatch.delenv("BAMBU_CLOUD_REGION", raising=False)
    FakeCloud.seen, FakeCloud.accept, FakeCloud.total = [], TOKEN, None
    yield FakeCloud
    srv.shutdown()


def test_login_with_emailed_code_and_read_spools(fake_cloud):
    with pytest.raises(ToolError, match="cloud_login"):
        s.filament_inventory()
    r = s.cloud_login(" me@example.com ")
    assert r["code_sent_to"] == "me@example.com"
    path, body, headers = fake_cloud.seen[-1]
    assert body == {"email": "me@example.com", "type": "codeLogin"} and headers["User-Agent"] == cloud.USER_AGENT
    with pytest.raises(ToolError, match="not right"):
        s.cloud_login("me@example.com", "000000")
    with pytest.raises(ToolError, match="expired"):
        s.cloud_login("me@example.com", "111111")
    r = s.cloud_login("me@example.com", "123456")
    assert r["logged_in"] and r["expires"] and TOKEN not in json.dumps(r)          # the token is never shown
    assert fake_cloud.seen[-1][1] == {"account": "me@example.com", "code": "123456"}
    if os.name != "nt":
        assert stat.S_IMODE(os.stat(cloud.TOKEN_FILE).st_mode) == 0o600

    inv = s.filament_inventory()
    assert fake_cloud.seen[-1][2]["Authorization"] == f"Bearer {TOKEN}"
    assert inv["count"] == 4 and inv["grams_left_by_material"] == {"PLA": 1570, "TPU": 1000} and "warning" not in inv
    by_id = {sp["id"]: sp for sp in inv["spools"]}
    assert by_id[7]["color"] == "#FFFFFF" and by_id[7]["grams_left"] == 640 and by_id[7]["grams_full"] == 1000
    assert by_id[8]["color"] == "#77167E" and by_id[8]["note"] == "shelf 2" and by_id[8]["added"] == "manual"
    assert by_id[9]["grams_left"] == 0 and by_id[9]["color_name"] is None and "note" not in by_id[9]
    assert by_id[7]["loaded"] == {"printer": "My P1S", "ams": 2, "tray": 3, "slot": 7} and "used_up" not in by_id[7]
    assert by_id[9]["used_up"] and by_id[9]["label"] == "the blue one" and "loaded" not in by_id[9]
    assert "loaded" not in by_id[8] and "label" not in by_id[8]
    assert by_id[10]["color"] == "#00AE42" and [sp["material"] for sp in inv["spools"]] == ["PLA", "PLA", "PLA", "TPU"]

    fake_cloud.total = 6
    assert s.filament_inventory()["warning"] == "Bambu Lab gave 4 of the 6 spools it counts"
    fake_cloud.accept = "another token"                                           # revoked by Bambu Lab
    with pytest.raises(ToolError, match="no longer accepts"):
        s.filament_inventory()
    assert s.cloud_logout() == {"logged_out": True} and not os.path.exists(cloud.TOKEN_FILE)
    assert s.cloud_logout() == {"logged_out": False}


def test_token_from_the_environment(fake_cloud, monkeypatch):
    monkeypatch.setenv("BAMBU_CLOUD_TOKEN", TOKEN)
    assert s.filament_inventory()["count"] == 4
    monkeypatch.setenv("BAMBU_CLOUD_REGION", "moon")
    with pytest.raises(ToolError, match="region must be one of"):
        s.filament_inventory()


@pytest.mark.skipif(not studio.profile_roots(), reason="Bambu Studio profiles not installed")
def test_bambu_colors_get_name_and_product_code(fake_cloud, monkeypatch):
    monkeypatch.setenv("BAMBU_CLOUD_TOKEN", TOKEN)
    white = next(sp for sp in s.filament_inventory()["spools"] if sp["id"] == 7)
    assert (white["product_code"], white["color_name"]) == presets.color_of("GFA00", ["#FFFFFF"]) != (None, None)
    green = next(sp for sp in s.filament_inventory()["spools"] if sp["id"] == 10)
    assert green["color_name"] == presets.color_of("GFA00", ["#00AE42"])[1] is not None
    white_it = next(sp for sp in s.filament_inventory(language="it")["spools"] if sp["id"] == 7)
    assert white_it["color_name"] == presets.color_of("GFA00", ["#FFFFFF"], "it")[1]
