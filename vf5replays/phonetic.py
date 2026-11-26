"""Offline transcription modules and Unicode search keys."""
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol
import unicodedata

from .metadata import normalized


def relaxed_key(value: str) -> str:
    result = []
    latin = False
    for char in unicodedata.normalize('NFKD', value):
        if unicodedata.category(char).startswith('M'):
            if not latin:
                result.append(char)
        else:
            latin = unicodedata.name(char, '').startswith('LATIN ')
            result.append(char)
    return normalized(''.join(result))


@dataclass(frozen=True)
class Candidate:
    text: str
    language_tag: str
    script: str
    system: str
    method: str
    confidence: float
    ambiguous: bool
    resource_version: str


class Converter(Protocol):
    system: str

    def supports(self, language_tag: str) -> bool: ...

    def convert(self, text: str, language_tag: str) -> tuple[Candidate, ...]: ...


@lru_cache(maxsize=1)
def converters() -> tuple[Converter, ...]:
    from .phonetic_ja import JapaneseConverter
    return (JapaneseConverter(),)


def convert(text: str, language_tag: str, system: str) -> tuple[Candidate, ...]:
    return tuple(candidate for converter in converters()
                 if converter.system == system and converter.supports(language_tag)
                 for candidate in converter.convert(text, language_tag))
