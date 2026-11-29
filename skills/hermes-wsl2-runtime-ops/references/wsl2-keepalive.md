# Keeping a WSL2 distro (and its user services) alive

## Why linger alone is not enough

`loginctl enable-linger` keeps the systemd *user manager* alive across logout, but closing the last
WSL client powers down the whole distro: `systemd-logind: The system will power off now!` followed by
`Stopping user@1000.service`. PID 1 exits, so no amount of linger saves the gateway. The distro needs
one Windows-side client that never detaches.

Still enable linger first, because it removes the logout path as a second cause:

```bash
sudo loginctl enable-linger $USER     # needs the user's password, so ask them to run it
loginctl show-user $USER -p Linger    # want Linger=yes
```

## Keepalive client (the actual fix)

A one-line VBScript launched hidden, holding `sleep infinity` inside the distro. Write it to the
Windows side, then place a copy in the Startup folder so it survives reboot without admin rights.

`C:\Users\<WinUser>\hermes-wsl-keepalive.vbs`:

```vbscript
Set sh = CreateObject("WScript.Shell")
sh.Run "C:\Windows\System32\wsl.exe -d <Distro> --exec /bin/sleep infinity", 0, False
```

```bash
STARTUP="/mnt/c/Users/<WinUser>/AppData/Roaming/Microsoft/Windows/Start Menu/Programs/Startup"
cp /mnt/c/Users/<WinUser>/hermes-wsl-keepalive.vbs "$STARTUP/"

# start it now, hidden, detached from this shell
powershell.exe -NoProfile -Command \
  "Start-Process wscript.exe -ArgumentList '\"C:\Users\<WinUser>\hermes-wsl-keepalive.vbs\"' -WindowStyle Hidden"
```

`schtasks.exe /Create /SC ONLOGON /RU <user>` returns `Access is denied` for a non-elevated user, so
do not plan around Task Scheduler. The Startup folder needs no elevation and runs at logon.

## Boot-level idle timeout

`C:\Users\<WinUser>\.wslconfig` delays the VM idle shutdown, but only takes effect after a real
`wsl --shutdown` (which also kills the gateway once). Treat it as insurance, not the primary fix:

```ini
[wsl2]
vmIdleTimeout=600000
```

## Verification that proves survival

```bash
pgrep -af "sleep infinity"                                   # keepalive alive inside distro
tasklist.exe /FI "IMAGENAME eq wsl.exe" | grep -c wsl.exe     # Windows clients attached
systemctl --user show hermes-gateway -p MainPID,NRestarts,ActiveEnterTimestamp
```

Ask the user to close the window, then re-check: same `MainPID`, `NRestarts=0`. A Telegram reconnect
proves nothing, because it reconnects after a distro restart too. `who | wc -l` is likewise not a
signal, since other sessions may still be attached.

## Pitfalls

- `wsl --shutdown` tears down the keepalive along with everything else. It comes back at next logon or
  when the VBS is double-clicked; say so instead of letting the user believe the fix is permanent.
- Do not conclude "config change caused it" from a single silence window. Compare `power off`
  timestamps in the journal against when the user actually restarted.
- Keep the VBS ASCII-only and CRLF-tolerant: Windows Script Host chokes on some UTF-8 payloads.
