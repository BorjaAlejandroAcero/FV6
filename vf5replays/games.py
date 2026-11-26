"""Perfiles y frontera entre la biblioteca y los formatos de cada juego.

Solo VF5 REVO World Stage está implementado. Registrar un juego requiere
un adaptador propio; compartir saga, plataforma o extensión no implica compatibilidad.
"""
from .i18n import gettext as tr
from dataclasses import dataclass
from typing import Protocol


UNKNOWN_GAME_BUILD = "unknown"


@dataclass(frozen=True)
class GameProfile:
    id: str
    title: str
    platform: str
    app_id: int
    replay_format: str
    replay_files: tuple[str, ...]
    import_file: str
    max_records: int


class ReplayAdapter(Protocol):
    profile: GameProfile

    def records(self, data: bytes) -> list[bytes]: ...
    def enrich(self, manifest: dict, block: bytes) -> dict: ...


VF5_WORLD_STAGE = GameProfile(
    id="vf5-revo-world-stage", title="Virtua Fighter 5 R.E.V.O. World Stage",
    platform="Steam", app_id=3112260, replay_format="vf5ws-replay",
    replay_files=("dl_replay.dat", "my_replay.dat", "ol_replay.dat"),
    import_file="dl_replay.dat", max_records=100,
)


class VF5WorldStageAdapter:
    profile = VF5_WORLD_STAGE

    def records(self, data: bytes) -> list[bytes]:
        from .core import records
        return records(data)

    def enrich(self, manifest: dict, block: bytes) -> dict:
        from .metadata import enrich_metadata
        result = enrich_metadata(manifest, block)
        result["gameId"] = self.profile.id
        return result


DEFAULT_GAME = VF5_WORLD_STAGE
ADAPTERS: dict[str, ReplayAdapter] = {DEFAULT_GAME.id: VF5WorldStageAdapter()}


def resolve_adapter(manifest: dict) -> ReplayAdapter:
    """Identidad explícita, o identificación estricta de paquetes antiguos."""
    from .core import ReplayError
    if not isinstance(manifest, dict):
        raise ReplayError(tr('Identidad de juego inválida.'))
    game_id = manifest.get("gameId", DEFAULT_GAME.id)
    if not isinstance(game_id, str) or game_id not in ADAPTERS:
        raise ReplayError(tr('Juego no compatible: falta un adaptador para esta entrega.'))
    adapter = ADAPTERS[game_id]
    profile = adapter.profile
    source = manifest.get("source")
    if (manifest.get("format") != profile.replay_format or not isinstance(source, dict)
            or source.get("platform") != profile.platform
            or type(source.get("appId")) is not int or source["appId"] != profile.app_id):
        raise ReplayError(tr('El juego declarado no coincide con el formato y el origen del paquete.'))
    return adapter


def enrich_replay(manifest: dict, block: bytes) -> dict:
    return resolve_adapter(manifest).enrich(manifest, block)
