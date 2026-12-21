"""Ephemeral loopback identity for integration tests. Never install it globally."""
from pathlib import Path
import os
import shutil
import subprocess


def certificate(directory):
    openssl = shutil.which('openssl')
    if not openssl and os.name == 'nt':
        for base in ('ProgramFiles', 'ProgramFiles(x86)'):
            candidate = Path(os.environ.get(base, '')) / 'Git/usr/bin/openssl.exe'
            if candidate.is_file():
                openssl = str(candidate)
                break
    if not openssl:
        raise RuntimeError('Install the OpenSSL CLI to run TLS integration tests.')
    cert, key = (Path(directory) / name for name in ('localhost.pem', 'key.pem'))
    subprocess.run([openssl, 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                    '-days', '1', '-subj', '/CN=localhost', '-addext', 'subjectAltName=DNS:localhost',
                    '-keyout', str(key), '-out', str(cert)], check=True, capture_output=True)
    return str(cert), str(key)
