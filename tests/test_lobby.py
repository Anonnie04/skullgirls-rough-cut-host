import asyncio
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).parents[1]))
from rough_cut_host.relay import Host, HELLO, WELCOME
from rough_cut_host.lobby import PROPOSAL, MATCH, STATE, InputHistory, Member


class Client:
    def __init__(self, reader, writer):
        self.reader, self.writer = reader, writer
        self.messages = []

    async def send(self, kind, data=b''):
        packet = bytes([kind])+data
        self.writer.write(struct.pack('<I', len(packet))+packet)
        await self.writer.drain()

    async def message(self, kind):
        while True:
            for i, packet in enumerate(self.messages):
                if packet[0] == kind:
                    return self.messages.pop(i)[1:]
            prefix = await asyncio.wait_for(self.reader.readexactly(4), 3)
            size, = struct.unpack('<I', prefix)
            self.messages.append(await asyncio.wait_for(self.reader.readexactly(size), 3))


class LobbyTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.host = Host()
        self.server = await asyncio.start_server(self.host.handle, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.clients = []

    async def asyncTearDown(self):
        for client in self.clients:
            client.writer.close()
        await asyncio.gather(*(c.writer.wait_closed() for c in self.clients), return_exceptions=True)
        self.server.close()
        await self.server.wait_closed()
        await asyncio.sleep(.05)

    async def connect(self, role, delay=0, key=b'LOBBY-TEST-ROOM-01', build=b'test-build', rejection=None):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        raw = bytearray(HELLO.pack(b'SGTH', 3, delay, key, build))
        raw[6] = role
        writer.write(raw)
        await writer.drain()
        welcome = WELCOME.unpack(await asyncio.wait_for(reader.readexactly(16), 3))
        client = Client(reader, writer)
        self.clients.append(client)
        if rejection is not None:
            self.assertEqual(welcome, (b'SGNO', rejection, 0, 0, 0, 0, 3))
            self.assertEqual(await asyncio.wait_for(reader.read(), 2), b'')
            return
        self.assertEqual((welcome[0], welcome[-1]), (b'SGOK', 3))
        client.welcome = welcome
        return client

    async def start_match(self):
        a = await self.connect(1)
        b = await self.connect(2, delay=2)
        proposal = PROPOSAL.pack(1, 9, 9, 9, 0, 0, 0, 2, 4, 6, b'TEST_STAGE', 99, 3, 1)
        await a.send(3, proposal)
        await b.send(3, proposal)
        # Wait for each proposal before readiness: changes reset both consents.
        await a.message(3); await a.message(3)
        await b.message(3); await b.message(3)
        await a.send(4, b'\1'); await b.send(4, b'\1')
        match = await a.message(5)
        self.assertEqual(match, await b.message(5))
        self.assertEqual(len(match), MATCH.size+26)
        epoch, = struct.unpack_from('<I', match)
        await a.send(6, struct.pack('<I', epoch))
        await b.send(6, struct.pack('<I', epoch))
        await a.message(7); await b.message(7)
        return a, b, epoch, match

    async def test_lobby_play_spectate_desync_cleanup(self):
        a, b, epoch, match = await self.start_match()
        peer = struct.pack('<I', epoch)+b'1234567'
        await a.send(8, peer)
        self.assertEqual(await b.message(8), peer)
        for frame in range(4):
            await a.send(9, struct.pack('<II21s', epoch, frame, bytes(21)))
            await b.send(9, struct.pack('<II21s', epoch, frame+2, bytes(21)))
        spectator = await self.connect(3)
        self.assertEqual(spectator.welcome[1], 255)
        self.assertEqual(await spectator.message(5), match)
        await spectator.send(6, struct.pack('<I', epoch))
        await spectator.message(7)
        data = await spectator.message(10)
        self.assertEqual(struct.unpack_from('<IIH', data), (epoch, 0, 4))
        self.assertEqual(data[10:], bytes(42*4))
        await a.send(11, struct.pack('<III', epoch, 0, 123))
        await b.send(11, struct.pack('<III', epoch, 0, 456))
        self.assertIn(b'Desync', await a.message(17))
        self.assertIn(b'Desync', await spectator.message(17))

    async def test_failed_drain_closes_client_without_writer_exception(self):
        for error in (ConnectionResetError(), asyncio.TimeoutError()):
            stream = Mock(spec=asyncio.StreamWriter)
            stream.drain.side_effect = error
            member = Member(None, stream, 0, 5)
            self.host.lobby.send(member, 15, bytes(4))
            await asyncio.wait_for(self.host.lobby.writer(member), 1)
            stream.close.assert_called_once_with()

    async def test_disconnect_promotes_challenger_and_restarts(self):
        a, b, epoch, _ = await self.start_match()
        challenger = await self.connect(2)
        self.assertEqual(challenger.welcome[1], 255)
        await challenger.message(5)
        # The queued client received the original lineup on joining.
        await challenger.message(3)
        await challenger.message(3)
        b.writer.transport.abort()
        for peer in (a, challenger):
            self.assertIn(b'disconnected', await peer.message(17))
            self.assertEqual((await peer.message(3))[0], 0)
        # A packet from the previous match may arrive after the seat change.
        await a.send(8, struct.pack('<I', epoch)+b'1234567')
        proposal = PROPOSAL.pack(1, 17, 9, 9, 0, 0, 0, 2, 4, 6, b'TEST_STAGE', 99, 3, 1)
        await challenger.send(3, proposal)
        for peer in (a, challenger):
            self.assertEqual(await peer.message(3), b'\1'+proposal)
            await peer.send(4, b'\1')
        match = await a.message(5)
        self.assertEqual(match, await challenger.message(5))
        self.assertNotEqual(match[:4], struct.pack('<I', epoch))
        for peer in (a, challenger):
            await peer.send(6, match[:4])
        for peer in (a, challenger):
            self.assertEqual(await peer.message(7), match[:4])
        packet = match[:4]+b'1234567'
        await challenger.send(8, packet)
        self.assertEqual(await a.message(8), packet)

    async def test_results_rematch_and_challenger_promotion(self):
        a, b, epoch, _ = await self.start_match()
        await a.send(4, b'\1')  # A rapid second Ready press after the start is harmless.
        await a.send(15, bytes(4))
        self.assertEqual(await a.message(15), bytes(4))
        challenger = await self.connect(2)
        self.assertEqual(challenger.welcome[1], 255)
        state = STATE.unpack(await challenger.message(1))
        self.assertEqual(state[9], 1)  # queue position
        result = struct.pack('<IIbB', epoch, 0, 0, 1)
        await a.send(12, result); await b.send(12, result)
        self.assertEqual(await a.message(12), result)
        await a.send(4, b'\1'); await b.send(4, b'\1')
        match = await a.message(5)
        next_epoch, = struct.unpack_from('<I', match)
        self.assertNotEqual(next_epoch, epoch)
        await b.message(5)
        await a.send(13, struct.pack('<I', next_epoch))
        await a.message(17)
        # Promotion state can follow several prior status updates.
        for _ in range(10):
            state = STATE.unpack(await challenger.message(1))
            if state[1] < 2:
                break
        self.assertEqual(state[1], 1)
        await a.send(6, struct.pack('<I', next_epoch))  # A cancelled load can finish late.
        await a.send(15, bytes(4))
        self.assertEqual(await a.message(15), bytes(4))

    async def test_browse_quick_match_and_chat(self):
        a = await self.connect(4)
        b = await self.connect(4)
        await a.send(2, b'ALICE')
        await a.send(14, b'HELLO')
        self.assertEqual(await b.message(14), b'ALICE: HELLO')
        browser = await self.connect(5)
        await browser.send(2, b'BROWSER')
        self.assertEqual(STATE.unpack(await browser.message(1))[2], 5)
        rooms = await browser.message(19)
        self.assertEqual(rooms[0], 1)
        self.assertTrue(rooms[1:33].rstrip(b'\0').startswith(b'quick_'))
        self.assertEqual(rooms[33], 2)
        a.writer.close()
        await b.message(17)

    async def test_incompatible_build_and_invalid_selection(self):
        a = await self.connect(1)
        await self.connect(2, build=b'other-build', rejection=4)
        b = await self.connect(2)
        await a.send(3, PROPOSAL.pack(1, 10, 9, 9, 0, 0, 0, 2, 4, 6, b'TEST_STAGE', 99, 3, 1))
        self.assertIn(b'Invalid fighter', await b.message(17))

    async def test_browser_never_joins_matching_room_code(self):
        await self.connect(1)
        room = next(iter(self.host.lobby.rooms.values()))
        for build, count in [(b'test-build', 1), (b'other-build', 0)]:
            browser = await self.connect(5, build=build)
            self.assertEqual(browser.welcome[1], 255)
            self.assertEqual((await browser.message(19))[0], count)
            await browser.send(19)
            self.assertEqual((await browser.message(19))[0], count)
        self.assertEqual(len(room.members), 1)
        self.assertEqual((await self.connect(2)).welcome[1], 1)

    async def test_quick_match_ignores_manual_room_prefix(self):
        await self.connect(1, key=b'quick_custom_room_1')
        self.assertEqual((await self.connect(4)).welcome[1], 0)
        self.assertEqual((await self.connect(4)).welcome[1], 1)
        self.assertEqual(len(self.host.lobby.rooms), 2)

    async def test_admission_reasons_and_reserved_player_seat(self):
        self.host.lobby.max_rooms = 1
        await self.connect(2, rejection=1)
        await self.connect(1)
        await self.connect(1, rejection=3)
        await self.connect(4, rejection=2)
        for _ in range(8):
            await self.connect(3)
        await self.connect(3, rejection=5)
        self.assertEqual((await self.connect(2)).welcome[1], 1)
        await self.connect(2, rejection=5)

    async def test_rotation_preserves_winner_and_ignores_duplicate_returns(self):
        a, b, epoch, _ = await self.start_match()
        await b.send(2, b'WINNER')
        await self.connect(2)
        await self.connect(2)
        result = struct.pack('<IIbB', epoch, 0, 1, 1)
        await a.send(12, result)
        await b.send(12, result)
        await b.message(12)
        late = await self.connect(3)
        await late.send(15, bytes(4))
        await late.message(15)
        self.assertFalse(any(p[0] == 5 for p in late.messages))
        for c in (b, a, b):
            await c.send(13, struct.pack('<I', epoch))
            await c.send(15, bytes(4))
            await c.message(15)
        await b.message(17)
        # The ping barrier above also collected all preceding state updates.
        state = [STATE.unpack(p[1:]) for p in b.messages if p[0] == 1][-1]
        self.assertNotEqual(state[0], epoch)
        self.assertEqual(state[1], 0)
        self.assertEqual(state[13].rstrip(b'\0'), b'WINNER')
        room = next(iter(self.host.lobby.rooms.values()))
        self.assertEqual(room.players[1], room.members[1])
        self.assertEqual(room.wins, [0, 0])
        self.assertEqual(len(room.members), 5)
        self.assertEqual(sum(p[0] == 17 for p in b.messages), 0)

    async def test_stalled_match_and_missing_result_recover_in_lobby(self):
        a, b, epoch, _ = await self.start_match()
        room = next(iter(self.host.lobby.rooms.values()))
        room.deadline = 0
        self.assertIn(b'inputs', await a.message(17))
        await b.message(17)
        await a.send(4, b'\1')
        await b.send(4, b'\1')
        match = await a.message(5)
        self.assertNotEqual(struct.unpack_from('<I', match)[0], epoch)
        for client in (a, b):
            await client.send(6, match[:4])
        await a.message(7)
        await a.send(12, match[:4]+struct.pack('<IbB', 0, 1, 1))
        await a.send(15, bytes(4))
        await a.message(15)
        room.deadline = 0
        self.assertIn(b'confirm', await b.message(17))
        self.assertEqual(room.phase, 0)
        self.assertEqual(len(room.players), 2)


class HistoryTest(unittest.TestCase):
    def test_control_budget_is_per_client_and_refills(self):
        client = Member(None, None, 0, 5, control_time=0)
        for _ in range(40):
            self.assertTrue(client.accept_control(0))
        self.assertFalse(client.accept_control(0))
        self.assertTrue(Member(None, None, 0, 5, control_time=0).accept_control(0))
        self.assertTrue(client.accept_control(.1))
        self.assertFalse(client.accept_control(.1))

    def test_disk_spill_seek_and_clear(self):
        history = InputHistory()
        try:
            for i in range(100000):
                history.append(bytes([i % 251])*42)
            self.assertEqual(len(history), 100000)
            self.assertEqual(history[99997:100000], [bytes([i % 251])*42 for i in range(99997, 100000)])
            history.clear()
            history.append(bytes(42))
            self.assertEqual(history[0:1], [bytes(42)])
        finally:
            history.close()


if __name__ == '__main__':
    unittest.main()
