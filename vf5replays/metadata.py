"""Metadatos observados en las muestras locales; nunca se altera el registro."""
from .i18n import gettext as tr
import unicodedata
import struct
from datetime import datetime, timezone
from copy import deepcopy

# El usuario confirmó Goh para el código 14 en xliiv_goh (tres combates).
# Correspondencias confirmadas por el usuario en las repeticiones de Erik:
# 11=Lei Fei (vs azuraelu, índice 4), 17=Jean Kujo (vs Aizen),
# 9=Wolf (vs Rockshooter), 13=Brad (vs Rnoa),
# 12=Vanessa (vs Spawn92), 5=Pai Chan (vs Fraudefiscal).
# Confirmación posterior del usuario: 18=Taka Arashi (kinoppy0126),
# 15=Eileen y 4=Jeffry.
# 10=Aoi, confirmado por el usuario en あをゐ vs ∈挙 動 不 審∋ (14=Goh).
# 2=Lau Chan: asignación provisional solicitada por el usuario, pendiente de
# contrastar en una repetición. Dural permanece sin código asignado.
CHARACTERS = {0: "Akira", 1: "Sarah", 2: "Lau Chan", 3: "Shun", 4: "Jeffry", 5: "Pai Chan",
              6: "Jacky", 7: "Kage", 8: "Lion (Li)", 9: "Wolf", 10: "Aoi",
              11: "Lei Fei", 12: "Vanessa", 13: "Brad", 14: "Goh", 15: "Eileen",
              16: "El Blaze", 17: "Jean Kujo", 18: "Taka Arashi"}
NAME_OFFSETS = (4185, 6009)


def refresh_characters(manifest: dict) -> dict:
    """Actualizar etiquetas automáticas antiguas conservando correcciones manuales."""
    result = deepcopy(manifest)
    for field in ("players", "observedPlayers"):
        players = result.get(field, [])
        if not isinstance(players, list):
            continue
        for player in players:
            if isinstance(player, dict) and player.get("metadataSource") == "observed-layout-v1":
                code = player.get("characterCode")
                player["character"] = CHARACTERS.get(code) if type(code) is int else None
    return result


def validate_players(players) -> None:
    from .core import ReplayError
    if not isinstance(players, list) or len(players) > 2:
        raise ReplayError(tr('Metadatos de jugadores inválidos.'))
    sides = set()
    for player in players:
        if (not isinstance(player, dict) or type(player.get("side")) is not int
                or player["side"] not in (1, 2) or player["side"] in sides
                or not isinstance(player.get("name"), str) or len(player["name"]) > 256
                or (player.get("character") is not None and
                    (not isinstance(player["character"], str) or len(player["character"]) > 128))
                or (player.get("characterCode") is not None and
                    (type(player["characterCode"]) is not int or not 0 <= player["characterCode"] <= 255))):
            raise ReplayError(tr('Metadatos de jugadores inválidos.'))
        sides.add(player["side"])


def extract_players(block: bytes) -> list[dict]:
    players = []
    for side, offset in enumerate(NAME_OFFSETS, 1):
        if len(block) <= offset + 262:
            continue
        field = block[offset:offset + 101]
        if b"\0" not in field:
            continue
        try:
            name = field.split(b"\0", 1)[0].decode("utf-8")
        except UnicodeDecodeError:
            continue
        # Exigir un nombre y dos códigos coincidentes evita interpretar basura.
        if not name or any(unicodedata.category(c).startswith("C") for c in name):
            continue
        code = block[offset - 369]
        if code != block[offset + 261]:
            continue
        players.append(dict(side=side, name=name, characterCode=code,
                            character=CHARACTERS.get(code), metadataSource="observed-layout-v1",
                            nameOffset=offset, validation="experimental",
                            rankLevel=block[offset + 262] + 1 if block[offset + 262] != 255 else None))
    return players


def normalized(value: str) -> str:
    return unicodedata.normalize("NFC", value).casefold()


def matches(manifest: dict, user: str = "", character: str = "") -> bool:
    players = manifest.get("players", [])
    return ((not user or any(normalized(user) in normalized(p.get("name", "")) for p in players))
            and (not character or any(
                normalized(character) in normalized(p.get("character") or "")
                or character.strip() == str(p.get("characterCode")) for p in players)))


# Niveles contrastados con la captura del usuario; no se inventan los restantes.
RANK_NAMES = {5: "6.º kyu", 9: "2.º kyu", 16: "6.º dan", 22: "Asaltador",
              26: "Guardián", 27: "Guerrero", 33: "Vengador"}


def extract_played_at(block: bytes) -> str | None:
    """struct tm UTC: nueve uint32 little-endian desde registro+36."""
    if len(block) < 72:
        return None
    second, minute, hour, day, month0, year1900, weekday, yearday, dst = struct.unpack_from("<9I", block, 36)
    if not (100 <= year1900 <= 200 and month0 < 12 and weekday < 7 and yearday < 366 and dst in (0, 1, 0xffffffff)):
        return None
    try:
        value = datetime(year1900 + 1900, month0 + 1, day, hour, minute, second, tzinfo=timezone.utc)
    except ValueError:
        return None
    if (value.weekday() + 1) % 7 != weekday or value.timetuple().tm_yday - 1 != yearday:
        return None
    return value.isoformat()


def enrich_metadata(manifest: dict, block: bytes) -> dict:
    """Releer campos binarios también en paquetes y bibliotecas antiguos."""
    result = refresh_characters(manifest)
    observed = {p["side"]: p for p in extract_players(block)}
    for field in ("players", "observedPlayers"):
        for player in result.get(field, []):
            original = observed.get(player.get("side"))
            if original:
                player["rankLevel"] = original["rankLevel"]
    result["playedAt"] = extract_played_at(block)
    from .rules import extract_match_rules
    result["matchRules"] = extract_match_rules(block)
    from .stages import extract_stage
    result["stage"] = extract_stage(block)
    return result


def rank_label(player: dict) -> str:
    level = player.get("rankLevel")
    if type(level) is not int or not 1 <= level <= 255:
        return tr("Desconocido")
    name = RANK_NAMES.get(level)
    return tr("{name} · Nv. {level}").format(name=tr(name), level=level) if name else tr("Nv. {level}").format(level=level)


def replay_datetime(manifest: dict) -> datetime | None:
    value = manifest.get("playedAt")
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else None


def date_label(manifest: dict) -> str:
    """Presentar UTC en la zona horaria local del equipo."""
    value = replay_datetime(manifest)
    if value is None:
        return tr("Desconocida")
    return value.astimezone().strftime("%d/%m/%Y %H:%M:%S")


def matches_details(manifest: dict, *, date_from=None, date_to=None,
                    rank_min=None, rank_max=None) -> bool:
    """Fechas locales inclusivas y rango de cualquiera de los jugadores."""
    if date_from is not None or date_to is not None:
        value = replay_datetime(manifest)
        if value is None:
            return False
        day = value.astimezone().date()
        if (date_from is not None and day < date_from) or (date_to is not None and day > date_to):
            return False
    if rank_min is not None or rank_max is not None:
        if not any(type(p.get("rankLevel")) is int
                   and (rank_min is None or p["rankLevel"] >= rank_min)
                   and (rank_max is None or p["rankLevel"] <= rank_max)
                   for p in manifest.get("players", [])):
            return False
    return True
