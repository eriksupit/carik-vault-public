"""Run one Lane A command, optionally in a fresh --export export-a|export-b."""
import argparse
import io
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import zlib

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'work/build/.lane-a-sandbox'


def checked(path):
    real = Path(os.path.realpath(path))
    forbidden = ('/tmp', '/var', '/private/tmp', '/private/var', ROOT / '.agents/sessions')
    if (real != path or not real.is_relative_to(BASE)
            or any(real.is_relative_to(p) for p in forbidden)
            or '/.agents/sessions/' in str(real)
            or real == Path.home().resolve() or Path.home().resolve().is_relative_to(BASE)):
        raise SystemExit(f'Unsafe Lane A path: {real}')
    return str(real)


def main():
    print(os.path.realpath(sys.executable), sys.version.split()[0], zlib.ZLIB_VERSION,
          zlib.ZLIB_RUNTIME_VERSION, flush=True)
    if sys.version_info[:3] != (3, 14, 4) or zlib.ZLIB_VERSION != '1.2.12' or zlib.ZLIB_RUNTIME_VERSION != '1.2.12':
        raise SystemExit('Lane A requires Python 3.14.4 and compiled/runtime zlib 1.2.12')
    parser = argparse.ArgumentParser()
    parser.add_argument('--export', choices=('export-a', 'export-b'))
    parser.add_argument('command', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    if args.command[:1] != ['--'] or len(args.command) < 2:
        parser.error('expected -- COMMAND ...')
    checked(BASE)
    BASE.mkdir(mode=0o700)  # Refuse an existing workspace; never clean another run.
    try:
        env = {k: os.environ[k] for k in ('PATH', 'LANG', 'LC_ALL', 'TERM') if k in os.environ}
        for key, name in [('HOME', 'home'), ('TMPDIR', 'tmp'), ('EXPORTS', 'exports'), ('FIXTURES', 'fixtures')]:
            folder = BASE / name
            folder.mkdir()
            env[key] = checked(folder)
        env.update(TEMP=env['TMPDIR'], TMP=env['TMPDIR'], PYTHONDONTWRITEBYTECODE='1',
                   PYTHONNOUSERSITE='1', GIT_CONFIG_NOSYSTEM='1', GIT_CEILING_DIRECTORIES=checked(BASE))
        cwd = ROOT
        if args.export:
            archive = subprocess.check_output(['git', 'archive', 'HEAD'], cwd=ROOT, env=env)
            cwd = Path(env['EXPORTS']) / args.export
            cwd.mkdir()
            with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
                tar.extractall(checked(cwd), filter='data')
            probe = subprocess.run(['git', 'rev-parse', '--show-toplevel'], cwd=cwd, env=env, capture_output=True)
            if probe.returncode == 0 or b'not a git repository' not in probe.stderr.lower():
                raise SystemExit('Cannot verify no-Git export isolation')
        return subprocess.run(args.command[1:], cwd=cwd, env=env).returncode
    finally:
        shutil.rmtree(BASE)


if __name__ == '__main__':
    sys.exit(main())
