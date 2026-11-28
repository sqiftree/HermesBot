#!/usr/bin/env python3
"""
Hermes Agent Telegram Bot Bridge for WSL2 Ubuntu.
Inspired by fritzuu/agy-telegrambot, adapted to run over Nous Research Hermes Agent
in an isolated WSL2 Ubuntu workspace shared with Hermes Desktop on Windows.
"""

from __future__ import annotations

import asyncio
import functools
import html
import logging
import os
import re
import time
import uuid
from pathlib import Path
from typing import Optional

from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.ext import (
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)
from telegram.request import HTTPXRequest

from config import (
    ALLOWED_USERS,
    AUTO_APPROVE,
    BASE_DIR,
    BOT_PERSONA_ENABLED,
    BOT_TOKEN,
    DEFAULT_WORKSPACE,
    DOWNLOADS_DIR,
    HERMES_API_BASE_URL,
    HERMES_ENGINE,
    SYNC_HERMES_CONFIG,
    TELEGRAM_PERSONA_INSTRUCTION,
    get_configured_provider_keys,
    load_models_catalog,
)
from formatting import extract_images_from_text, markdown_to_telegram_html, split_html_chunks
from hermes_client import check_hermes_gateway_health, stream_hermes_turn, sync_hermes_config
from sessions import (
    SESSION_LOCK,
    get_or_init_user_data,
    load_sessions,
    mark_session_initialized,
    reset_user_session,
    save_sessions,
)
from wsl_utils import (
    WindowsAwakeManager,
    capture_windows_screenshot,
    cleanup_old_downloads,
    get_wsl_telemetry,
    is_dangerous_command,
    is_sensitive_path,
    is_within_allowed_root,
    preprocess_and_resize_image,
    transcribe_audio_file,
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

GLOBAL_SEMAPHORE = asyncio.Semaphore(2)
active_turn_tasks: dict[str, asyncio.Task] = {}
active_cli_procs: dict[str, asyncio.subprocess.Process] = {}
user_queues: dict[str, asyncio.Queue] = {}
awake_manager = WindowsAwakeManager()


def _resolve_model_spec(model_key: str):
    catalog, default_key = load_models_catalog()
    spec = catalog.get(model_key) or catalog[default_key]
    return spec, catalog


def check_auth(func):
    """Decorator to enforce whitelist user authorization with SECURE-BY-DEFAULT policy."""

    @functools.wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user = update.effective_user
        if not user:
            return

        user_id_str = str(user.id)
        if not ALLOWED_USERS:
            logger.error(f"Access BLOCKED: ALLOWED_TELEGRAM_USERS is empty. User ID: {user.id}")
            msg = (
                "🔒 <b>Bot Terkunci (Secure by Default)</b>\n\n"
                "Belum ada Telegram User ID yang didaftarkan di <code>ALLOWED_TELEGRAM_USERS</code> pada file <code>.env</code>.\n\n"
                f"User ID Anda: <code>{user.id}</code>\n"
                "Masukkan ID di atas ke file <code>.env</code> di WSL untuk membuka akses bot."
            )
            if update.message:
                await update.message.reply_text(msg, parse_mode="HTML")
            elif update.callback_query:
                await update.callback_query.answer("🔒 Bot terkunci: daftarkan ID Anda di .env", show_alert=True)
            return

        if user_id_str not in ALLOWED_USERS:
            logger.warning(f"Unauthorized access attempt by user ID {user.id} (@{user.username})")
            denied_msg = (
                f"⛔ <b>Akses Ditolak</b>\n"
                f"Telegram User ID Anda (<code>{user.id}</code>) belum terdaftar di whitelist bot."
            )
            if update.message:
                await update.message.reply_text(denied_msg, parse_mode="HTML")
            elif update.callback_query:
                await update.callback_query.answer("⛔ Akses ditolak: ID Anda belum terdaftar.", show_alert=True)
            return

        return await func(update, context, *args, **kwargs)

    return wrapper


async def monitor_heartbeat(
    update: Update,
    user_id: str,
    done_event: asyncio.Event,
    get_last_activity_time,
):
    """Monitor stream activity and notify user if inactive for >120s."""
    notified = False
    while not done_event.is_set():
        try:
            await asyncio.wait_for(done_event.wait(), timeout=10.0)
            break
        except asyncio.TimeoutError:
            pass

        if time.time() - get_last_activity_time() > 120 and not notified:
            notified = True
            try:
                cancel_kb = InlineKeyboardMarkup([
                    [InlineKeyboardButton("🛑 Hentikan Sekarang", callback_data=f"cancel_task:{user_id}")]
                ])
                await update.message.reply_text(
                    "⚠️ <b>Pemberitahuan Aktivitas:</b>\n"
                    "Tidak ada respons dari Hermes Agent selama 2 menit. "
                    "Agent mungkin sedang menjalankan tool berat atau menunggu API provider.",
                    parse_mode="HTML",
                    reply_markup=cancel_kb,
                )
            except Exception:
                pass


async def _cancel_active_user_work(user_id: str) -> bool:
    """Cancel active asyncio turn task, CLI subprocess, and drain pending queue."""
    cancelled = False

    task = active_turn_tasks.pop(user_id, None)
    if task and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        except Exception:
            pass
        cancelled = True

    proc = active_cli_procs.pop(user_id, None)
    if proc and proc.returncode is None:
        try:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
            cancelled = True
        except Exception as e:
            logger.warning(f"Error terminating CLI process for {user_id}: {e}")

    if user_id in user_queues:
        while not user_queues[user_id].empty():
            try:
                user_queues[user_id].get_nowait()
                cancelled = True
            except asyncio.QueueEmpty:
                break

    return cancelled


async def execute_hermes_turn(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    user_prompt: str,
    image_paths: Optional[list[Path]] = None,
):
    """Execute one prompt turn against Hermes Agent with live 1-bubble streaming."""
    user_id = str(update.effective_user.id)

    async with SESSION_LOCK:
        sessions = load_sessions()
        user_data = get_or_init_user_data(sessions, user_id)
        save_sessions(sessions)

    session_id = user_data["session_id"]
    model_spec, _ = _resolve_model_spec(user_data.get("model", ""))
    user_workspace = user_data.get("workspace") or str(DEFAULT_WORKSPACE)
    if not Path(user_workspace).is_dir():
        user_workspace = str(DEFAULT_WORKSPACE)
        Path(user_workspace).mkdir(parents=True, exist_ok=True)

    system_prompt: Optional[str] = None
    effective_prompt = user_prompt
    if BOT_PERSONA_ENABLED and not user_data.get("initialized", False):
        if HERMES_ENGINE == "api":
            system_prompt = TELEGRAM_PERSONA_INSTRUCTION
        else:
            effective_prompt = f"{TELEGRAM_PERSONA_INSTRUCTION}\n\n[Pesan Pengguna]:\n{user_prompt}"

    cancel_keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton("🛑 Batalkan Proses", callback_data=f"cancel_task:{user_id}")]
    ])

    status_msg = await update.message.reply_text(
        f"⚡ <b>Hermes Agent</b> (<i>{html.escape(model_spec.label)}</i>) siap...",
        parse_mode="HTML",
        reply_markup=cancel_keyboard,
    )

    accumulated_text = ""
    current_status = "Sedang berpikir..."
    last_edit_time = time.time()
    last_stream_activity = time.time()
    first_edit_done = False
    was_cancelled = False
    had_error = False
    done_event = asyncio.Event()

    heartbeat_task = asyncio.create_task(
        monitor_heartbeat(update, user_id, done_event, lambda: last_stream_activity)
    )

    try:
        async with GLOBAL_SEMAPHORE:
            async for event_type, payload in stream_hermes_turn(
                prompt=effective_prompt,
                user_id=user_id,
                session_id=session_id,
                workspace=user_workspace,
                model_spec=model_spec,
                system_prompt=system_prompt,
                image_paths=image_paths,
                sync_config=SYNC_HERMES_CONFIG,
                auto_approve=AUTO_APPROVE,
                engine=HERMES_ENGINE,
                proc_registry=active_cli_procs,
            ):
                last_stream_activity = time.time()
                if event_type == "status":
                    current_status = payload
                elif event_type == "delta":
                    accumulated_text += payload
                    current_status = "✍️ Ngetik jawaban..."

                now = time.time()
                should_edit = False
                if not first_edit_done and accumulated_text.strip():
                    should_edit = True
                    first_edit_done = True
                elif now - last_edit_time >= 0.8 and (accumulated_text.strip() or event_type == "status"):
                    should_edit = True

                if should_edit:
                    last_edit_time = now
                    preview = accumulated_text[-350:] if len(accumulated_text) > 350 else accumulated_text
                    bubble_text = (
                        f"⚙️ <b>Hermes Agent</b> (<i>{html.escape(model_spec.label)}</i>)\n"
                        f"<b>Status:</b> {html.escape(current_status)}\n\n"
                        f"<code>{html.escape(preview.strip() or '...')}</code>"
                    )
                    try:
                        await status_msg.edit_text(
                            bubble_text,
                            parse_mode="HTML",
                            reply_markup=cancel_keyboard,
                        )
                    except Exception:
                        pass

        if not user_data.get("initialized", False):
            await mark_session_initialized(user_id, session_id=session_id)

    except asyncio.CancelledError:
        was_cancelled = True
        logger.info(f"Turn cancelled for user {user_id}.")
        try:
            await status_msg.edit_text("🛑 <b>Tugas telah dibatalkan.</b>", parse_mode="HTML")
        except Exception:
            pass
        raise
    except Exception as e:
        had_error = True
        logger.error(f"Hermes execution error: {e}", exc_info=True)
        err_html = (
            f"⚠️ <b>Gagal menjalankan Hermes Agent:</b>\n"
            f"<code>{html.escape(str(e))}</code>"
        )
        try:
            await status_msg.edit_text(err_html, parse_mode="HTML")
        except Exception:
            await update.message.reply_text(err_html, parse_mode="HTML")
    finally:
        done_event.set()
        await heartbeat_task
        current_task = asyncio.current_task()
        if active_turn_tasks.get(user_id) is current_task:
            active_turn_tasks.pop(user_id, None)

        if not was_cancelled and not had_error:
            raw_final = accumulated_text.strip() or "(Tidak ada respon dari Hermes Agent)"
            cleaned_text, images = extract_images_from_text(raw_final)
            html_formatted = markdown_to_telegram_html(cleaned_text)
            chunks = split_html_chunks(html_formatted, max_chars=4000)

            first_chunk = chunks[0] if chunks else "✅ <i>Beres!</i>"
            try:
                await status_msg.edit_text(first_chunk, parse_mode="HTML")
            except Exception as e:
                logger.warning(f"Error updating final bubble: {e}. Falling back to plain text.")
                clean_plain = html.unescape(re.sub(r"<[^>]+>", "", first_chunk))
                try:
                    await status_msg.edit_text(clean_plain)
                except Exception:
                    await update.message.reply_text(clean_plain)

            for chunk in chunks[1:]:
                try:
                    await update.message.reply_text(chunk, parse_mode="HTML")
                except Exception:
                    clean_plain = html.unescape(re.sub(r"<[^>]+>", "", chunk))
                    await update.message.reply_text(clean_plain)

            for img_path, caption in images:
                cap = f"🖼️ {caption}" if caption else None
                try:
                    with open(img_path, "rb") as f:
                        await update.message.reply_photo(photo=f, caption=cap)
                except Exception:
                    try:
                        with open(img_path, "rb") as f:
                            await update.message.reply_document(document=f, caption=cap)
                    except Exception:
                        await update.message.reply_text(f"⚠️ Gagal mengirim file gambar: {img_path.name}")

        if not was_cancelled and user_id in user_queues and not user_queues[user_id].empty():
            try:
                next_update, next_context, next_prompt, next_images = user_queues[user_id].get_nowait()
                _launch_turn_task(next_update, next_context, next_prompt, next_images)
            except asyncio.QueueEmpty:
                pass


def _launch_turn_task(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    user_prompt: str,
    image_paths: Optional[list[Path]] = None,
) -> asyncio.Task:
    user_id = str(update.effective_user.id)
    task = asyncio.create_task(execute_hermes_turn(update, context, user_prompt, image_paths=image_paths))
    active_turn_tasks[user_id] = task
    return task


async def enqueue_or_run_task(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    user_prompt: str,
    image_paths: Optional[list[Path]] = None,
):
    """Enqueue prompt if user already has a running turn, or start immediately."""
    user_id = str(update.effective_user.id)
    if user_id not in user_queues:
        user_queues[user_id] = asyncio.Queue()

    existing = active_turn_tasks.get(user_id)
    if existing and not existing.done():
        await user_queues[user_id].put((update, context, user_prompt, image_paths))
        qsize = user_queues[user_id].qsize()
        cancel_q_btn = InlineKeyboardMarkup([
            [InlineKeyboardButton("❌ Batalkan Semua Antrean", callback_data=f"cancel_queue:{user_id}")]
        ])
        await update.message.reply_text(
            f"📥 <b>Pesan masuk antrean (#{qsize})</b>\n"
            f"Tugas yang lagi jalan bakal diselesaikan dulu ya.",
            parse_mode="HTML",
            reply_markup=cancel_q_btn,
        )
        return

    task = _launch_turn_task(update, context, user_prompt, image_paths=image_paths)
    try:
        await task
    except asyncio.CancelledError:
        pass


@check_auth
async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    async with SESSION_LOCK:
        sessions = load_sessions()
        u_data = get_or_init_user_data(sessions, user_id)
        save_sessions(sessions)

    current_ws = u_data["workspace"]
    model_spec, _ = _resolve_model_spec(u_data["model"])

    welcome = (
        "Yo! 🤖 <b>Hermes Agent WSL2 siap nemenin lu ngoding!</b>\n\n"
        "Bot ini terhubung langsung ke <b>Hermes Agent</b> di ruang isolasi <b>Ubuntu WSL2</b> "
        "(sinkron dengan Hermes Desktop Windows).\n\n"
        "<b>Status Saat Ini:</b>\n"
        f"• Model aktif: <code>{html.escape(model_spec.label)}</code>\n"
        f"• Workspace WSL: <code>{html.escape(current_ws)}</code>\n\n"
        "<b>Perintah Cepat:</b>\n"
        "• <code>/model</code> — Ganti model (Gemini 3.8 Flash, Hydrogen 4, DeepSeek, Kimi)\n"
        "• <code>/gateway</code> — Cek status Hermes Gateway & API keys provider\n"
        "• <code>/projects</code> — Switcher folder proyek via tombol tap\n"
        "• <code>/pwd</code> &amp; <code>/cd &lt;path&gt;</code> — Cek / pindah folder workspace WSL\n"
        "• <code>/sys</code> — Telemetry Ubuntu WSL2 (RAM, disk, CPU load, baterai)\n"
        "• <code>/awake [on/off]</code> — Anti-sleep laptop Windows dari WSL\n"
        "• <code>/screen</code> — Screenshot layar Windows &amp; kirim ke Telegram\n"
        "• <code>/get &lt;file&gt;</code> — Download file dari WSL ke Telegram\n"
        "• <code>/sh &lt;cmd&gt;</code> atau <code>$ &lt;cmd&gt;</code> — Terminal bash instan di WSL\n"
        "• <code>/new</code>, <code>/stop</code>, <code>/menu</code>, <code>/help</code>\n"
    )
    await update.message.reply_text(welcome, parse_mode="HTML", reply_markup=ReplyKeyboardRemove())


@check_auth
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    help_text = (
        "<b>📖 Panduan Hermes Agent Telegram Bridge (WSL2 Ubuntu)</b>\n\n"
        "Kirim teks, Voice Note (VN), atau foto/screenshot error untuk langsung dieksekusi oleh Hermes Agent di ruang WSL.\n\n"
        "<b>🤖 Model &amp; Gateway:</b>\n"
        "• <code>/model</code> — Ganti model AI (Gemini Pro Jio / Antigravity, DeepSeek &amp; Kimi gratis)\n"
        "• <code>/gateway</code> — Cek status koneksi Hermes Gateway (<code>127.0.0.1:8642</code>) &amp; API key\n"
        "• <code>/session</code> — Cek ID sesi aktif\n"
        "• <code>/new</code> atau <code>/reset</code> — Reset sesi percakapan bersih total\n"
        "• <code>/stop</code> atau <code>/cancel</code> — Hentikan proses yang sedang berjalan\n\n"
        "<b>🛠️ Workspace WSL2:</b>\n"
        "• <code>/projects</code> atau <code>/fav</code> — Switch proyek via tombol tap\n"
        "• <code>/pwd</code> — Lihat folder aktif saat ini\n"
        "• <code>/cd &lt;path&gt;</code> — Pindah folder proyek di Linux home\n"
        "• <code>/get &lt;path&gt;</code> — Unduh file dari WSL (kredensial &amp; folder rahasia diblokir)\n"
        "• <code>/sh &lt;cmd&gt;</code> atau <code>$ &lt;cmd&gt;</code> — Eksekusi bash WSL langsung tanpa LLM\n\n"
        "<b>🐧 Host Monitoring &amp; Windows Companion:</b>\n"
        "• <code>/sys</code> atau <code>/status</code> — RAM, disk, load CPU WSL &amp; baterai\n"
        "• <code>/awake [on/off]</code> (alias <code>/caffeinate</code>) — Cegah Windows sleep\n"
        "• <code>/screen</code> — Screenshot desktop Windows\n"
        "• <code>/menu</code> — Dashboard tombol cepat\n"
    )
    await update.message.reply_text(help_text, parse_mode="HTML", reply_markup=ReplyKeyboardRemove())


@check_auth
async def gateway_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Check Hermes WSL Gateway health, active model, and configured provider keys."""
    user_id = str(update.effective_user.id)
    sessions = load_sessions()
    u_data = sessions.get(user_id, {})
    model_spec, _ = _resolve_model_spec(u_data.get("model", ""))
    is_up, detail = await check_hermes_gateway_health()
    keys_map = get_configured_provider_keys()

    status_badge = "🟢 Online" if is_up else "🔴 Offline"
    key_lines = "\n".join(
        f"• <code>{k}</code>: {'✅ Terpasang' if present else '⚪ Belum diset'}"
        for k, present in keys_map.items()
    )
    text = (
        "🔌 <b>Status Hermes WSL Gateway</b>\n"
        "━━━━━━━━━━━━━━━━━━━━\n"
        f"• <b>Engine:</b> <code>{HERMES_ENGINE}</code>\n"
        f"• <b>Gateway API:</b> {status_badge} (<code>{html.escape(detail)}</code>)\n"
        f"• <b>Model Aktif:</b> <code>{html.escape(model_spec.provider)}:{html.escape(model_spec.model)}</code>\n\n"
        "<b>Provider Keys (~/.hermes/.env):</b>\n"
        f"{key_lines}\n"
        "• <code>Antigravity OAuth</code>: Cek di WSL via <code>hermes auth status</code> / <code>agy --version</code>\n"
    )
    if not is_up and HERMES_ENGINE == "api":
        text += "\n<i>💡 Jalankan <code>hermes gateway run</code> di terminal Ubuntu WSL agar API &amp; Hermes Desktop terhubung.</i>"
    await update.message.reply_text(text, parse_mode="HTML")


@check_auth
async def pwd_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    sessions = load_sessions()
    current_ws = sessions.get(user_id, {}).get("workspace", str(DEFAULT_WORKSPACE))
    await update.message.reply_text(
        f"📍 <b>Workspace WSL Aktif:</b>\n<code>{html.escape(str(current_ws))}</code>",
        parse_mode="HTML",
    )


@check_auth
async def cd_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if not context.args:
        await update.message.reply_text(
            "ℹ️ <b>Format Perintah:</b>\n<code>/cd &lt;path&gt;</code>\n\n"
            "Contoh:\n"
            "• <code>/cd ~/hermes-workspace</code>\n"
            "• <code>/cd ~/Hermes-Tele</code>",
            parse_mode="HTML",
        )
        return

    raw_path = " ".join(context.args).strip()
    target_path = Path(raw_path).expanduser().resolve()

    if not is_within_allowed_root(target_path):
        await update.message.reply_text(
            "⛔ <b>Akses Dibatasi:</b> Workspace harus berada di dalam direktori home Ubuntu WSL (<code>~</code>).",
            parse_mode="HTML",
        )
        return

    if not target_path.exists() or not target_path.is_dir():
        await update.message.reply_text(
            f"❌ <b>Folder nggak ketemu bro!</b>\nPath <code>{html.escape(str(target_path))}</code> nggak ada atau bukan direktori.",
            parse_mode="HTML",
        )
        return

    async with SESSION_LOCK:
        sessions = load_sessions()
        u_data = get_or_init_user_data(sessions, user_id)
        u_data["workspace"] = str(target_path)
        save_sessions(sessions)
        model_spec, _ = _resolve_model_spec(u_data["model"])

    if SYNC_HERMES_CONFIG:
        try:
            sync_hermes_config(model_spec.provider, model_spec.model, cwd=str(target_path))
        except Exception as e:
            logger.warning(f"Failed syncing cwd to Hermes config: {e}")

    await update.message.reply_text(
        f"📂 <b>Workspace WSL Dipindahkan!</b>\n"
        f"Lokasi: <code>{html.escape(str(target_path))}</code>",
        parse_mode="HTML",
    )


@check_auth
async def stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    cancelled = await _cancel_active_user_work(user_id)
    if cancelled:
        await update.message.reply_text("🛑 <b>Tugas dan antrean aktif berhasil disetop!</b>", parse_mode="HTML")
    else:
        await update.message.reply_text("ℹ️ Lagi santai, nggak ada tugas atau antrean yang jalan kok.")


@check_auth
async def model_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    async with SESSION_LOCK:
        sessions = load_sessions()
        u_data = get_or_init_user_data(sessions, user_id)
        save_sessions(sessions)

    current_spec, catalog = _resolve_model_spec(u_data["model"])
    keys_map = get_configured_provider_keys()

    keyboard = []
    for key, spec in catalog.items():
        is_selected = " ✅" if key == current_spec.key else ""
        key_warn = " (perlu key)" if spec.env_key and not keys_map.get(spec.env_key, False) else ""
        keyboard.append([
            InlineKeyboardButton(
                f"{spec.label}{key_warn}{is_selected}",
                callback_data=f"select_model:{key}",
            )
        ])

    await update.message.reply_text(
        f"🤖 <b>Pilih Model Hermes Agent</b>\n\n"
        f"Model aktif: <code>{html.escape(current_spec.label)}</code>\n"
        f"Provider: <code>{html.escape(current_spec.provider)}/{html.escape(current_spec.model)}</code>",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="HTML",
    )


async def select_model_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    if not user or str(user.id) not in ALLOWED_USERS:
        await query.answer("⛔ Akses ditolak.", show_alert=True)
        return

    data = query.data or ""
    if not data.startswith("select_model:"):
        return

    model_key = data.split(":", 1)[1]
    _, catalog = _resolve_model_spec("")
    if model_key not in catalog:
        await query.edit_message_text("❌ Model tidak ditemukan di models.json.")
        return

    spec = catalog[model_key]
    user_id = str(user.id)
    async with SESSION_LOCK:
        sessions = load_sessions()
        u_data = get_or_init_user_data(sessions, user_id)
        u_data["model"] = model_key
        workspace = u_data["workspace"]
        save_sessions(sessions)

    if SYNC_HERMES_CONFIG:
        try:
            sync_hermes_config(spec.provider, spec.model, cwd=workspace)
        except Exception as e:
            logger.warning(f"Failed syncing model to Hermes config: {e}")

    keys_map = get_configured_provider_keys()
    warning = ""
    if spec.env_key and not keys_map.get(spec.env_key, False):
        warning = (
            f"\n\n⚠️ <i>Catatan: <code>{spec.env_key}</code> belum terdeteksi di <code>~/.hermes/.env</code>. "
            f"Tambahkan API key gratisnya agar provider <b>{html.escape(spec.provider)}</b> bisa merespons.</i>"
        )

    await query.edit_message_text(
        f"✅ <b>Model berhasil diubah!</b>\n\n"
        f"• Label: <b>{html.escape(spec.label)}</b>\n"
        f"• Provider/Model: <code>{html.escape(spec.provider)}/{html.escape(spec.model)}</code>"
        f"{warning}",
        parse_mode="HTML",
    )


@check_auth
async def menu_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    sessions = load_sessions()
    current_ws = sessions.get(user_id, {}).get("workspace", str(DEFAULT_WORKSPACE))

    keyboard = [
        [
            InlineKeyboardButton("📊 Git Status", callback_data="menu:git_status"),
            InlineKeyboardButton("🐧 WSL Telemetry", callback_data="menu:telemetry"),
        ],
        [
            InlineKeyboardButton("📸 Screenshot Layar", callback_data="menu:screen"),
            InlineKeyboardButton("📂 Projects Switcher", callback_data="menu:projects"),
        ],
        [
            InlineKeyboardButton("🔌 Cek Gateway", callback_data="menu:gateway"),
            InlineKeyboardButton("☕ Toggle Awake", callback_data="menu:awake_toggle"),
        ],
        [
            InlineKeyboardButton("📍 Cek PWD", callback_data="menu:pwd"),
            InlineKeyboardButton("🔄 Reset Sesi (/new)", callback_data="menu:reset_session"),
        ],
        [
            InlineKeyboardButton("ℹ️ Info Sesi", callback_data="menu:info"),
            InlineKeyboardButton("❌ Tutup Menu", callback_data="menu:close"),
        ],
    ]
    await update.message.reply_text(
        f"🎛️ <b>Quick Actions Hub (WSL2)</b>\n"
        f"📁 Workspace: <code>{html.escape(current_ws)}</code>\n\n"
        "Pilih tindakan cepat:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="HTML",
    )


async def menu_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    if not user or str(user.id) not in ALLOWED_USERS:
        await query.answer("⛔ Akses ditolak.", show_alert=True)
        return

    data = query.data or ""
    user_id = str(user.id)
    sessions = load_sessions()
    u_data = sessions.get(user_id, {})
    current_ws = u_data.get("workspace", str(DEFAULT_WORKSPACE))

    if data == "menu:git_status":
        await query.edit_message_text("⏳ Memeriksa status git di workspace WSL...")
        try:
            proc = await asyncio.create_subprocess_exec(
                "git",
                "status",
                "-s",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=current_ws,
            )
            stdout, stderr = await proc.communicate()
            if proc.returncode != 0:
                res = stderr.decode("utf-8", errors="replace").strip() or "Bukan git repository."
            else:
                res = stdout.decode("utf-8", errors="replace").strip() or "Bersih (tidak ada file berubah)."
            await query.edit_message_text(
                f"📊 <b>Git Status ({html.escape(Path(current_ws).name)}):</b>\n<pre><code>{html.escape(res)}</code></pre>",
                parse_mode="HTML",
            )
        except Exception as e:
            await query.edit_message_text(f"❌ Gagal cek git: {e}")

    elif data == "menu:telemetry":
        _, gw_detail = await check_hermes_gateway_health()
        info = get_wsl_telemetry(current_ws, gateway_status=gw_detail, awake_active=awake_manager.is_active)
        await query.edit_message_text(info, parse_mode="HTML")

    elif data == "menu:gateway":
        is_up, detail = await check_hermes_gateway_health()
        badge = "🟢 Online" if is_up else "🔴 Offline"
        await query.edit_message_text(
            f"🔌 <b>Hermes Gateway:</b> {badge}\n"
            f"Endpoint: <code>{html.escape(HERMES_API_BASE_URL)}</code>\n"
            f"Detail: <code>{html.escape(detail)}</code>",
            parse_mode="HTML",
        )

    elif data == "menu:screen":
        await query.edit_message_text("📸 <i>Mengambil screenshot layar Windows dari WSL...</i>", parse_mode="HTML")
        tmp_path = Path("/tmp") / f"win_screen_{uuid.uuid4().hex[:8]}.png"
        try:
            ok, msg = await capture_windows_screenshot(tmp_path)
            if not ok:
                await query.edit_message_text(
                    f"⚠️ <b>Gagal Ambil Screenshot</b>\n<code>{html.escape(msg)}</code>",
                    parse_mode="HTML",
                )
                return
            with open(tmp_path, "rb") as f:
                await context.bot.send_photo(
                    chat_id=update.effective_chat.id,
                    photo=f,
                    caption=f"📸 <b>Windows Desktop Snapshot</b>\n🕒 <i>{time.strftime('%H:%M:%S - %d %b %Y')}</i>",
                    parse_mode="HTML",
                )
            await query.delete_message()
        finally:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)

    elif data == "menu:projects":
        favs = u_data.get("favorites") or [str(DEFAULT_WORKSPACE), str(BASE_DIR)]
        clean_favs = [f for f in dict.fromkeys(favs) if Path(f).exists()] or [str(DEFAULT_WORKSPACE)]
        keyboard = [
            [
                InlineKeyboardButton(
                    f"📁 {Path(p).name or p}{' ✅' if p == current_ws else ''}",
                    callback_data=f"proj_switch:{idx}",
                )
            ]
            for idx, p in enumerate(clean_favs)
        ]
        bottom = []
        if current_ws not in clean_favs:
            bottom.append(InlineKeyboardButton("⭐ Bookmark Saat Ini", callback_data="proj_fav:add_current"))
        bottom.append(InlineKeyboardButton("❌ Tutup", callback_data="proj_fav:close"))
        keyboard.append(bottom)
        await query.edit_message_text(
            f"📂 <b>Project Workspace Switcher</b>\nWorkspace saat ini: <code>{html.escape(current_ws)}</code>",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="HTML",
        )

    elif data == "menu:awake_toggle":
        if awake_manager.is_active:
            await awake_manager.stop()
            await query.edit_message_text("💤 <b>Windows Awake Dimatikan.</b>\nLaptop bisa sleep normal.", parse_mode="HTML")
        else:
            ok, msg = await awake_manager.start()
            if ok:
                await query.edit_message_text("☕ <b>Windows Awake Dinyalakan!</b>\nHost Windows tidak akan sleep.", parse_mode="HTML")
            else:
                await query.edit_message_text(f"❌ Gagal mengaktifkan awake: <code>{html.escape(msg)}</code>", parse_mode="HTML")

    elif data == "menu:pwd":
        await query.edit_message_text(f"📍 <b>Workspace Aktif:</b>\n<code>{html.escape(current_ws)}</code>", parse_mode="HTML")

    elif data == "menu:reset_session":
        await _cancel_active_user_work(user_id)
        sid = await reset_user_session(user_id)
        await query.edit_message_text(
            f"🔄 <b>Sesi direset total.</b>\nSession ID baru: <code>{sid}</code>",
            parse_mode="HTML",
        )

    elif data == "menu:info":
        spec, _ = _resolve_model_spec(u_data.get("model", ""))
        sid = u_data.get("session_id") or "Belum ada"
        await query.edit_message_text(
            f"ℹ️ <b>Informasi Sesi Pengguna</b>\n"
            f"• User ID: <code>{user_id}</code>\n"
            f"• Model AI: <code>{html.escape(spec.label)}</code>\n"
            f"• Workspace: <code>{html.escape(current_ws)}</code>\n"
            f"• Session ID: <code>{html.escape(str(sid))}</code>",
            parse_mode="HTML",
        )

    elif data == "menu:close":
        await query.delete_message()


@check_auth
async def sys_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    sessions = load_sessions()
    current_ws = sessions.get(user_id, {}).get("workspace", str(DEFAULT_WORKSPACE))
    _, gw_detail = await check_hermes_gateway_health()
    telemetry_text = get_wsl_telemetry(
        user_workspace=current_ws,
        gateway_status=gw_detail,
        awake_active=awake_manager.is_active,
    )
    await update.message.reply_text(telemetry_text, parse_mode="HTML")


@check_auth
async def awake_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args or []
    action = args[0].lower() if args else "status"

    if action in {"on", "start"}:
        ok, msg = await awake_manager.start()
        if ok:
            await update.message.reply_text(
                "☕ <b>Windows Awake Aktif!</b>\nHost Windows nggak bakal sleep sampai kamu jalankan <code>/awake off</code>.",
                parse_mode="HTML",
            )
        else:
            await update.message.reply_text(f"❌ Gagal mengaktifkan awake: <code>{html.escape(msg)}</code>", parse_mode="HTML")
    elif action in {"off", "stop"}:
        stopped = await awake_manager.stop()
        if stopped:
            await update.message.reply_text("💤 <b>Windows Awake Dimatikan.</b>", parse_mode="HTML")
        else:
            await update.message.reply_text("ℹ️ Windows Awake memang lagi nggak aktif.")
    else:
        status_text = "🟢 <b>Aktif</b>" if awake_manager.is_active else "⚪ <b>Mati</b>"
        await update.message.reply_text(
            f"☕ <b>Status Windows Awake:</b> {status_text}\n\n"
            "• <code>/awake on</code> — Cegah Windows sleep\n"
            "• <code>/awake off</code> — Kembalikan ke mode sleep normal",
            parse_mode="HTML",
        )


@check_auth
async def screen_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = await update.message.reply_text("📸 <i>Mengambil screenshot layar Windows...</i>", parse_mode="HTML")
    tmp_path = Path("/tmp") / f"win_screen_{uuid.uuid4().hex[:8]}.png"
    try:
        ok, err_msg = await capture_windows_screenshot(tmp_path)
        if not ok:
            await msg.edit_text(
                f"⚠️ <b>Gagal Ambil Screenshot</b>\n<code>{html.escape(err_msg)}</code>",
                parse_mode="HTML",
            )
            return

        with open(tmp_path, "rb") as f:
            await update.message.reply_photo(
                photo=f,
                caption=f"📸 <b>Windows Desktop Snapshot</b>\n🕒 <i>{time.strftime('%H:%M:%S - %d %b %Y')}</i>",
                parse_mode="HTML",
            )
        await msg.delete()
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


@check_auth
async def projects_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    args = context.args or []

    async with SESSION_LOCK:
        sessions = load_sessions()
        u_data = get_or_init_user_data(sessions, user_id)
        current_ws = u_data["workspace"]
        favs = u_data.get("favorites") or [str(DEFAULT_WORKSPACE), str(BASE_DIR)]
        clean_favs = [f for f in dict.fromkeys(favs) if Path(f).exists()] or [str(DEFAULT_WORKSPACE)]
        u_data["favorites"] = clean_favs
        save_sessions(sessions)

    if args and args[0].lower() == "add":
        raw_add = " ".join(args[1:]).strip() if len(args) > 1 else current_ws
        p_add = Path(raw_add).expanduser().resolve()
        if not is_within_allowed_root(p_add):
            await update.message.reply_text("⛔ Hanya folder di dalam Linux home (`~`) yang boleh dibookmark.")
            return
        if p_add.is_dir():
            p_str = str(p_add)
            if p_str not in clean_favs:
                async with SESSION_LOCK:
                    sessions = load_sessions()
                    u_data = get_or_init_user_data(sessions, user_id)
                    u_data["favorites"] = clean_favs + [p_str]
                    save_sessions(sessions)
                await update.message.reply_text(
                    f"⭐ <b>Folder dibookmark:</b>\n<code>{html.escape(p_str)}</code>",
                    parse_mode="HTML",
                )
            else:
                await update.message.reply_text("ℹ️ Folder ini sudah ada di daftar bookmark.")
        else:
            await update.message.reply_text(
                f"❌ Folder tidak valid: <code>{html.escape(str(p_add))}</code>",
                parse_mode="HTML",
            )
        return

    keyboard = [
        [
            InlineKeyboardButton(
                f"📁 {Path(p).name or p}{' ✅' if p == current_ws else ''}",
                callback_data=f"proj_switch:{idx}",
            )
        ]
        for idx, p in enumerate(clean_favs)
    ]
    bottom = []
    if current_ws not in clean_favs:
        bottom.append(InlineKeyboardButton("⭐ Bookmark Folder Ini", callback_data="proj_fav:add_current"))
    bottom.append(InlineKeyboardButton("❌ Tutup", callback_data="proj_fav:close"))
    keyboard.append(bottom)

    await update.message.reply_text(
        f"📂 <b>Project Workspace Switcher</b>\n"
        f"Workspace saat ini: <code>{html.escape(current_ws)}</code>\n\n"
        "Tap tombol di bawah untuk langsung pindah project:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="HTML",
    )


async def projects_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    if not user or str(user.id) not in ALLOWED_USERS:
        await query.answer("⛔ Akses ditolak.", show_alert=True)
        return

    data = query.data or ""
    user_id = str(user.id)

    async with SESSION_LOCK:
        sessions = load_sessions()
        u_data = get_or_init_user_data(sessions, user_id)
        favs = u_data.get("favorites") or [str(DEFAULT_WORKSPACE), str(BASE_DIR)]
        current_ws = u_data["workspace"]
        spec, _ = _resolve_model_spec(u_data["model"])

        if data.startswith("proj_switch:"):
            idx = int(data.split(":", 1)[1])
            if 0 <= idx < len(favs):
                new_path = favs[idx]
                u_data["workspace"] = new_path
                save_sessions(sessions)
            else:
                await query.answer("Project tidak ditemukan.", show_alert=True)
                return
        elif data == "proj_fav:add_current":
            if current_ws not in favs and Path(current_ws).exists():
                favs.append(current_ws)
                u_data["favorites"] = favs
                save_sessions(sessions)
        elif data == "proj_fav:close":
            await query.delete_message()
            return

    if data.startswith("proj_switch:"):
        if SYNC_HERMES_CONFIG:
            try:
                sync_hermes_config(spec.provider, spec.model, cwd=new_path)
            except Exception as e:
                logger.warning(f"Failed syncing workspace on project switch: {e}")
        await query.edit_message_text(
            f"✅ <b>Workspace Berpindah!</b>\n\n"
            f"📁 Proyek: <b>{html.escape(Path(new_path).name or new_path)}</b>\n"
            f"Lokasi: <code>{html.escape(new_path)}</code>",
            parse_mode="HTML",
        )
    elif data == "proj_fav:add_current":
        await query.answer("⭐ Workspace berhasil dibookmark!", show_alert=True)
        keyboard = [
            [
                InlineKeyboardButton(
                    f"📁 {Path(p).name or p}{' ✅' if p == current_ws else ''}",
                    callback_data=f"proj_switch:{idx}",
                )
            ]
            for idx, p in enumerate(favs)
        ]
        keyboard.append([InlineKeyboardButton("❌ Tutup", callback_data="proj_fav:close")])
        await query.edit_message_reply_markup(reply_markup=InlineKeyboardMarkup(keyboard))


@check_auth
async def get_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "ℹ️ <b>Format Perintah:</b>\n<code>/get &lt;nama_file_atau_path&gt;</code>\n\n"
            "Contoh:\n"
            "• <code>/get README.md</code> (relatif terhadap workspace aktif)\n"
            "• <code>/get ~/hermes-workspace/output.txt</code>",
            parse_mode="HTML",
        )
        return

    raw_path = " ".join(context.args).strip()
    user_id = str(update.effective_user.id)
    sessions = load_sessions()
    current_ws = Path(sessions.get(user_id, {}).get("workspace", str(DEFAULT_WORKSPACE)))

    target_path = Path(raw_path).expanduser()
    if not target_path.is_absolute():
        target_path = (current_ws / target_path).resolve()
    else:
        target_path = target_path.resolve()

    if not is_within_allowed_root(target_path):
        await update.message.reply_text(
            "⛔ <b>Akses Dibatasi:</b> Hanya file di dalam direktori home Ubuntu WSL yang dapat diunduh.",
            parse_mode="HTML",
        )
        return

    if is_sensitive_path(target_path):
        logger.warning(f"Blocked sensitive download attempt: {target_path} by user {user_id}")
        await update.message.reply_text(
            "⛔ <b>Akses Ditolak:</b> File ini termasuk konfigurasi sensitif / kredensial sistem.",
            parse_mode="HTML",
        )
        return

    if not target_path.exists():
        await update.message.reply_text(
            f"❌ <b>File tidak ditemukan:</b>\n<code>{html.escape(str(target_path))}</code>",
            parse_mode="HTML",
        )
        return

    if target_path.is_dir():
        items = sorted(list(target_path.iterdir()), key=lambda x: (not x.is_dir(), x.name.lower()))[:20]
        item_list = "\n".join(f"• {'📁' if x.is_dir() else '📄'} <code>{html.escape(x.name)}</code>" for x in items)
        await update.message.reply_text(
            f"📁 <b>Target adalah Folder ({len(items)} item teratas):</b>\n{item_list}",
            parse_mode="HTML",
        )
        return

    size_bytes = target_path.stat().st_size
    if size_bytes > 50 * 1024 * 1024:
        await update.message.reply_text(
            f"⚠️ Ukuran file terlalu besar ({size_bytes / (1024 * 1024):.1f} MB). Batas Telegram 50 MB."
        )
        return

    size_kb = size_bytes / 1024
    size_str = f"{size_kb:.1f} KB" if size_kb < 1024 else f"{size_kb / 1024:.1f} MB"
    msg = await update.message.reply_text(f"⏳ Mengirim <code>{html.escape(target_path.name)}</code> ({size_str})...", parse_mode="HTML")
    try:
        with open(target_path, "rb") as f:
            await update.message.reply_document(
                document=f,
                caption=f"📄 <code>{html.escape(target_path.name)}</code> ({size_str})",
                parse_mode="HTML",
            )
        await msg.delete()
    except Exception as e:
        await msg.edit_text(f"❌ Gagal mengirim file: {e}")


@check_auth
async def sh_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args:
        await update.message.reply_text(
            "ℹ️ <b>Format Perintah:</b>\n<code>/sh &lt;command&gt;</code> atau <code>$ &lt;command&gt;</code>",
            parse_mode="HTML",
        )
        return

    cmd_str = " ".join(context.args).strip()
    user_id = str(update.effective_user.id)
    sessions = load_sessions()
    current_ws = sessions.get(user_id, {}).get("workspace", str(DEFAULT_WORKSPACE))

    if is_dangerous_command(cmd_str):
        await update.message.reply_text(
            "⛔ <b>Perintah Diblokir:</b> Terdeteksi perintah destruktif berbahaya.",
            parse_mode="HTML",
        )
        return

    status_msg = await update.message.reply_text(
        f"⚡ <i>Menjalankan:</i> <code>{html.escape(cmd_str)}</code>...",
        parse_mode="HTML",
    )

    try:
        env = os.environ.copy()
        env["PATH"] = f"{Path.home()}/.local/bin:{env.get('PATH', '')}"
        proc = await asyncio.create_subprocess_shell(
            cmd_str,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            cwd=current_ws,
            env=env,
        )
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=20.0)
        out_text = stdout.decode("utf-8", errors="replace").strip()
        err_text = stderr.decode("utf-8", errors="replace").strip()

        combined = out_text
        if err_text:
            combined = f"{out_text}\n[STDERR]:\n{err_text}" if out_text else err_text
        if not combined:
            combined = "(Perintah selesai tanpa output / exit 0)"
        if len(combined) > 3500:
            combined = combined[:3500] + "\n... (output dipotong karena batas panjang pesan)"

        ret_emoji = "✅" if proc.returncode == 0 else f"⚠️ (exit {proc.returncode})"
        response = (
            f"⚡ <b>Output Terminal WSL</b> {ret_emoji}\n"
            f"📁 <code>{html.escape(Path(current_ws).name)}</code> $ <code>{html.escape(cmd_str)}</code>\n\n"
            f"<pre><code>{html.escape(combined)}</code></pre>"
        )
        await status_msg.edit_text(response, parse_mode="HTML")
    except asyncio.TimeoutError:
        await status_msg.edit_text("⏱️ <b>Timeout:</b> Perintah melebihi batas 20 detik.", parse_mode="HTML")
    except Exception as e:
        await status_msg.edit_text(f"❌ <b>Error:</b> <code>{html.escape(str(e))}</code>", parse_mode="HTML")


async def cancel_callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user = update.effective_user
    if not user or str(user.id) not in ALLOWED_USERS:
        await query.answer("⛔ Akses ditolak.", show_alert=True)
        return

    data = query.data or ""
    user_id = str(user.id)

    if data.startswith("cancel_task:"):
        target_uid = data.split(":", 1)[1]
        if target_uid != user_id:
            await query.answer("Hanya pemilik task yang dapat membatalkannya.", show_alert=True)
            return
        cancelled = await _cancel_active_user_work(user_id)
        if cancelled:
            await query.edit_message_text("🛑 <b>Tugas berhasil dibatalkan.</b>", parse_mode="HTML")
        else:
            await query.edit_message_text("ℹ️ Tidak ada tugas aktif yang sedang berjalan.")

    elif data.startswith("cancel_queue:"):
        target_uid = data.split(":", 1)[1]
        if target_uid != user_id:
            await query.answer("Hanya pemilik antrean yang dapat membatalkannya.", show_alert=True)
            return
        cleared = 0
        if user_id in user_queues:
            while not user_queues[user_id].empty():
                try:
                    user_queues[user_id].get_nowait()
                    cleared += 1
                except asyncio.QueueEmpty:
                    break
        await query.edit_message_text(f"🗑️ <b>Semua antrean ({cleared} pesan) berhasil dibatalkan.</b>", parse_mode="HTML")


@check_auth
async def new_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    await _cancel_active_user_work(user_id)
    fresh_sid = await reset_user_session(user_id)
    await update.message.reply_text(
        f"🔄 <b>Sesi berhasil direset total!</b>\n"
        f"Session ID baru: <code>{fresh_sid}</code>\n"
        "Pesan berikutnya bakal mulai percakapan baru yang fresh.",
        parse_mode="HTML",
        reply_markup=ReplyKeyboardRemove(),
    )


@check_auth
async def session_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    sessions = load_sessions()
    u_data = sessions.get(user_id, {})
    sid = u_data.get("session_id")
    if sid:
        await update.message.reply_text(f"📌 <b>Active Session ID:</b>\n<code>{html.escape(str(sid))}</code>", parse_mode="HTML")
    else:
        await update.message.reply_text("Belum ada sesi aktif. Kirim pesan apa aja buat mulai sesi.")


@check_auth
async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return

    text = update.message.text.strip()
    if text.lower() in {"/new", "/reset", "new", "reset", "🔄 reset", "🔄 reset sesi", "reset sesi"}:
        await new_command(update, context)
        return

    if text.startswith("$ "):
        context.args = text[2:].strip().split()
        await sh_command(update, context)
        return

    await enqueue_or_run_task(update, context, text)


@check_auth
async def unknown_command_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.text:
        return
    cmd = update.message.text.strip().split()[0]
    await update.message.reply_text(
        f"⚠️ Perintah <code>{html.escape(cmd)}</code> belum tersedia atau tidak dikenali.\n\n"
        "• Ketik /help atau /menu untuk melihat daftar command.\n"
        "• Kirim pesan biasa (tanpa awalan <code>/</code>) untuk langsung berdialog dengan Hermes AI.",
        parse_mode="HTML",
    )


@check_auth
async def handle_photo_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message or not update.message.photo:
        return

    photo = update.message.photo[-1]
    caption = update.message.caption or "Analisis gambar ini."

    tg_file = await context.bot.get_file(photo.file_id)
    saved_path = DOWNLOADS_DIR / f"tele_photo_{int(time.time() * 1000)}.jpg"
    await tg_file.download_to_drive(custom_path=str(saved_path))

    optimized_path = preprocess_and_resize_image(saved_path, max_dim=1024, quality=85)
    cleanup_old_downloads(max_files=30, max_age_hours=24)

    prompt_with_image = (
        f"[User mengirim file gambar dari Telegram, tersimpan di WSL path: {optimized_path}]\n"
        f"{caption}"
    )
    await enqueue_or_run_task(update, context, prompt_with_image, image_paths=[optimized_path])


@check_auth
async def handle_voice_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.message:
        return

    voice = update.message.voice or update.message.audio
    if not voice:
        return

    status_msg = await update.message.reply_text(
        "🎧 <i>Mendengarkan voice note &amp; transkrip lokal...</i>",
        parse_mode="HTML",
    )

    try:
        tg_file = await context.bot.get_file(voice.file_id)
        ext = ".oga" if update.message.voice else Path(getattr(voice, "file_name", None) or "audio.mp3").suffix or ".mp3"
        saved_path = DOWNLOADS_DIR / f"tele_voice_{int(time.time() * 1000)}{ext}"
        await tg_file.download_to_drive(custom_path=str(saved_path))

        transcribed_text = await asyncio.to_thread(transcribe_audio_file, saved_path)
        cleanup_old_downloads(max_files=30, max_age_hours=24)

        if not transcribed_text or not transcribed_text.strip():
            await status_msg.edit_text(
                "🔇 <i>Voice note kosong atau suaranya kurang jelas bro, coba kirim lagi ya!</i>",
                parse_mode="HTML",
            )
            return

        await status_msg.edit_text(
            f"🎙️ <b>Transkrip VN:</b>\n<i>\"{html.escape(transcribed_text)}\"</i>",
            parse_mode="HTML",
        )

        if transcribed_text.lower().strip() in {"/new", "/reset", "new", "reset", "reset sesi", "reset session", "mulai sesi baru"}:
            await new_command(update, context)
            return

        caption = (update.message.caption or "").strip()
        full_prompt = f"{transcribed_text}\n\n(Catatan tambahan: {caption})" if caption else transcribed_text
        await enqueue_or_run_task(update, context, full_prompt)

    except Exception as e:
        logger.error(f"Error handling voice message: {e}", exc_info=True)
        try:
            await status_msg.edit_text(
                f"⚠️ Gagal memproses voice note:\n<code>{html.escape(str(e))}</code>",
                parse_mode="HTML",
            )
        except Exception:
            await update.message.reply_text(
                f"⚠️ Gagal memproses voice note:\n<code>{html.escape(str(e))}</code>",
                parse_mode="HTML",
            )


async def post_init(application):
    commands = [
        BotCommand("menu", "🎛️ Quick Actions Hub"),
        BotCommand("model", "🤖 Ganti Model AI (Gemini/DeepSeek/Kimi)"),
        BotCommand("gateway", "🔌 Cek Status Hermes WSL Gateway"),
        BotCommand("projects", "📂 Quick Project Switcher"),
        BotCommand("sys", "🐧 Telemetry WSL2 & Host"),
        BotCommand("awake", "☕ Anti-Sleep Windows"),
        BotCommand("screen", "📸 Screenshot Layar Windows"),
        BotCommand("get", "📥 Download File dari WSL"),
        BotCommand("sh", "⚡ Eksekusi Bash Instan"),
        BotCommand("pwd", "📍 Cek Lokasi Workspace"),
        BotCommand("cd", "📂 Pindah Folder Project"),
        BotCommand("new", "🔄 Reset Sesi Percakapan"),
        BotCommand("stop", "🛑 Batalkan Proses Berjalan"),
        BotCommand("help", "📖 Panduan Lengkap"),
    ]
    await application.bot.set_my_commands(commands)
    logger.info("Telegram bot commands registered.")


def main():
    if not BOT_TOKEN:
        print("ERROR: TELEGRAM_BOT_TOKEN belum diset di /home/vic/Hermes-Tele/.env!")
        return

    print(f"Engine Hermes: {HERMES_ENGINE} ({HERMES_API_BASE_URL})")
    print(f"Default WSL workspace: {DEFAULT_WORKSPACE}")
    if ALLOWED_USERS:
        print(f"Whitelist aktif untuk user ID: {', '.join(sorted(ALLOWED_USERS))}")
    else:
        print("PERINGATAN KRITIS: Whitelist kosong! Bot terkunci (Secure by Default).")

    request_client = HTTPXRequest(
        http_version="2",
        connection_pool_size=16,
        read_timeout=60.0,
        write_timeout=20.0,
        connect_timeout=10.0,
        pool_timeout=5.0,
    )

    app = (
        ApplicationBuilder()
        .token(BOT_TOKEN)
        .request(request_client)
        .post_init(post_init)
        .build()
    )

    app.add_handler(CommandHandler("start", start_command))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("menu", menu_command))
    app.add_handler(CommandHandler("model", model_command))
    app.add_handler(CommandHandler("gateway", gateway_command))
    app.add_handler(CommandHandler("sys", sys_command))
    app.add_handler(CommandHandler("status", sys_command))
    app.add_handler(CommandHandler("awake", awake_command))
    app.add_handler(CommandHandler("caffeinate", awake_command))
    app.add_handler(CommandHandler("screen", screen_command))
    app.add_handler(CommandHandler("screenshot", screen_command))
    app.add_handler(CommandHandler("projects", projects_command))
    app.add_handler(CommandHandler("fav", projects_command))
    app.add_handler(CommandHandler("get", get_command))
    app.add_handler(CommandHandler("sh", sh_command))
    app.add_handler(CommandHandler("pwd", pwd_command))
    app.add_handler(CommandHandler("cd", cd_command))
    app.add_handler(CommandHandler("stop", stop_command))
    app.add_handler(CommandHandler("cancel", stop_command))
    app.add_handler(CommandHandler("new", new_command))
    app.add_handler(CommandHandler("reset", new_command))
    app.add_handler(CommandHandler("session", session_command))

    app.add_handler(CallbackQueryHandler(select_model_callback, pattern=r"^select_model:"))
    app.add_handler(CallbackQueryHandler(menu_callback_handler, pattern=r"^menu:"))
    app.add_handler(CallbackQueryHandler(projects_callback_handler, pattern=r"^proj_"))
    app.add_handler(CallbackQueryHandler(cancel_callback_handler, pattern=r"^(cancel_task|cancel_queue):"))

    app.add_handler(MessageHandler(filters.VOICE | filters.AUDIO, handle_voice_message))
    app.add_handler(MessageHandler(filters.PHOTO, handle_photo_message))
    app.add_handler(MessageHandler(filters.TEXT & (~filters.COMMAND), handle_text_message))
    app.add_handler(MessageHandler(filters.COMMAND, unknown_command_handler))

    print("Hermes-Tele Bot berjalan di WSL2 Ubuntu. Tekan Ctrl+C untuk berhenti.")
    app.run_polling()


if __name__ == "__main__":
    main()
