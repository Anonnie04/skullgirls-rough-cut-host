Standalone host for Skullgirls: Rough Cut, with Linux x86-64 and Windows x86-64 builds.

- Python runtime included; no Python, Steam, game assets or GPU required on the host.
- Lobbies, quick matching, browsing, chat, challenger queues, ready/load agreement,
  input relay, late spectators, results, rematches and desync reporting.
- Linux launcher, optional systemd service and clean SIGTERM shutdown.
- Windows console launchers for local and LAN hosting.
- Legacy relay protocols 1/2 and game lobby protocol 3 supported.

Extract the whole archive before launching. Default: `127.0.0.1:24517`.
Use `--bind 0.0.0.0` (or Start LAN Host.cmd on Windows) to accept other computers.

Linux requires x86-64 glibc 2.35 or newer. Windows requires 64-bit Windows 10/11.
See README.md for setup and NOTICE.md for bundled runtime licenses.
