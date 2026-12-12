#!/usr/bin/env python3
"""Run subprocess protocol tests against a built standalone executable."""
import argparse
import os
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--executable', required=True, type=Path)
    options = args.parse_args()
    binary = options.executable.resolve()
    if not binary.is_file():
        args.error(f'executable not found: {binary}')
    os.environ['ROUGH_CUT_TEST_EXECUTABLE'] = str(binary)
    suite = unittest.defaultTestLoader.discover(str(ROOT/'tests'), pattern='test_cli.py')
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
