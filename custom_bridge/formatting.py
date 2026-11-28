"""Markdown to Telegram HTML formatting, tag balancing, chunking, and image extraction."""

from __future__ import annotations

import html
import re
from pathlib import Path

from config import IMAGE_EXTENSIONS


def markdown_to_telegram_html(text: str) -> str:
    """Convert GitHub-flavored Markdown into clean, robust Telegram HTML."""
    if not text:
        return ""

    code_blocks: list[str] = []

    def save_code_block(match: re.Match) -> str:
        lang = match.group(1) or ""
        code = match.group(2)
        idx = len(code_blocks)
        escaped_code = html.escape(code.strip())
        tag = (
            f'<pre><code class="language-{lang}">{escaped_code}</code></pre>'
            if lang
            else f"<pre><code>{escaped_code}</code></pre>"
        )
        code_blocks.append(tag)
        return f"%%%CODE_BLOCK_{idx}%%%"

    text = re.sub(r"```(\w*)\n?([\s\S]*?)```", save_code_block, text)

    file_links: list[str] = []

    def save_file_link(match: re.Match) -> str:
        cap = match.group(1).strip()
        if cap.startswith("`") and cap.endswith("`"):
            cap = cap[1:-1]
        idx = len(file_links)
        file_links.append(f"<code>{html.escape(cap)}</code>")
        return f"%%%FILE_LINK_{idx}%%%"

    text = re.sub(r"\[(.*?)\]\(file:\/\/[^\)]+\)", save_file_link, text)

    inline_codes: list[str] = []

    def save_inline_code(match: re.Match) -> str:
        code = match.group(1)
        idx = len(inline_codes)
        inline_codes.append(f"<code>{html.escape(code)}</code>")
        return f"%%%INLINE_CODE_{idx}%%%"

    text = re.sub(r"`([^`\n]+)`", save_inline_code, text)

    text = html.escape(text)
    text = re.sub(r"^(?:#{1,6})\s+(.+)$", r"<b>\1</b>", text, flags=re.MULTILINE)
    text = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", text)
    text = re.sub(r"__(.+?)__", r"<b>\1</b>", text)
    text = re.sub(r"(?<!\w)\*([^\*\n]+)\*(?!\w)", r"<i>\1</i>", text)
    text = re.sub(r"(?<!\w)_([^_\n]+)_(?!\w)", r"<i>\1</i>", text)
    text = re.sub(r"~~(.+?)~~", r"<s>\1</s>", text)
    text = re.sub(r"\[(.*?)\]\((https?:\/\/[^\s\)]+)\)", r'<a href="\2">\1</a>', text)
    text = re.sub(r"^\s*[-*_]{3,}\s*$", "—————————————", text, flags=re.MULTILINE)

    for idx, code_html in enumerate(file_links):
        text = text.replace(f"%%%FILE_LINK_{idx}%%%", code_html)
    for idx, code_html in enumerate(inline_codes):
        text = text.replace(f"%%%INLINE_CODE_{idx}%%%", code_html)
    for idx, block_html in enumerate(code_blocks):
        text = text.replace(f"%%%CODE_BLOCK_{idx}%%%", block_html)

    return text


def balance_html_tags(chunk: str) -> tuple[str, str]:
    """Close unclosed HTML tags in chunk and return (closed_chunk, reopen_prefix)."""
    tag_pattern = r"<\/?([a-zA-Z0-9\-]+)(?:\s+[^>]*?)?>"
    tag_stack: list[tuple[str, str]] = []

    for match in re.finditer(tag_pattern, chunk):
        raw_tag = match.group(0)
        tag_name = match.group(1).lower()
        if raw_tag.startswith("</"):
            if tag_stack and tag_stack[-1][0] == tag_name:
                tag_stack.pop()
        elif not raw_tag.endswith("/>"):
            tag_stack.append((tag_name, raw_tag))

    if not tag_stack:
        return chunk, ""

    closing_suffix = "".join(f"</{name}>" for name, _ in reversed(tag_stack))
    reopen_prefix = "".join(raw for _, raw in tag_stack)
    return chunk + closing_suffix, reopen_prefix


def split_html_chunks(text: str, max_chars: int = 4000) -> list[str]:
    """Split formatted HTML text into chunks under Telegram's 4096 limit while preserving tags."""
    if len(text) <= max_chars:
        return [text]

    raw_chunks: list[str] = []
    current = ""
    for line in text.splitlines(keepends=True):
        if len(current) + len(line) > max_chars:
            if current:
                raw_chunks.append(current)
                current = ""
            if len(line) > max_chars:
                for i in range(0, len(line), max_chars):
                    raw_chunks.append(line[i : i + max_chars])
            else:
                current = line
        else:
            current += line
    if current:
        raw_chunks.append(current)

    balanced_chunks: list[str] = []
    carry_over = ""
    for chunk in raw_chunks:
        full_chunk = carry_over + chunk
        closed_chunk, carry_over = balance_html_tags(full_chunk)
        balanced_chunks.append(closed_chunk)

    return balanced_chunks


def extract_images_from_text(text: str) -> tuple[str, list[tuple[Path, str]]]:
    """Extract referenced local Linux/WSL images from Markdown syntax and raw filepaths."""
    found_images: list[tuple[Path, str]] = []
    seen_paths: set[str] = set()

    md_pattern = r"!\[(.*?)\]\(\s*(?:file:\/\/)?([^\s\)]+)\s*\)"

    def replace_md(match: re.Match) -> str:
        caption = match.group(1).strip()
        raw_path = match.group(2).strip()
        p = Path(raw_path).expanduser().resolve()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS:
            if str(p) not in seen_paths:
                found_images.append((p, caption))
                seen_paths.add(str(p))
            return f"🖼️ <b>[{caption or p.name}]</b>"
        return match.group(0)

    cleaned_text = re.sub(md_pattern, replace_md, text)

    raw_path_pattern = r'(?<!\()(\/(?:home|tmp|var|mnt|Users|private)[^\s"\'<>`*]+\.(?:png|jpg|jpeg|webp|gif|bmp))'
    for match in re.finditer(raw_path_pattern, cleaned_text, flags=re.IGNORECASE):
        raw_path = match.group(1)
        p = Path(raw_path).expanduser().resolve()
        if p.is_file() and str(p) not in seen_paths:
            found_images.append((p, p.name))
            seen_paths.add(str(p))

    return cleaned_text, found_images
