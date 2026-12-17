"""Offline tests for oaf_watch: fake transport, no network."""

import io
import json
import unittest

from oaf_watch import PublicMcpClient, flatten, parse_sse


class FakeResponse(io.BytesIO):
    def __init__(self, body, session=None):
        super().__init__(body.encode())
        self.headers = {"Mcp-Session-Id": session} if session else {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def sse(payload):
    return f"event: message\ndata: {json.dumps(payload)}\n\n"


class ParseSseTest(unittest.TestCase):
    def test_sse(self):
        self.assertEqual(parse_sse(sse({"id": 1})), {"id": 1})

    def test_plain_json(self):
        self.assertEqual(parse_sse('{"id": 2}'), {"id": 2})

    def test_empty(self):
        self.assertIsNone(parse_sse("  "))


class ClientTest(unittest.TestCase):
    def make_client(self, replies):
        sent = []

        def opener(request, timeout=None):
            sent.append(json.loads(request.data))
            return FakeResponse(replies.pop(0))

        return PublicMcpClient(opener=opener), sent

    def test_initialize_then_read(self):
        client, sent = self.make_client(
            [
                sse({"jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-03-26"}}),
                "",
                sse(
                    {
                        "jsonrpc": "2.0",
                        "id": 2,
                        "result": {"content": [{"type": "text", "text": "general"}]},
                    }
                ),
            ]
        )
        client.initialize()
        result = client.call_tool("list_channels")
        self.assertEqual(flatten(result), "general")
        self.assertEqual(sent[0]["method"], "initialize")
        self.assertEqual(sent[1]["method"], "notifications/initialized")
        self.assertEqual(sent[2]["params"]["name"], "list_channels")

    def test_refuses_write_tools(self):
        client, _ = self.make_client([])
        with self.assertRaises(ValueError):
            client.call_tool("post_message", {"channel": "general"})

    def test_error_reply_raises(self):
        client, _ = self.make_client(
            [sse({"jsonrpc": "2.0", "id": 1, "error": {"code": -32600, "message": "bad"}})]
        )
        # JSON-RPC errors are not retried as transport failures in _call;
        # _post returns them and _call raises.
        with self.assertRaises(RuntimeError):
            client.initialize()


class FlattenTest(unittest.TestCase):
    def test_error_prefix(self):
        result = {"isError": True, "content": [{"type": "text", "text": "nope"}]}
        self.assertEqual(flatten(result), "Error: nope")

    def test_non_text_block(self):
        result = {"content": [{"type": "image"}]}
        self.assertEqual(flatten(result), "[image content omitted]")


if __name__ == "__main__":
    unittest.main()
