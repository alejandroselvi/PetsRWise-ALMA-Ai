import http.client
import json
import unittest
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

    def update_profile(self, data, **headers):
        defaults = {
            "Content-Type": "application/json",
            "Origin": f"{ORIGIN}:{server.PORT}",
        }
        return self.request("POST", "/profile", data, **(defaults | headers))

    def test_page_and_private_files(self):
        code, page, headers = self.request("GET", "/")
        self.assertEqual(code, 200)
        self.assertIn(b"LLAMADA DE PRUEBA", page)
        self.assertIn(b"Llamar a Alma", page)
        avatar_code, avatar, _ = self.request("GET", "/alma-avatar.png")
        self.assertEqual(avatar_code, 200)
        self.assertTrue(avatar.startswith(b"\x89PNG"))
        self.assertIn("microphone=(self)", headers["Permissions-Policy"])
        profile_code, profile_body, _ = self.request("GET", "/profile")
        self.assertEqual(profile_code, 200)
        self.assertIn("pet_name", json.loads(profile_body)["profile"])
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
            self.assertIn(b'"name": "save_pet_profile"', req.data)
            self.assertIn(b"PERFIL DE MASCOTA COMPARTIDO", req.data)
            self.assertIn(OFFER, req.data)
            self.assertNotIn(b"fake-key", answer)


if __name__ == "__main__":
    unittest.main()
