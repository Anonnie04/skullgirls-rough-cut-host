#!/usr/bin/env python3
"""Build a native, self-contained host archive on Linux or Windows."""
import argparse
import hashlib
import importlib.metadata
import platform
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def collect_licenses(destination):
    destination.mkdir(parents=True, exist_ok=True)
    python_license = next((p for p in (
        Path(sys.base_prefix)/'LICENSE.txt', Path(sys.base_prefix)/'LICENSE',
        Path(sys.base_prefix)/'lib'/f'python{sys.version_info.major}.{sys.version_info.minor}'/'LICENSE.txt',
    ) if p.is_file()), None)
    if python_license:
        shutil.copy2(python_license, destination/'PYTHON-LICENSE.txt')
    else:
        url = f'https://raw.githubusercontent.com/python/cpython/{sys.version_info.major}.{sys.version_info.minor}/LICENSE'
        with urllib.request.urlopen(url, timeout=30) as response:
            (destination/'PYTHON-LICENSE.txt').write_bytes(response.read())
    distribution = importlib.metadata.distribution('pyinstaller')
    copies = [p for p in distribution.files if p.name.lower() == 'copying.txt']
    if not copies:
        raise RuntimeError('PyInstaller license text is missing from the build environment')
    shutil.copy2(distribution.locate_file(copies[0]), destination/'PYINSTALLER-COPYING.txt')
    openssl_license = Path('/usr/share/doc/libssl3/copyright')
    if sys.platform == 'linux' and openssl_license.is_file():
        shutil.copy2(openssl_license, destination/'OpenSSL-copyright.txt')
        shutil.copy2('/usr/share/common-licenses/Apache-2.0', destination/'Apache-2.0.txt')


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--version', default='0.1.2')
    options = args.parse_args()
    version = options.version.removeprefix('v')
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:[-.][A-Za-z0-9.-]+)?', version):
        args.error('version must look like 0.1.2 or 0.1.2-dev')
    system = platform.system().lower()
    if system not in ('linux', 'windows') or platform.machine().lower() not in ('amd64', 'x86_64'):
        args.error('native releases currently target Linux and Windows x86-64; use Python source on other systems')
    build = ROOT/'build'
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean',
        '--name', 'skullgirls-rough-cut-host', '--onedir', '--console',
        '--distpath', str(build/'bundle'), '--workpath', str(build/'pyinstaller-work'),
        '--specpath', str(build/'spec'), str(ROOT/'run_host.py')], cwd=ROOT, check=True)
    bundle = build/'bundle/skullgirls-rough-cut-host'
    for name in ('README.md', 'LICENSE', 'NOTICE.md'):
        shutil.copy2(ROOT/name, bundle/name)
    shutil.copytree(ROOT/'docs', bundle/'docs', dirs_exist_ok=True)
    shutil.copytree(ROOT/'packaging', bundle/'packaging', dirs_exist_ok=True)
    (bundle/'VERSION.txt').write_text(version+'\n', encoding='utf-8')
    collect_licenses(bundle/'licenses')
    if system == 'linux':
        shutil.copy2(ROOT/'packaging/start-host.sh', bundle/'start-host.sh')
        (bundle/'start-host.sh').chmod(0o755)
    else:
        for name in ('Start Host.cmd', 'Start LAN Host.cmd'):
            shutil.copy2(ROOT/'packaging'/name, bundle/name)
    output = ROOT/'dist'
    output.mkdir(exist_ok=True)
    name = f'Skullgirls-Rough-Cut-Host-{system}-x86_64'
    if system == 'linux':
        archive = output/(name+'.tar.gz')
        with tarfile.open(archive, 'w:gz') as tar:
            tar.add(bundle, arcname=name)
    else:
        archive = output/(name+'.zip')
        with zipfile.ZipFile(archive, 'w', zipfile.ZIP_DEFLATED) as zip_file:
            for file in sorted(bundle.rglob('*')):
                if file.is_file():
                    zip_file.write(file, Path(name)/file.relative_to(bundle))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (output/f'SHA256SUMS-{system}.txt').write_text(f'{digest}  {archive.name}\n', encoding='utf-8')
    print(f'Built {archive} ({archive.stat().st_size:,} bytes)')


if __name__ == '__main__':
    main()
