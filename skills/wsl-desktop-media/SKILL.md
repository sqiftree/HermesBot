---
name: wsl-desktop-media
description: Capture live Windows desktop screenshots from WSL2 and edit local images with Pillow/ffmpeg so results auto-deliver to Telegram.
---

# WSL Desktop Screenshot & Local Image Editing

Use this skill whenever the user asks to see/capture their Windows desktop screen or edit an image (crop, resize, annotate, add text/watermark, filter, convert, compress, collage).

## 1. Capture Windows Desktop Screenshot
Run:
```bash
/home/vic/Hermes-Tele/scripts/capture_screen.sh
```
The script prints the saved PNG path under `/home/vic/hermes-workspace/screenshots/`.
To deliver the image back to the user across all surfaces (Hermes API server, web/chat endpoints, and Telegram bridge), include the standard Hermes media tag:
`MEDIA:/exact/path/from/script.png`
(or Markdown format `![Desktop Screenshot](/exact/path/from/script.png)`). The runtime intercepts `MEDIA:/...` tags to inline images as base64 and dispatch them as photos.

## 2. Local Image Editing (Pillow & ffmpeg)
Always use `/home/vic/Hermes-Tele/.venv/bin/python` (which includes `PIL` / Pillow) or `ffmpeg` to edit images, save the output file inside `/home/vic/hermes-workspace/`, and include `![Hasil Edit](/path/output.png)` in your reply so the Telegram bot automatically delivers the edited image as a photo.
