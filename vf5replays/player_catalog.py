"""SQLite catalog for player identities, names, and their documented readings."""
from contextlib import contextmanager
import json
from pathlib import Path
import re
import sqlite3
import unicodedata

from .core import ReplayError
from .i18n import gettext as tr
from .metadata import normalized
from .phonetic import convert, relaxed_key

SEED = Path(__file__).with_name('data') / 'japanese_players.json'
SCHEMA = """
CREATE TABLE IF NOT EXISTS catalog_metadata (key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS players (
    id TEXT PRIMARY KEY, character_evidence TEXT NOT NULL DEFAULT '[]'
);
CREATE TABLE IF NOT EXISTS player_names (
    id INTEGER PRIMARY KEY, player_id TEXT NOT NULL REFERENCES players(id),
    original_text TEXT NOT NULL, kind TEXT NOT NULL,
    language_tag TEXT NOT NULL, script TEXT NOT NULL,
    search_key TEXT NOT NULL, relaxed_key TEXT NOT NULL,
    UNIQUE(player_id, original_text, language_tag, script)
);
CREATE TABLE IF NOT EXISTS transcriptions (
    id INTEGER PRIMARY KEY, name_id INTEGER NOT NULL REFERENCES player_names(id),
    transcription TEXT NOT NULL, language_tag TEXT NOT NULL, script TEXT NOT NULL,
    system TEXT NOT NULL, method TEXT NOT NULL, status TEXT NOT NULL
        CHECK(status IN ('confirmed', 'proposed', 'ambiguous')),
    confidence REAL CHECK(confidence BETWEEN 0 AND 1), resource_version TEXT,
    search_key TEXT NOT NULL, relaxed_key TEXT NOT NULL,
    UNIQUE(name_id, transcription, language_tag, script, system)
);
CREATE TABLE IF NOT EXISTS sources (id INTEGER PRIMARY KEY, url TEXT NOT NULL UNIQUE,
    title TEXT, language_tag TEXT, accessed_on TEXT);
CREATE TABLE IF NOT EXISTS player_name_sources (
    name_id INTEGER NOT NULL REFERENCES player_names(id),
    source_id INTEGER NOT NULL REFERENCES sources(id), locator TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(name_id, source_id, locator)
);
CREATE TABLE IF NOT EXISTS transcription_sources (
    transcription_id INTEGER NOT NULL REFERENCES transcriptions(id),
    source_id INTEGER NOT NULL REFERENCES sources(id), locator TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(transcription_id, source_id, locator)
);
CREATE INDEX IF NOT EXISTS player_names_key ON player_names(search_key);
CREATE INDEX IF NOT EXISTS player_names_relaxed ON player_names(relaxed_key);
CREATE INDEX IF NOT EXISTS transcriptions_key ON transcriptions(search_key);
CREATE INDEX IF NOT EXISTS transcriptions_relaxed ON transcriptions(relaxed_key);
CREATE INDEX IF NOT EXISTS transcriptions_name ON transcriptions(name_id);
"""


def default_catalog_path() -> Path:
    from .library import default_library_path
    return default_library_path().with_name('players.sqlite3')


def mandatory_text(record, field):
    value = record[field]
    if not isinstance(value, str) or not value.strip() or '\0' in value:
        raise ValueError(field)
    return value


def canonical_tag(tag):
    # Structural validation. The actual language/script vocabulary is open.
    match = re.fullmatch(
        r'(?P<language>[a-z]{2,3}(?:-[a-z]{3}){0,3}|[a-z]{4,8})'
        r'(?P<script>-[a-z]{4})?(?P<region>-(?:[a-z]{2}|[0-9]{3}))?'
        r'(?P<rest>(?:-(?:[a-z0-9]{5,8}|[0-9][a-z0-9]{3}))*'
        r'(?:-[0-9a-wy-z](?:-[a-z0-9]{2,8})+)*(?:-x(?:-[a-z0-9]{1,8})+)?)',
        tag.lower())
    if not match:
        raise ValueError('languageTag')
    return (match['language'] + (match['script'] or '').title()
            + (match['region'] or '').upper() + match['rest'])


def locale(record):
    tag = canonical_tag(mandatory_text(record, 'languageTag'))
    script = mandatory_text(record, 'script')
    if not re.fullmatch(r'[A-Za-z]{4}', script):
        raise ValueError('script')
    script = script.title()
    parts = tag.split('-')
    written_script = next((part for part in parts[1:] if part.istitle()), None)
    if written_script is not None and written_script != script:
        raise ValueError('script/languageTag')
    return tag, script


def seed_records(document):
    def name_record(text, kind, sources):
        scripts = set()
        for char in text:
            description = unicodedata.name(char, '')
            if description.startswith('HIRAGANA'):
                scripts.add('Hira')
            elif description.startswith('KATAKANA') and char != 'ー':
                scripts.add('Kana')
            elif description.startswith('CJK UNIFIED IDEOGRAPH'):
                scripts.add('Hani')
        script = next(iter(scripts)) if len(scripts) == 1 else 'Jpan' if scripts else 'Latn'
        language = 'ja' if scripts else 'und'
        return dict(text=text, kind=kind, languageTag=f'{language}-{script}', script=script,
                    sources=sources, transcriptions=[])

    for player in document['players']:
        sources = list({(s['url'], s.get('section', '')): s for item in
                        player['characters'] + player['readings'] for s in item['sources']}.values())
        names = {player['name']: name_record(player['name'], 'primary', sources)}
        for alias in player['aliases']:
            names[alias['value']] = name_record(alias['value'], 'alias', alias['sources'])
        for reading in player['readings']:
            original = names[reading.get('forAlias', player['name'])]
            value = reading['value']
            candidates = convert(original['text'], 'ja', 'hepburn')
            inferred = reading['kind'] == 'phonetic_candidate'
            phonetic = inferred or any(normalized(value) == normalized(c.text) for c in candidates)
            if reading['status'] == 'confirmed' and not phonetic:
                if value in names:
                    names[value]['sources'] += reading['sources']
                else:
                    names[value] = name_record(value, 'alias', reading['sources'])
            else:
                original['transcriptions'].append(dict(
                    text=value, languageTag='ja-Latn', script='Latn',
                    system='hepburn' if phonetic else 'published',
                    method=reading.get('method', 'kana_rules') if inferred else 'documented',
                    status=reading['status'], confidence=0.50 if inferred else None,
                    resourceVersion='seed-1' if inferred else None, sources=reading['sources']))
        yield dict(id=player['id'], names=list(names.values()), characters=player['characters'])


class PlayerCatalog:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            version = db.execute('PRAGMA user_version').fetchone()[0]
            has_seed = SEED.is_file()
            if version == 2 and (not has_seed or db.execute(
                    "SELECT 1 FROM catalog_metadata WHERE key='japanese-seed-1'").fetchone()):
                return
            if version not in (0, 1, 2):
                raise ReplayError(tr('Catálogo de jugadores incompatible.'))
            if version == 0 and db.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone():
                # An initializer in another process may have committed while we inspected the file.
                if db.execute('PRAGMA user_version').fetchone()[0] not in (1, 2):
                    raise ReplayError(tr('Catálogo de jugadores incompatible.'))
            db.executescript('BEGIN IMMEDIATE;\n' + SCHEMA)
            if has_seed and db.execute(
                    "INSERT OR IGNORE INTO catalog_metadata VALUES ('japanese-seed-1')").rowcount:
                source = json.loads(SEED.read_text(encoding='utf-8'))
                self._import(db, seed_records(source))
            db.execute('PRAGMA user_version = 2')

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path)
        try:
            db.execute('PRAGMA foreign_keys = ON')
            with db:
                yield db
        finally:
            db.close()

    def import_document(self, document, *, dry_run=False):
        if (not isinstance(document, dict) or document.get('format') != 'vf5-player-catalog'
                or document.get('schemaVersion') != 1 or not isinstance(document.get('players'), list)):
            raise ReplayError(tr('Formato del lote de jugadores no compatible.'))
        try:
            with self.connection() as db:
                db.execute('BEGIN IMMEDIATE')
                report = self._import(db, document['players'])
                if dry_run:
                    db.rollback()
                return report
        except (KeyError, TypeError, ValueError, AttributeError, sqlite3.IntegrityError) as exc:
            raise ReplayError(tr('Lote de jugadores inválido: {detail}').format(detail=exc)) from exc

    @staticmethod
    def _import(db, players):
        report = dict(players=0, names=0, transcriptions=0, sources=0, conflicts=[])
        for player in players:
            player_id = mandatory_text(player, 'id')
            names = player['names']
            if not isinstance(names, list) or not names:
                raise ValueError('names')
            player_saved = False
            for name in names:
                text = mandatory_text(name, 'text')
                tag, script = locale(name)
                kind = name.get('kind', 'alias')
                if kind not in ('primary', 'alias', 'variant'):
                    raise ValueError('kind')
                sources = name['sources']
                if not sources:
                    raise ValueError('name.sources')
                key, relaxed = normalized(text), relaxed_key(text)
                others = PlayerCatalog._other_players(db, relaxed, player_id)
                if others:
                    report['conflicts'].append(dict(text=text, playerId=player_id, otherPlayerIds=others))
                    if name.get('allowSharedName') is not True:
                        continue
                if not player_saved:
                    report['players'] += db.execute(
                        'INSERT OR IGNORE INTO players VALUES (?, ?)',
                        (player_id, json.dumps(player.get('characters', []), ensure_ascii=False))).rowcount
                    player_saved = True
                report['names'] += db.execute('''
                    INSERT OR IGNORE INTO player_names
                    (player_id, original_text, kind, language_tag, script, search_key, relaxed_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?)''', (player_id, text, kind, tag, script, key, relaxed)).rowcount
                name_id = db.execute('''SELECT id FROM player_names WHERE player_id=? AND original_text=?
                                        AND language_tag=? AND script=?''', (player_id, text, tag, script)).fetchone()[0]
                PlayerCatalog._sources(db, name_id, sources, report)
                for reading in name.get('transcriptions', []):
                    PlayerCatalog._transcription(db, player_id, name_id, reading, report)
        return report

    @staticmethod
    def _other_players(db, key, player_id):
        return [row[0] for row in db.execute('''
            SELECT player_id FROM player_names WHERE relaxed_key=? AND player_id<>?
            UNION SELECT n.player_id FROM transcriptions t JOIN player_names n ON n.id=t.name_id
                  WHERE t.relaxed_key=? AND t.status='confirmed' AND n.player_id<>?
            ORDER BY player_id
            ''', (key, player_id, key, player_id))]

    @staticmethod
    def _sources(db, row_id, sources, report, *, transcription=False):
        if not isinstance(sources, list):
            raise ValueError('sources')
        for source in sources:
            url = mandatory_text(source, 'url')
            tag = source.get('languageTag')
            report['sources'] += db.execute('INSERT OR IGNORE INTO sources (url,title,language_tag,accessed_on) '
                                            'VALUES (?, ?, ?, ?)', (url, source.get('title'),
                                            canonical_tag(tag) if tag else None, source.get('accessedOn'))).rowcount
            source_id = db.execute('SELECT id FROM sources WHERE url=?', (url,)).fetchone()[0]
            table = 'transcription_sources' if transcription else 'player_name_sources'
            db.execute(f'INSERT OR IGNORE INTO {table} VALUES (?, ?, ?)',
                       (row_id, source_id, source.get('locator', source.get('section', ''))))

    @staticmethod
    def _transcription(db, player_id, name_id, reading, report):
        text = mandatory_text(reading, 'text')
        tag, script = locale(reading)
        system = mandatory_text(reading, 'system')
        method = mandatory_text(reading, 'method')
        status = mandatory_text(reading, 'status')
        confidence = reading.get('confidence')
        if status not in ('confirmed', 'proposed', 'ambiguous'):
            raise ValueError('status')
        if confidence is not None and (type(confidence) not in (int, float) or not 0 <= confidence <= 1):
            raise ValueError('confidence')
        sources = reading.get('sources', [])
        if status == 'confirmed' and not sources:
            raise ValueError('transcription.sources')
        if status == 'confirmed' and method in ('kana_rules', 'kanji_dictionary', 'automatic'):
            raise ValueError('transcription.method')
        search_key = relaxed_key(text)
        if status == 'confirmed' and (others := PlayerCatalog._other_players(db, search_key, player_id)):
            report['conflicts'].append(dict(text=text, playerId=player_id, otherPlayerIds=others))
            if reading.get('allowSharedName') is not True:
                return
        report['transcriptions'] += db.execute('''
            INSERT OR IGNORE INTO transcriptions
            (name_id, transcription, language_tag, script, system, method, status, confidence, resource_version,
             search_key, relaxed_key) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (name_id, text, tag, script, system, method, status, confidence,
             reading.get('resourceVersion'), normalized(text), search_key)).rowcount
        row_id, old_status, old_method = db.execute('''
            SELECT id, status, method FROM transcriptions WHERE name_id=? AND transcription=?
                AND language_tag=? AND script=? AND system=?''', (name_id, text, tag, script, system)).fetchone()
        if status != old_status or method != old_method:
            report['conflicts'].append(dict(text=text, nameId=name_id, existingStatus=old_status, proposedStatus=status))
            return
        PlayerCatalog._sources(db, row_id, sources, report, transcription=True)

    def verify_transcription(self, row_id, source):
        with self.connection() as db:
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT transcription FROM transcriptions WHERE id=?', (row_id,)).fetchone()
            if row is None:
                raise ReplayError(tr('La transcripción indicada no existe.'))
            self._sources(db, row_id, [source], {'sources': 0}, transcription=True)
            db.execute("UPDATE transcriptions SET status='confirmed' WHERE id=?", (row_id,))
            return dict(id=row_id, text=row[0], status='confirmed')

    def search_rows(self):
        with self.connection() as db:
            return db.execute("""
                SELECT player_id, search_key, relaxed_key, 'name', 1.0, original_text, NULL FROM player_names
                UNION ALL
                SELECT n.player_id, t.search_key, t.relaxed_key, t.status, t.confidence, t.transcription, n.search_key
                FROM player_names n JOIN transcriptions t ON t.name_id = n.id
                """).fetchall()
