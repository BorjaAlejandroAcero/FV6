"""Formato observado en el informe técnico v1.0; sin interpretación especulativa."""
from __future__ import annotations
from .i18n import gettext as tr

import hashlib
import json
import os
import struct
from pathlib import Path
import tempfile
from datetime import datetime, timezone
import uuid
import zipfile

from .metadata import extract_players, validate_players, refresh_characters, enrich_metadata, extract_played_at

from .games import DEFAULT_GAME, UNKNOWN_GAME_BUILD, enrich_replay

MAX_RECORD_SIZE = 1024 * 1024
RECORD_MAGIC = bytes.fromhex("c80e00802007000060010000e00e000000160000")
MAX_RECORDS = DEFAULT_GAME.max_records


class ReplayError(ValueError):
    pass


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def records(data: bytes) -> list[bytes]:
    if not data:
        raise ReplayError(tr('El archivo está vacío.'))
    result = []
    offset = 0
    while offset < len(data):
        if len(data) - offset < 28:
            raise ReplayError(tr('Cabecera truncada en {value0}.').format(value0=offset))
        size = struct.unpack_from("<I", data, offset)[0] + 8
        if not 28 <= size <= MAX_RECORD_SIZE or offset + size > len(data):
            raise ReplayError(tr('Longitud de registro inválida en {value0}.').format(value0=offset))
        if data[offset + 8:offset + 28] != RECORD_MAGIC:
            raise ReplayError(tr('Firma de registro desconocida en {value0}.').format(value0=offset))
        result.append(data[offset:offset + size])
        offset += size
    return result


def listing(path: Path) -> list[dict]:
    from .stages import extract_stage
    seen: set[str] = set()
    result = []
    offset = 0
    for index, block in enumerate(records(path.read_bytes())):
        digest = sha256(block)
        result.append(dict(index=index, offset=offset, recordSize=len(block),
                           sha256=digest, duplicate=digest in seen,
                           players=extract_players(block), playedAt=extract_played_at(block),
                           stage=extract_stage(block)))
        seen.add(digest)
        offset += len(block)
    return result


def read_package(path: Path) -> tuple[dict, bytes]:
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) != 2 or {e.filename for e in entries} != {"manifest.json", "replay.bin"}:
                raise ReplayError(tr('El paquete debe contener solo manifest.json y replay.bin.'))
            if archive.getinfo("manifest.json").file_size > 65536:
                raise ReplayError(tr('Manifiesto demasiado grande.'))
            if not 28 <= archive.getinfo("replay.bin").file_size <= MAX_RECORD_SIZE:
                raise ReplayError(tr('Tamaño de replay.bin incorrecto.'))
            manifest = json.loads(archive.read("manifest.json"))
            block = archive.read("replay.bin")
    except (zipfile.BadZipFile, UnicodeError, json.JSONDecodeError, RuntimeError, NotImplementedError) as exc:
        raise ReplayError(tr('Paquete ilegible: {value0}').format(value0=exc)) from exc
    if not isinstance(manifest, dict):
        raise ReplayError(tr('El manifiesto debe ser un objeto JSON.'))
    if (manifest.get("format") != "vf5ws-replay"
            or type(manifest.get("formatVersion")) is not int
            or manifest["formatVersion"] != 1
            or type(manifest.get("recordSize")) is not int
            or manifest["recordSize"] != len(block)):
        raise ReplayError(tr('Formato o versión de paquete no compatible.'))
    if len(records(block)) != 1:
        raise ReplayError(tr('El paquete debe contener exactamente un registro.'))
    if manifest.get("sha256") != sha256(block):
        raise ReplayError(tr('SHA-256 de replay.bin incorrecto.'))
    if not isinstance(manifest.get("gameBuild"), str) or not manifest["gameBuild"].strip():
        raise ReplayError(tr('Falta gameBuild.'))
    source = manifest.get("source")
    if not isinstance(source, dict) or source.get("appId") != 3112260 or source.get("platform") != "Steam":
        raise ReplayError(tr('Origen del paquete no compatible.'))
    validate_players(manifest.get("players", []))
    return enrich_replay(manifest, block), block


def export_replay(source: Path, index: int, output: Path, game_build: str) -> dict:
    blocks = records(source.read_bytes())
    if not 0 <= index < len(blocks):
        raise ReplayError(tr('Índice fuera de rango (el primer bloque es 0).'))
    if not game_build.strip():
        raise ReplayError(tr('Indica la versión observada del juego.'))
    block = blocks[index]
    manifest = dict(format=DEFAULT_GAME.replay_format, formatVersion=1, gameBuild=game_build,
                    gameId=DEFAULT_GAME.id,
                    recordSize=len(block), sha256=sha256(block), players=extract_players(block),
                    storedEpoch=None, displayTime=None, probableRoundCount=None,
                    source=dict(appId=DEFAULT_GAME.app_id, platform=DEFAULT_GAME.platform, physicalIndex=index,
                                offset=sum(map(len, blocks[:index])),
                                compatibility="Traslado ol → dl probado en una cuenta Windows/Steam 1.12; entre cuentas sin validar."))
    manifest = enrich_replay(manifest, block)
    # Construir y verificar antes de publicar; no sobrescribir paquetes existentes.
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        temporary = Path(folder) / "package.vf5wsr"
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            archive.writestr("replay.bin", block)
        read_package(temporary)
        with output.open("xb") as stream:
            stream.write(temporary.read_bytes())
            stream.flush()
            os.fsync(stream.fileno())
    return manifest


def import_replay(package: Path, target: Path, game_build: str, *, game_closed: bool = False,
                  dry_run: bool = False) -> dict:
    manifest, block = read_package(package)
    return import_entries([(manifest, block)], target, game_build,
                          game_closed=game_closed, dry_run=dry_run)


def import_entries(entries: list[tuple[dict, bytes]], target: Path, game_build: str, *,
                   game_closed: bool = False, dry_run: bool = False,
                   archive_dir: Path | None = None, backup_dir: Path | None = None,
                   missing_records=None, expected_target_sha256: str | None = None,
                   cumulative_backup: bool = False, removed_records: list[bytes] | None = None) -> dict:
    from .exchange import validate_entry
    if not entries:
        raise ReplayError(tr('Selecciona al menos una repetición.'))
    for manifest, block in entries:
        validate_entry(manifest, block)
        if manifest.get("gameId", DEFAULT_GAME.id) != DEFAULT_GAME.id:
            raise ReplayError(tr('El importador de VF5 no admite repeticiones de otros juegos.'))
    if any(m.get("gameBuild") == UNKNOWN_GAME_BUILD for m, _ in entries):
        raise ReplayError(tr('Hay repeticiones sin versión de origen confirmada.'))
    if any(m.get("gameBuild") != game_build for m, _ in entries):
        raise ReplayError(tr('La versión declarada del destino no coincide con gameBuild.'))
    if target.name != "dl_replay.dat":
        raise ReplayError(tr('El destino debe ser dl_replay.dat (Descargadas).'))
    if target.is_symlink():
        raise ReplayError(tr('El destino no puede ser un enlace simbólico.'))
    original = target.read_bytes()
    original_hash = sha256(original)
    if expected_target_sha256 is not None and original_hash != expected_target_sha256:
        raise ReplayError(tr('El destino cambió después de la confirmación. Vuelve a revisar la importación.'))
    blocks = records(original)
    hashes = [sha256(b) for _, b in entries]
    if len(set(hashes)) != len(hashes) or set(hashes).intersection(map(sha256, blocks)):
        raise ReplayError(tr('Hay repeticiones duplicadas en la selección o en el destino.'))
    overflow = max(0, len(blocks) + len(entries) - MAX_RECORDS)
    if len(entries) > MAX_RECORDS or (overflow and archive_dir is None):
        raise ReplayError(tr('Se ha alcanzado el límite de 100 repeticiones.'))
    removed = []
    if overflow:
        dates = [extract_played_at(block) for block in blocks]
        indices = sorted(range(len(blocks)), key=dates.__getitem__) if all(dates) else range(len(blocks))
        oldest = set(indices[:overflow])
        removed = [block for index, block in enumerate(blocks) if index in oldest]
        blocks = [block for index, block in enumerate(blocks) if index not in oldest]
    new_data = b"".join(blocks) + b"".join(block for _, block in entries)
    result = dict(target=str(target.resolve()), previousSha256=original_hash,
                  newSha256=sha256(new_data), replaySha256s=hashes,
                  previousCount=len(blocks) + len(removed), newCount=len(blocks) + len(entries),
                  removedSha256s=[sha256(block) for block in removed], dryRun=dry_run)
    if len(hashes) == 1:
        result["replaySha256"] = hashes[0]
    if dry_run:
        return result
    if not game_closed:
        raise ReplayError(tr('Confirma que el juego está cerrado mediante --game-closed.'))
    # El bloqueo evita importaciones concurrentes realizadas por esta herramienta.
    lock = target.with_name(target.name + ".vf5replays.lock")
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ReplayError(tr('Existe un bloqueo de importación: {value0}').format(value0=lock)) from exc
    temporary = None
    try:
        os.close(descriptor)
        if target.read_bytes() != original:
            raise ReplayError(tr('El destino cambió durante la preparación.'))
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
        backup_dir = backup_dir or target.parent
        operation = f"{stamp}.{original_hash[:12]}.{uuid.uuid4().hex[:8]}"
        if cumulative_backup:
            target_key = sha256(os.fsencode(os.path.normcase(result['target'])))[:20]
            backup_dir = backup_dir / target_key
            log = backup_dir / f'operacion.{operation}.json'
        else:
            backup_dir.mkdir(parents=True, exist_ok=True)
            backup = backup_dir / f"{target.name}.{operation}.bak"
            with backup.open("xb") as stream:
                stream.write(original)
                stream.flush()
                os.fsync(stream.fileno())
            if backup.read_bytes() != original:
                raise ReplayError(tr('No se pudo verificar el respaldo.'))
            result['backup'] = str(backup.resolve())
            log = backup.with_suffix(".json")
        result['date'] = stamp
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".vf5replays-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(new_data)
            stream.flush()
            os.fsync(stream.fileno())
        candidate = temporary.read_bytes()
        if candidate != new_data or len(records(candidate)) != result['newCount']:
            raise ReplayError(tr('La verificación del temporal ha fallado.'))
        os.chmod(temporary, target.stat().st_mode & 0o777)
        if removed:
            from .archive import archive_records
            to_archive = missing_records(removed) if missing_records is not None else removed
            result['archives'] = archive_records(archive_dir, to_archive)
        if cumulative_backup:
            from .archive import prepare_downloads_backup
            result['backups'] = prepare_downloads_backup(backup_dir, original, [block for _, block in entries])
        # Registro previo durable: permite recuperar incluso si el reemplazo falla.
        result["log"] = str(log.resolve())
        with log.open("x", encoding="utf-8") as stream:
            json.dump(dict(result, operation="prepared-import"), stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        if target.read_bytes() != original:
            raise ReplayError(tr('El destino cambió; se conserva el respaldo sin importar.'))
        os.replace(temporary, target)
        temporary = None
        if target.read_bytes() != candidate:
            raise ReplayError(tr('El destino cambió tras importar. Registro: {value0}').format(value0=log))
        if removed_records is not None:
            removed_records.extend(removed)
        return result
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        lock.unlink(missing_ok=True)
