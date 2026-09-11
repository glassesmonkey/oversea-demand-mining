#!/usr/bin/env python3

import os
import json
import sys
import unittest
from unittest import mock


HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPTS = os.path.join(os.path.dirname(HERE), "scripts")
sys.path.insert(0, SCRIPTS)

import cdp  # noqa: E402


class FakeSocket:
    def __init__(self, messages=None):
        self.closed = False
        self.messages = list(messages or [])

    def send(self, payload):
        self.sent = json.loads(payload)

    def recv(self):
        return json.dumps(self.messages.pop(0))

    def settimeout(self, timeout):
        self.timeout = timeout

    def close(self):
        self.closed = True


class ExistingTargetTest(unittest.TestCase):
    def test_attach_existing_does_not_create_or_close_the_user_target(self):
        socket = FakeSocket()
        with mock.patch.object(
            cdp.Tab,
            "_targets",
            return_value=[{"id": "authorized", "type": "page"}],
        ), mock.patch.object(cdp.Tab, "_connect_page", return_value=socket), mock.patch.object(
            cdp.Tab,
            "_new_target",
        ) as create_target, mock.patch.object(cdp.Tab, "_browser_ws") as browser_ws:
            tab = cdp.Tab.attach_existing("authorized", port=9222)
            tab.close()

        create_target.assert_not_called()
        browser_ws.assert_not_called()
        self.assertFalse(tab.owns_target)
        self.assertTrue(socket.closed)

    def test_attach_existing_rejects_unknown_or_non_page_target(self):
        with mock.patch.object(
            cdp.Tab,
            "_targets",
            return_value=[{"id": "worker", "type": "service_worker"}],
        ):
            with self.assertRaises(ValueError):
                cdp.Tab.attach_existing("worker", port=9222)

    def test_network_429_is_buffered_without_headers_or_body(self):
        socket = FakeSocket(
            [
                {
                    "method": "Network.responseReceived",
                    "params": {
                        "type": "XHR",
                        "response": {
                            "url": "https://sim.3ue.co/widgetApi/Test?key=example.com",
                            "status": 429,
                            "statusText": "Too Many Requests",
                            "mimeType": "text/plain",
                            "protocol": "h2",
                            "headers": {"authorization": "must-not-be-retained"},
                        },
                    },
                },
                {"id": 1, "result": {}},
            ]
        )
        tab = cdp.Tab.__new__(cdp.Tab)
        tab.ws = socket
        tab.msg_id = 0
        tab._network_response_sequence = 0
        tab._network_responses = []
        cursor = tab.network_response_cursor()

        tab.send("Runtime.evaluate", {"expression": "1"})
        observed = tab.network_responses_since(
            cursor,
            host="sim.3ue.co",
            path_contains="/widgetApi/",
            status=429,
        )

        self.assertEqual(len(observed), 1)
        self.assertEqual(observed[0]["status"], 429)
        self.assertNotIn("headers", observed[0])
        self.assertNotIn("body", observed[0])


if __name__ == "__main__":
    unittest.main()
