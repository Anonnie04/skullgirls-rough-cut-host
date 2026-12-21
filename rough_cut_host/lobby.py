"""Steam-free lobby/match service, multiplexed on relay protocol version 3."""
import asyncio
from collections import deque
from dataclasses import dataclass, field
import secrets
import struct
import time
import tempfile

TEAM = struct.Struct('<B3B3H3B')
PROPOSAL = struct.Struct('<B3B3H3B64sHBB')
MATCH = struct.Struct('<II2BHBB64s')
STATE = struct.Struct('<IBBBBBBBBBBHH24s24s')
VALID_FIGHTERS = {1, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20}
MAX_FRAMES = 0x7ffffffe


class InputHistory:
    """Seekable confirmed inputs; long matches spill to disk instead of growing RAM."""
    def __init__(self):
        self.file = tempfile.SpooledTemporaryFile(max_size=4*1024*1024)
        self.count = 0

    def __len__(self):
        return self.count

    def append(self, record):
        if len(record) != 42:
            raise ValueError('Invalid confirmed input pair')
        self.file.seek(self.count*42)
        self.file.write(record)
        self.count += 1

    def __getitem__(self, region):
        start, end, _ = region.indices(self.count)
        self.file.seek(start*42)
        data = self.file.read((end-start)*42)
        return [data[i:i+42] for i in range(0, len(data), 42)]

    def clear(self):
        self.file.seek(0)
        self.file.truncate(0)
        self.count = 0

    def close(self):
        self.file.close()


@dataclass(eq=False)
class Member:
    reader: object
    writer: object
    delay: int
    role: int
    name: bytes = b'Player'
    ready: bool = False
    loaded: bool = False
    proposal: bytes = b''
    voices: bytes = bytes(42)
    cursor: int = 0
    last_message: float = 0
    last_chat: float = 0
    control_credit: float = 40
    control_time: float = field(default_factory=time.monotonic)
    queue: object = field(default_factory=lambda: asyncio.Queue(maxsize=512))

    def accept_control(self, now):
        # Limit actions that fan out to the room without throttling gameplay.
        self.control_credit = min(40, self.control_credit + (now-self.control_time)*10)
        self.control_time = now
        if self.control_credit < 1:
            return False
        self.control_credit -= 1
        return True


@dataclass
class Room:
    key: bytes
    build: bytes
    quick: bool = False
    members: list = field(default_factory=list)
    players: list = field(default_factory=list)
    epoch: int = 0
    phase: int = 0
    match: bytes = b''
    inputs: list = field(default_factory=lambda: [deque(), deque()])
    input_next: list = field(default_factory=lambda: [0, 0])
    history: object = field(default_factory=InputHistory)
    checksums: dict = field(default_factory=dict)
    results: dict = field(default_factory=dict)
    wins: list = field(default_factory=lambda: [0, 0])
    last_winner: int = -1
    deadline: float = 0


class LobbyHost:
    def __init__(self, max_rooms=32):
        self.rooms = {}
        self.max_rooms = max_rooms
        self.next_epoch = secrets.randbelow(0x7fffffff)

    def send(self, member, kind, payload=b''):
        try:
            member.queue.put_nowait(bytes([kind]) + payload)
        except asyncio.QueueFull:
            member.writer.close()  # Slow spectator never holds up a player.

    def broadcast(self, room, kind, payload=b''):
        for member in room.members:
            self.send(member, kind, payload)

    def state(self, room):
        players = room.players + [None] * (2-len(room.players))
        queued = [m for m in room.members if m.role != 3 and m not in room.players]
        for member in room.members:
            side = room.players.index(member) if member in room.players else 255
            self.send(member, 1, STATE.pack(room.epoch, side, member.role, room.phase,
                int(bool(players[0] and players[0].ready)), int(bool(players[1] and players[1].ready)),
                players[0].delay if players[0] else 0, players[1].delay if players[1] else 0,
                len(room.members)-len(room.players), queued.index(member)+1 if member in queued else 0,
                len(room.players), *room.wins,
                players[0].name if players[0] else b'Waiting for player', players[1].name if players[1] else b'Waiting for player'))

    def stop(self, room, reason):
        room.phase = 0
        room.results.clear()
        room.checksums.clear()
        room.inputs = [deque(), deque()]
        room.history.clear()
        room.match = b''
        room.last_winner = -1
        for m in room.members:
            m.ready = m.loaded = False
        self.broadcast(room, 17, reason.encode('utf-8')[:240])
        self.state(room)
        for member in room.members:
            self.send_selections(room, member)

    def send_selections(self, room, member):
        for i, player in enumerate(room.players):
            if player.proposal:
                self.send(member, 3, bytes([i])+player.proposal)
            self.send(member, 21, bytes([i])+player.voices)

    def change_players(self, room, departing, reason, requeue=False):
        # Publish only the final seat assignment. Two returns for the same match
        # must not rotate two challengers or disconnect the newly queued player.
        room.players.remove(departing)
        if requeue:
            departing.proposal = b''
            departing.voices = bytes(42)
            room.members.append(departing)
        self.promote(room)
        room.wins = [0, 0]
        room.epoch = self.new_epoch()
        self.stop(room, reason)

    def promote(self, room):
        for m in room.members:
            if len(room.players) == 2:
                break
            if m.role != 3 and m not in room.players:
                room.players.append(m)
                m.ready = False

    def list_rooms(self, member, build):
        # Protocol 3 has a one-byte listing count, even on larger servers.
        rows = [r for r in self.rooms.values() if r.build == build][:255]
        payload = bytes([len(rows)])
        for room in rows:
            payload += struct.pack('<32sBBB', room.key, len(room.players), len(room.members)-len(room.players), room.phase)
        self.send(member, 19, payload)

    def new_epoch(self):
        self.next_epoch = (self.next_epoch+1) & 0xffffffff
        return self.next_epoch

    def start(self, room):
        room.epoch = self.new_epoch()
        room.last_winner = -1
        room.phase = 1
        host = PROPOSAL.unpack(room.players[0].proposal)
        # Player one controls stage/rules. Both players inspect before readying.
        room.match = MATCH.pack(room.epoch, secrets.randbits(32), *(p.delay for p in room.players),
                                host[11], host[12], host[13], host[10])
        room.match += b''.join(p.proposal[:TEAM.size] for p in room.players)
        room.inputs = [deque([bytes(21)] * p.delay) for p in room.players]
        room.input_next = [p.delay for p in room.players]
        room.history.clear()
        room.checksums.clear()
        room.results.clear()
        room.deadline = time.monotonic()+90
        for m in room.members:
            m.loaded = False
            m.cursor = 0
        self.broadcast(room, 5, room.match)
        self.state(room)

    @staticmethod
    def validate_proposal(data):
        if len(data) != PROPOSAL.size:
            raise ValueError('Bad team selection')
        p = PROPOSAL.unpack(data)
        if not 1 <= p[0] <= 3 or any(f not in VALID_FIGHTERS for f in p[1:1+p[0]]):
            raise ValueError('Invalid fighter')
        if any(c > 4095 for c in p[4:7]):
            raise ValueError('Invalid palette')
        if any(a > 8 for a in p[7:10]):
            raise ValueError('Invalid assist')
        stage = p[10].rstrip(b'\0')
        if not stage or any(c not in b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-. ' for c in stage):
            raise ValueError('Invalid stage')
        if p[11] > 999 or p[12] not in (1, 3, 5, 7) or p[13] not in (1, 3, 5, 7):
            raise ValueError('Invalid rules')

    def spectators(self, room):
        for m in room.members:
            if m in room.players or not m.loaded:
                continue
            # Send a bounded batch per service tick, then resume from its cursor.
            end = min(len(room.history), m.cursor+120)
            if end > m.cursor and m.queue.qsize() < 32:
                self.send(m, 10, struct.pack('<IIH', room.epoch, m.cursor, end-m.cursor)
                          + b''.join(room.history[m.cursor:end]))
                m.cursor = end

    def message(self, room, m, packet):
        kind, data = packet[0], packet[1:]
        playing = m in room.players
        side = room.players.index(m) if playing else 255
        # Reliable packets already in flight can outlive the result/lobby transition.
        if kind in (8, 9, 11, 12) and len(data) >= 4:
            if data[:4] != struct.pack('<I', room.epoch) or room.phase != 2:
                return
        if kind == 2:
            if not 1 <= len(data) <= 24 or any(c < 32 or c > 126 for c in data):
                raise ValueError('Invalid player name')
            m.name = data
            self.state(room)
        elif kind == 3:
            if not playing or room.phase in (1, 2):
                raise ValueError('Team selection is locked')
            self.validate_proposal(data)
            m.proposal = data
            # A change invalidates both consents, including host rules/stage changes.
            for p in room.players:
                p.ready = False
            self.broadcast(room, 3, bytes([side])+data)
            self.state(room)
        elif kind == 4:
            if len(data) != 1 or data[0] > 1 or not playing:
                raise ValueError('Cannot ready in this state')
            if room.phase in (1, 2):
                return  # A double press can already be queued when a match starts.
            if data[0] and not m.proposal:
                raise ValueError('Choose your team first')
            m.ready = bool(data[0])
            self.state(room)
            if len(room.players) == 2 and all(p.ready and p.proposal for p in room.players):
                self.start(room)
        elif kind == 6:
            if len(data) != 4:
                raise ValueError('Invalid load acknowledgement')
            if data != struct.pack('<I', room.epoch) or room.phase == 0:
                return  # Loading can finish after another player has cancelled.
            m.loaded = True
            if room.phase == 1 and len(room.players) == 2 and all(p.loaded for p in room.players):
                room.phase = 2
                room.deadline = time.monotonic()+35  # Includes the peer handshake.
                self.broadcast(room, 7, struct.pack('<I', room.epoch))
                self.state(room)
            elif not playing and room.phase in (2, 3):
                self.send(m, 7, struct.pack('<I', room.epoch))
        elif kind == 8:
            if not playing or room.phase != 2 or len(data) < 11 or len(data) > 4139 or data[:4] != struct.pack('<I', room.epoch):
                raise ValueError('Invalid peer packet')
            self.send(room.players[1-side], 8, data)
        elif kind == 9:
            if not playing or room.phase != 2 or len(data) != 29:
                raise ValueError('Invalid input stream')
            epoch, frame = struct.unpack_from('<II', data)
            if epoch != room.epoch or frame != room.input_next[side] or data[-1] > 1 or frame >= MAX_FRAMES:
                raise ValueError('Stale or nonconsecutive input')
            # The prediction window bounds how far one side can run ahead.
            if frame > room.input_next[1-side]+128:
                raise ValueError('Input exceeds peer window')
            room.inputs[side].append(data[8:])
            room.input_next[side] += 1
            while room.inputs[0] and room.inputs[1]:
                room.history.append(room.inputs[0].popleft()+room.inputs[1].popleft())
                if not room.results:
                    room.deadline = time.monotonic()+30
            self.spectators(room)
        elif kind == 11:
            if not playing or room.phase != 2 or len(data) != 12:
                raise ValueError('Invalid checksum')
            epoch, frame, checksum = struct.unpack('<III', data)
            # A peer packet on the other TCP stream can arrive before that peer's
            # spectator copy. Validate against the sender's ordered input stream;
            # two reports imply both streams have reached the checksum frame.
            if epoch != room.epoch or frame > room.input_next[side] or frame % 60:
                raise ValueError('Checksum is not confirmed')
            values = room.checksums.setdefault(frame, {})
            if side in values and values[side] != checksum:
                raise ValueError('Conflicting checksum')
            values[side] = checksum
            if len(values) == 2:
                if values[0] != values[1]:
                    self.stop(room, f'Desync detected at frame {frame}; return to lobby.')
                room.checksums.pop(frame, None)
            if len(room.checksums) > 128:
                self.stop(room, 'Peer stopped confirming checksums.')
        elif kind == 12:
            if not playing or room.phase != 2 or len(data) != 10:
                raise ValueError('Invalid result')
            epoch, frame, winner, match_over = struct.unpack('<IIbB', data)
            if epoch != room.epoch or frame > room.input_next[side] or winner not in (-1, 0, 1) or match_over > 1:
                raise ValueError('Unconfirmed result')
            result = (frame, winner, match_over)
            if side in room.results:
                if room.results[side] != result:
                    self.stop(room, 'Conflicting match results from one player.')
                return
            if not room.results:
                room.deadline = time.monotonic()+30
            room.results[side] = result
            if len(room.results) == 2:
                if room.results[0] != room.results[1]:
                    self.stop(room, 'Peers disagree on the match result.')
                    return
                room.phase = 3
                room.last_winner = winner
                if winner >= 0 and match_over:
                    room.wins[winner] = min(65535, room.wins[winner]+1)
                for p in room.players:
                    p.ready = False
                self.broadcast(room, 12, data)
                self.state(room)
        elif kind == 13:
            if len(data) != 4:
                raise ValueError('Invalid lobby request')
            if data != struct.pack('<I', room.epoch) or not playing:
                return
            # Winner stays; a waiting challenger replaces the loser on lobby return.
            if len(room.players) == 2:
                queued = [p for p in room.members if p.role != 3 and p not in room.players]
                if queued:
                    old = room.players[1-room.last_winner if room.last_winner>=0 else 1]
                    room.members.remove(old)
                    self.change_players(room, old, 'Next challenger joined.', requeue=True)
                    return
            self.stop(room, 'Returned to lobby.')
        elif kind == 14:
            now = time.monotonic()
            if not 1 <= len(data) <= 160 or any(c < 32 or c > 126 for c in data):
                raise ValueError('Invalid chat text')
            if now-m.last_chat >= .5:
                self.broadcast(room, 14, m.name+b': '+data)
                m.last_chat = now
        elif kind == 15:
            if len(data) != 4:
                raise ValueError('Invalid ping')
            self.send(m, 15, data)
        elif kind == 19:
            self.list_rooms(m, room.build)
        elif kind == 21:
            if not playing or len(data) != 42 or any(data[i] > 1 for i in range(0, 42, 2)):
                raise ValueError('Invalid voice preferences')
            m.voices = data
            self.broadcast(room, 21, bytes([side])+data)
        else:
            raise ValueError('Unknown lobby message')

    async def writer(self, m):
        try:
            while True:
                packet = await m.queue.get()
                m.writer.write(struct.pack('<I', len(packet))+packet)
                await asyncio.wait_for(m.writer.drain(), 5)
        except (OSError, asyncio.TimeoutError):
            # A reset can race with cancellation during shutdown. Close just
            # this stream so the reader wakes up and releases the lobby seat.
            m.writer.close()

    @staticmethod
    async def reject(writer, code):
        # Same length as the welcome. Older clients reject the non-SGOK magic.
        writer.write(struct.pack('<4sB7xI', b'SGNO', code, 3))
        await asyncio.wait_for(writer.drain(), 5)

    def check_deadline(self, room):
        if room.phase in (1, 2) and time.monotonic() > room.deadline:
            if room.phase == 1:
                reason = 'Match loading timed out.'
            elif room.results:
                reason = 'Opponent did not confirm the match result.'
            else:
                reason = 'Match stopped receiving inputs.'
            self.stop(room, reason)

    async def handle(self, reader, writer, raw):
        _, _, delay, key, build = struct.unpack('<4sBB2x32s16s8x', raw)
        role = raw[6]
        room = None
        member = None
        writer_task = None
        reason = 'Opponent disconnected.'
        try:
            token = key.rstrip(b'\0')
            if (delay >= 36 or role not in (1, 2, 3, 4, 5) or raw[7] or raw[56:] != bytes(8)
                    or not build.rstrip(b'\0') or len(token) < 16
                    or any(c not in b'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-' for c in token)):
                return
            if role != 5:
                if role == 4:
                    room = next((r for r in self.rooms.values()
                                 if r.quick and r.build == build and len(r.players) < 2), None)
                    if room is None:
                        key = (b'quick_'+secrets.token_hex(12).encode()).ljust(32, b'\0')
                else:
                    room = self.rooms.get(key)
                if room is None:
                    if role not in (1, 4):
                        return await self.reject(writer, 1)
                    if len(self.rooms) >= self.max_rooms:
                        return await self.reject(writer, 2)
                    room = Room(key, build, quick=role == 4)
                    self.rooms[key] = room
                elif role == 1:
                    return await self.reject(writer, 3)
                elif room.build != build:
                    return await self.reject(writer, 4)
                elif (role == 3 or len(room.players) == 2) and len(room.members)-len(room.players) >= 8:
                    return await self.reject(writer, 5)
            member = Member(reader, writer, delay, role, last_message=time.monotonic())
            if room:
                room.members.append(member)
                self.promote(room)
            side = room.players.index(member) if room and member in room.players else 255
            writer.write(struct.pack('<4sBBBBII', b'SGOK', side, delay, 0, 0, 0, 3))
            writer_task = asyncio.create_task(self.writer(member))
            if room:
                self.state(room)
                self.send_selections(room, member)
                # New arrivals after the result wait for the next match.
                if room.phase in (1, 2):
                    self.send(member, 5, room.match)
            else:
                self.send(member, 1, STATE.pack(0, 255, 5, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, b'', b''))
                self.list_rooms(member, build)
            while True:
                if writer_task.done():
                    writer_task.result()
                    return
                if room:
                    self.check_deadline(room)
                    self.spectators(room)
                try:
                    prefix = await asyncio.wait_for(reader.readexactly(4), .1)
                except asyncio.TimeoutError:
                    if writer.is_closing():
                        return
                    if time.monotonic()-member.last_message > 30:
                        reason = 'Opponent connection timed out.'
                        return
                    continue
                length, = struct.unpack('<I', prefix)
                if not 1 <= length <= 65536:
                    return
                packet = await asyncio.wait_for(reader.readexactly(length), 5)
                member.last_message = time.monotonic()
                if packet[0] in (2, 3, 4, 13, 14, 15, 19, 21) and not member.accept_control(member.last_message):
                    raise ValueError('Too many lobby actions')
                if room:
                    self.message(room, member, packet)
                elif packet[0] == 19:
                    self.list_rooms(member, build)
                elif packet[0] == 15 and len(packet) == 5:
                    self.send(member, 15, packet[1:])
                elif packet[0] == 2 and 1 < len(packet) <= 25:
                    member.name = packet[1:]
                else:
                    return
        except (ValueError, struct.error) as error:
            reason = 'Invalid player data: '+str(error)[:120]
        except (asyncio.TimeoutError, asyncio.IncompleteReadError, ConnectionError, OSError):
            pass
        finally:
            if room and member in room.members:
                room.members.remove(member)
                if member in room.players:
                    self.change_players(room, member, reason)
                elif room.members:
                    self.state(room)
                if not room.members:
                    self.rooms.pop(room.key, None)
                    room.history.close()
            writer.close()
            if writer_task:
                writer_task.cancel()
                await asyncio.gather(writer_task, return_exceptions=True)
