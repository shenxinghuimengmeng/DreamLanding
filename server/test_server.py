"""Unit and HTTP integration tests for DreamLanding Mac receiver."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app import create_server


class DreamServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmpdir.name) / "test.db"
        cls.token = "test-secret-token-123"
        cls.srv = create_server(
            {"host": "127.0.0.1", "port": 0, "bearer_token": cls.token, "parcel_archive_days": 7},
            db_override=cls.db_path,
        )
        cls.port = cls.srv.server_address[1]
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.srv.shutdown()
        cls.srv.server_close()
        cls.tmpdir.cleanup()

    def _req(self, method: str, path: str, body: dict | None = None, auth: bool = True):
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self.token}"
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method)
        try:
            with urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    def test_01_health_and_auth(self) -> None:
        code, data = self._req("GET", "/health", auth=False)
        self.assertEqual(code, 200)
        self.assertEqual(data["service"], "dreamlanding")
        code, _ = self._req("GET", "/api/state/summary", auth=False)
        self.assertEqual(code, 401)

    def test_02_report_dedup_and_privacy(self) -> None:
        payload = {
            "schema_version": "1.0",
            "report_id": "rpt-001",
            "device_id": "iphone-starting",
            "ts": "2026-12-24T12:00:00+08:00",
            "trigger_reason": "manual",
            "signals": {
                "location.place": {"status": "ok", "value": {"place_name": "家", "lat": 31.2, "lng": 121.4}},
                "device.battery": {"status": "ok", "value": {"percent": 14, "state": "unplugged"}},
                "activity.steps": {"status": "no_data", "value": None},
            },
        }
        code, res1 = self._req("POST", "/api/report", payload)
        self.assertEqual(code, 200)
        self.assertFalse(res1["deduplicated"])
        self.assertEqual(len(res1["wake_events"]), 2)

        code, res2 = self._req("POST", "/api/report", payload)
        self.assertEqual(code, 200)
        self.assertTrue(res2["deduplicated"])

        code, summary = self._req("GET", "/api/state/summary")
        self.assertEqual(code, 200)
        loc_val = summary["signals"]["location.place"]["value"]
        self.assertEqual(loc_val, {"place_name": "家"})
        self.assertEqual(summary["signals"]["activity.steps"]["status"], "no_data")
        self.assertEqual(summary["chibi_pose"], "nap")

    def test_03_parcels_mood_and_note(self) -> None:
        code, created = self._req(
            "POST",
            "/api/parcels",
            {"pickup_code": "12-3-4567", "station_name": "东门菜鸟驿站", "courier": "顺丰", "source": "ocr"},
        )
        self.assertEqual(code, 201)
        pid = created["item"]["id"]

        code, _ = self._req("POST", "/api/mood", {"sticker": "想吃点好的", "note": "下班了"})
        self.assertEqual(code, 201)
        code, _ = self._req("POST", "/api/note", {"message": "别忘了顺手把东门那个快递拿上。"})
        self.assertEqual(code, 201)

        code, summary = self._req("GET", "/api/state/summary")
        self.assertEqual(summary["pending_parcels_count"], 1)
        self.assertIn("东门菜鸟驿站", summary["pending_by_station"])
        self.assertEqual(summary["latest_mood"]["sticker"], "想吃点好的")
        self.assertIn("顺手", summary["xavier_note"]["message"])

        code, patched = self._req("PATCH", f"/api/parcels/{pid}", {"status": "picked"})
        self.assertEqual(code, 200)
        self.assertEqual(patched["item"]["status"], "picked")

        code, pending = self._req("GET", "/api/parcels?status=pending")
        self.assertEqual(pending["count"], 0)

    def test_smarthome_reserved_interface(self) -> None:
        code, sh = self._req("GET", "/api/extensions/smarthome")
        self.assertEqual(code, 200)
        self.assertFalse(sh["configured"])
        self.assertEqual(sh["status"], "reserved")
        self.assertGreaterEqual(len(sh["devices"]), 1)

        code, act = self._req(
            "POST",
            "/api/extensions/smarthome/action",
            {"entity_id": "light.living_room", "service": "toggle"},
        )
        self.assertEqual(code, 501)
        self.assertEqual(act["error"], "hass_not_configured")

    def test_04_todos_and_periods_and_extended_signals(self) -> None:
        code, created_todo = self._req(
            "POST",
            "/api/todos",
            {"title": "买牛奶", "due_date": "2026-12-25", "priority": 1},
        )
        self.assertEqual(code, 201)
        tid = created_todo["item"]["id"]

        code, patched = self._req("PATCH", f"/api/todos/{tid}", {"done": True})
        self.assertEqual(code, 200)
        self.assertTrue(patched["item"]["done"])

        code, p1 = self._req("POST", "/api/periods", {"start_date": "2026-11-20", "flow": "normal"})
        self.assertEqual(code, 201)
        code, p2 = self._req("POST", "/api/periods", {"start_date": "2026-12-18", "flow": "heavy"})
        self.assertEqual(code, 201)
        self.assertEqual(p2["summary"]["avg_cycle_days"], 28)
        self.assertEqual(p2["summary"]["predicted_next_start"], "2027-01-15")

        payload = {
            "schema_version": "1.0",
            "report_id": "rpt-ext-001",
            "device_id": "iphone-starting",
            "ts": "2026-12-24T14:00:00Z",
            "trigger_reason": "manual",
            "signals": {
                "device.battery": {"status": "ok", "value": {"level": 0.72, "state": "unplugged"}},
                "health.steps": {"status": "ok", "value": {"count": 4321}},
                "health.sleep": {"status": "ok", "value": {"hours": 7.5}},
                "health.cycle": {"status": "ok", "value": {"in_period": True, "last_start": "2026-12-18"}},
                "calendar.today": {"status": "ok", "value": {"events": [{"title": "项目评审", "start": "15:00"}]}},
                "location.place": {
                    "status": "ok",
                    "value": {"city": "杭州市", "district": "西湖区", "poi": "文三路", "place_name": "单位", "lat": 30.2, "lng": 120.1},
                },
            },
        }
        code, res = self._req("POST", "/api/report", payload)
        self.assertEqual(code, 200)
        self.assertTrue(res["ok"])

        code, summary = self._req("GET", "/api/state/summary")
        self.assertEqual(code, 200)
        self.assertEqual(summary["period_summary"]["avg_cycle_days"], 28)
        self.assertEqual(summary["pending_todos_count"], 0)
        self.assertNotIn("lat", summary["signals"]["location.place"]["value"])
        self.assertIn("72%", summary["summary_text"])
        self.assertIn("项目评审", summary["summary_text"])

        code, todo_list = self._req("GET", "/api/todos")
        self.assertEqual(code, 200)
        self.assertEqual(len(todo_list["items"]), 1)
        self.assertIsInstance(todo_list["items"][0]["done"], bool)
        self.assertEqual(todo_list["items"][0]["due_text"], "2026-12-25")
        self.assertEqual(todo_list["items"][0]["prio"], 1)

        code, fence_created = self._req(
            "POST",
            "/api/station_fences",
            {"station_name": "东门菜鸟驿站", "radius_meters": 150, "enabled": True},
        )
        self.assertEqual(code, 201)
        fid = fence_created["item"]["id"]
        code, fences = self._req("GET", "/api/station_fences")
        self.assertEqual(code, 200)
        self.assertEqual(len(fences["items"]), 1)
        code, fence_del = self._req("DELETE", f"/api/station_fences/{fid}")
        self.assertEqual(code, 200)

        code, _ = self._req("DELETE", f"/api/todos/{tid}")
        self.assertEqual(code, 200)
        code, _ = self._req("DELETE", f"/api/periods/{p1['item']['id']}")
        self.assertEqual(code, 200)

    def test_05_sms_ingest_period_sync_and_chatdb_watcher(self) -> None:
        # 1) Courier SMS extraction + deduplication
        sms_text = "【菜鸟驿站】您的极兔快递已到临空花苑南路602菜鸟驿站，请凭取件码8-2-3016及时取件。"
        code, res = self._req("POST", "/api/parcels/ingest_sms", {"text": sms_text, "source": "shortcut"})
        self.assertEqual(code, 200)
        self.assertEqual(res["matched"], 1)
        self.assertEqual(res["created"], 1)
        self.assertEqual(res["items"][0]["pickup_code"], "8-2-3016")

        # Duplicate SMS should not create a second pending row
        code, res_dup = self._req("POST", "/api/parcels/ingest_sms", {"text": sms_text, "source": "shortcut"})
        self.assertEqual(code, 200)
        self.assertEqual(res_dup["created"], 0)

        # OTP verification SMS must be ignored
        otp_sms = "【招商银行】您的登录验证码为 394821，5分钟内有效，请勿泄露。"
        code, res_otp = self._req("POST", "/api/parcels/ingest_sms", {"text": otp_sms})
        self.assertEqual(code, 200)
        self.assertEqual(res_otp["matched"], 0)

        # 2) Idempotent HealthKit period sync
        code, sync1 = self._req(
            "POST",
            "/api/periods/sync",
            {
                "items": [
                    {"start_date": "2026-10-01", "end_date": "2026-10-05", "flow": "normal", "note": "Apple 健康同步"},
                    {"start_date": "2026-10-29", "end_date": "", "flow": "heavy", "note": "Apple 健康同步"},
                ]
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(sync1["inserted"], 2)

        code, sync2 = self._req(
            "POST",
            "/api/periods/sync",
            {
                "items": [
                    {"start_date": "2026-10-29", "end_date": "2026-11-03", "flow": "heavy", "note": "Apple 健康同步"},
                ]
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(sync2["inserted"], 0)
        self.assertEqual(sync2["updated"], 1)

        # 3) Synthetic macOS Messages chat.db watcher (both text & attributedBody)
        import sqlite3
        from chatdb_watcher import ChatDBWatcher
        from storage import DreamStorage

        fake_chat = Path(self.tmpdir.name) / "fake_chat.db"
        conn = sqlite3.connect(str(fake_chat))
        conn.executescript(
            """
            CREATE TABLE handle (ROWID INTEGER PRIMARY KEY, id TEXT);
            CREATE TABLE message (
                ROWID INTEGER PRIMARY KEY,
                text TEXT,
                attributedBody BLOB,
                is_from_me INTEGER DEFAULT 0,
                date INTEGER DEFAULT 0,
                handle_id INTEGER DEFAULT 1
            );
            INSERT INTO handle (ROWID, id) VALUES (1, '10698000');
            """
        )
        # Recent Apple epoch ns (e.g., 2030-01-01 so lookback always catches it)
        recent_ns = 900_000_000 * 1_000_000_000
        attr_blob = (
            b"\x04\x0bstreamtyped\x81\xe8\x03\x84\x01@\x84\x84\x84\x12NSAttributedString\x00"
            b"\x84\x84\x08NSObject\x00\x85\x92\x84\x84\x84\x08NSString\x01\x94\x84\x01+\x45"
            + "【丰巢】您的顺丰包裹已存入丰巢快递柜，取件码 68192045，请及时取件。".encode("utf-8")
            + b"\x86\x84\x02iI\x01\x92\x86"
        )
        conn.execute(
            "INSERT INTO message (ROWID, text, attributedBody, is_from_me, date, handle_id) VALUES (?, ?, ?, 0, ?, 1)",
            (101, None, attr_blob, recent_ns),
        )
        conn.commit()
        conn.close()

        watcher_store = DreamStorage(Path(self.tmpdir.name) / "watcher_store.db")
        watcher = ChatDBWatcher(storage=watcher_store, chat_db_path=fake_chat, enabled=True)
        st = watcher.poll_once()
        self.assertEqual(st["status"], "ok")
        self.assertEqual(st["ingested_total"], 1)
        items = watcher_store.list_parcels(status="pending")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["pickup_code"], "68192045")

    def test_07_shifts_crud_and_classify(self) -> None:
        code, res = self._req(
            "POST",
            "/api/shifts/bulk",
            {
                "source": "test",
                "items": [
                    {"shift_date": "2026-12-21", "raw_label": "主"},
                    {"shift_date": "2026-12-23", "raw_label": "门手术"},
                    {"shift_date": "2026-12-24", "raw_label": "休"},
                    {"shift_date": "2026-12-28", "raw_label": "国庆2"},
                    {"shift_date": "2026-12-29", "raw_label": "门诊早"},
                    {"shift_date": "2026-12-30", "raw_label": "门诊(妇科内分泌门诊)"},
                    {"shift_date": "2027-01-03", "raw_label": "值"},
                ],
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(res["saved_count"], 7)
        by_date = {x["shift_date"]: x for x in res["items"]}
        self.assertEqual(by_date["2026-12-21"]["shift_type"], "main")
        self.assertEqual(by_date["2026-12-23"]["short_label"], "门手")
        self.assertTrue(by_date["2026-12-24"]["is_rest"])
        self.assertTrue(by_date["2026-12-28"]["is_rest"])
        self.assertEqual(by_date["2026-12-29"]["special_tag"], "early_pregnancy")
        self.assertEqual(by_date["2026-12-30"]["special_tag"], "endocrine")
        self.assertEqual(by_date["2027-01-03"]["shift_type"], "night")

        code, lst = self._req("GET", "/api/shifts?start=2026-12-21&end=2026-12-28")
        self.assertEqual(code, 200)
        self.assertEqual(lst["count"], 4)

        code, del_res = self._req("DELETE", "/api/shifts/2026-12-21")
        self.assertEqual(code, 200)
        self.assertTrue(del_res["ok"])

        code, summary = self._req("GET", "/api/state/summary")
        self.assertEqual(code, 200)
        self.assertIn("shift_summary", summary)

    def test_08_sleep_inference_and_priority(self) -> None:
        # Invalid event returns 422
        code, err = self._req("POST", "/api/sleep/signal", {"event": "invalid_evt"})
        self.assertEqual(code, 422)
        self.assertIn("error", err)

        # 1) Silent overnight inference (no explicit sleep_start/screen_lock session)
        code, _ = self._req(
            "POST",
            "/api/sleep/signal",
            {"event": "phone_active", "ts": "2026-12-20T23:20:00+08:00", "source": "ios"},
        )
        self.assertEqual(code, 200)
        code, res = self._req(
            "POST",
            "/api/sleep/signal",
            {"event": "phone_active", "ts": "2026-12-21T07:20:00+08:00", "source": "ios"},
        )
        self.assertEqual(code, 200)
        ln = res["status"]["last_night"]
        self.assertIsNotNone(ln)
        self.assertTrue(ln["is_inferred"])
        self.assertEqual(ln["hours"], 8.0)

        # 2) Screen lock opens session, brief night wake increments wakes_count, morning active closes
        code, _ = self._req(
            "POST",
            "/api/sleep/signal",
            {"event": "screen_lock", "ts": "2026-12-21T23:30:00+08:00", "source": "shortcut"},
        )
        self.assertEqual(code, 200)
        code, st_mid = self._req(
            "POST",
            "/api/sleep/signal",
            {"event": "phone_active", "ts": "2026-12-22T02:15:00+08:00", "source": "ios"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(st_mid["status"]["state"], "probably_asleep")
        self.assertEqual(st_mid["status"]["open_session"]["wakes_count"], 1)

        code, st_wake = self._req(
            "POST",
            "/api/sleep/signal",
            {"event": "phone_active", "ts": "2026-12-22T07:00:00+08:00", "source": "ios"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(st_wake["status"]["state"], "awake")
        self.assertEqual(st_wake["status"]["last_night"]["hours"], 7.5)
        self.assertEqual(st_wake["status"]["last_night"]["wakes_count"], 1)

        # 3) Manual sleep_start / wake_up sets is_inferred=False
        code, st_man_start = self._req(
            "POST",
            "/api/sleep/signal",
            {"event": "sleep_start", "ts": "2026-12-23T00:00:00+08:00", "source": "manual"},
        )
        self.assertEqual(code, 200)
        self.assertEqual(st_man_start["status"]["state"], "asleep")
        self.assertFalse(st_man_start["status"]["is_inferred_state"])
        code, st_man_end = self._req(
            "POST",
            "/api/sleep/signal",
            {"event": "wake_up", "ts": "2026-12-23T06:30:00+08:00", "source": "manual"},
        )
        self.assertEqual(code, 200)
        self.assertFalse(st_man_end["status"]["last_night"]["is_inferred"])
        self.assertEqual(st_man_end["status"]["last_night"]["hours"], 6.5)

        # 4) GET /api/sleep/status and /api/state/summary expose sleep_status
        code, slp_get = self._req("GET", "/api/sleep/status")
        self.assertEqual(code, 200)
        self.assertIn("state", slp_get)
        self.assertIn("last_night", slp_get)

        code, summary = self._req("GET", "/api/state/summary")
        self.assertEqual(code, 200)
        self.assertIn("sleep_status", summary)

        # 5) HealthKit health.sleep always overrides inferred/manual last_night
        code, _ = self._req(
            "POST",
            "/api/report",
            {
                "schema_version": "1.0",
                "report_id": "rpt-sleep-hk-001",
                "device_id": "iphone-starting",
                "ts": "2026-12-23T08:00:00+08:00",
                "trigger_reason": "manual",
                "signals": {
                    "health.sleep": {"status": "ok", "value": {"hours": 7.2}},
                },
            },
        )
        self.assertEqual(code, 200)
        code, slp_hk = self._req("GET", "/api/sleep/status")
        self.assertEqual(code, 200)
        self.assertEqual(slp_hk["last_night"]["source"], "healthkit")
        self.assertEqual(slp_hk["last_night"]["hours"], 7.2)

    def test_location_status_note(self):
        # 1) Initial place with status_note
        code, r1 = self._req(
            "POST",
            "/api/report",
            {
                "schema_version": "1.0",
                "report_id": "rpt-note-001",
                "device_id": "iphone-starting",
                "ts": "2026-12-27T10:00:00+08:00",
                "trigger_reason": "geofence_enter",
                "signals": {
                    "location.place": {
                        "status": "ok",
                        "value": {
                            "place_name": "护理中心",
                            "is_home": False,
                            "status_note": "  美美护理中  ",
                        },
                    }
                },
            },
        )
        self.assertEqual(code, 200)
        code, summary = self._req("GET", "/api/state/summary")
        self.assertEqual(code, 200)
        self.assertEqual(summary["signals"]["location.place"]["value"]["status_note"], "美美护理中")
        self.assertIn("护理中心", summary["summary_text"])
        self.assertIn("状态：美美护理中", summary["summary_text"])

        # 2) Move to another place with a different status_note -> event summary includes note
        code, r2 = self._req(
            "POST",
            "/api/report",
            {
                "schema_version": "1.0",
                "report_id": "rpt-note-002",
                "device_id": "iphone-starting",
                "ts": "2026-12-27T12:00:00+08:00",
                "trigger_reason": "geofence_enter",
                "signals": {
                    "location.place": {
                        "status": "ok",
                        "value": {
                            "place_name": "医院",
                            "is_home": False,
                            "status_note": "搬砖中",
                        },
                    }
                },
            },
        )
        self.assertEqual(code, 200)
        self.assertTrue(any("（搬砖中）" in e.get("summary", "") for e in r2.get("wake_events", [])))

        # 3) Empty/whitespace status_note is stripped and omitted
        code, _ = self._req(
            "POST",
            "/api/report",
            {
                "schema_version": "1.0",
                "report_id": "rpt-note-003",
                "device_id": "iphone-starting",
                "ts": "2026-12-27T14:00:00+08:00",
                "trigger_reason": "manual",
                "signals": {
                    "location.place": {
                        "status": "ok",
                        "value": {
                            "place_name": "家",
                            "is_home": True,
                            "status_note": "   ",
                        },
                    }
                },
            },
        )
        self.assertEqual(code, 200)
        code, summary3 = self._req("GET", "/api/state/summary")
        self.assertEqual(code, 200)
        self.assertNotIn("status_note", summary3["signals"]["location.place"]["value"])
        self.assertNotIn("状态：", summary3["summary_text"])

    def test_petkit_summary_negative_deodorizer_and_no_error(self) -> None:
        from extensions_smarthome import _petkit_summary

        def _pets(n50: str, n60: str, err: str = "No error") -> dict:
            return {
                "sensor.petkit_max2_error": {"state": err},
                "sensor.petkit_max2_odor_eliminator_n50_left_days": {"state": n50},
                "sensor.petkit_max2_odor_eliminator_n60_left_days": {"state": n60},
                "binary_sensor.petkit_max2_wastebin_filled": {"state": "off"},
                "binary_sensor.petkit_max2_sand_lack": {"state": "off"},
                "binary_sensor.petkit_max2_toilet_occupied": {"state": "off"},
            }

        # -1 means uninstalled/not-applicable, and "No error" must not trigger an alert.
        s = _petkit_summary(_pets("15", "-1", "No error"))
        self.assertEqual(s["n50_days"], 15)
        self.assertIsNone(s["n60_days"])
        self.assertIsNone(s["error"])
        self.assertEqual(s["alerts"], [])

        s_both_uninstalled = _petkit_summary(_pets("-1", "-1", "normal"))
        self.assertIsNone(s_both_uninstalled["n50_days"])
        self.assertIsNone(s_both_uninstalled["n60_days"])
        self.assertIsNone(s_both_uninstalled["error"])
        self.assertEqual(s_both_uninstalled["alerts"], [])

        s_soon = _petkit_summary(_pets("2", "-1", "no_error"))
        self.assertEqual(s_soon["alerts"], ["除臭快到期"])

        s_due = _petkit_summary(_pets("0", "-1", "No error"))
        self.assertEqual(s_due["n50_days"], 0)
        self.assertEqual(s_due["alerts"], ["除臭到期"])

        s_real_err = _petkit_summary(_pets("15", "-1", "Motor jammed"))
        self.assertEqual(s_real_err["error"], "Motor jammed")
        self.assertEqual(s_real_err["alerts"], ["异常"])

        s_bin_full = _petkit_summary(_pets("15", "-1", "Bin is full"))
        self.assertEqual(s_bin_full["alerts"], ["集便仓满"])

    def test_09_allowed_client_ips_whitelist(self) -> None:
        cfg_orig = list(self.srv.app_ctx["config"].get("allowed_client_ips", ["127.0.0.1", "::1"]))
        try:
            # 1) Restrict to another IP -> 127.0.0.1 gets 403 on /health and API
            self.srv.app_ctx["config"]["allowed_client_ips"] = ["192.168.31.187"]
            code_h, body_h = self._req("GET", "/health", auth=False)
            self.assertEqual(code_h, 403)
            self.assertEqual(body_h.get("error"), "forbidden")

            code_s, body_s = self._req("GET", "/api/state/summary", auth=True)
            self.assertEqual(code_s, 403)
            self.assertEqual(body_s.get("error"), "forbidden")

            # 2) Wildcard allows all
            self.srv.app_ctx["config"]["allowed_client_ips"] = ["*"]
            code_h2, _ = self._req("GET", "/health", auth=False)
            self.assertEqual(code_h2, 200)
        finally:
            self.srv.app_ctx["config"]["allowed_client_ips"] = cfg_orig

    def test_10_home_wifi_state_machine_and_report_override(self) -> None:
        from datetime import datetime, timedelta, timezone
        from home_wifi import META_KEY, record_home_wifi_event, resolve_home_wifi_state

        storage = self.srv.app_ctx["storage"]
        try:
            # 1) Invalid action -> 422
            code_bad, _ = self._req("POST", "/api/home/wifi", {"action": "maybe"})
            self.assertEqual(code_bad, 422)

            # 2) Joined via HTTP endpoint -> sets connected + location.place=家 + arrived_home
            code, res = self._req(
                "POST",
                "/api/home/wifi",
                {"action": "joined", "ssid": "LMD", "source": "ios_shortcut"},
            )
            self.assertEqual(code, 200)
            self.assertTrue(res["ok"])
            self.assertEqual(res["home_wifi"]["state"], "connected")
            self.assertEqual(res["home_wifi"]["ssid"], "LMD")

            # 3) GET /api/home/wifi & /api/state/summary reflect home_wifi
            code_g, g = self._req("GET", "/api/home/wifi")
            self.assertEqual(code_g, 200)
            self.assertEqual(g["home_wifi"]["state"], "connected")

            # 4) GPS drift report while home Wi-Fi connected is overridden to 家
            code_r, _ = self._req(
                "POST",
                "/api/report",
                {
                    "schema_version": "1.0",
                    "report_id": "rpt-wifi-drift-001",
                    "device_id": "iphone-starting",
                    "ts": "2026-12-28T21:40:00+08:00",
                    "trigger_reason": "location_change",
                    "signals": {
                        "location.place": {
                            "status": "ok",
                            "value": {"place_name": "外出中", "is_home": False},
                        }
                    },
                },
            )
            self.assertEqual(code_r, 200)
            code_sum, summary = self._req("GET", "/api/state/summary")
            self.assertEqual(code_sum, 200)
            self.assertEqual(summary["signals"]["location.place"]["value"]["place_name"], "家")
            self.assertTrue(summary["signals"]["location.place"]["value"]["is_home"])
            self.assertEqual(summary["home_wifi"]["state"], "connected")

            # 5) Grace window: left -> grace_leaving; rejoin within 2 min cancels leave;
            #    left again and > 2 min expires -> away + left_home wake event
            cfg = {"home_wifi_grace_seconds": 120}
            t0 = datetime(2026, 12, 28, 14, 0, 0, tzinfo=timezone.utc)
            r_left = record_home_wifi_event(storage, "left", ssid="LMD", config=cfg, now=t0)
            self.assertEqual(r_left["home_wifi"]["state"], "grace_leaving")
            self.assertEqual(r_left["wake_events"], [])

            # Rejoin after 60s -> back to connected, no arrived_home / left_home spam
            r_rejoin = record_home_wifi_event(storage, "joined", ssid="LMD", config=cfg, now=t0 + timedelta(seconds=60))
            self.assertEqual(r_rejoin["home_wifi"]["state"], "connected")
            self.assertEqual(r_rejoin["wake_events"], [])

            # Leave again and let 125s pass -> resolves to away and writes left_home
            record_home_wifi_event(storage, "left", ssid="LMD", config=cfg, now=t0 + timedelta(seconds=100))
            resolved = resolve_home_wifi_state(storage, config=cfg, now=t0 + timedelta(seconds=225))
            self.assertEqual(resolved["state"], "away")
            loc = storage.get_all_signals()["location.place"]["value"]
            self.assertFalse(loc["is_home"])
            self.assertEqual(loc["place_name"], "外出中")
        finally:
            storage.set_meta(META_KEY, "")

    def test_11_cycle_status_single_source_of_truth(self) -> None:
        from datetime import date
        from adapter import compute_cycle_status

        # 1) Day 1 of period
        s1 = compute_cycle_status(
            {"status": "ok", "value": {"in_period": True, "last_start": "2026-12-29"}},
            {"count": 1, "latest": {"start_date": "2026-12-29", "end_date": ""}},
            today=date(2026, 12, 29),
        )
        self.assertTrue(s1["in_period"])
        self.assertEqual(s1["phase"], "menstrual")
        self.assertEqual(s1["day_num"], 1)
        self.assertEqual(s1["summary_line"], "生理期：月经第1天")

        # 2) Day 3 inferred from persisted record when health.cycle says false
        s3 = compute_cycle_status(
            {"status": "ok", "value": {"in_period": False, "last_start": "2026-12-27"}},
            {"count": 1, "latest": {"start_date": "2026-12-27", "end_date": ""}},
            today=date(2026, 12, 29),
        )
        self.assertTrue(s3["in_period"])
        self.assertEqual(s3["day_num"], 3)
        self.assertEqual(s3["summary_line"], "生理期：月经第3天")

        # 3) Explicit end_date overrides past default 5-day window
        s_after = compute_cycle_status(
            {"status": "ok", "value": {"in_period": False, "last_start": "2026-12-25"}},
            {"count": 1, "latest": {"start_date": "2026-12-25", "end_date": "2026-12-28"}},
            today=date(2026, 12, 29),
        )
        self.assertFalse(s_after["in_period"])
        self.assertEqual(s_after["summary_line"], "最近生理期：2026-12-25")

        # 4) Default 5-day window matches HomeView (day 6 is no longer inferred in_period)
        s6 = compute_cycle_status(
            {"status": "ok", "value": {"in_period": False, "last_start": "2026-12-24"}},
            {"count": 1, "latest": {"start_date": "2026-12-24", "end_date": ""}},
            today=date(2026, 12, 29),
        )
        self.assertFalse(s6["in_period"])
        self.assertIsNone(s6["day_num"])

        # 5) End-to-end /api/state/summary exposes cycle_status and matching summary_text
        today_str = date.today().isoformat()
        code, created = self._req("POST", "/api/periods", {"start_date": today_str, "flow": "normal"})
        self.assertEqual(code, 201)
        pid = created["item"]["id"]
        try:
            self._req(
                "POST",
                "/api/report",
                {
                    "schema_version": "1.0",
                    "report_id": "rpt-cycle-001",
                    "device_id": "iphone-test",
                    "ts": f"{today_str}T10:00:00Z",
                    "trigger_reason": "manual",
                    "signals": {
                        "health.cycle": {"status": "ok", "value": {"in_period": True, "last_start": today_str}},
                    },
                },
            )
            code_s, summary = self._req("GET", "/api/state/summary")
            self.assertEqual(code_s, 200)
            self.assertEqual(summary["cycle_status"]["summary_line"], "生理期：月经第1天")
            self.assertIn("生理期：月经第1天", summary["summary_text"])
            self.assertNotIn("生理期：进行中", summary["summary_text"])
        finally:
            self._req("DELETE", f"/api/periods/{pid}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
