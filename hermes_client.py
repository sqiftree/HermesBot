"""Hermes Agent WSL client: config synchronization, API Server SSE streaming, and CLI fallback."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, AsyncGenerator, Optional

import httpx
import yaml

from config import HERMES_API_BASE_URL, HERMES_API_KEY, HERMES_BIN, HERMES_ENGINE, HERMES_HOME, ModelSpec

logger = logging.getLogger(__name__)

NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


def sync_hermes_config(
    provider: str,
    model_id: str,
    cwd: Optional[str] = None,
    hermes_home: Path = HERMES_HOME,
) -> Path:
    """Safely update model/provider (and optional terminal.cwd) in ~/.hermes/config.yaml."""
    hermes_home.mkdir(parents=True, exist_ok=True)
    config_path = hermes_home / "config.yaml"

    data: dict = {}
    if config_path.is_file():
        try:
            loaded = yaml.safe_load(config_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception as e:
            logger.warning(f"Could not parse existing {config_path}, merging carefully: {e}")

    model_cfg = data.get("model")
    if not isinstance(model_cfg, dict):
        model_cfg = {}
    model_cfg["provider"] = provider
    model_cfg["default"] = model_id
    if provider != "openrouter":
        model_cfg.pop("base_url", None)
    data["model"] = model_cfg

    if cwd:
        term_cfg = data.get("terminal")
        if not isinstance(term_cfg, dict):
            term_cfg = {}
        term_cfg.setdefault("backend", "local")
        term_cfg["cwd"] = cwd
        data["terminal"] = term_cfg

    if provider == "nvidia":
        providers_cfg = data.get("providers")
        if not isinstance(providers_cfg, dict):
            providers_cfg = {}
        nvidia_cfg = providers_cfg.get("nvidia")
        if not isinstance(nvidia_cfg, dict):
            nvidia_cfg = {}
        nvidia_cfg.setdefault("base_url", NVIDIA_BASE_URL)
        nvidia_cfg.setdefault("api_mode", "chat_completions")
        nvidia_cfg.setdefault("api_key_env", "NVIDIA_API_KEY")
        providers_cfg["nvidia"] = nvidia_cfg
        data["providers"] = providers_cfg

    tmp_path = config_path.with_suffix(f".tmp.{os.getpid()}")
    tmp_path.write_text(
        yaml.safe_dump(data, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    os.replace(tmp_path, config_path)
    return config_path


async def check_hermes_gateway_health(
    base_url: str = HERMES_API_BASE_URL,
    api_key: str = HERMES_API_KEY,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> tuple[bool, str]:
    """Probe Hermes Gateway API Server (/health or /v1/models)."""
    root_url = base_url[:-3] if base_url.endswith("/v1") else base_url
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    async with httpx.AsyncClient(timeout=3.0, transport=transport) as client:
        for url in (f"{root_url}/health", f"{base_url}/models"):
            try:
                resp = await client.get(url, headers=headers)
                if resp.status_code < 400:
                    return True, f"Online ({url})"
                if resp.status_code in (401, 403):
                    return True, f"Online (auth required di {url})"
            except httpx.HTTPError:
                continue
    return False, f"Offline ({base_url})"


def parse_sse_delta(line: str) -> tuple[Optional[str], Optional[str], bool]:
    """
    Parse a single OpenAI-compatible SSE line.
    Returns (text_delta, tool_status, is_done).
    """
    stripped = line.strip()
    if not stripped or not stripped.startswith("data:"):
        return None, None, False

    payload_str = stripped[5:].strip()
    if payload_str == "[DONE]":
        return None, None, True

    try:
        data = json.loads(payload_str)
    except json.JSONDecodeError:
        return None, None, False

    choices = data.get("choices") or []
    if not choices:
        return None, None, False

    choice = choices[0]
    delta = choice.get("delta") or {}
    content = delta.get("content")
    tool_calls = delta.get("tool_calls")

    tool_status: Optional[str] = None
    if isinstance(tool_calls, list) and tool_calls:
        fn = (tool_calls[0].get("function") or {}).get("name")
        tool_status = f"🛠️ Eksekusi tool {fn}..." if fn else "🛠️ Menjalankan tool..."

    text_delta: Optional[str] = None
    if isinstance(content, str) and content:
        text_delta = content

    if choice.get("finish_reason") == "stop" and not text_delta and not tool_status:
        return None, None, True

    return text_delta, tool_status, False


def _build_user_content(prompt: str, image_paths: Optional[list[Path]] = None) -> str | list[dict[str, Any]]:
    """Build plain string or OpenAI-compatible multimodal content parts for local images."""
    if not image_paths:
        return prompt

    parts: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
    for img_path in image_paths:
        p = Path(img_path)
        if not p.is_file():
            continue
        mime, _ = mimetypes.guess_type(str(p))
        mime = mime or "image/jpeg"
        b64 = base64.b64encode(p.read_bytes()).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})

    return parts if len(parts) > 1 else prompt


async def stream_hermes_api(
    prompt: str,
    user_id: str,
    session_id: str,
    model_spec: ModelSpec,
    system_prompt: Optional[str] = None,
    image_paths: Optional[list[Path]] = None,
    base_url: str = HERMES_API_BASE_URL,
    api_key: str = HERMES_API_KEY,
    transport: Optional[httpx.AsyncBaseTransport] = None,
) -> AsyncGenerator[tuple[str, str], None]:
    """Stream a turn from Hermes Gateway OpenAI-compatible /v1/chat/completions endpoint."""
    messages: list[dict[str, Any]] = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": _build_user_content(prompt, image_paths)})

    headers = {
        "Content-Type": "application/json",
        "X-Hermes-Session-Key": f"telegram:{user_id}:{session_id}",
        "X-Chat-ID": f"telegram-{user_id}-{session_id}",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    payload = {
        "model": "hermes-agent",
        "messages": messages,
        "stream": True,
    }

    yield ("status", f"⚡ Terhubung ke Hermes Gateway ({model_spec.provider}:{model_spec.model})...")

    timeout = httpx.Timeout(connect=10.0, read=180.0, write=20.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
        async with client.stream(
            "POST",
            f"{base_url}/chat/completions",
            headers=headers,
            json=payload,
        ) as resp:
            if resp.status_code >= 400:
                body = (await resp.aread()).decode("utf-8", errors="replace")
                raise RuntimeError(f"Hermes API error {resp.status_code}: {body[:500]}")

            async for line in resp.aiter_lines():
                text_delta, tool_status, is_done = parse_sse_delta(line)
                if tool_status:
                    yield ("status", tool_status)
                if text_delta:
                    yield ("delta", text_delta)
                if is_done:
                    break

    yield ("done", "")


_ANSI_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")


async def stream_hermes_cli(
    prompt: str,
    workspace: str,
    model_spec: ModelSpec,
    session_id: str,
    auto_approve: bool = False,
    hermes_bin: str = HERMES_BIN,
    proc_registry: Optional[dict[str, asyncio.subprocess.Process]] = None,
    user_id: Optional[str] = None,
) -> AsyncGenerator[tuple[str, str], None]:
    """Run Hermes Agent CLI in headless quiet mode inside the target WSL workspace."""
    if not Path(hermes_bin).exists():
        raise FileNotFoundError(
            f"Binary Hermes CLI tidak ditemukan di {hermes_bin}. Jalankan scripts/setup_wsl_hermes.sh terlebih dahulu."
        )

    cmd = [
        hermes_bin,
        "chat",
        "-q",
        prompt,
        "--model",
        f"{model_spec.provider}/{model_spec.model}",
        "--resume",
        session_id,
    ]
    if auto_approve:
        cmd.append("--yolo")

    env = os.environ.copy()
    env["PATH"] = f"{Path.home()}/.local/bin:{env.get('PATH', '')}"

    yield ("status", f"⚙️ Menjalankan Hermes CLI di {Path(workspace).name}...")

    proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=workspace,
        env=env,
    )
    if proc_registry is not None and user_id is not None:
        proc_registry[user_id] = proc

    try:
        assert proc.stdout is not None
        while True:
            chunk = await proc.stdout.read(256)
            if not chunk:
                break
            clean = _ANSI_RE.sub("", chunk.decode("utf-8", errors="replace"))
            if clean:
                yield ("delta", clean)

        rc = await proc.wait()
        if rc != 0:
            err = ""
            if proc.stderr is not None:
                err = (await proc.stderr.read()).decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"Hermes CLI exit code {rc}: {err[:500]}")
        yield ("done", "")
    except asyncio.CancelledError:
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        raise
    finally:
        if proc_registry is not None and user_id is not None:
            proc_registry.pop(user_id, None)


async def stream_hermes_turn(
    prompt: str,
    user_id: str,
    session_id: str,
    workspace: str,
    model_spec: ModelSpec,
    system_prompt: Optional[str] = None,
    image_paths: Optional[list[Path]] = None,
    sync_config: bool = True,
    auto_approve: bool = False,
    engine: str = HERMES_ENGINE,
    proc_registry: Optional[dict[str, asyncio.subprocess.Process]] = None,
) -> AsyncGenerator[tuple[str, str], None]:
    """Unified streaming turn dispatcher for Hermes Agent (API Gateway or CLI)."""
    if sync_config:
        try:
            sync_hermes_config(
                provider=model_spec.provider,
                model_id=model_spec.model,
                cwd=workspace,
            )
        except Exception as e:
            logger.warning(f"Failed syncing Hermes config: {e}")

    if engine == "cli":
        async for ev in stream_hermes_cli(
            prompt=prompt,
            workspace=workspace,
            model_spec=model_spec,
            session_id=session_id,
            auto_approve=auto_approve,
            proc_registry=proc_registry,
            user_id=user_id,
        ):
            yield ev
        return

    try:
        async for ev in stream_hermes_api(
            prompt=prompt,
            user_id=user_id,
            session_id=session_id,
            model_spec=model_spec,
            system_prompt=system_prompt,
            image_paths=image_paths,
        ):
            yield ev
    except httpx.ConnectError as exc:
        raise ConnectionError(
            "Hermes Gateway di WSL belum aktif (`http://127.0.0.1:8642`). "
            "Jalankan `hermes gateway run` di terminal Ubuntu WSL kamu, atau set `HERMES_ENGINE=cli` di `.env`."
        ) from exc
