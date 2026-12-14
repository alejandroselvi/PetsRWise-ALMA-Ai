import http.client
import json
import os
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from unittest.mock import Mock, patch

import server

OFFER = b"v=0\r\ns=local test\r\n"
ANSWER = b"v=0\r\ns=simulated answer\r\n"
ORIGIN = "http://127.0.0.1"


class VoiceServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port_patch = patch.object(server, "PORT", cls.httpd.server_port)
        cls.port_patch.start()
        cls.thread = Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join(timeout=2)
        cls.port_patch.stop()

    def request(self, method, path, data=None, **headers):
        c = http.client.HTTPConnection("127.0.0.1", server.PORT, timeout=3)
        try:
            c.request(method, path, body=data, headers=headers)
            res = c.getresponse()
            return res.status, res.read(), res.headers
        finally:
            c.close()

    def offer(self, data=OFFER, **headers):
        defaults = {"Content-Type": "application/sdp", "Origin": f"http://127.0.0.1:{server.PORT}"}
        return self.request("POST", "/session", data, **(defaults | headers))

    def search(self, data, **headers):
        defaults = {
            "Content-Type": "application/json",
            "Origin": f"{ORIGIN}:{server.PORT}",
        }
        return self.request("POST", "/knowledge-search", data, **(defaults | headers))

    def clinic_search(self, data, **headers):
        defaults = {
            "Content-Type": "application/json",
            "Origin": f"{ORIGIN}:{server.PORT}",
        }
        return self.request("POST", "/clinic-search", data, **(defaults | headers))

    def update_profile(self, data, **headers):
        defaults = {
            "Content-Type": "application/json",
            "Origin": f"{ORIGIN}:{server.PORT}",
        }
        return self.request("POST", "/profile", data, **(defaults | headers))

    def test_page_and_private_files(self):
        code, page, headers = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"ORIENTACI\xc3\x93N VETERINARIA", page)
        self.assertIn("Asistente virtual de orientación veterinaria".encode(), page)
        self.assertNotIn(b"escenarios ficticios", page)
        self.assertIn(b"Llamar a Alma", page)
        avatar_code, avatar, _ = self.request("GET", "/alma-avatar.png")
        self.assertEqual(avatar_code, 200)
        self.assertTrue(avatar.startswith(b"\x89PNG"))
        self.assertIn("microphone=(self)", headers["Permissions-Policy"])
        profile_code, profile_body, _ = self.request("GET", "/profile")
        self.assertEqual(profile_code, 200)
        self.assertIn("pet_name", json.loads(profile_body)["profile"])
        font_code, poppins, _ = self.request("GET", "/fonts/Poppins-Regular.ttf")
        self.assertEqual(font_code, 200)
        self.assertTrue(poppins.startswith(b"\x00\x01\x00\x00") or len(poppins) > 1_000)
        hey_code, hey_comic, _ = self.request("GET", "/fonts/HeyComic.otf")
        self.assertEqual(hey_code, 200)
        self.assertTrue(hey_comic.startswith(b"OTTO") or len(hey_comic) > 1_000)
        self.assertEqual(self.request("GET", "/.env")[0], 404)
        self.assertEqual(self.request("GET", "/", Host="not-local.test")[0], 403)

    def test_profile_update_is_local_and_validates_payload(self):
        updated_profile = {
            "species": "Gato", "pet_name": "Luna", "breed": "Criolla",
            "age": 2.0, "sex": "Hembra",
        }
        with patch.object(server, "save_shared_profile", return_value=(updated_profile, 42)) as save:
            code, body, _ = self.update_profile(b'{"pet_name":"Luna"}')
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"profile": updated_profile, "revision": 42})
        save.assert_called_once_with({"pet_name": "Luna"})
        self.assertEqual(self.update_profile(b'{"unknown":"value"}')[0], 400)
        self.assertEqual(self.update_profile(b'{"pet_name":"Luna"}', Origin="https://other.test")[0], 403)

    def test_errors_do_not_contact_openai(self):
        with patch.object(server, "load_key", return_value=""), patch.object(server, "urlopen") as api:
            self.assertEqual(self.offer()[0], 503)
            self.assertEqual(self.offer(Origin="https://other.test")[0], 403)
            self.assertEqual(self.offer(**{"Content-Type": "text/plain"})[0], 415)
            self.assertEqual(self.offer(data=b"oops")[0], 400)
            self.assertEqual(self.search(b'{"query":"salud"}', Origin="https://other.test")[0], 403)
            api.assert_not_called()

    def test_knowledge_search_uses_configured_vectors_without_web_or_chat_history(self):
        reply = Mock(text="Respuesta breve sustentada.", sources=[{"type": "file", "title": "guia.pdf", "url": ""}])
        request = json.dumps({"query": "¿Qué dice la guía?"}).encode()
        with patch.object(server, "load_key", return_value="fake-key"), \
             patch.object(server, "load_vector_store_ids", return_value=["vs_test"]), \
             patch.object(server, "OpenAI") as client, \
             patch.object(server.alma_backend(), "ask_alma", return_value=reply) as ask:
            code, body, headers = self.search(request)
        self.assertEqual(code, 200)
        self.assertIn("application/json", headers["Content-Type"])
        self.assertEqual(json.loads(body), {"text": "Respuesta breve sustentada.", "sources": reply.sources})
        args, kwargs = ask.call_args
        self.assertEqual(args[1], "¿Qué dice la guía?")
        self.assertEqual(args[3], ["vs_test"])
        self.assertIs(kwargs["use_web_search"], False)
        self.assertNotIn("previous_response_id", kwargs)
        client.assert_called_once_with(api_key="fake-key", timeout=45, max_retries=1)

    def test_knowledge_search_requires_key_and_vector_stores(self):
        request = b'{"query":"pregunta de prueba"}'
        with patch.object(server, "load_key", return_value=""), patch.object(server, "OpenAI") as client:
            self.assertEqual(self.search(request)[0], 503)
            client.assert_not_called()
        with patch.object(server, "load_key", return_value="fake-key"), \
             patch.object(server, "load_vector_store_ids", return_value=[]), \
             patch.object(server, "OpenAI") as client:
            self.assertEqual(self.search(request)[0], 503)
            client.assert_not_called()

    def test_end_to_end_signaling_with_mock_api(self):
        reply = Mock()
        reply.__enter__ = Mock(return_value=reply)
        reply.__exit__ = Mock(return_value=False)
        reply.read.return_value = ANSWER
        with patch.object(server, "load_key", return_value="fake-key"), patch.object(server, "urlopen", return_value=reply) as api:
            code, answer, headers = self.offer()
            self.assertEqual((code, answer, headers["Content-Type"]), (200, ANSWER, "application/sdp"))
            req = api.call_args.args[0]
            self.assertEqual(req.full_url, server.CALL_URL)
            self.assertEqual(req.get_header("Authorization"), "Bearer fake-key")
            self.assertIn(b'"interrupt_response": true', req.data)
            self.assertIn(b'"voice": "marin"', req.data)
            self.assertIn(b'"name": "search_alma_knowledge"', req.data)
            self.assertIn(b'"name": "search_veterinary_clinics"', req.data)
            self.assertIn(b'"name": "save_pet_profile"', req.data)
            self.assertIn(b"PERFIL DE MASCOTA", req.data)
            self.assertIn(
                b"Hola, soy ALMA, la asistente virtual de Pets R Wise para orientaci\\u00f3n veterinaria general. \\u00bfEn qu\\u00e9 puedo ayudarte con tu mascota?",
                req.data,
            )
            self.assertIn(b"No omitas ni cambies", req.data)
            self.assertIn(b"no repitas la presentaci\\u00f3n en respuestas", req.data)
            self.assertIn(b"consulta search_alma_knowledge antes de", req.data)
            self.assertIn(b"precios, disponibilidad", req.data)
            self.assertIn(b"Google Maps", req.data)
            self.assertIn(b"5 millas para ZIP", req.data)
            self.assertIn(b"10 millas", req.data)
            self.assertNotIn(b"escenarios ficticios", req.data)
            self.assertIn(OFFER, req.data)
            self.assertNotIn(b"fake-key", answer)

    def test_public_page_is_origin_limited_and_does_not_expose_shared_profile(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "ALMA_VOICE_PUBLIC": "1",
                "RENDER_EXTERNAL_HOSTNAME": "alma-live-voice.onrender.com",
                "ALMA_STREAMLIT_APP_URL": "https://petsrwise-alma-aigit-gu9crsgerrr6gmfmjzgmsj.streamlit.app",
                "ALMA_RATE_LIMIT_SALT": "s" * 40,
                "ALMA_USAGE_DB": str(Path(directory) / "usage.sqlite3"),
            }
            with patch.dict(os.environ, config):
                host = "alma-live-voice.onrender.com"
                code, page, _ = self.request("GET", "/", Host=host)
                self.assertEqual(code, 200)
                self.assertIn(b'data-profile-mode="browser"', page)
                self.assertIn(b"no se comparte con otros visitantes", page)
                self.assertIn(b"se env\xc3\xada a OpenAI", page)
                self.assertIn(config["ALMA_STREAMLIT_APP_URL"].encode(), page)
                self.assertEqual(self.request("GET", "/profile", Host=host)[0], 404)
                self.assertEqual(
                    self.request(
                        "GET", "/", Host=host, Origin="https://attacker.example"
                    )[0],
                    200,
                )
                self.assertEqual(
                    self.request(
                        "POST", "/knowledge-search", b'{"query":"x"}',
                        Host=host, Origin="https://attacker.example",
                    )[0],
                    403,
                )
                self.assertEqual(
                    self.request(
                        "POST", "/clinic-search", b'{"location_type":"zip","location":"33139"}',
                        Host=host, Origin="https://attacker.example",
                    )[0],
                    403,
                )
                options, _, headers = self.request(
                    "OPTIONS", "/session", Host=host,
                    Origin=f"https://{host}",
                )
                self.assertEqual(options, 204)
                self.assertEqual(headers["Access-Control-Allow-Origin"], f"https://{host}")

    def test_public_session_uses_browser_profile_and_server_enforces_hangup_timer(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "ALMA_VOICE_PUBLIC": "1",
                "RENDER_EXTERNAL_HOSTNAME": "alma-live-voice.onrender.com",
                "ALMA_STREAMLIT_APP_URL": "https://petsrwise-alma-aigit-gu9crsgerrr6gmfmjzgmsj.streamlit.app",
                "ALMA_RATE_LIMIT_SALT": "s" * 40,
                "ALMA_USAGE_DB": str(Path(directory) / "usage.sqlite3"),
            }
            response = Mock()
            response.__enter__ = Mock(return_value=response)
            response.__exit__ = Mock(return_value=False)
            response.headers = {"Location": "/v1/realtime/calls/rtc_test"}
            response.read.return_value = ANSWER
            payload = json.dumps({
                "sdp": OFFER.decode(),
                "profile": {"species": "Gato", "pet_name": "Luna"},
            }).encode()
            with patch.dict(os.environ, config), \
                 patch.object(server, "load_key", return_value="fake-key"), \
                 patch.object(server, "urlopen", return_value=response) as api, \
                 patch.object(server, "Timer") as timer, \
                 patch.object(server, "ACTIVE_CALL_LOCK", server.BoundedSemaphore(1)), \
                 patch.object(server, "ACTIVE_CALLS", {}), \
                 patch.object(server, "ACTIVE_CALLS_LOCK", server.Lock()):
                code, answer, headers = self.request(
                    "POST", "/session", payload,
                    Host="alma-live-voice.onrender.com",
                    Origin="https://alma-live-voice.onrender.com",
                    **{"Content-Type": "application/json"},
                )
            self.assertEqual((code, answer, headers["Content-Type"]), (200, ANSWER, "application/sdp"))
            request = api.call_args.args[0]
            self.assertIn(b"species: Gato", request.data)
            self.assertIn(b"pet_name: Luna", request.data)
            timer_args = timer.call_args.kwargs["args"]
            self.assertEqual(timer.call_args.args, (300, server.expire_realtime_call))
            self.assertEqual(timer_args[:2], ("rtc_test", "fake-key"))
            self.assertRegex(timer_args[2], r"^[a-f0-9]{32}$")
            self.assertEqual(headers["X-ALMA-Session-Token"], timer_args[2])
            timer.return_value.start.assert_called_once()

    def test_public_knowledge_search_uses_browser_profile_without_shared_storage(self):
        with tempfile.TemporaryDirectory() as directory:
            config = {
                "ALMA_VOICE_PUBLIC": "1",
                "RENDER_EXTERNAL_HOSTNAME": "alma-live-voice.onrender.com",
                "ALMA_STREAMLIT_APP_URL": "https://petsrwise-alma-aigit-gu9crsgerrr6gmfmjzgmsj.streamlit.app",
                "ALMA_RATE_LIMIT_SALT": "s" * 40,
                "ALMA_USAGE_DB": str(Path(directory) / "usage.sqlite3"),
            }
            reply = Mock(text="Respuesta breve.", sources=[])
            request = json.dumps({
                "query": "¿Qué dice la guía?",
                "profile": {"species": "Gato", "pet_name": "Luna"},
            }).encode()
            with patch.dict(os.environ, config), \
                 patch.object(server, "load_key", return_value="fake-key"), \
                 patch.object(server, "load_vector_store_ids", return_value=["vs_test"]), \
                 patch.object(server, "OpenAI"), \
                 patch.object(server.alma_backend(), "ask_alma", return_value=reply) as ask:
                code, body, _ = self.request(
                    "POST", "/knowledge-search", request,
                    Host="alma-live-voice.onrender.com",
                    Origin="https://alma-live-voice.onrender.com",
                    **{"Content-Type": "application/json"},
                )
            self.assertEqual(code, 200)
            self.assertEqual(json.loads(body)["text"], "Respuesta breve.")
            profile = ask.call_args.args[2]
            self.assertEqual(profile.species, "gato")
            self.assertEqual(profile.pet_name, "Luna")

    def test_clinic_search_uses_web_search_with_zip_and_city_radii(self):
        reply = Mock(
            text="Google Maps muestra reseñas para la Clínica Norte.",
            sources=[{
                "type": "web",
                "title": "Google Maps",
                "url": "https://www.google.com/maps/place/clinic",
            }],
        )
        with patch.object(server, "load_key", return_value="fake-key"), \
             patch.object(server, "load_shared_profile", return_value=({
                 "species": "Perro", "pet_name": "Max", "breed": "", "age": None, "sex": "",
             }, 1)), \
             patch.object(server, "OpenAI"), \
             patch.object(server.alma_backend(), "ask_alma", side_effect=[reply, reply]) as ask:
            for location_type, location, radius in (
                ("zip", "33139", 5),
                ("city", "Miami, Florida, Estados Unidos", 10),
            ):
                code, body, _ = self.clinic_search(json.dumps({
                    "location_type": location_type,
                    "location": location,
                }).encode())
                self.assertEqual(code, 200)
                result = json.loads(body)
                self.assertTrue(result["google_maps_source_available"])
                self.assertEqual(result["radius_miles"], radius)
                self.assertIn("Google Maps", result["text"])
        self.assertIn("5 millas", ask.call_args_list[0].args[1])
        self.assertIn("10 millas", ask.call_args_list[1].args[1])
        for call in ask.call_args_list:
            self.assertEqual(call.args[3], [])
            self.assertIs(call.kwargs["use_web_search"], True)
            self.assertEqual(call.args[2].species, "perro")

    def test_clinic_search_validates_zip_and_does_not_claim_unverified_google_reviews(self):
        with patch.object(server, "load_key", return_value="fake-key"), \
             patch.object(server, "OpenAI") as client:
            self.assertEqual(
                self.clinic_search(b'{"location_type":"zip","location":"1234"}')[0],
                400,
            )
            client.assert_not_called()
        reply = Mock(
            text="Found a clinic on Yelp.",
            sources=[{"type": "web", "title": "Yelp", "url": "https://www.yelp.com/clinic"}],
        )
        with patch.object(server, "load_key", return_value="fake-key"), \
             patch.object(server, "load_shared_profile", return_value=({
                 "species": "", "pet_name": "", "breed": "", "age": None, "sex": "",
             }, 1)), \
             patch.object(server, "OpenAI"), \
             patch.object(server.alma_backend(), "ask_alma", return_value=reply):
            code, body, _ = self.clinic_search(
                b'{"location_type":"city","location":"Miami, Florida, Estados Unidos"}'
            )
        self.assertEqual(code, 200)
        result = json.loads(body)
        self.assertFalse(result["google_maps_source_available"])
        self.assertNotIn("Yelp", result["text"])
        self.assertIn("No pude verificar reseñas de Google Maps", result["text"])

    def test_public_usage_quota_caps_sessions_and_searches_persistently(self):
        with tempfile.TemporaryDirectory() as directory:
            quota = server.PublicUsageQuota(Path(directory) / "usage.sqlite3", "salt")
            now = 1_800_000_000
            self.assertTrue(quota.consume("192.0.2.1", "session", now))
            self.assertTrue(quota.consume("192.0.2.1", "session", now + 1))
            self.assertTrue(quota.consume("192.0.2.1", "session", now + 2))
            self.assertFalse(quota.consume("192.0.2.1", "session", now + 3))
            for index in range(17):
                self.assertTrue(quota.consume(f"192.0.2.{index + 2}", "session", now + 4 + index))
            self.assertFalse(quota.consume("192.0.2.200", "session", now + 22))
            for index in range(20):
                self.assertTrue(quota.consume("192.0.2.1", "search", now + 30 + index))
            self.assertFalse(quota.consume("192.0.2.1", "search", now + 51))
            self.assertFalse(
                server.PublicUsageQuota(Path(directory) / "usage.sqlite3", "salt")
                .consume("192.0.2.1", "search", now + 52)
            )

    def test_hangup_requests_are_sent_to_the_realtime_call_endpoint(self):
        with patch.object(server, "urlopen") as api:
            api.return_value.__enter__.return_value = Mock()
            server.hangup_realtime_call("rtc_test", "fake-key")
        request = api.call_args.args[0]
        self.assertEqual(request.full_url, f"{server.CALL_URL}/rtc_test/hangup")
        self.assertEqual(request.get_header("Authorization"), "Bearer fake-key")

    def test_public_hangup_cancels_the_server_timer(self):
        token = "a" * 32
        timer = Mock()
        lock = server.BoundedSemaphore(1)
        self.assertTrue(lock.acquire(blocking=False))
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        payload = json.dumps({"session_token": token}).encode()
        config = {
            "ALMA_VOICE_PUBLIC": "1",
            "RENDER_EXTERNAL_HOSTNAME": "alma-live-voice.onrender.com",
            "ALMA_STREAMLIT_APP_URL": "https://petsrwise-alma-aigit-gu9crsgerrr6gmfmjzgmsj.streamlit.app",
            "ALMA_RATE_LIMIT_SALT": "s" * 40,
            "ALMA_USAGE_DB": "/var/data/unused.sqlite3",
        }
        with patch.dict(os.environ, config), \
             patch.object(server, "ACTIVE_CALL_LOCK", lock), \
             patch.object(server, "ACTIVE_CALLS", {token: ("rtc_test", timer)}), \
             patch.object(server, "ACTIVE_CALLS_LOCK", server.Lock()), \
             patch.object(server, "load_key", return_value="fake-key"), \
             patch.object(server, "urlopen", return_value=response) as api:
            code, body, _ = self.request(
                "POST", "/hangup", payload,
                Host="alma-live-voice.onrender.com",
                Origin="https://alma-live-voice.onrender.com",
                **{"Content-Type": "application/json"},
            )
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"status": "closed"})
        timer.cancel.assert_called_once()
        self.assertEqual(
            api.call_args.args[0].full_url,
            f"{server.CALL_URL}/rtc_test/hangup",
        )
        self.assertTrue(lock.acquire(blocking=False))

    def test_call_id_requires_openai_realtime_location(self):
        self.assertEqual(
            server.realtime_call_id("/v1/realtime/calls/rtc_valid-123"),
            "rtc_valid-123",
        )
        self.assertIsNone(
            server.realtime_call_id("https://attacker.example/v1/realtime/calls/id")
        )
        self.assertIsNone(server.realtime_call_id("/v1/realtime/calls/id/hangup"))


if __name__ == "__main__":
    unittest.main()
