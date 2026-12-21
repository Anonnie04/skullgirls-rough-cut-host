"""Shared policy for the local, private LAN and TLS relay listeners."""
import asyncio
import ipaddress
import os
import ssl
import sys


def add_listener_options(parser):
    parser.add_argument('--cert', default=os.environ.get('HOST_TLS_CERT'),
                        help='PEM server certificate with its intermediate chain')
    parser.add_argument('--key', default=os.environ.get('HOST_TLS_KEY'),
                        help='PEM private key for the certificate')
    parser.add_argument('--allow-insecure-lan', action='store_true',
                        help='allow unencrypted connections from private IPv4 networks')
    parser.add_argument('--max-connections', type=int, default=384,
                        help='maximum simultaneous relay clients, including browsers')


def tls_context(cert, key):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    # An unattended host must fail at startup instead of waiting for a prompt.
    context.load_cert_chain(cert, key, password=lambda: b'')
    return context


LAN = tuple(map(ipaddress.ip_network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))


def local_address(value, allow_lan):
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    return address.is_loopback or (allow_lan and any(address in network for network in LAN))


async def listen(options, handler):
    if options.max_connections < 1:
        raise ValueError('--max-connections must be positive')
    if bool(options.cert) != bool(options.key):
        raise ValueError('Supply both --cert and --key for TLS.')
    kwargs = {}
    if options.cert:
        if options.allow_insecure_lan:
            raise ValueError('TLS and --allow-insecure-lan are mutually exclusive.')
        kwargs.update(ssl=tls_context(options.cert, options.key), ssl_handshake_timeout=8)
        if sys.version_info >= (3, 11):
            kwargs['ssl_shutdown_timeout'] = 3
    elif not local_address(options.bind, options.allow_insecure_lan) and not (
            options.bind == '0.0.0.0' and options.allow_insecure_lan):
        raise ValueError('A network listener needs --cert and --key. For a trusted LAN only, use --allow-insecure-lan.')

    active = 0

    async def admit(reader, writer):
        nonlocal active
        peer = writer.get_extra_info('peername')
        if active >= options.max_connections or not peer or (
                not options.cert and not local_address(peer[0], options.allow_insecure_lan)):
            writer.close()
            return
        active += 1
        try:
            await handler(reader, writer)
        finally:
            active -= 1
            writer.close()

    return await asyncio.start_server(admit, options.bind, options.port, limit=4096, **kwargs)
