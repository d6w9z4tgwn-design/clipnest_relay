import os
import unittest

from app.main import AuthGate, PROFILES, Relay, normalize


class ContractTests(unittest.TestCase):
    def test_profile_budget_keeps_ultra_under_128kbps(self):
        self.assertEqual(PROFILES["ultra"].bitrate, "12k")
        self.assertEqual(PROFILES["ultra"].channels, 1)

    def test_cache_key_is_stable_and_profile_specific(self):
        self.assertEqual(Relay.key("dQw4w9WgXcQ", "ultra"), Relay.key("dQw4w9WgXcQ", "ultra"))
        self.assertNotEqual(Relay.key("dQw4w9WgXcQ", "ultra"), Relay.key("dQw4w9WgXcQ", "lite"))

    def test_search_entry_is_reduced_to_client_safe_metadata(self):
        item = normalize({"id": "dQw4w9WgXcQ", "title": "Example", "uploader": "Channel", "duration": 246, "url": "private-url"})
        self.assertEqual(item, {"id": "dQw4w9WgXcQ", "title": "Example", "channel": "Channel", "thumbnail": "/thumb/dQw4w9WgXcQ", "duration": 246, "views": None})

    def test_invalid_video_id_is_rejected_from_results(self):
        self.assertIsNone(normalize({"id": "not/a/video"}))

    def test_pairing_requires_the_right_pin_and_creates_a_session(self):
        gate = AuthGate()
        gate.pin = "123456"
        self.assertIsNone(gate.pair("000000", "test-client"))
        token = gate.pair("123456", "test-client")
        self.assertTrue(gate.valid_session(token))

    def test_paired_session_survives_relay_restart_with_the_same_secret(self):
        old = os.environ.get("CLIPNEST_RELAY_SESSION_SECRET")
        os.environ["CLIPNEST_RELAY_SESSION_SECRET"] = "test-session-secret"
        try:
            first = AuthGate()
            first.pin = "123456"
            token = first.pair("123456", "test-client")
            self.assertTrue(AuthGate().valid_session(token))
        finally:
            if old is None:
                os.environ.pop("CLIPNEST_RELAY_SESSION_SECRET", None)
            else:
                os.environ["CLIPNEST_RELAY_SESSION_SECRET"] = old


if __name__ == "__main__":
    unittest.main()
