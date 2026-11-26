"""DAT volumes holding unique replays displaced from Steam Downloads."""

import os
from pathlib import Path
import re
import tempfile

from .core import MAX_RECORDS, ReplayError, records
from .i18n import gettext as tr
from .review_csv import replay_identity


def archive_records(directory: Path, blocks: list[bytes], *, prefix='retiradas',
                    previous_volumes: int | None = None) -> list[str]:
    if not blocks:
        return []
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / '.archive.lock'
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ReplayError(tr('Otra operación está guardando las repeticiones retiradas.')) from exc

    try:
        os.close(descriptor)
        volumes = {}
        for path in directory.glob(f'{prefix}-*.dat'):
            match = re.fullmatch(rf'{re.escape(prefix)}-([0-9]{{6,}})\.dat', path.name)
            if match:
                volumes[int(match[1])] = path
        last = max(volumes, default=0)
        current = []
        seen = []
        recent_indices = sorted(volumes, reverse=True)
        if previous_volumes is not None:
            recent_indices = recent_indices[:previous_volumes + 1]
        for index in recent_indices:
            path = volumes[index]
            existing = records(path.read_bytes())
            if len(existing) > MAX_RECORDS and index != 0:
                raise ReplayError(tr('El DAT tiene más de 100 repeticiones: {path}').format(path=path))
            seen.append({replay_identity(block) for block in existing})
            if index == last and index != 0:
                current = existing

        additions = {}
        for block in blocks:
            additions.setdefault(replay_identity(block), block)

        written = []
        dirty = False
        for identity, block in additions.items():
            new_volume = not current or len(current) == MAX_RECORDS
            window = seen
            if new_volume and previous_volumes is not None:
                window = seen[:previous_volumes]
            if any(identity in identities for identities in window):
                continue
            if new_volume:
                if dirty:
                    target = directory / f'{prefix}-{last:06d}.dat'
                    write_volume(target, current)
                    written.append(str(target.resolve()))
                last += 1
                current = []
                seen = [set(), *window]
            current.append(block)
            seen[0].add(identity)
            dirty = True
        if dirty:
            target = directory / f'{prefix}-{last:06d}.dat'
            write_volume(target, current)
            written.append(str(target.resolve()))
        return written
    finally:
        lock.unlink(missing_ok=True)


def prepare_downloads_backup(directory: Path, original: bytes, added: list[bytes]) -> list[str]:
    directory.mkdir(parents=True, exist_ok=True)
    initial = directory / 'respaldo-000000.dat'
    pending = directory / '.primera-incorporacion.dat'
    if not initial.exists():
        write_volume(initial, records(original))
        write_volume(pending, added)
        return [str(initial.resolve())]

    first_batch = records(pending.read_bytes()) if pending.exists() else []
    written = archive_records(directory, first_batch + added, prefix='respaldo', previous_volumes=5)
    pending.unlink(missing_ok=True)
    return written


def write_volume(target: Path, blocks: list[bytes]) -> None:
    data = b''.join(blocks)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.retiradas-', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        if temporary.read_bytes() != data:
            raise ReplayError(tr('No se pudo verificar el DAT de repeticiones retiradas.'))
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
