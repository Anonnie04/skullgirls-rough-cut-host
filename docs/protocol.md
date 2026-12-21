# Protocol compatibility

On TLS listeners the TLS handshake precedes all game data. The minimum version
is TLS 1.2. There is no plaintext negotiation or fallback. The server certificate
identifies the relay, which reads and forwards game messages. Once connected,
all three protocols use the same wire layouts as on loopback. Handshakes have
an 8-second TLS deadline followed by 5 seconds for the application hello.
The connection limit applies after the TLS handshake. Lobby controls share
a per-client burst of 40 actions, refilling at 10 per second. The limiter
excludes real-time input, match synchronization, checksums and results.

The host accepts the same 64-byte `SGTH` hello as the Rough Cut development host:
`<4sBB2x32s16s8x` in little-endian Python `struct` notation. It contains magic,
version, input delay, room code and compatibility label. Version 3 uses byte 6
for the connection role: create (1), join/queue (2), spectate (3), quick match (4),
or browse (5). The 16-byte `SGOK` welcome is `<4sBBBBII`.

For a valid v3 request that cannot be admitted, the host sends a 16-byte
`SGNO` response (`<4sB7xI`, reason byte and version 3) before closing.
Reasons 1–5 mean missing room, host at capacity, duplicate room code,
incompatible client and full room, respectively. A malformed hello still
gets no response. Older clients treat `SGNO` as a failed handshake.
Browsers never enter a room and see up to 255 compatible rooms per response.
Only rooms created through Quick Match participate in automatic pairing.

Version 1 relays uint32 frame numbers followed by 21-byte inputs. Version 2
relays uint32 length-prefixed opaque recovered peer packets. Version 3 carries
uint32 length-prefixed lobby messages, each beginning with a one-byte kind.

| Kind | Meaning |
| --- | --- |
| 1 | Lobby state and seat assignment |
| 2 / 3 / 4 | Name / selection proposal / ready |
| 5 | Agreed match, including seed, teams, stage, rules and delays |
| 6 / 7 | Loaded acknowledgement / start barrier |
| 8 | Recovered peer packet with match epoch |
| 9 / 10 | Local input copy / confirmed spectator input pairs |
| 11 / 12 | Confirmed checksum / result |
| 13 / 14 / 15 | Return/rotate lobby / chat / heartbeat |
| 16 / 17 / 19 / 21 | Notice / stop match / room list / voice preferences |

Canonical fixed layouts are `TEAM`, `PROPOSAL`, `MATCH` and `STATE` in
`rough_cut_host/lobby.py`. Team records are 13 bytes, proposals are 81 bytes and
match agreements are 104 bytes. Epochs prevent in-flight messages from an old
match entering a rematch. Spectators replay agreed initial conditions plus
confirmed input; saved-state memory and game assets never pass through the host.

Seat changes advance the epoch so duplicate returns cannot skip challengers.
After a stop the host sends the new state and current player proposals and voice
preferences. Loading has a 90-second deadline, then the peer handshake and first
inputs have 35 seconds. Stalled input pairs or a missing second result return
the room to the lobby after 30 seconds, even if heartbeats continue.

The recovered peer packets inside kind 8 keep their original big-endian fields;
the lobby envelope is specific to Rough Cut. This host does not implement Steam
or provide retail-game interoperability.
