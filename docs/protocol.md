# Protocol compatibility

The host accepts the same 64-byte `SGTH` hello as the Rough Cut development host:
`<4sBB2x32s16s8x` in little-endian Python `struct` notation. It contains magic,
version, input delay, room code and compatibility label. Version 3 uses byte 6
for the connection role: create (1), join/queue (2), spectate (3), quick match (4),
or browse (5). The 16-byte `SGOK` welcome is `<4sBBBBII`.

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

The recovered peer packets inside kind 8 keep their original big-endian fields;
the lobby envelope is specific to Rough Cut. This host does not implement Steam
or provide retail-game interoperability.
