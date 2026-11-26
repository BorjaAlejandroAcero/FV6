"""Bidirectional name matching shared by the desktop and CLI."""
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
import re
import sqlite3
import unicodedata

from .core import ReplayError
from .metadata import normalized
from .phonetic import convert, relaxed_key
from .player_catalog import PlayerCatalog, default_catalog_path


@dataclass(frozen=True)
class SearchSuggestion:
    text: str
    status: str
    confidence: float | None


@lru_cache(maxsize=4096)
def kana_candidates(text):
    if not re.search(r'[ぁ-ゖァ-ヺｦ-ﾟ]', text):
        return ()
    return convert(text, 'ja', 'hepburn')


@lru_cache(maxsize=4096)
def kana_keys(text):
    return tuple((normalized(c.text), relaxed_key(c.text)) for c in kana_candidates(text) if not c.ambiguous)


def non_latin_letters(text):
    return any(char.isalpha() and not unicodedata.name(char, '').startswith('LATIN ') for char in text)


class PlayerNameIndex:
    def __init__(self, rows=()):
        self.rows = rows
        self.exact = defaultdict(set)
        self.folded = defaultdict(set)
        self.forms = defaultdict(list)
        for player, key, relaxed, status, confidence, text, original_key in rows:
            if status in ('name', 'confirmed'):
                self.exact[key].add(player)
                self.folded[relaxed].add(player)
            if not non_latin_letters(text) and any(char.isalpha() for char in text):
                self.forms[player].append((original_key, SearchSuggestion(
                    text, 'confirmed' if status == 'name' else status, confidence)))

    @classmethod
    def local(cls):
        try:
            return cls(PlayerCatalog(default_catalog_path()).search_rows())
        except (OSError, sqlite3.Error, ReplayError, ValueError, KeyError, TypeError):
            return cls()

    def query(self, text):
        return NameQuery(self, text)

    def suggestion(self, observed):
        if not non_latin_letters(observed):
            return None
        key = normalized(observed)
        players = self.exact.get(key) or self.folded.get(relaxed_key(observed), ())
        if len(players) > 1:
            return None
        forms = self.forms.get(next(iter(players)), ()) if players else ()
        for status in ('confirmed', 'proposed', 'ambiguous'):
            candidates = [(source == key, form.confidence or 0, form)
                          for source, form in forms if form.status == status]
            if candidates:
                return max(candidates, key=lambda candidate: candidate[:2])[2]
        candidates = kana_candidates(observed)
        if candidates:
            candidate = candidates[0]
            return SearchSuggestion(candidate.text, 'ambiguous' if candidate.ambiguous else 'proposed',
                                    candidate.confidence)
        return None


class NameQuery:
    def __init__(self, index, text):
        self.index = index
        self.key = normalized(text)
        self.relaxed = relaxed_key(text)
        self.generated = kana_keys(text)
        self.players = {}
        if not self.key:
            return
        for player, key, relaxed, status, confidence, *_ in index.rows:
            score = self.compare(key, relaxed)
            if score is None or status == 'ambiguous':
                continue
            if status == 'proposed':
                score = score / 4 + (confidence or 0)
            self.players[player] = max(score, self.players.get(player, 0))

    def compare(self, key, relaxed):
        if self.key == key:
            return 90
        if self.relaxed and self.relaxed == relaxed:
            return 80
        if self.key in key:
            return 65
        if self.relaxed and self.relaxed in relaxed:
            return 55
        return None

    def rank(self, observed_names):
        if not self.key:
            return 0
        best = None
        for name in observed_names:
            key, relaxed = normalized(name), relaxed_key(name)
            score = 100 if self.key == key else self.compare(key, relaxed)
            # The observed name anchors a player only through a unique verified key.
            players = self.index.exact.get(key) or self.index.folded.get(relaxed, ())
            if len(players) == 1:
                score = max(score or 0, self.players.get(next(iter(players)), 0)) or None
            if score is None and (any(self.compare(k, r) is not None for k, r in kana_keys(name))
                                  or any(k == key or r == relaxed for k, r in self.generated)):
                score = 15
            if score is not None and (best is None or score > best):
                best = score
        return best

    def replay_rank(self, manifest):
        return self.rank(p.get('name') or '' for p in manifest.get('players', []))


def ranked_players(items, query, *, manifest=lambda item: item):
    if not query:
        return list(items)
    search = PlayerNameIndex.local().query(query)
    ranked = [(rank, item) for item in items if (rank := search.replay_rank(manifest(item))) is not None]
    ranked.sort(key=lambda pair: pair[0], reverse=True)
    return [item for _, item in ranked]
