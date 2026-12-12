import asyncio
import importlib.util
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).parents[1]))
from rough_cut_host.relay import Host, HELLO, WELCOME
from rough_cut_host.lobby import PROPOSAL, MATCH, STATE, InputHistory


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

    async def connect(self, role, delay=0, key=b'LOBBY-TEST-ROOM-01', build=b'test-build'):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        raw = bytearray(HELLO.pack(b'SGTH', 3, delay, key, build))
        raw[6] = role
        writer.write(raw)
        await writer.drain()
        welcome = WELCOME.unpack(await asyncio.wait_for(reader.readexactly(16), 3))
        self.assertEqual(welcome[-1], 3)
        client = Client(reader, writer)
        self.clients.append(client)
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
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        raw = bytearray(HELLO.pack(b'SGTH', 3, 0, b'LOBBY-TEST-ROOM-01', b'other-build'));raw[6] = 2
        writer.write(raw);await writer.drain()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b'')
        writer.close();await writer.wait_closed()
        b = await self.connect(2)
        await a.send(3, PROPOSAL.pack(1, 10, 9, 9, 0, 0, 0, 2, 4, 6, b'TEST_STAGE', 99, 3, 1))
        self.assertIn(b'Invalid fighter', await b.message(17))


class HistoryTest(unittest.TestCase):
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
