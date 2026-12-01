#!/usr/bin/python3
"""B6.9 part 4 (owner, 2026-12-01): the agent's apt packages survive a move to a new VM (B7.7).

`record` runs after every apt/dpkg run (an apt hook): the packages installed on purpose that the image didn't ship with,
and any extra package sources and signing keys the agent added, are saved on the data drive. `restore` runs at boot,
before the worker: on a VM that lacks any of those packages (a new VM on a newer image), the sources are put back and
the packages installed again. Neither ever stops apt or the worker: failures are reported by code only.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

STORE = Path('/srv/craxii-data/system/apt')
BASELINE = Path('/opt/craxii/guest/baseline-packages.list')
# Where apt keeps extra sources and keys (Docker's instructions use /etc/apt/keyrings).
SOURCES = [('sources.list.d', Path('/etc/apt/sources.list.d')), ('keyrings', Path('/etc/apt/keyrings')), ('trusted.gpg.d', Path('/etc/apt/trusted.gpg.d'))]
ENV = {'PATH': '/usr/sbin:/usr/bin:/sbin:/bin', 'LANG': 'C', 'LC_ALL': 'C', 'DEBIAN_FRONTEND': 'noninteractive'}
# Set for the apt runs of a restore, so the apt hook doesn't record a half-finished reinstall over the saved list.
RESTORING = 'CRAXII_AGENT_PACKAGES_RESTORING'
MAX_FILE = 1048576
MAX_PACKAGES = 2000
# A new VM has 30 minutes to sign in before the fleet replaces it (B7.5); the reinstall gets at most 15 of them.
BUDGET_SECONDS = 900
# A package that fails to reinstall on this many boots (it no longer exists, say) is dropped from the list.
MAX_TRIES = 3


def run(args, timeout):
    return subprocess.run(args, env=ENV, stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout, check=False)


def manual():
    out = run(['/usr/bin/apt-mark', 'showmanual'], 120)
    if out.returncode != 0:
        raise RuntimeError('apt_mark_failed')
    return {line.strip() for line in out.stdout.decode().splitlines() if line.strip()}


def write_atomic(path, data):
    fd, name = tempfile.mkstemp(prefix='.craxii-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.chmod(name, 0o600)
        os.replace(name, path)
    except BaseException:
        Path(name).unlink(missing_ok=True)
        raise


def record():
    # Only on a VM whose data drive is mounted (never on the image builder), and not during a restore.
    if not STORE.is_dir() or STORE.is_symlink() or os.environ.get(RESTORING):
        return
    baseline = set(BASELINE.read_text().split())
    installed = manual()
    # Packages a restore couldn't reinstall yet stay on the list until they are installed (the next boot retries).
    lines = (STORE / 'pending.list').read_text().splitlines() if (STORE / 'pending.list').is_file() else []
    counts = {line.partition(' ')[0]: line.partition(' ')[2] for line in lines if line.strip()}
    pending = set(counts) - installed
    packages = sorted((installed - baseline) | pending)[:MAX_PACKAGES]
    write_atomic(STORE / 'packages.list', ''.join(p + '\n' for p in packages).encode())
    if pending: write_atomic(STORE / 'pending.list', ''.join(f'{p} {counts[p] or 1}\n' for p in sorted(pending)).encode())
    else: (STORE / 'pending.list').unlink(missing_ok=True)
    for name, source in SOURCES:
        target = STORE / name
        target.mkdir(mode=0o700, exist_ok=True)
        present = {f.name for f in source.iterdir() if f.is_file() and not f.is_symlink()} if source.is_dir() else set()
        for file in source.iterdir() if source.is_dir() else []:
            if file.is_file() and not file.is_symlink() and file.stat().st_size <= MAX_FILE:
                write_atomic(target / file.name, file.read_bytes())
        # A source the agent removed is removed from the record too.
        for old in target.iterdir():
            if old.name not in present:
                old.unlink()


def restore():
    listed = STORE / 'packages.list'
    if not listed.is_file():
        return
    wanted = [p for p in listed.read_text().split() if p][:MAX_PACKAGES]
    installed = manual()
    missing = [p for p in wanted if p not in installed]
    if not missing:
        return
    # Sources and keys the image doesn't have come back first; nothing the image ships with is replaced.
    for name, source in SOURCES:
        saved = STORE / name
        if not saved.is_dir():
            continue
        source.mkdir(mode=0o755, parents=True, exist_ok=True)
        for file in saved.iterdir():
            if file.is_file() and not file.is_symlink() and not (source / file.name).exists():
                shutil.copyfile(file, source / file.name)
                os.chmod(source / file.name, 0o644)
    deadline = time.monotonic() + BUDGET_SECONDS
    left = lambda: max(1, int(deadline - time.monotonic()))
    install = ['/usr/bin/apt-get', 'install', '-y', '--no-install-recommends', '-o', 'Dpkg::Options::=--force-confold']
    ENV[RESTORING] = '1'
    run(['/usr/bin/apt-get', 'update'], min(300, left()))
    out = run([*install, *missing], left())
    attempted = set(missing)
    if out.returncode != 0:
        # Each missing package separately, so one that no longer exists doesn't hold back the rest.
        attempted = set()
        for package in missing:
            if time.monotonic() >= deadline:
                break
            attempted.add(package)
            run([*install, package], left())
    # What couldn't be reinstalled now is kept for the next boot (and kept on the list by `record`), each with the
    # number of boots it has failed on; after MAX_TRIES it is dropped from both lists.
    tries = {}
    if (STORE / 'pending.list').is_file():
        for line in (STORE / 'pending.list').read_text().splitlines():
            name, _, count = line.partition(' ')
            tries[name] = int(count) if count.isdigit() else 1
    still = sorted(set(missing) - manual())
    # A package the time limit kept from being tried isn't counted against.
    keep = {p: tries.get(p, 0) + (p in attempted) for p in still if tries.get(p, 0) + (p in attempted) < MAX_TRIES}
    dropped = set(still) - set(keep)
    if dropped:
        write_atomic(listed, ''.join(p + '\n' for p in wanted if p not in dropped).encode())
    if keep: write_atomic(STORE / 'pending.list', ''.join(f'{p} {n}\n' for p, n in sorted(keep.items())).encode())
    else: (STORE / 'pending.list').unlink(missing_ok=True)


def main():
    if os.geteuid() != 0 or sys.argv[1:] not in (['record'], ['restore']):
        print('agent_packages_refused', file=sys.stderr)
        return 1
    try:
        record() if sys.argv[1] == 'record' else restore()
    except BaseException as error:  # never stops apt or the worker
        print('agent_packages_failed', type(error).__name__, file=sys.stderr)
    return 0


if __name__ == '__main__':
    sys.exit(main())
