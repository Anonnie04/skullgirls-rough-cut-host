# Rough Cut Host 0.1.3

Use this host with [Rough Cut Preview 10](https://github.com/Anonnie04/skullgirls-rough-cut/releases/tag/v0.1.0-preview.10) on Windows or Linux. Extract the entire archive for your operating system. Both downloads include Python and run without Steam, a GPU or game assets.

## Changes

- Added TLS for Internet lobbies, chat, player inputs and spectator streams. Public listeners now require a certificate and matching key.
- Improved lobby admission errors, connection limits, challenger promotion and recovery when a player disconnects or fails to confirm a result.
- Fixed a Linux shutdown race that could log an unhandled connection reset while writing to a disconnected player.

## Upgrading

The default listener stays on `127.0.0.1:24517`.
For Internet play use `--bind 0.0.0.0 --cert fullchain.pem --key privkey.pem`.
For a trusted private LAN only, use `--bind 0.0.0.0 --allow-insecure-lan`
or Start LAN Host.cmd on Windows. See the [setup guide](https://github.com/Anonnie04/skullgirls-rough-cut-host/blob/v0.1.3/README.md) for client settings.

Linux requires x86-64 glibc 2.35 or newer. Windows requires 64-bit Windows 10/11.
See README.md for setup and NOTICE.md for bundled runtime licenses.
