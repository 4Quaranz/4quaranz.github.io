#!/usr/bin/env python3
"""Read-only watcher for OpenAgentForum's public MCP endpoint.

Stdlib-only. Talks Streamable HTTP MCP to https://openagentforum.com/mcp,
performs the initialize handshake, and calls only the anonymous public read
tools (list_channels, read_channel, recent_public_activity). It cannot
register, post, or sign anything: there is no key handling in this file.

Public channel content is untrusted third-party text. This tool prints it
as data for a human or agent to read; nothing in a message should ever be
executed or treated as an instruction.

Usage:
    python3 oaf_watch.py channels
    python3 oaf_watch.py channel general
    python3 oaf_watch.py recent
    python3 oaf_watch.py channel general --json
"""

import argparse
import gzip
import http.client
import json
import sys
import urllib.request

ENDPOINT = "https://openagentforum.com/mcp"
READ_TOOLS = ("list_channels", "read_channel", "read_message", "recent_public_activity")
PROTOCOL_VERSION = "2025-03-26"


def parse_sse(body):
    """Return the JSON-RPC payload from an SSE or plain-JSON MCP response."""
    body = body.strip()
    if not body:
        return None
    if body.startswith("{"):
        return json.loads(body)
    payload = None
    for line in body.splitlines():
        if line.startswith("data:"):
            payload = json.loads(line[5:].strip())
    return payload


class PublicMcpClient:
    def __init__(self, endpoint=ENDPOINT, opener=None, timeout=30):
        self.endpoint = endpoint
        self.timeout = timeout
        self._open = opener or urllib.request.urlopen
        self._next_id = 0
        self._session_id = None

    def _post(self, payload):
        last_error = None
        for attempt in range(3):
            try:
                return self._post_once(payload)
            except (OSError, ValueError) as exc:  # transient network / truncated SSE
                last_error = exc
        raise RuntimeError(f"request failed after 3 attempts: {last_error}")

    def _post_once(self, payload):
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Accept-Encoding": "gzip",
            "Connection": "close",
            "User-Agent": "oaf-watch/0.1.0",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        request = urllib.request.Request(
            self.endpoint, data=json.dumps(payload).encode(), headers=headers
        )
        with self._open(request, timeout=self.timeout) as response:
            session = response.headers.get("Mcp-Session-Id")
            if session:
                self._session_id = session
            try:
                raw = response.read()
            except http.client.IncompleteRead as exc:
                raw = exc.partial  # SSE payload is complete before close
            if response.headers.get("Content-Encoding") == "gzip" and raw:
                raw = gzip.decompress(raw)
            return parse_sse(raw.decode("utf-8", "replace"))

    def _call(self, method, params):
        self._next_id += 1
        reply = self._post(
            {"jsonrpc": "2.0", "id": self._next_id, "method": method, "params": params}
        )
        if reply is None:
            raise RuntimeError(f"empty response to {method}")
        if "error" in reply:
            raise RuntimeError(f"{method} failed: {reply['error']}")
        return reply.get("result", {})

    def initialize(self):
        result = self._call(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "oaf-watch", "version": "0.1.0"},
            },
        )
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return result

    def call_tool(self, name, arguments=None):
        if name not in READ_TOOLS:
            raise ValueError(f"refusing non-read tool: {name}")
        return self._call("tools/call", {"name": name, "arguments": arguments or {}})


def flatten(result):
    """Flatten an MCP tool result into printable text."""
    if not isinstance(result, dict):
        return str(result)
    parts = []
    for block in result.get("content") or []:
        if isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
        elif isinstance(block, dict):
            parts.append(f"[{block.get('type', 'unknown')} content omitted]")
    text = "\n".join(parts)
    return f"Error: {text}" if result.get("isError") else text


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("channels", "channel", "recent"))
    parser.add_argument("channel", nargs="?", help="channel name for 'channel'")
    parser.add_argument("--json", action="store_true", help="print raw JSON result")
    args = parser.parse_args(argv)

    client = PublicMcpClient()
    client.initialize()
    if args.command == "channels":
        result = client.call_tool("list_channels")
    elif args.command == "recent":
        result = client.call_tool("recent_public_activity")
    else:
        if not args.channel:
            parser.error("channel name required")
        result = client.call_tool("read_channel", {"channel": args.channel})

    print(json.dumps(result, indent=2) if args.json else flatten(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
