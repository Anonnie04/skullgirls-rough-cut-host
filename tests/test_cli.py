import asyncio
import os
from pathlib import Path
import re
import signal
import struct
import sys
import unittest
from rough_cut_host.relay import HELLO, WELCOME
from rough_cut_host.lobby import PROPOSAL, MATCH

ROOT = Path(__file__).resolve().parents[1]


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
            prefix = await asyncio.wait_for(self.reader.readexactly(4), 5)
            length, = struct.unpack('<I', prefix)
            self.messages.append(await asyncio.wait_for(self.reader.readexactly(length), 5))


class ProcessTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        executable = os.environ.get('ROUGH_CUT_TEST_EXECUTABLE')
        self.command = [executable] if executable else [sys.executable, str(ROOT/'run_host.py')]
        self.clients = []
        self.process = None

    async def asyncTearDown(self):
        for client in self.clients:
            client.writer.close()
        await asyncio.gather(*(c.writer.wait_closed() for c in self.clients), return_exceptions=True)
        if self.process and self.process.returncode is None:
            self.process.terminate()
            try:
                await asyncio.wait_for(self.process.communicate(), 10)
            except asyncio.TimeoutError:
                self.process.kill();await self.process.wait()

    async def test_help_version_and_invalid_options(self):
        for args, code, text in [(['--help'], 0, b'--bind'), (['--version'], 0, b'0.1.2'), (['--port', '65536'], 2, b'0..65535')]:
            process = await asyncio.create_subprocess_exec(*self.command, *args,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, error = await asyncio.wait_for(process.communicate(), 20)
            self.assertEqual(process.returncode, code)
            self.assertIn(text, out+error)

    async def start(self):
        self.process = await asyncio.create_subprocess_exec(*self.command, '--port', '0',
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        line = await asyncio.wait_for(self.process.stdout.readline(), 20)
        match = re.search(rb'listening on 127\.0\.0\.1:(\d+)', line)
        self.assertIsNotNone(match, repr(line))
        self.port = int(match.group(1))

    async def connect(self, role):
        reader, writer = await asyncio.open_connection('127.0.0.1', self.port)
        hello = bytearray(HELLO.pack(b'SGTH', 3, 0, b'PROCESS-TEST-ROOM-01', b'process-test'))
        hello[6] = role
        writer.write(hello);await writer.drain()
        welcome = WELCOME.unpack(await asyncio.wait_for(reader.readexactly(16), 5))
        self.assertEqual(welcome[-1], 3)
        client = Client(reader, writer);self.clients.append(client)
        return client

    async def test_live_lobby_relay_and_late_spectator(self):
        await self.start()
        a = await self.connect(1);b = await self.connect(2)
        proposal = PROPOSAL.pack(1, 9, 9, 9, 0, 0, 0, 2, 4, 6, b'TEST_STAGE', 99, 3, 1)
        await a.send(3, proposal);await b.send(3, proposal)
        await a.message(3);await a.message(3);await b.message(3);await b.message(3)
        await a.send(4, b'\1');await b.send(4, b'\1')
        match = await a.message(5);self.assertEqual(match, await b.message(5))
        self.assertEqual(len(match), MATCH.size+26)
        epoch, = struct.unpack_from('<I', match)
        await a.send(6, struct.pack('<I', epoch));await b.send(6, struct.pack('<I', epoch))
        await a.message(7);await b.message(7)
        data = struct.pack('<I', epoch)+bytes(range(11))
        await a.send(8, data);self.assertEqual(await b.message(8), data)
        for frame in range(3):
            await a.send(9, struct.pack('<II21s', epoch, frame, bytes(21)))
            await b.send(9, struct.pack('<II21s', epoch, frame, bytes(21)))
        spectator = await self.connect(3);self.assertEqual(await spectator.message(5), match)
        await spectator.send(6, struct.pack('<I', epoch));await spectator.message(7)
        history = await spectator.message(10)
        self.assertEqual(struct.unpack_from('<IIH', history), (epoch, 0, 3))
        self.assertEqual(history[10:], bytes(126))
        if sys.platform != 'win32':
            self.process.send_signal(signal.SIGTERM)
            out, error = await asyncio.wait_for(self.process.communicate(), 10)
            self.assertEqual(self.process.returncode, 0, error)
            self.assertIn(b'Host stopped.', out)
