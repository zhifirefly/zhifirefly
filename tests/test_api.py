# SPDX-License-Identifier: GPL-3.0-or-later

import importlib.util
import json
import os
import sys
import unittest
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "scene_assistant_api", Path(__file__).resolve().parents[1] / "ai_scene_assistant" / "api.py",
)
api = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = api
spec.loader.exec_module(api)


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.request_data = self.path, self.headers, json.loads(body)
        self.respond()

    def do_GET(self):
        self.server.request_data = self.path, self.headers, None
        self.respond()

    def respond(self):
        status, mime_type, response = self.server.response_data
        self.send_response(status)
        self.send_header("Content-Type", mime_type)
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


class ProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FixtureHandler)
        cls.thread = Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base_url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.thread.join()
        cls.server.server_close()

    def call(self, protocol, response, *, status=200, stream=False, bearer=False):
        content = response.encode() if stream else json.dumps(response).encode()
        self.server.response_data = status, "text/event-stream" if stream else "application/json", content
        call = api.model_test_request(protocol, self.base_url + "/v1", "fixture", bearer=bearer)
        return api.perform_request(asdict(call), "fixture-key")

    def test_model_check_uses_all_five_wire_formats(self):
        cases = [
            ("CHAT", "/v1/chat/completions", "Authorization", "Bearer fixture-key",
             {"choices": [{"message": {"content": "OK"}}]}, "messages"),
            ("RESPONSES", "/v1/responses", "Authorization", "Bearer fixture-key",
             {"output": [{"type": "message", "content": [{"type": "output_text", "text": "OK"}]}]}, "input"),
            ("ANTHROPIC", "/v1/messages", "x-api-key", "fixture-key",
             {"content": [{"type": "thinking", "thinking": "Private"}, {"type": "text", "text": "OK"}]}, "messages"),
            ("GEMINI", "/v1/models/fixture:generateContent", "x-goog-api-key", "fixture-key",
             {"candidates": [{"content": {"parts": [{"text": "Private", "thought": True}, {"text": "OK"}]}}]}, "contents"),
            ("SYSTEM_ONE", "/v1/systemone", "Authorization", "Bearer fixture-key",
             {"answers": {"scene_check": {"choice": "yes", "confidence": 0.9}}}, "questions"),
        ]
        for protocol, path, auth, key, response, field in cases:
            with self.subTest(protocol=protocol):
                result = self.call(protocol, response)
                received_path, headers, body = self.server.request_data
                self.assertEqual(received_path, path)
                self.assertEqual(headers[auth], key)
                self.assertIn(field, body)
                self.assertNotIn("scene_summary", json.dumps(body))
                if protocol == "SYSTEM_ONE":
                    self.assertEqual(body["state"], {"lamp_on": True})
                    self.assertEqual(result, {"choice": "yes", "confidence": 0.9})
                else:
                    self.assertIn("Reply with OK only.", json.dumps(body))
                    self.assertEqual(result, {"text": "OK"})

    def test_responses_stream_and_midstream_disconnect(self):
        deltas = (
            ': keepalive\n\n'
            'event: response.output_text.delta\n'
            'data: {"delta":"O"}\n\n'
            'data: {"type":"response.output_text.delta","delta":"K"}\n\n'
        )
        with self.assertRaisesRegex(api.APIError, "before the model finished"):
            self.call("RESPONSES", deltas, stream=True)
        done = 'data: {"type":"response.completed","response":{"status":"completed"}}\n\n'
        self.assertEqual(self.call("RESPONSES", deltas + done, stream=True), {"text": "OK"})
        self.assertTrue(self.server.request_data[2]["stream"])
        self.assertFalse(self.server.request_data[2]["store"])

    def test_displays_http_error_without_echoing_key(self):
        response = {"error": {"message": "bad key fixture-key\nPlease check your token"}}
        with self.assertRaises(api.APIError) as error:
            self.call("RESPONSES", response, status=401)
        self.assertEqual(error.exception.status, 401)
        self.assertEqual(error.exception.as_payload("fixture-key")["detail"], "bad key [redacted] Please check your token")

    def test_client_authorization_error_has_its_own_message(self):
        response = {"error": {"message": "AgentRouter: unauthorized client detected for sk-fixture12345"}}
        with self.assertRaises(api.APIError) as error:
            self.call("RESPONSES", response, status=401)
        self.assertIn("client's authorization", str(error.exception))
        self.assertEqual(error.exception.as_payload("")["detail"], "AgentRouter: unauthorized client detected for [redacted]")

    def test_declines_an_empty_or_truncated_completion(self):
        with self.assertRaisesRegex(api.APIError, "empty reply"):
            self.call("CHAT", {"choices": [{"message": {"content": ""}}]})
        with self.assertRaisesRegex(api.APIError, "did not finish"):
            self.call("RESPONSES", {"status": "incomplete", "output_text": "Truncated"})

    def test_anthropic_and_gemini_gateways_can_use_bearer(self):
        for protocol, response in [
            ("ANTHROPIC", {"content": [{"type": "text", "text": "OK"}]}),
            ("GEMINI", {"candidates": [{"content": {"parts": [{"text": "OK"}]}}]}),
        ]:
            with self.subTest(protocol=protocol):
                self.call(protocol, response, bearer=True)
                headers = self.server.request_data[1]
                self.assertEqual(headers["Authorization"], "Bearer fixture-key")
                self.assertIsNone(headers["x-api-key"])
                self.assertIsNone(headers["x-goog-api-key"])
                if protocol == "ANTHROPIC":
                    self.assertEqual(headers["anthropic-version"], "2023-06-01")

    def test_base_urls_and_complete_endpoints(self):
        cases = [
            ("https://relay.example", "CHAT", "https://relay.example/chat/completions"),
            ("https://relay.example/v1/chat/completions/", "RESPONSES", "https://relay.example/v1/responses"),
            ("https://relay.example/anthropic", "ANTHROPIC", "https://relay.example/anthropic/v1/messages"),
            ("https://relay.example/v1beta/models/old:streamGenerateContent", "GEMINI",
             "https://relay.example/v1beta/models/fixture:generateContent"),
            ("https://openrouter.ai", "SYSTEM_ONE", "https://openrouter.ai/api/v1/systemone"),
        ]
        for base, protocol, expected in cases:
            with self.subTest(base=base, protocol=protocol):
                self.assertEqual(api.endpoint_url(base, protocol, "fixture"), expected)

    def test_magpie_loads_scene_models_from_local_catalog_without_a_key(self):
        catalog = {"data": [
            {"id": "relay/gpt", "magpie_label": "GPT · Relay", "native_endpoints": ["/v1/responses"]},
            {"id": "vendor/chat"},
            {"id": "vendor/decision", "native_endpoints": ["/v1/systemone"]},
            {"id": "vendor/image", "modalities": {"input": ["text"], "output": ["image"]}},
        ]}
        self.server.response_data = 200, "application/json", json.dumps(catalog).encode()
        with patch.dict(os.environ, {"MAGPIE_ADDR": self.base_url}):
            result = api.perform_request(asdict(api.magpie_catalog_request()), "custom-provider-key")
        path, headers, _ = self.server.request_data
        self.assertEqual(path, "/v1/models")
        self.assertIsNone(headers["Authorization"])
        self.assertEqual(result["url"], self.base_url + "/v1")
        self.assertEqual(result["models"], [
            {"id": "relay/gpt", "label": "GPT · Relay", "protocol": "RESPONSES"},
            {"id": "vendor/chat", "label": "vendor/chat", "protocol": "CHAT"},
            {"id": "vendor/decision", "label": "vendor/decision", "protocol": "SYSTEM_ONE"},
        ])

    def test_magpie_auto_discovery_requires_a_local_address(self):
        self.assertEqual(api._magpie_base("[::1]:443"), "http://[::1]:443/v1")
        self.assertEqual(api._magpie_base("0.0.0.0:3425"), "http://127.0.0.1:3425/v1")
        self.assertIsNone(api._magpie_base("https://api.example.com/v1"))
        self.assertIsNone(api._magpie_base("http://key@127.0.0.1:3425"))
