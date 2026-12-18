"""The pooled httpx client must not cross event loops.

`_http.client()` pools one AsyncClient per base URL for the whole process.
The CLI runs several `asyncio.run()` blocks (doctor --ping, bench --provider),
so a client created in one loop used to be handed to the next loop, where
httpx fails with "Event loop is closed" before sending anything.
"""

import asyncio
import threading
import tomllib
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from skyfall.providers._http import _origin, aclose_all, client, post_json, sse_json


def test_query_is_preserved_when_adding_api_paths_and_streaming_options(monkeypatch):
    from skyfall.audio.stt import loopback_url
    from skyfall.catalog import catalog_url
    from skyfall.config import Config
    from skyfall.providers._http import endpoint

    base = "http://127.0.0.1:8123/team%2Fone/v1/?id=one%2Btwo&id=three/"
    monkeypatch.setenv("SKYFALL_OPENROUTER_BASE_URL", base)
    assert loopback_url(base) == base
    assert catalog_url("openrouter", Config()) == "http://127.0.0.1:8123/team%2Fone/v1/models?id=one%2Btwo&id=three/"
    assert endpoint(base + "#unused", "/models/demo:streamGenerateContent?alt=sse") == (
        "http://127.0.0.1:8123/team%2Fone/v1/models/demo:streamGenerateContent?id=one%2Btwo&id=three/&alt=sse"
    )


def test_realtime_routes_preserve_gateway_queries_and_drop_fragments():
    from skyfall.live.interactions import ws_url
    from skyfall.providers._http import realtime_url
    from skyfall.providers.gemini_live import build_ws_url

    base = "https://gateway.example/v1beta?tenant=a%2Fb/#unused"
    assert ws_url(base) == "wss://gateway.example/v1beta/interactions/live?tenant=a%2Fb/"
    assert build_ws_url(base).endswith("GenerativeService.BidiGenerateContent?tenant=a%2Fb/")
    assert (
        realtime_url(base, "demo & voice") == "wss://gateway.example/v1beta/realtime?tenant=a%2Fb/&model=demo+%26+voice"
    )
    assert realtime_url("http://127.0.0.1:8123/v1/", "demo") == "ws://127.0.0.1:8123/v1/realtime?model=demo"


def test_loopback_voice_handshake_preserves_route_and_model():
    import json

    from websockets.asyncio.server import serve
    from skyfall.live.openai import OpenAIRealtimeBackend

    async def check():
        received = []

        async def accept(socket):
            received.append((socket.request.path, json.loads(await socket.recv())["type"]))

        async with asyncio.timeout(5), serve(accept, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            backend = OpenAIRealtimeBackend(
                "voice demo", api_key="fixture", base_url=f"http://127.0.0.1:{port}/v1?team=a/"
            )
            try:
                await backend.connect("Local test", [])
            finally:
                await backend.close()
        assert received == [("/v1/realtime?team=a/&model=voice+demo", "session.update")]

    asyncio.run(check())


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_POST(self):
        self.rfile.read(int(self.headers.get("content-length", 0)))
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def test_user_agent_matches_the_published_series():
    from skyfall import __version__

    manifest = Path(__file__).resolve().parents[1] / "pyproject.toml"
    version = tomllib.loads(manifest.read_text(encoding="utf-8"))["project"]["version"]
    assert __version__ == version

    async def check():
        try:
            agent = client("http://localhost").headers["user-agent"]
            assert agent == "skyfall/" + ".".join(version.split(".")[:2])
        finally:
            await aclose_all()

    asyncio.run(check())


def test_only_loopback_clients_ignore_environment():
    async def check():
        try:
            for host in ("localhost", "127.0.0.2", "[::1]"):
                origin = _origin(f"http://{host}:8080/v1/chat?model=test")
                assert origin == f"http://{host}:8080"
                assert not client(origin).trust_env
            assert client("https://localhost.example.com/v1").trust_env
        finally:
            await aclose_all()

    asyncio.run(check())


def test_loopback_skips_proxy_but_remote_still_uses_it(monkeypatch):
    class Handler(_Handler):
        def do_POST(self):
            self.rfile.read(int(self.headers.get("content-length", 0)))
            # A proxy sees an absolute URL; the origin sees just the path.
            body = b'{"proxy":true}' if self.path.startswith("http://") else b'{"proxy":false}'
            if self.path.endswith("/stream"):
                body = b"data: " + body + b"\n\n"
            self.send_response(200)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        local = f"http://127.0.0.1:{server.server_port}"
        for key in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(key, raising=False)
        monkeypatch.setenv("http_proxy", local)

        async def check():
            try:
                assert await post_json(local + "/chat", headers={}, payload={}) == {"proxy": False}
                remote = "http://model.invalid/chat"
                assert await post_json(remote, headers={}, payload={}) == {"proxy": True}
                events = sse_json(local + "/stream", headers={}, payload={}, base_url=local)
                assert [event async for event in events] == [{"proxy": False}]
            finally:
                await aclose_all()

        try:
            asyncio.run(check())
        finally:
            server.shutdown()


def test_pooled_client_is_not_reused_across_event_loops():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    server.block_on_close = False  # keep-alive handler threads outlive the test
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}/v1/chat"
    try:

        async def call():
            return await post_json(url, headers={}, payload={"q": 1})

        assert asyncio.run(call()) == {"ok": True}
        # A second asyncio.run() is a new loop: reusing the first client fails.
        assert asyncio.run(call()) == {"ok": True}
    finally:
        server.shutdown()
        server.server_close()


def test_loopback_forms_that_skip_the_proxy():
    from skyfall.config import _is_loopback, ws_proxy

    # IPv4-mapped IPv6 and a fully qualified "localhost." are this Mac too.
    for host in (
        "localhost",
        "LOCALHOST.",
        "localhost.",
        "127.0.0.1",
        "127.9.9.9",
        "::1",
        "[::1]",
        "::ffff:127.0.0.1",
        "[::ffff:127.0.0.1]",
    ):
        assert _is_loopback(host), host
    for host in ("", None, "localhost.example.com", "10.0.0.1", "::ffff:10.0.0.1", "8.8.8.8", "example.com."):
        assert not _is_loopback(host), host
    assert ws_proxy("wss://[::ffff:127.0.0.1]:9/v1") is None
    assert ws_proxy("wss://localhost.:9/v1") is None
    assert ws_proxy("wss://api.example/v1") is True

    # httpx clients follow the same rule: no proxy for these hosts.
    async def check():
        try:
            assert not client("http://[::ffff:127.0.0.1]:8080").trust_env
            assert not client("http://localhost.:8080").trust_env
        finally:
            await aclose_all()

    asyncio.run(check())
