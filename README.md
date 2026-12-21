# Skullgirls: Rough Cut Host

Standalone multiplayer host for [Skullgirls: Rough Cut](https://github.com/Anonnie04/skullgirls-rough-cut).
Linux and Windows builds are available from [Releases](https://github.com/Anonnie04/skullgirls-rough-cut-host/releases/latest).

The host provides lobbies, quick matching, room browsing, chat, challenger queues,
ready/load barriers, input relay, late-joining spectators, results, rematches and
desync checks. It requires no Steam installation, game assets or dedicated GPU.
Only the players/spectators need their own compatible game and original assets.

## Internet play with TLS

1. Use a reachable host with a DNS name such as `play.example.org`. Obtain
   a certificate for that name and keep the private key on the server. The
   examples assume a PEM full chain and a PEM key readable by the service.
2. Allow inbound TCP on the chosen port (default 24517). If the machine is
   behind a router, forward that TCP port to it or use a reachable server.
3. Launch the extracted package with the paths for your certificate and key.

Linux

```sh
./start-host.sh --bind 0.0.0.0 --cert /etc/rough-cut/fullchain.pem --key /etc/rough-cut/privkey.pem
```

Windows PowerShell

```powershell
.\skullgirls-rough-cut-host.exe --bind 0.0.0.0 --cert C:\RoughCut\fullchain.pem --key C:\RoughCut\privkey.pem
```

Check for **TLS enabled** at startup. Enter the matching DNS name and port
in the updated game. The client verifies the certificate before sending the
room code. For a private CA, share its public PEM file through a trusted channel
and set `ROUGH_CUT_CA_FILE` to its absolute path before starting the game.
Never distribute the private key. Restart the service after replacing certificates.

TLS protects each client connection to the relay. The host sees lobby and
game traffic, and anyone who can connect can browse compatible rooms. Room
codes are public labels. Restrict network access if the server is private.

## Linux

Download `Skullgirls-Rough-Cut-Host-linux-x86_64.tar.gz`, extract it, and run:

```sh
tar -xzf Skullgirls-Rough-Cut-Host-linux-x86_64.tar.gz
cd Skullgirls-Rough-Cut-Host-linux-x86_64
./start-host.sh
```

To accept clients on a LAN:

```sh
./start-host.sh --bind 0.0.0.0 --allow-insecure-lan
```

The standalone Linux build targets x86-64 Linux with glibc 2.35 or newer
(for example Ubuntu 22.04 or newer). Python is bundled. On other Linux systems
or ARM, run the source with Python 3.10 or newer; no pip dependencies are needed:

```sh
python3 run_host.py --bind 0.0.0.0 --cert fullchain.pem --key privkey.pem
```

Stop with Ctrl+C. SIGTERM also shuts down cleanly, including active rooms and
temporary spectator histories. See [Linux service setup](docs/linux-service.md)
for the included optional systemd unit.

## Windows

Download `Skullgirls-Rough-Cut-Host-windows-x86_64.zip` and **extract the whole
archive**. Run **Start Host.cmd** for same-computer connections, or **Start LAN
Host.cmd** to accept clients on other computers. Keep the executable beside its
`_internal` folder. Python is bundled; you do not need to install it.

From PowerShell, you can also run:

```powershell
.\skullgirls-rough-cut-host.exe --bind 0.0.0.0 --allow-insecure-lan
```

The Windows build targets 64-bit Windows 10/11. Stop with Ctrl+C. This initial
community build is unsigned, so Windows may identify it as an unrecognized app.

## Connecting the game

The default listen address is **127.0.0.1:24517**. Use **Versus → Lobby Play**
or **Quick Match** in Rough Cut, enter the server name or IPv4 address and TCP port,
and create/join a room. Players must use the same simulation build and gameplay
archives. The host compares the compatibility labels supplied by clients.

Room codes contain 16–32 letters, digits, hyphens or underscores. A room holds
two players plus up to eight queued challengers/spectators. The default limit
is 32 lobbies. Spectators receive confirmed inputs; no game state pointers or
assets are transmitted. Long spectator histories spill to a temporary file.

Browse Lobbies lists compatible rooms without taking a seat. Room codes are
visible to compatible browsers. In updated clients, **Enter** joins or queues,
**S** spectates and **R** refreshes the list. Quick Match pairs players in
automatically created rooms. A player who joins after a result waits for the
next game. If play stalls or one player never confirms the result, the room
returns to the lobby so connected players can try again.

Auto mode uses TLS except for `127.0.0.1`. Press **F3** on the connection
screen to require TLS on loopback or explicitly select unencrypted Trusted LAN
mode for a private IPv4 host. Never forward a LAN-only listener to the Internet.
Use the updated client on every machine.

## Options

```text
--bind ADDRESS   Listen address, default 127.0.0.1
--port PORT      TCP port, default 24517 (0 chooses a free port)
--max-rooms N    Maximum lobbies, default 32
--timeout N      Legacy relay timeout in seconds, default 30
--cert PATH      PEM full chain (or HOST_TLS_CERT)
--key PATH       PEM private key (or HOST_TLS_KEY)
--max-connections N  Active clients including browsers, default 384
--allow-insecure-lan  Plaintext on private IPv4 only, incompatible with TLS
--version       Print the host version
--help          Show usage
```

Legacy relay protocols 1 and 2 and the game's lobby protocol 3 are supported.
Steam identity, invitations, rankings and retail Skullgirls interoperability
are not provided. This server relays inputs; rollback simulation runs in the
game clients, not on the host.

## Development and builds

```sh
python3 -m unittest discover -s tests -v
python3 -m pip install -r requirements-build.txt
python3 tools/build.py
python3 tools/smoke_bundle.py --executable build/bundle/skullgirls-rough-cut-host/skullgirls-rough-cut-host
```

On Windows use `python` and append `.exe` to the executable path. Packaging
produces the native archive in `dist/`. Linux binaries must be built on Linux;
Windows binaries must be built on Windows. GitHub Actions tests both platforms,
builds both packages, runs live packaged-host tests, and publishes them together
when a version tag is pushed. `SHA256SUMS.txt` accompanies release downloads.

Host source was extracted from the Rough Cut development host. Protocol tests
cover pairing, framing, invalid inputs, compatibility, lobbies, queues, chat,
spectator history, results, rematches and clean shutdown without game assets.

[License](LICENSE) · [Third-party notices](NOTICE.md) · [Protocol reference](docs/protocol.md)
