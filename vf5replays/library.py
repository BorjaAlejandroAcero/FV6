"""Almacén SQLite local, con registros íntegros y deduplicación por SHA-256."""
from __future__ import annotations
from .i18n import gettext as tr
from contextlib import closing, contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import sqlite3
from tempfile import TemporaryDirectory

from .core import ReplayError, sha256
from .exchange import validate_entry
from .games import DEFAULT_GAME, UNKNOWN_GAME_BUILD, enrich_replay
from .review_csv import replay_identity, review_values
from .rules import extract_match_rules, matches_rules
from .stages import STAGES, NAME_SOURCES, EVIDENCE, extract_stage, matches_stage
from .metadata import matches, refresh_characters, enrich_metadata


def default_library_path() -> Path:
    if os.name == "nt":
        local_app_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local")
        return windows_data_directory(local_app_data) / "library.sqlite3"
    return Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local/share"))) / "vf5replays/library.sqlite3"


def windows_data_directory(local_app_data: Path) -> Path:
    target = local_app_data / "FV6_Replays" / "VF5REVO"
    old = local_app_data / "VF5ReplayTools"
    if target.exists() or not old.is_dir():
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    # Prepare a complete copy before publishing the new directory. SQLite's
    # backup API includes committed changes in the WAL without copying locks.
    with TemporaryDirectory(prefix=".migracion-", dir=target.parent) as work:
        staged = Path(work) / target.name
        staged.mkdir()
        for name in ("library.sqlite3", "players.sqlite3"):
            source = old / name
            if source.is_file():
                with (closing(sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True)) as db,
                      closing(sqlite3.connect(staged / name)) as copy):
                    db.backup(copy)
        for name in ("retiradas", "respaldos-descargadas"):
            source = old / name
            if source.is_dir():
                shutil.copytree(source, staged / name, ignore=shutil.ignore_patterns("*.lock"))
        try:
            staged.rename(target)
        except FileExistsError:
            # Another instance finished the migration before this one.
            if not target.is_dir():
                raise
    return target


NOTES_SOURCE = """(SELECT source FROM review_history
    WHERE replay_sha256 = r.sha256 AND field = 'notas' ORDER BY id DESC LIMIT 1)"""


class Library:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as connection:
            version = connection.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1, 2, 3, 4):
                raise ReplayError(tr('Versión del almacén no compatible.'))
            if version == 0 and connection.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table'").fetchone():
                raise ReplayError(tr('El archivo es una base de datos de otra aplicación.'))
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS replays (
                    sha256 TEXT PRIMARY KEY, raw_record BLOB NOT NULL,
                    manifest TEXT NOT NULL, acquired_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS provenance (
                    replay_sha256 TEXT NOT NULL REFERENCES replays(sha256),
                    description TEXT NOT NULL,
                    UNIQUE(replay_sha256, description));
                CREATE TABLE IF NOT EXISTS replay_rules (
                    replay_sha256 TEXT PRIMARY KEY REFERENCES replays(sha256),
                    round_time_frames INTEGER, round_time_seconds INTEGER,
                    rounds_to_win INTEGER, recorded_rounds INTEGER,
                    status TEXT NOT NULL, layout TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS replay_rules_filter
                    ON replay_rules(round_time_seconds, rounds_to_win, recorded_rounds);
                CREATE TABLE IF NOT EXISTS stage_catalog (
                    game_id TEXT NOT NULL, code INTEGER NOT NULL, name TEXT NOT NULL,
                    character TEXT NOT NULL, evidence TEXT NOT NULL, name_source TEXT,
                    PRIMARY KEY (game_id, code));
                CREATE TABLE IF NOT EXISTS replay_stages (
                    replay_sha256 TEXT PRIMARY KEY REFERENCES replays(sha256),
                    stage_code INTEGER);
                CREATE INDEX IF NOT EXISTS replay_stages_filter ON replay_stages(stage_code);
                CREATE TABLE IF NOT EXISTS desktop_settings (
                    name TEXT PRIMARY KEY, value TEXT NOT NULL);
            """)
            if version < 2:
                for digest, block in connection.execute("SELECT sha256, raw_record FROM replays").fetchall():
                    self._save_rules(connection, digest, block)
            from .games import DEFAULT_GAME
            connection.executemany('INSERT OR REPLACE INTO stage_catalog VALUES (?, ?, ?, ?, ?, ?)',
                [(DEFAULT_GAME.id, code, name, character, EVIDENCE, NAME_SOURCES.get(code))
                 for code, (name, character) in STAGES.items()])
            if version < 3:
                for digest, block, raw in connection.execute(
                        'SELECT sha256, raw_record, manifest FROM replays').fetchall():
                    self._save_stage(connection, digest, block)
                    manifest = enrich_replay(json.loads(raw), block)
                    connection.execute('UPDATE replays SET manifest = ? WHERE sha256 = ?',
                                       (json.dumps(manifest, ensure_ascii=False), digest))
            columns = {row[1] for row in connection.execute("PRAGMA table_info(replays)")}
            for name, declaration in (("resultado", "TEXT NOT NULL DEFAULT ''"),
                                      ("notas", "TEXT NOT NULL DEFAULT ''"),
                                      ("identidad_sha256", "TEXT")):
                if name not in columns:
                    connection.execute(f"ALTER TABLE replays ADD COLUMN {name} {declaration}")
            for digest, block in connection.execute(
                    "SELECT sha256, raw_record FROM replays WHERE identidad_sha256 IS NULL").fetchall():
                connection.execute("UPDATE replays SET identidad_sha256 = ? WHERE sha256 = ?",
                                   (replay_identity(block), digest))
            connection.execute("CREATE INDEX IF NOT EXISTS replay_identity ON replays(identidad_sha256)")
            connection.execute("""CREATE TABLE IF NOT EXISTS review_history (
                id INTEGER PRIMARY KEY, replay_sha256 TEXT NOT NULL REFERENCES replays(sha256),
                field TEXT NOT NULL, previous_value TEXT NOT NULL, new_value TEXT NOT NULL,
                source TEXT NOT NULL, imported_at TEXT NOT NULL)""")
            connection.execute("""CREATE INDEX IF NOT EXISTS review_history_replay_field
                ON review_history(replay_sha256, field, id)""")
            connection.execute("PRAGMA user_version = 4")

    @staticmethod
    def _save_stage(connection, digest, block):
        connection.execute('INSERT OR REPLACE INTO replay_stages VALUES (?, ?)',
                           (digest, extract_stage(block)['code']))

    @staticmethod
    def _save_rules(connection, digest, block):
        rules = extract_match_rules(block)
        connection.execute("""INSERT OR REPLACE INTO replay_rules VALUES (?, ?, ?, ?, ?, ?, ?)""",
                           (digest, rules['roundTimeFrames'], rules['roundTimeSeconds'],
                            rules['roundsToWin'], rules['recordedRounds'], rules['status'], rules['layout']))

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path)
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def desktop_setting(self, name: str):
        with self.connect() as connection:
            row = connection.execute("SELECT value FROM desktop_settings WHERE name = ?", (name,)).fetchone()
        return json.loads(row[0]) if row is not None else None

    def missing_records(self, blocks: list[bytes]) -> list[bytes]:
        with self.connect() as connection:
            return [block for block in blocks if connection.execute(
                "SELECT 1 FROM replays WHERE identidad_sha256 = ? LIMIT 1",
                (replay_identity(block),)).fetchone() is None]

    def set_desktop_setting(self, name: str, value) -> None:
        with self.connect() as connection:
            connection.execute("INSERT OR REPLACE INTO desktop_settings VALUES (?, ?)",
                               (name, json.dumps(value)))

    def save(self, entries: list[tuple[dict, bytes]], provenance: str) -> dict:
        for manifest, block in entries:
            validate_entry(manifest, block)
        added = 0
        now = datetime.now(timezone.utc).isoformat()
        with self.connect() as connection:
            for manifest, block in entries:
                existing = connection.execute("SELECT raw_record, manifest FROM replays WHERE sha256 = ?",
                                              (manifest["sha256"],)).fetchone()
                if existing is not None:
                    if existing[0] != block:
                        raise ReplayError(tr('El registro almacenado no coincide con su hash.'))
                    stored = json.loads(existing[1])
                    incoming_build = manifest["gameBuild"]
                    if stored["gameBuild"] == UNKNOWN_GAME_BUILD and incoming_build != UNKNOWN_GAME_BUILD:
                        stored["gameBuild"] = incoming_build
                        connection.execute("UPDATE replays SET manifest = ? WHERE sha256 = ?",
                                           (json.dumps(stored, ensure_ascii=False), manifest["sha256"]))
                    elif incoming_build not in (stored["gameBuild"], UNKNOWN_GAME_BUILD):
                        raise ReplayError(tr('La repetición ya está guardada con otra versión declarada.'))
                else:
                    stored = enrich_replay(manifest, block)
                    stored.pop("review", None)
                    stored.pop("notesSource", None)
                    connection.execute("""INSERT INTO replays
                        (sha256, raw_record, manifest, acquired_at, identidad_sha256) VALUES (?, ?, ?, ?, ?)""",
                        (manifest["sha256"], block, json.dumps(stored, ensure_ascii=False), now,
                         replay_identity(block)))
                    added += 1
                self._save_rules(connection, manifest["sha256"], block)
                self._save_stage(connection, manifest["sha256"], block)
                connection.execute("INSERT OR IGNORE INTO provenance VALUES (?, ?)",
                                   (manifest["sha256"], provenance))
            rows = [dict(sha256=m['sha256'], identidad_sha256='', game_id=m.get('gameId', DEFAULT_GAME.id),
                         game_build=m['gameBuild'], **review_values(m.get('review')))
                    for m, _ in entries if m.get('review')]
            reviews = self._import_reviews(connection, rows, provenance)
        return dict(added=added, existing=len(entries) - added, reviews=reviews)

    def list(self, user: str = "", character: str = "", *, round_time=None,
             rounds_to_win=None, recorded_rounds=None, stage=None) -> list[dict]:
        conditions, parameters = [], []
        for column, value in (("round_time_seconds", round_time), ("rounds_to_win", rounds_to_win),
                              ("recorded_rounds", recorded_rounds)):
            if value == "unknown":
                conditions.append(f"rules.{column} IS NULL")
            elif value is not None:
                conditions.append(f"rules.{column} = ?")
                parameters.append(value)
        query = (f"SELECT r.manifest, r.raw_record, r.resultado, r.notas, {NOTES_SOURCE} FROM replays r "
                 "LEFT JOIN replay_rules rules ON rules.replay_sha256 = r.sha256 "
                 "LEFT JOIN replay_stages stages ON stages.replay_sha256 = r.sha256")
        if type(stage) is int or (isinstance(stage, str) and stage.isdecimal()):
            conditions.append('stages.stage_code = ?')
            parameters.append(int(stage))
        if conditions:
            query += " WHERE " + " AND ".join(conditions)
        query += " ORDER BY r.acquired_at, r.sha256"
        with self.connect() as connection:
            manifests = [self._with_review(enrich_replay(json.loads(row[0]), row[1]), row[2], row[3], row[4])
                         for row in connection.execute(query, parameters)]
        from .player_search import ranked_players
        return ranked_players(
            (m for m in manifests if matches(m, character=character)
             and matches_rules(m, round_time=round_time, rounds_to_win=rounds_to_win,
                               recorded_rounds=recorded_rounds) and matches_stage(m, stage)), user)

    def entries(self, hashes: list[str]) -> list[tuple[dict, bytes]]:
        result = []
        with self.connect() as connection:
            for digest in hashes:
                row = connection.execute(
                    f"SELECT manifest, raw_record, resultado, notas, {NOTES_SOURCE} FROM replays r WHERE sha256 = ?",
                    (digest,)).fetchone()
                if row is None:
                    raise ReplayError(tr('La repetición no existe en el almacén.'))
                manifest = json.loads(row[0])
                validate_entry(manifest, row[1])
                if sha256(row[1]) != digest:
                    raise ReplayError(tr('Hash del almacén incorrecto.'))
                result.append((self._with_review(enrich_replay(manifest, row[1]), row[2], row[3], row[4]), row[1]))
        return result

    @staticmethod
    def _with_review(manifest, result, notes, notes_source):
        manifest.pop('review', None)
        manifest.pop('notesSource', None)
        if notes and notes_source and notes_source != 'manual':
            manifest['notesSource'] = notes_source
        if result or notes:
            manifest['review'] = dict(resultado=result, notas=notes)
        return manifest

    def import_reviews(self, rows: list[dict], source: str, *, overwrite=False, dry_run=False) -> dict:
        """Empty cells never erase values; conflicting nonempty cells need explicit overwrite."""
        with self.connect() as connection:
            return self._import_reviews(connection, rows, source, overwrite=overwrite, dry_run=dry_run)

    def set_review(self, digest: str, resultado: str, notas: str) -> None:
        """Explicit manual editing can also clear fields, with an audit trail."""
        with self.connect() as connection:
            row = connection.execute('''SELECT replays.resultado, replays.notas, replay_rules.recorded_rounds
                FROM replays LEFT JOIN replay_rules ON replay_rules.replay_sha256 = replays.sha256
                WHERE replays.sha256 = ?''', (digest,)).fetchone()
            if row is None:
                raise ReplayError(tr('La repetición no existe en el almacén.'))
            old_result, old_notes, recorded_rounds = row
            values = review_values(dict(resultado=resultado, notas=notas), recorded_rounds=recorded_rounds)
            for (field, value), old in zip(values.items(), (old_result, old_notes)):
                if value == old:
                    continue
                connection.execute(f'UPDATE replays SET {field} = ? WHERE sha256 = ?', (value, digest))
                connection.execute('''INSERT INTO review_history
                    (replay_sha256, field, previous_value, new_value, source, imported_at)
                    VALUES (?, ?, ?, ?, ?, ?)''',
                    (digest, field, old, value, 'manual', datetime.now(timezone.utc).isoformat()))

    @staticmethod
    def _import_reviews(connection, rows, source, *, overwrite=False, dry_run=False):
        report = dict(rows=len(rows), matched=0, updated_fields=0, unchanged_fields=0,
                      conflicts=[], unmatched=[], ambiguous=[])
        targets = set()
        for row in rows:
            values = review_values(row)
            digest = row['sha256']
            existing = connection.execute(
                "SELECT sha256, manifest, resultado, notas, identidad_sha256 FROM replays WHERE sha256 = ?",
                (digest,)).fetchall()
            if not existing and row.get('identidad_sha256'):
                existing = connection.execute(
                    "SELECT sha256, manifest, resultado, notas, identidad_sha256 FROM replays WHERE identidad_sha256 = ?",
                    (row['identidad_sha256'],)).fetchall()
            if not existing:
                report['unmatched'].append(digest)
                continue
            if len(existing) != 1:
                report['ambiguous'].append(digest)
                continue
            target, raw, old_result, old_notes, identity = existing[0]
            manifest = json.loads(raw)
            source_build = row.get('game_build')
            target_build = manifest['gameBuild']
            if ((row.get('game_id') and row['game_id'] != manifest.get('gameId', DEFAULT_GAME.id))
                    or (source_build and source_build != target_build
                        and UNKNOWN_GAME_BUILD not in (source_build, target_build))
                    or (row.get('identidad_sha256') and row['identidad_sha256'] != identity)):
                raise ReplayError(tr('El juego, versión o identidad del CSV no coincide con la repetición.'))
            if target in targets:
                raise ReplayError(tr('Varias filas del CSV apuntan a la misma repetición.'))
            targets.add(target)
            report['matched'] += 1
            for field, old in (('resultado', old_result), ('notas', old_notes)):
                new = values[field]
                if not new.strip() or new == old:
                    report['unchanged_fields'] += 1
                    continue
                if old:
                    report['conflicts'].append(dict(sha256=target, field=field, current=old, incoming=new))
                    if not overwrite:
                        continue
                report['updated_fields'] += 1
                if not dry_run:
                    connection.execute(f"UPDATE replays SET {field} = ? WHERE sha256 = ?", (new, target))
                    connection.execute("""INSERT INTO review_history
                        (replay_sha256, field, previous_value, new_value, source, imported_at)
                        VALUES (?, ?, ?, ?, ?, ?)""",
                        (target, field, old, new, source, datetime.now(timezone.utc).isoformat()))
        return report

    def backup(self, output: Path) -> None:
        # Reserva exclusiva; SQLite backup produce una copia coherente incluso en uso.
        with output.open("xb"):
            pass
        try:
            with self.connect() as source:
                destination = sqlite3.connect(output)
                try:
                    source.backup(destination)
                finally:
                    destination.close()
        except Exception:
            output.unlink(missing_ok=True)
            raise
