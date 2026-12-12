"""Console entry point shared by the Linux and Windows builds."""
import argparse
import asyncio
import signal
import sys
from . import __version__
from .relay import Host


def parser():
    args = argparse.ArgumentParser(description='Standalone multiplayer lobby/relay for Skullgirls: Rough Cut.')
    args.add_argument('--version', action='version', version=f'Rough Cut Host {__version__}')
    args.add_argument('--bind', default='127.0.0.1', help='listen address (default: localhost; use 0.0.0.0 for LAN)')
    args.add_argument('--port', type=int, default=24517, help='TCP port (default: 24517; 0 selects a free port)')
    args.add_argument('--timeout', type=float, default=30, help='legacy relay idle/partner timeout in seconds')
    args.add_argument('--max-rooms', type=int, default=32, help='maximum lobbies (default: 32)')
    return args


async def serve(options):
    host = Host(options.timeout, options.max_rooms)
    stop = asyncio.Event()
    writers = set()
    handlers = set()

    async def connection(reader, writer):
        task = asyncio.current_task()
        writers.add(writer)
        handlers.add(task)
        try:
            await host.handle(reader, writer)
        finally:
            writers.discard(writer)
            handlers.discard(task)

    loop = asyncio.get_running_loop()
    installed = []
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
            installed.append(sig)
        except (NotImplementedError, RuntimeError):
            pass  # Windows console Ctrl+C is handled by asyncio.run/KeyboardInterrupt.
    server = None
    try:
        server = await asyncio.start_server(connection, options.bind, options.port, limit=4096)
        for sock in server.sockets:
            address = sock.getsockname()
            print(f'Skullgirls: Rough Cut Host {__version__} listening on {address[0]}:{address[1]}', flush=True)
        print('Relay protocols 1/2 and multiplayer lobbies 3 enabled. Stop with Ctrl+C.', flush=True)
        # The server context manager waits for clients on exit in Python 3.12+.
        # Close our tracked connections in finally before awaiting that exit.
        await stop.wait()
    finally:
        if server:
            server.close()
        for writer in tuple(writers):
            writer.close()
        if handlers:
            done, pending = await asyncio.wait(tuple(handlers), timeout=5)
            for task in pending:
                task.cancel()
            await asyncio.gather(*done, *pending, return_exceptions=True)
        if server:
            await server.wait_closed()
        for sig in installed:
            loop.remove_signal_handler(sig)
        print('Host stopped.', flush=True)


def main(argv=None):
    args = parser()
    options = args.parse_args(argv)
    if not 0 <= options.port <= 65535:
        args.error('--port must be 0..65535')
    if options.timeout <= 0 or options.max_rooms <= 0:
        args.error('--timeout and --max-rooms must be positive')
    try:
        asyncio.run(serve(options))
    except KeyboardInterrupt:
        return 0
    except OSError as error:
        print(f'Cannot start host: {error}', file=sys.stderr)
        return 1
    return 0
