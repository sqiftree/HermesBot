"""WSL2 Ubuntu utilities: path guards, telemetry, Windows screenshot/awake, images, and Whisper STT."""

from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from config import (
    ALLOW_WINDOWS_PATHS,
    DANGEROUS_SH_PATTERNS,
    DOWNLOADS_DIR,
    FORBIDDEN_DIR_NAMES,
    FORBIDDEN_EXTENSIONS,
    FORBIDDEN_FILES,
    WHISPER_MODEL_NAME,
)

logger = logging.getLogger(__name__)


def is_sensitive_path(p: Path) -> bool:
    """Check if a path targets sensitive credentials, keys, or private configs."""
    try:
        resolved = p.resolve()
        for part in resolved.parts:
            if part in FORBIDDEN_DIR_NAMES:
                return True
        if resolved.name in FORBIDDEN_FILES:
            return True
        if resolved.suffix.lower() in FORBIDDEN_EXTENSIONS:
            return True
        if resolved.name.startswith(".env"):
            return True
    except Exception:
        return True
    return False


def is_within_allowed_root(
    target: Path,
    home_dir: Optional[Path] = None,
    allow_windows: Optional[bool] = None,
) -> bool:
    """Ensure target path stays inside WSL Linux home unless Windows paths are explicitly allowed."""
    root = (home_dir or Path.home()).resolve()
    allow_win = ALLOW_WINDOWS_PATHS if allow_windows is None else allow_windows
    try:
        resolved = target.resolve()
        resolved.relative_to(root)
        return True
    except ValueError:
        if allow_win:
            try:
                target.resolve().relative_to(Path("/mnt"))
                return True
            except ValueError:
                return False
        return False


def is_dangerous_command(cmd_str: str) -> bool:
    """Detect destructive shell commands before /sh execution."""
    return any(re.search(pat, cmd_str, re.I) for pat in DANGEROUS_SH_PATTERNS)


def cleanup_old_downloads(
    downloads_dir: Path = DOWNLOADS_DIR,
    max_files: int = 30,
    max_age_hours: int = 24,
) -> None:
    """Remove old cached photos/audio from downloads directory."""
    try:
        if not downloads_dir.exists():
            return
        now = time.time()
        files = [p for p in downloads_dir.iterdir() if p.is_file()]
        files.sort(key=lambda p: p.stat().st_mtime)

        remaining = []
        for f in files:
            age_hours = (now - f.stat().st_mtime) / 3600
            if age_hours > max_age_hours:
                try:
                    f.unlink()
                except Exception:
                    pass
            else:
                remaining.append(f)

        if len(remaining) > max_files:
            for f in remaining[: len(remaining) - max_files]:
                try:
                    f.unlink()
                except Exception:
                    pass
    except Exception as e:
        logger.warning(f"Error in cleanup_old_downloads: {e}")


def preprocess_and_resize_image(img_path: Path, max_dim: int = 1024, quality: int = 85) -> Path:
    """Downscale high-resolution images to accelerate vision processing."""
    try:
        from PIL import Image

        with Image.open(img_path) as img:
            if max(img.size) > max_dim:
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
                opt_path = img_path.with_name(f"opt_{img_path.name}")
                img.save(opt_path, "JPEG", optimize=True, quality=quality)
                return opt_path
    except Exception as e:
        logger.warning(f"Could not resize image {img_path}: {e}")
    return img_path


_WHISPER_MODEL = None
_WHISPER_LOCK = threading.Lock()


def get_whisper_model(model_size: Optional[str] = None):
    """Lazy-load and cache the faster-whisper model singleton thread-safely."""
    global _WHISPER_MODEL
    with _WHISPER_LOCK:
        if _WHISPER_MODEL is None:
            size = model_size or WHISPER_MODEL_NAME
            logger.info(f"Loading faster-whisper model '{size}' on CPU/int8...")
            from faster_whisper import WhisperModel

            _WHISPER_MODEL = WhisperModel(size, device="cpu", compute_type="int8")
            logger.info(f"faster-whisper model '{size}' loaded successfully.")
        return _WHISPER_MODEL


def transcribe_audio_file(audio_path: Path | str, model_size: Optional[str] = None) -> str:
    """Transcribe an audio or voice note file to text using faster-whisper."""
    model = get_whisper_model(model_size)
    segments, _ = model.transcribe(
        str(audio_path),
        beam_size=5,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
    )
    texts = [segment.text.strip() for segment in segments if segment.text.strip()]
    return " ".join(texts).strip()


def find_powershell() -> Optional[str]:
    """Locate Windows PowerShell executable from WSL2."""
    ps = shutil.which("powershell.exe")
    if ps:
        return ps
    fallback = Path("/mnt/c/WINDOWS/System32/WindowsPowerShell/v1.0/powershell.exe")
    return str(fallback) if fallback.is_file() else None


def _read_proc_meminfo() -> str:
    """Parse /proc/meminfo into human-readable RAM usage."""
    try:
        mem_text = Path("/proc/meminfo").read_text(encoding="utf-8")
        vals: dict[str, int] = {}
        for line in mem_text.splitlines():
            parts = line.split(":")
            if len(parts) == 2:
                num_match = re.search(r"(\d+)", parts[1])
                if num_match:
                    vals[parts[0].strip()] = int(num_match.group(1))
        total_kb = vals.get("MemTotal", 0)
        avail_kb = vals.get("MemAvailable", vals.get("MemFree", 0))
        if total_kb <= 0:
            return "Unknown"
        used_kb = max(0, total_kb - avail_kb)
        used_gb = used_kb / (1024**2)
        total_gb = total_kb / (1024**2)
        pct = (used_kb / total_kb) * 100
        return f"{used_gb:.1f} GB / {total_gb:.1f} GB ({pct:.0f}%)"
    except Exception as e:
        return f"Error: {e}"


def _read_proc_uptime() -> str:
    """Parse /proc/uptime into readable duration."""
    try:
        raw = Path("/proc/uptime").read_text(encoding="utf-8").split()[0]
        seconds = int(float(raw))
        hours, rem = divmod(seconds, 3600)
        mins, _ = divmod(rem, 60)
        days, hours = divmod(hours, 24)
        if days:
            return f"{days}h {hours}j {mins}m"
        if hours:
            return f"{hours}j {mins}m"
        return f"{mins}m"
    except Exception:
        return "Unknown"


def _query_windows_battery() -> str:
    """Query laptop battery status via Windows PowerShell if available."""
    ps = find_powershell()
    if not ps:
        return "N/A (PowerShell tidak tersedia)"
    script = (
        "$b = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1; "
        "if ($null -eq $b) { 'Desktop / AC Power' } "
        "else { \"$($b.EstimatedChargeRemaining)% (Status: $($b.BatteryStatus))\" }"
    )
    try:
        out = subprocess.check_output(
            [ps, "-NoProfile", "-NonInteractive", "-Command", script],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=3.0,
        ).strip()
        return out or "Desktop / AC Power"
    except Exception:
        return "Tidak terdeteksi"


def get_wsl_telemetry(
    user_workspace: str = "",
    gateway_status: str = "Belum dicek",
    awake_active: bool = False,
) -> str:
    """Collect real-time WSL2 Ubuntu + Windows host telemetry."""
    distro = os.getenv("WSL_DISTRO_NAME", "Ubuntu WSL2")
    ram_str = _read_proc_meminfo()

    try:
        du = shutil.disk_usage(str(Path.home()))
        free_gb = du.free / (1024**3)
        total_gb = du.total / (1024**3)
        used_pct = ((du.total - du.free) / du.total) * 100
        disk_str = f"{free_gb:.1f} GB free / {total_gb:.0f} GB ({used_pct:.0f}% terpakai)"
    except Exception as e:
        disk_str = f"Error: {e}"

    try:
        l1, l5, l15 = os.getloadavg()
        load_str = f"{l1:.2f}, {l5:.2f}, {l15:.2f}"
    except Exception:
        load_str = "Unknown"

    uptime_str = _read_proc_uptime()
    batt_str = _query_windows_battery()
    awake_str = "☕ Aktif (Anti-Sleep ON)" if awake_active else "💤 Normal (Bisa Sleep)"
    ws_display = html.escape(user_workspace) if user_workspace else "Default"

    return (
        f"🐧 <b>WSL2 Telemetry Hub ({html.escape(distro)})</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"🤖 <b>Hermes Gateway:</b> {html.escape(gateway_status)}\n"
        f"🔋 <b>Baterai Host:</b> {html.escape(batt_str)}\n"
        f"☕ <b>Windows Awake:</b> {awake_str}\n"
        f"🧠 <b>RAM WSL:</b> {html.escape(ram_str)}\n"
        f"💾 <b>Disk WSL:</b> {html.escape(disk_str)}\n"
        f"⚡ <b>CPU Load (1/5/15m):</b> <code>{load_str}</code>\n"
        f"⏱️ <b>Uptime WSL:</b> {html.escape(uptime_str)}\n"
        f"📁 <b>Workspace:</b> <code>{ws_display}</code>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        "<i>💡 Ketik <code>/awake on</code> biar laptop Windows nggak sleep pas ditinggal.</i>"
    )


async def capture_windows_screenshot(output_path: Path) -> tuple[bool, str]:
    """Capture primary Windows desktop screen from WSL2 via PowerShell .NET."""
    ps = find_powershell()
    if not ps:
        return False, "powershell.exe tidak ditemukan dari WSL."

    try:
        wslpath_proc = await asyncio.create_subprocess_exec(
            "wslpath",
            "-w",
            str(output_path),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        wp_out, wp_err = await wslpath_proc.communicate()
        if wslpath_proc.returncode != 0:
            return False, wp_err.decode("utf-8", errors="replace").strip() or "Gagal konversi wslpath."
        win_path = wp_out.decode("utf-8", errors="replace").strip().replace("'", "''")

        ps_script = (
            "try { "
            "$dpiSig = '[DllImport(\"user32.dll\")] public static extern bool SetProcessDPIAware();'; "
            "$dpiType = Add-Type -MemberDefinition $dpiSig -Name 'Win32Dpi' -Namespace 'Native' -PassThru; "
            "$null = $dpiType::SetProcessDPIAware() "
            "} catch {}; "
            "Add-Type -AssemblyName System.Windows.Forms; "
            "Add-Type -AssemblyName System.Drawing; "
            "$bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds; "
            "$bmp = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height; "
            "$gfx = [System.Drawing.Graphics]::FromImage($bmp); "
            "$gfx.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size); "
            f"$bmp.Save('{win_path}', [System.Drawing.Imaging.ImageFormat]::Png); "
            "$gfx.Dispose(); $bmp.Dispose()"
        )

        proc = await asyncio.create_subprocess_exec(
            ps,
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            ps_script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await asyncio.wait_for(proc.communicate(), timeout=15.0)
        if proc.returncode != 0 or not output_path.is_file() or output_path.stat().st_size == 0:
            err_msg = stderr.decode("utf-8", errors="replace").strip() or "Screenshot gagal diambil."
            return False, err_msg
        return True, "OK"
    except asyncio.TimeoutError:
        return False, "Timeout mengambil screenshot Windows (>15s)."
    except Exception as e:
        return False, str(e)


class WindowsAwakeManager:
    """Keep Windows host awake from WSL using SetThreadExecutionState in background PowerShell."""

    def __init__(self) -> None:
        self._proc: Optional[asyncio.subprocess.Process] = None

    @property
    def is_active(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    async def start(self) -> tuple[bool, str]:
        if self.is_active:
            return True, "Anti-sleep sudah aktif."
        ps = find_powershell()
        if not ps:
            return False, "powershell.exe tidak ditemukan."

        ps_script = (
            "$sig = '[DllImport(\"kernel32.dll\")] public static extern uint SetThreadExecutionState(uint esFlags);'; "
            "$t = Add-Type -MemberDefinition $sig -Name 'Win32Power' -Namespace 'Native' -PassThru; "
            "while ($true) { $null = $t::SetThreadExecutionState(0x80000003); Start-Sleep -Seconds 30 }"
        )
        try:
            self._proc = await asyncio.create_subprocess_exec(
                ps,
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                ps_script,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.PIPE,
            )
            await asyncio.sleep(0.3)
            if self._proc.returncode is not None:
                err = ""
                if self._proc.stderr:
                    err = (await self._proc.stderr.read()).decode("utf-8", errors="replace").strip()
                self._proc = None
                return False, err or "Proses anti-sleep berhenti mendadak."
            return True, "Anti-sleep Windows aktif."
        except Exception as e:
            self._proc = None
            return False, str(e)

    async def stop(self) -> bool:
        if not self._proc:
            return False
        proc = self._proc
        self._proc = None
        if proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        return True
