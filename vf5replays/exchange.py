"""Paquetes portables con una o varias repeticiones íntegras."""
from .i18n import gettext as tr
from pathlib import Path
import json
import os
import tempfile
import zipfile

from .core import MAX_RECORD_SIZE, ReplayError, read_package, records, sha256
from .metadata import extract_players, validate_players, refresh_characters, enrich_metadata

from .games import DEFAULT_GAME, resolve_adapter, enrich_replay

from .review_csv import create_csv, read_csv, review_values, replay_identity, write_csv, MAX_CSV_SIZE

MAX_ENTRIES = 1000
MAX_TOTAL_SIZE = 64 * 1024 * 1024


def validate_entry(manifest: dict, block: bytes) -> None:
    if (not isinstance(manifest, dict) or manifest.get("format") != "vf5ws-replay"
            or type(manifest.get("formatVersion")) is not int or manifest["formatVersion"] != 1
            or not isinstance(manifest.get("gameBuild"), str) or not manifest["gameBuild"].strip()
            or type(manifest.get("recordSize")) is not int or manifest["recordSize"] != len(block)
            or manifest.get("sha256") != sha256(block)):
        raise ReplayError(tr('Manifiesto de repetición inválido.'))
    adapter = resolve_adapter(manifest)
    validate_players(manifest.get("players", []))
    if len(adapter.records(block)) != 1:
        raise ReplayError(tr('Cada entrada debe contener un solo registro.'))


def entries_from_dat(path: Path, game_build: str, *, allow_custom_name=False) -> list[tuple[dict, bytes]]:
    if path.name not in DEFAULT_GAME.replay_files and not (allow_custom_name and path.suffix.lower() == '.dat'):
        raise ReplayError(tr('Selecciona dl_replay.dat, my_replay.dat u ol_replay.dat.'))
    if not game_build.strip():
        raise ReplayError(tr('Indica la versión observada del juego.'))
    data = path.read_bytes()
    # La instantánea se rechaza si el archivo cambia mientras se adquiere.
    if path.read_bytes() != data:
        raise ReplayError(tr('El archivo cambió durante la lectura. Cierra el juego y vuelve a abrirlo.'))
    return entries_from_data(data, path.name, game_build)


def entries_from_data(data: bytes, filename: str, game_build: str) -> list[tuple[dict, bytes]]:
    entries = []
    offset = 0
    file_digest = sha256(data)
    for index, block in enumerate(records(data)):
        manifest = dict(format=DEFAULT_GAME.replay_format, formatVersion=1, gameBuild=game_build,
                        gameId=DEFAULT_GAME.id,
                        recordSize=len(block), sha256=sha256(block), players=extract_players(block),
                        source=dict(platform=DEFAULT_GAME.platform, appId=DEFAULT_GAME.app_id, physicalIndex=index,
                                    offset=offset, fileName=filename, fileSha256=file_digest))
        entries.append((enrich_replay(manifest, block), block))
        offset += len(block)
    return entries


def write_dat(output: Path, entries: list[tuple[dict, bytes]], *, csv_path: Path | None = None) -> None:
    if not entries:
        raise ReplayError(tr('Selecciona al menos una repetición.'))
    for manifest, block in entries:
        validate_entry(manifest, block)
        if manifest.get('gameId', DEFAULT_GAME.id) != DEFAULT_GAME.id:
            raise ReplayError(tr('El archivo DAT de VF5 no admite repeticiones de otros juegos.'))
    stream = output.open('xb')
    try:
        with stream:
            for _, block in entries:
                stream.write(block)
            stream.flush()
            os.fsync(stream.fileno())
        if csv_path is not None:
            write_csv(csv_path, entries)
    except (OSError, ReplayError):
        output.unlink()
        raise


def write_collection(output: Path, entries: list[tuple[dict, bytes]], *, include_csv: bool = True) -> None:
    if not 1 <= len(entries) <= MAX_ENTRIES:
        raise ReplayError(tr('Selecciona entre 1 y {value0} repeticiones.').format(value0=MAX_ENTRIES))
    hashes = set()
    for manifest, block in entries:
        validate_entry(manifest, block)
        if manifest["sha256"] in hashes:
            raise ReplayError(tr('La selección contiene duplicados.'))
        hashes.add(manifest["sha256"])
    entries = [(enrich_replay(m, b), b) for m, b in entries]
    if sum(len(b) for _, b in entries) > MAX_TOTAL_SIZE:
        raise ReplayError(tr('La selección supera 64 MiB; exporta menos repeticiones.'))
    csv_data = create_csv(entries) if include_csv else None
    if not include_csv and any(m.get('review') for m, _ in entries):
        raise ReplayError(tr('No se pueden omitir los datos de revisión al exportar sin CSV.'))
    manifests = [{key: value for key, value in m.items() if key not in ('review', 'notesSource')} for m, _ in entries]
    payload = dict(format="vf5ws-collection", formatVersion=2 if include_csv else 1, replays=manifests)
    if include_csv:
        payload['reviewCsv'] = dict(path='resultados.csv', schemaVersion=1)
    document = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(document.encode("utf-8")) > 4 * 1024 * 1024:
        raise ReplayError(tr('Metadatos demasiado grandes.'))
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        temporary = Path(folder) / "collection.zip"
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", document)
            if csv_data is not None:
                archive.writestr('resultados.csv', csv_data)
            for manifest, block in entries:
                archive.writestr(f"replays/{manifest['sha256']}.bin", block)
        read_collection(temporary)
        with output.open("xb") as stream:
            stream.write(temporary.read_bytes())
            stream.flush()
            os.fsync(stream.fileno())


def read_collection(path: Path) -> list[tuple[dict, bytes]]:
    try:
        with zipfile.ZipFile(path) as archive:
            infos = archive.infolist()
            if len(infos) == 2 and {i.filename for i in infos} == {"manifest.json", "replay.bin"}:
                manifest, block = read_package(path)
                validate_entry(manifest, block)
                return [(manifest, block)]
            names = [i.filename for i in infos]
            if len(names) != len(set(names)) or not 2 <= len(names) <= MAX_ENTRIES + 2:
                raise ReplayError(tr('Entradas del paquete inválidas o duplicadas.'))
            if "manifest.json" not in names or archive.getinfo("manifest.json").file_size > 4 * 1024 * 1024:
                raise ReplayError(tr('Manifiesto ausente o demasiado grande.'))
            if sum(i.file_size for i in infos if i.filename != "manifest.json") > MAX_TOTAL_SIZE:
                raise ReplayError(tr('El paquete supera 64 MiB.'))
            document = json.loads(archive.read("manifest.json"))
            if (not isinstance(document, dict) or document.get("format") != "vf5ws-collection"
                    or type(document.get("formatVersion")) is not int or document["formatVersion"] not in (1, 2)
                    or not isinstance(document.get("replays"), list)
                    or not 1 <= len(document["replays"]) <= MAX_ENTRIES):
                raise ReplayError(tr('Formato de colección no compatible.'))
            entries = []
            expected = {"manifest.json"}
            if document['formatVersion'] == 2:
                if document.get('reviewCsv') != dict(path='resultados.csv', schemaVersion=1):
                    raise ReplayError(tr('Declaración de CSV del bundle inválida.'))
                if 'resultados.csv' not in names or archive.getinfo('resultados.csv').file_size > MAX_CSV_SIZE:
                    raise ReplayError(tr('CSV ausente o demasiado grande en el bundle.'))
                expected.add('resultados.csv')
            elif 'reviewCsv' in document:
                raise ReplayError(tr('La versión del bundle no admite CSV.'))
            for manifest in document["replays"]:
                digest = manifest.get("sha256") if isinstance(manifest, dict) else None
                if not isinstance(digest, str) or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                    raise ReplayError(tr('Hash inválido en el manifiesto.'))
                name = f"replays/{digest}.bin"
                if name in expected or name not in names:
                    raise ReplayError(tr('Registro ausente o duplicado.'))
                expected.add(name)
                if not 28 <= archive.getinfo(name).file_size <= MAX_RECORD_SIZE:
                    raise ReplayError(tr('Tamaño de registro inválido.'))
                block = archive.read(name)
                validate_entry(manifest, block)
                entries.append((enrich_replay(manifest, block), block))
            if set(names) != expected:
                raise ReplayError(tr('El paquete contiene archivos inesperados.'))
            if document['formatVersion'] == 2:
                reviews = {row['sha256']: row for row in read_csv(archive.read('resultados.csv'))}
                if not reviews.keys() <= {m['sha256'] for m, _ in entries}:
                    raise ReplayError(tr('El CSV del bundle no corresponde a sus repeticiones.'))
                for manifest, block in entries:
                    manifest.pop('review', None)
                    row = reviews.get(manifest['sha256'])
                    if row is None:
                        continue
                    if ((row['game_id'] and row['game_id'] != manifest.get('gameId', DEFAULT_GAME.id))
                            or (row['game_build'] and row['game_build'] != manifest['gameBuild'])
                            or (row['identidad_sha256'] and row['identidad_sha256'] != replay_identity(block))):
                        raise ReplayError(tr('Identidad incompatible en el CSV del bundle.'))
                    values = review_values(row)
                    if any(values.values()):
                        manifest['review'] = values
            return entries
    except (zipfile.BadZipFile, UnicodeError, json.JSONDecodeError, RuntimeError,
            NotImplementedError, KeyError) as exc:
        raise ReplayError(tr('Paquete ilegible: {value0}').format(value0=exc)) from exc


def append_collection(path: Path, entries: list[tuple[dict, bytes]]) -> None:
    _update_collection(path, lambda previous: previous + entries)


def ensure_collection_csv(path: Path) -> list[tuple[dict, bytes]]:
    return _update_collection(path, lambda entries: entries, only_without_csv=True)


def set_collection_review(path: Path, digest: str, previous_review: dict, result: str, notes: str):
    def update(entries):
        for manifest, _ in entries:
            if manifest['sha256'] == digest:
                if review_values(manifest.get('review')) != review_values(previous_review):
                    raise ReplayError(tr('El paquete cambió antes de guardar.'))
                values = review_values(dict(resultado=result, notas=notes),
                                       recorded_rounds=(manifest.get('matchRules') or {}).get('recordedRounds'))
                manifest.pop('review', None)
                if any(values.values()):
                    manifest['review'] = values
                return entries
        raise ReplayError(tr('El paquete cambió antes de guardar.'))

    return _update_collection(path, update)


def _update_collection(path, update, *, only_without_csv=False):
    """Validar y reemplazar el bundle de forma atómica bajo bloqueo."""
    lock = path.with_name(path.name + '.lock')
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise ReplayError(tr('El paquete está siendo modificado por otra operación.')) from exc
    try:
        os.close(descriptor)
        original = path.read_bytes()
        previous = read_collection(path)
        if path.read_bytes() != original:
            raise ReplayError(tr('El paquete cambió durante la lectura.'))
        if only_without_csv:
            with zipfile.ZipFile(path) as archive:
                if 'resultados.csv' in archive.namelist():
                    return previous
        updated = update(previous)
        with tempfile.TemporaryDirectory(dir=path.parent) as folder:
            temporary = Path(folder) / 'updated.vf5wsbundle'
            write_collection(temporary, updated)
            if path.read_bytes() != original:
                raise ReplayError(tr('El paquete cambió antes de guardar.'))
            os.replace(temporary, path)
        return updated
    finally:
        lock.unlink()
