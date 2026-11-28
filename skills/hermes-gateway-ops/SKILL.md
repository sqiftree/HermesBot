---
name: hermes-gateway-ops
description: Manage Hermes native Telegram gateway, port configurations, systemd services, and multi-model fallback chains.
---

# Hermes Gateway & Ops Management

Use this skill when managing the native Hermes Telegram gateway, background systemd services, subagent delegation, or multi-model fallback chains in WSL2/Windows.

## 1. Network & Port Conventions
- **Port 9120:** Dashboard Backend (mapped to Hermes Desktop on Windows via `http://localhost:9120`). Never bind 9119 in WSL to avoid collision with Windows host default.
- **Port 8642:** Hermes REST API Server & Gateway internal endpoint.

## 2. Gateway Management
- Check running services: `systemctl --user status hermes-gateway hermes-dashboard`
- Restart gateway: `systemctl --user restart hermes-gateway`
- View live gateway logs: `journalctl --user -u hermes-gateway -n 50 -f`

## 3. Fallback Chain & Model Health
- Test fallback health live: `hermes fallback check --live`
- List active chain: `hermes fallback list`
- Clear stale entries: `hermes fallback clear`

## 4. Sub-Agent Delegation
- Subagents run isolated tasks using `antigravity-subscription-directsdk` with `gemini-4-hydrogen` for complex coding.
- Parent agent interacts via fast `gemini-3.8-flash`.
