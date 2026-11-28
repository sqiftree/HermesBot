"""Unit tests for Hermes-Tele core modules."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import patch

import httpx
import yaml

from config import load_models_catalog
from formatting import (
    balance_html_tags,
    extract_images_from_text,
    markdown_to_telegram_html,
    split_html_chunks,
)
from hermes_client import parse_sse_delta, stream_hermes_api, sync_hermes_config
from sessions import load_sessions, save_sessions
from wsl_utils import (
    get_wsl_telemetry,
    is_dangerous_command,
    is_sensitive_path,
    is_within_allowed_root,
)


def test_markdown_and_chunking():
    md = "# Judul\nHalo **dunia** dan `kode_satu`!\n```python\nprint('<ok>')\n```"
    converted = markdown_to_telegram_html(md)
    assert "<b>Judul</b>" in converted
    assert "<b>dunia</b>" in converted
    assert "<code>kode_satu</code>" in converted
    assert "&lt;ok&gt;" in converted

    long_text = "<b>" + ("baris panjang\n" * 400) + "</b>"
    chunks = split_html_chunks(long_text, max_chars=500)
    assert len(chunks) > 1
    for c in chunks:
        assert len(c) <= 520
        closed, _ = balance_html_tags(c)
        assert closed == c


def test_extract_images_from_text(tmp_path: Path):
    img = tmp_path / "chart.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\n")

    md_text = f"Hasilnya ![grafik]({img}) dan path /tmp/tidak_ada.png"
    cleaned, images = extract_images_from_text(md_text)
    assert len(images) == 1
    assert images[0][0] == img.resolve()
    assert images[0][1] == "grafik"
    assert "🖼️ <b>[grafik]</b>" in cleaned


def test_security_path_guards(tmp_path: Path):
    home = tmp_path / "home" / "vic"
    ws = home / "hermes-workspace"
    ws.mkdir(parents=True)
    safe_file = ws / "main.py"
    safe_file.write_text("print(1)", encoding="utf-8")

    hermes_env = home / ".hermes" / ".env"
    hermes_env.parent.mkdir(parents=True)
    hermes_env.write_text("API_SERVER_KEY=secret", encoding="utf-8")

    ssh_key = home / ".ssh" / "id_rsa"
    ssh_key.parent.mkdir(parents=True)
    ssh_key.write_text("PRIVATE", encoding="utf-8")

    assert is_sensitive_path(safe_file) is False
    assert is_sensitive_path(hermes_env) is True
    assert is_sensitive_path(ssh_key) is True
    assert is_sensitive_path(ws / ".env.local") is True
    assert is_sensitive_path(ws / "cert.pem") is True

    assert is_within_allowed_root(safe_file, home_dir=home, allow_windows=False) is True
    assert is_within_allowed_root(Path("/etc/passwd"), home_dir=home, allow_windows=False) is False
    assert is_within_allowed_root(Path("/mnt/c/Users/test"), home_dir=home, allow_windows=False) is False

    assert is_dangerous_command("rm -rf /") is True
    assert is_dangerous_command("rm -rf /mnt/c/Users") is True
    assert is_dangerous_command("git status") is False


def test_atomic_sessions_persistence(tmp_path: Path):
    s_file = tmp_path / "sessions.json"
    payload = {
        "12345": {
            "session_id": "abc123",
            "model": "antigravity:gemini-3.8-flash",
            "workspace": "/home/vic/hermes-workspace",
            "favorites": ["/home/vic/hermes-workspace"],
            "initialized": True,
        }
    }
    save_sessions(payload, sessions_file=s_file)
    loaded = load_sessions(sessions_file=s_file)
    assert loaded["12345"]["session_id"] == "abc123"
    assert loaded["12345"]["model"] == "antigravity:gemini-3.8-flash"


def test_models_catalog_contains_requested_models():
    catalog, default_key = load_models_catalog()
    assert default_key == "antigravity:gemini-3.8-flash"
    assert "antigravity:gemini-3.8-flash" in catalog
    assert "antigravity:gemini-4-hydrogen" in catalog
    assert catalog["antigravity:gemini-3.8-flash"].provider == "antigravity-subscription-directsdk"
    assert any("deepseek" in k for k in catalog)
    assert any("kimi" in k for k in catalog)


def test_sync_hermes_config_preserves_existing_keys(tmp_path: Path):
    hermes_home = tmp_path / ".hermes"
    hermes_home.mkdir()
    cfg_file = hermes_home / "config.yaml"
    cfg_file.write_text(
        yaml.safe_dump({
            "custom_flag": True,
            "model": {"provider": "auto", "base_url": "https://openrouter.ai/api/v1"},
            "api_server": {"enabled": True, "port": 8642},
        }),
        encoding="utf-8",
    )

    sync_hermes_config(
        provider="nvidia",
        model_id="deepseek-ai/deepseek-v3.2",
        cwd="/home/vic/hermes-workspace",
        hermes_home=hermes_home,
    )

    updated = yaml.safe_load(cfg_file.read_text(encoding="utf-8"))
    assert updated["custom_flag"] is True
    assert updated["api_server"]["port"] == 8642
    assert updated["model"]["provider"] == "nvidia"
    assert updated["model"]["default"] == "deepseek-ai/deepseek-v3.2"
    assert "base_url" not in updated["model"]
    assert updated["terminal"]["cwd"] == "/home/vic/hermes-workspace"
    assert updated["providers"]["nvidia"]["base_url"] == "https://integrate.api.nvidia.com/v1"


def test_parse_sse_delta_and_stream_hermes_api():
    d1 = parse_sse_delta('data: {"choices":[{"delta":{"content":"Halo "}}]}')
    assert d1 == ("Halo ", None, False)

    d2 = parse_sse_delta('data: {"choices":[{"delta":{"tool_calls":[{"function":{"name":"terminal"}}]}}]}')
    assert d2 == (None, "🛠️ Eksekusi tool terminal...", False)

    d3 = parse_sse_delta("data: [DONE]")
    assert d3 == (None, None, True)

    sse_body = (
        'data: {"choices":[{"delta":{"tool_calls":[{"function":{"name":"read_file"}}]}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"Halo "}}]}\n\n'
        'data: {"choices":[{"delta":{"content":"dunia!"}}]}\n\n'
        "data: [DONE]\n\n"
    ).encode("utf-8")

    class MockSSETransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            assert request.headers.get("X-Hermes-Session-Key") == "telegram:u1:s1"
            assert request.headers.get("Authorization") == "Bearer test-secret"
            return httpx.Response(200, content=sse_body, headers={"content-type": "text/event-stream"})

    catalog, default_key = load_models_catalog()
    spec = catalog[default_key]

    async def run_stream():
        events = []
        async for ev in stream_hermes_api(
            prompt="tes",
            user_id="u1",
            session_id="s1",
            model_spec=spec,
            base_url="http://127.0.0.1:8642/v1",
            api_key="test-secret",
            transport=MockSSETransport(),
        ):
            events.append(ev)
        return events

    events = asyncio.run(run_stream())
    deltas = "".join(payload for kind, payload in events if kind == "delta")
    statuses = [payload for kind, payload in events if kind == "status"]
    assert deltas == "Halo dunia!"
    assert any("read_file" in s for s in statuses)


def test_get_wsl_telemetry_formats_without_crashing():
    with patch("wsl_utils._query_windows_battery", return_value="Desktop / AC Power"):
        out = get_wsl_telemetry("/home/vic/hermes-workspace", gateway_status="Online", awake_active=False)
    assert "WSL2 Telemetry Hub" in out
    assert "Online" in out
    assert "/home/vic/hermes-workspace" in out


def test_stream_hermes_api_multimodal_image_payload(tmp_path: Path):
    img = tmp_path / "sample.png"
    img.write_bytes(b"\x89PNG\r\n\x1a\nfake-png")
    captured_payloads = []

    class MockMultimodalTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            captured_payloads.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                200,
                content=b'data: {"choices":[{"delta":{"content":"Sip"}}]}\n\ndata: [DONE]\n\n',
                headers={"content-type": "text/event-stream"},
            )

    catalog, default_key = load_models_catalog()
    spec = catalog[default_key]

    async def run_mm():
        return [
            ev
            async for ev in stream_hermes_api(
                prompt="crop gambar ini",
                user_id="u1",
                session_id="s1",
                model_spec=spec,
                image_paths=[img],
                base_url="http://127.0.0.1:8642/v1",
                api_key="test-secret",
                transport=MockMultimodalTransport(),
            )
        ]

    events = asyncio.run(run_mm())
    assert any(k == "delta" and v == "Sip" for k, v in events)
    user_msg = captured_payloads[0]["messages"][-1]
    assert isinstance(user_msg["content"], list)
    assert user_msg["content"][0] == {"type": "text", "text": "crop gambar ini"}
    assert user_msg["content"][1]["type"] == "image_url"
    assert user_msg["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
