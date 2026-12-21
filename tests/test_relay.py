import asyncio
import struct
import unittest
from rough_cut_host.relay import Host, HELLO, WELCOME, FRAME


class RelayTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.host = Host(timeout=.2)
        self.server = await asyncio.start_server(self.host.handle, '127.0.0.1', 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.writers = []

    async def asyncTearDown(self):
        for writer in self.writers:
            writer.close()
        await asyncio.gather(*(w.wait_closed() for w in self.writers), return_exceptions=True)
        self.server.close()
        await self.server.wait_closed()
        await asyncio.sleep(.02)

    async def connect(self, version=1, build=b'test-build', delay=0):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        self.writers.append(writer)
        data = HELLO.pack(b'SGTH', version, delay, b'HOST-TEST-ROOM-01', build)
        writer.write(data[:7]);await writer.drain()
        writer.write(data[7:]);await writer.drain()
        return reader, writer

    async def read(self, reader, length):
        return await asyncio.wait_for(reader.readexactly(length), 3)

    async def test_frame_relay_and_cleanup(self):
        a, aw = await self.connect(delay=2)
        bad, _ = await self.connect(build=b'wrong-build')
        self.assertEqual(await asyncio.wait_for(bad.read(), 2), b'')
        b, bw = await self.connect(delay=3)
        wa = WELCOME.unpack(await self.read(a, 16));wb = WELCOME.unpack(await self.read(b, 16))
        self.assertEqual(wa[1:4], (0, 2, 3));self.assertEqual(wb[1:4], (1, 3, 2));self.assertEqual(wa[5], wb[5])
        packet = FRAME.pack(2, bytes(range(20))+b'\1')
        aw.write(packet[:3]);await aw.drain()
        aw.write(packet[3:]+FRAME.pack(3, bytes(21)));await aw.drain()
        self.assertEqual(await self.read(b, 50), packet+FRAME.pack(3, bytes(21)))
        bw.write(FRAME.pack(4, bytes(21)));await bw.drain()  # expected 3
        self.assertEqual(await asyncio.wait_for(a.read(), 2), b'')
        await asyncio.sleep(.02)
        self.assertEqual(self.host.rooms, {})

    async def test_packet_relay_and_bounds(self):
        a, aw = await self.connect(version=2)
        wrong, _ = await self.connect(version=1)
        self.assertEqual(await asyncio.wait_for(wrong.read(), 2), b'')
        b, bw = await self.connect(version=2)
        self.assertEqual(WELCOME.unpack(await self.read(a, 16))[-1], 2)
        await self.read(b, 16)
        packet = struct.pack('<I', 11)+bytes(range(11))
        aw.write(packet+packet);await aw.drain()
        self.assertEqual(await self.read(b, len(packet)*2), packet*2)
        bw.write(struct.pack('<I', 4136));await bw.drain()
        self.assertEqual(await asyncio.wait_for(a.read(), 2), b'')

    async def test_abandoned_waiting_room_released(self):
        self.host.timeout = 30
        _, writer = await self.connect()
        # A rejected second hello proves the first room has been registered.
        wrong, _ = await self.connect(build=b'wrong-build')
        self.assertEqual(await asyncio.wait_for(wrong.read(), 2), b'')
        self.assertEqual(len(self.host.rooms), 1)
        writer.close()
        await writer.wait_closed()
        async def released():
            while self.host.rooms:
                await asyncio.sleep(.02)
        await asyncio.wait_for(released(), 2)

    async def test_waiting_room_timeout(self):
        reader, _ = await self.connect()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b'')
        self.assertEqual(self.host.rooms, {})
