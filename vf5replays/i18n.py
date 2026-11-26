"""Runtime translations; protocol keys and stored metadata stay language independent."""
import gettext as _gettext
import locale
import os
from pathlib import Path

DOMAIN = 'vf5replays'
LOCALE_DIR = Path(__file__).with_name('locales')
_translation = _gettext.NullTranslations()


def configure(language: str | None = None) -> None:
    """Load a gettext catalog. Missing catalogs fall back to the Spanish source.

    VF5REPLAYS_LANGUAGE overrides the system language when no explicit language
    is supplied. Call before creating the UI; changing existing widgets requires
    restarting the application.
    """
    global _translation
    language = language or os.environ.get('VF5REPLAYS_LANGUAGE')
    if not language and not any(os.environ.get(key) for key in ('LANGUAGE', 'LC_ALL', 'LC_MESSAGES', 'LANG')):
        language = locale.getlocale()[0]
    _translation = _gettext.translation(
        DOMAIN, localedir=LOCALE_DIR,
        languages=[language] if language else None, fallback=True)


def gettext(message: str) -> str:
    return _translation.gettext(message)


def ngettext(singular: str, plural: str, count: int) -> str:
    return _translation.ngettext(singular, plural, count)


configure()
