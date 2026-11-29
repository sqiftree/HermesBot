---
name: hermes-wsl2-runtime-ops
description: Keep the Hermes gateway alive on WSL2 and restart it safely.
version: 1.0.0
metadata:
  hermes:
    tags: [hermes, wsl2, systemd, gateway, keepalive]
    related_skills: [hermes-gateway-ops]
---

# Hermes runtime ops on WSL2

Use when the Hermes gateway (or any user service) stops answering after a Windows window closes,
when a restart is needed from inside a chat session, or when the user reports "it died again".
Gateway ports, fallback chains, and service names live in `hermes-gateway-ops`; this skill covers
the WSL2-specific survival problem.

## Diagnose before changing anything

```bash
systemctl --user show hermes-gateway -p MainPID,ActiveEnterTimestamp,NRestarts,ActiveState
journalctl --user -u hermes-gateway --since today --no-pager | grep -iE "error|traceback|Stopping|power off"
journalctl --since today --no-pager | grep -E "system will power off|System is powering down"
loginctl show-user $USER -p Linger
```

- Several `power off` lines at timestamps the user did not restart at = baseline WSL behavior, not a
  regression from a config change. Say so with the timestamps instead of guessing.
- `NRestarts=0` plus an old `ActiveEnterTimestamp` means the service never died, so the silence came
  from somewhere else (distro down, network, provider stream).
- A log line like `Clean EOF, no finish_reason` means the upstream provider closed the stream, not
  Hermes. Report the count before blaming the gateway.

## The real cause of "I closed the window and you vanished"

Closing the last WSL client powers down the entire distro (`systemd-logind: The system will power off
now!`), so PID 1 exits and every user service dies with it. `Linger` alone does not prevent this; it
only survives logout. The fix is a Windows-side keepalive client that never detaches.

Full recipe, including the VBScript, Startup-folder placement, and verification commands:
`references/wsl2-keepalive.md`.

## Restarting safely

- A restart from inside a gateway-hosted session is blocked by design: `hermes gateway restart`,
  `systemctl --user restart`, and `systemd-run` wrappers all match the guard, because SIGTERM would
  reach the child that carries out the restart. Do not fight the guard or retry it; ask the user to
  send `/restart` in chat (it drains active runs first) or to run the command from an outside shell.
- The same guard fires when documentation text containing that command sits inside a script with any
  control flow. Keep such text inert: straight-line top-level code, pure stdlib imports only.
- After any restart, report what actually happened (PID, start time, platform connect timestamp) and
  state plainly whether the current session already uses the new config or needs a fresh one.

## Verification that counts

`MainPID` unchanged together with `NRestarts=0` after the user closes the window is proof of survival.
A reconnected Telegram socket is not proof, because it reconnects after a distro restart as well.
