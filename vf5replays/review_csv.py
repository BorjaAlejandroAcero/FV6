"""Versioned review CSV. User notes are never used for technical diagnostics."""
import csv
import io
import re
from pathlib import Path

from .core import ReplayError, sha256
from .games import DEFAULT_GAME
from .i18n import gettext as tr

MAX_CSV_SIZE = 4 * 1024 * 1024
MAX_ROWS = 1000
MAX_NOTES = 16000
COLUMNS = ('numero', 'indice_bundle', 'valor_offset252', 'jugador1', 'personaje1',
           'jugador2', 'personaje2', 'fecha_utc', 'escenario', 'resultado', 'notas',
           'sha256', 'version_csv', 'game_id', 'game_build', 'identidad_sha256')


def valid_hash(value):
    return isinstance(value, str) and re.fullmatch(r'[0-9a-f]{64}', value) is not None


def replay_identity(block: bytes) -> str:
    """Only ignore the location flag at +5, never inputs, names or match rules."""
    return sha256(block[:5] + b'\0' + block[6:])


def review_values(value: dict | None, *, recorded_rounds: int | None = None) -> dict:
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ReplayError(tr('Datos de revisión inválidos.'))
    result = value.get('resultado', '')
    notes = value.get('notas', '')
    if not isinstance(result, str) or not isinstance(notes, str):
        raise ReplayError(tr('Resultado y notas deben ser texto.'))
    result = result.strip()
    if result:
        match = re.fullmatch(r'(\d{1,2})\s*[-–]\s*(\d{1,2})', result)
        if not match:
            raise ReplayError(tr('El resultado debe tener el formato jugador1-jugador2, por ejemplo 3-1.'))
        first, second = int(match[1]), int(match[2])
        total = first + second
        if type(recorded_rounds) is int and total != recorded_rounds:
            raise ReplayError(tr('El marcador suma {total} rounds, pero se disputaron {rounds}.').format(
                total=total, rounds=recorded_rounds))
        result = f'{first}-{second}'
    if len(notes) > MAX_NOTES or '\0' in notes:
        raise ReplayError(tr('Notas demasiado largas o con caracteres inválidos.'))
    return dict(resultado=result, notas=notes)


def create_csv(entries: list[tuple[dict, bytes]]) -> bytes:
    if not 1 <= len(entries) <= MAX_ROWS:
        raise ReplayError(tr('Selecciona entre 1 y 1000 repeticiones para el CSV.'))
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=COLUMNS)
    writer.writeheader()
    for index, (manifest, block) in enumerate(entries):
        players = {p['side']: p for p in manifest.get('players', [])}
        stage = manifest.get('stage') or {}
        writer.writerow(dict(numero=index + 1, indice_bundle=index,
            valor_offset252=stage.get('code'), jugador1=players.get(1, {}).get('name'),
            personaje1=players.get(1, {}).get('character'), jugador2=players.get(2, {}).get('name'),
            personaje2=players.get(2, {}).get('character'), fecha_utc=manifest.get('playedAt'),
            escenario=stage.get('name'), **review_values(manifest.get('review')),
            sha256=manifest['sha256'], version_csv='1', game_id=manifest.get('gameId', DEFAULT_GAME.id),
            game_build=manifest['gameBuild'], identidad_sha256=replay_identity(block)))
    data = stream.getvalue().encode('utf-8-sig')
    if len(data) > MAX_CSV_SIZE:
        raise ReplayError(tr('El CSV supera el límite de 4 MiB.'))
    return data


def write_csv(path: Path, entries: list[tuple[dict, bytes]]) -> None:
    data = create_csv(entries)
    stream = path.open('xb')
    try:
        with stream:
            stream.write(data)
    except OSError:
        path.unlink()
        raise


def read_csv(data: bytes) -> list[dict]:
    if len(data) > MAX_CSV_SIZE:
        raise ReplayError(tr('El CSV supera el límite de 4 MiB.'))
    try:
        text = data.decode('utf-8-sig')
        # Spreadsheet exports commonly use semicolons or tabs instead of commas.
        first_line = text.splitlines()[0] if text.splitlines() else ''
        delimiter = max((',', ';', '\t'), key=first_line.count)
        reader = csv.DictReader(io.StringIO(text, newline=''), delimiter=delimiter, strict=True)
        columns = reader.fieldnames or []
        if (len(columns) != len(set(columns)) or not {'sha256', 'resultado', 'notas'} <= set(columns)
                or any(column not in COLUMNS for column in columns)):
            raise ReplayError(tr('Columnas CSV inválidas: se requieren sha256, resultado y notas sin duplicados.'))
        rows, seen = [], set()
        for row in reader:
            if len(rows) >= MAX_ROWS or None in row or any(value is None for value in row.values()):
                raise ReplayError(tr('Filas CSV incompletas o demasiadas filas.'))
            digest = row['sha256'].strip().lower()
            identity = row.get('identidad_sha256', '').strip().lower()
            if not valid_hash(digest) or identity and not valid_hash(identity):
                raise ReplayError(tr('Hash inválido en el CSV.'))
            if digest in seen:
                raise ReplayError(tr('El CSV contiene filas duplicadas para una repetición.'))
            if row.get('version_csv', '1') != '1':
                raise ReplayError(tr('Versión de CSV no compatible.'))
            seen.add(digest)
            rows.append(dict(sha256=digest, identidad_sha256=identity,
                             game_id=row.get('game_id', ''), game_build=row.get('game_build', ''),
                             **review_values(row)))
        if not rows:
            raise ReplayError(tr('El CSV no contiene repeticiones.'))
        return rows
    except (UnicodeError, csv.Error) as exc:
        raise ReplayError(tr('CSV ilegible; utiliza UTF-8 y un separador de coma, punto y coma o tabulación.')) from exc


def load_csv(path: Path) -> list[dict]:
    with path.open('rb') as stream:
        return read_csv(stream.read(MAX_CSV_SIZE + 1))
