"""Localización de archivos de Steam sin modificar las instalaciones."""
from __future__ import annotations

import os
import re
from pathlib import Path
from .games import DEFAULT_GAME

REPLAY_FILES = DEFAULT_GAME.replay_files
APP_ID = str(DEFAULT_GAME.app_id)


def windows_steam_roots() -> list[Path]:
    """Consultar Steam en el registro, incluidas instalaciones en otros discos."""
    try:
        import winreg
    except ImportError:
        return []
    candidates = []
    locations = [(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                 (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam", "InstallPath")]
    for hive, key, value in locations:
        for view in (0, winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, key, 0, winreg.KEY_READ | view) as handle:
                    path, _ = winreg.QueryValueEx(handle, value)
                if isinstance(path, str) and path.strip():
                    candidates.append(Path(os.path.expandvars(path)))
            except OSError:
                continue
    return candidates


def default_steam_roots() -> list[Path]:
    home = Path.home()
    candidates = [home / ".steam/steam", home / ".local/share/Steam",
                  home / ".var/app/com.valvesoftware.Steam/.local/share/Steam"]
    for variable in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        if os.environ.get(variable):
            candidates.append(Path(os.environ[variable]) / "Steam")
    return windows_steam_roots() + candidates


def discover_import_targets(steam_roots: list[Path] | None = None) -> list[dict]:
    return [item for item in discover_replays(steam_roots) if item["importTarget"]]


def has_steam_game_manifest() -> bool:
    """Look for the app manifest in the main and registered Steam libraries."""
    for root in default_steam_roots():
        steamapps = root / "steamapps"
        manifest = f"appmanifest_{APP_ID}.acf"
        if (steamapps / manifest).is_file():
            return True
        folders = steamapps / "libraryfolders.vdf"
        if folders.is_file():
            for path in re.findall(r'"path"\s+"((?:\\.|[^"\\])*)"', folders.read_text(encoding='utf-8-sig')):
                if (Path(path.replace('\\\\', '\\')) / "steamapps" / manifest).is_file():
                    return True
    return False


def is_steam_downloads(path: Path) -> bool:
    """Identify Steam's live file from its userdata structure, including aliases."""
    for candidate in (path.absolute(), path.resolve()):
        tail = candidate.parts[-5:]
        if (len(tail) == 5 and tail[0].casefold() == "userdata"
                and tail[1].isascii() and tail[1].isdigit() and tail[2] == APP_ID
                and tail[3].casefold() == "remote" and tail[4].casefold() == DEFAULT_GAME.import_file):
            return True
    return False


def discover_replays(steam_roots: list[Path] | None = None) -> list[dict]:
    """Enumerar todas las cuentas; nunca seleccionar automáticamente un destino.

    Las rutas explícitas son carpetas Steam que contienen userdata. Las rutas
    predeterminadas son candidatas habituales, no una detección exhaustiva.
    """
    result = []
    seen: set[Path] = set()
    for root in default_steam_roots() if steam_roots is None else steam_roots:
        root = root.expanduser().resolve()
        userdata = root / "userdata"
        if not userdata.is_dir():
            continue
        for account in sorted(userdata.iterdir(), key=lambda path: path.name):
            if not account.name.isascii() or not account.name.isdigit() or not account.is_dir():
                continue
            remote = account / APP_ID / "remote"
            for name in REPLAY_FILES:
                path = remote / name
                if not path.is_file():
                    continue
                resolved = path.resolve()
                if resolved in seen:
                    continue
                seen.add(resolved)
                result.append(dict(platform="Steam", steamRoot=str(root),
                                   accountId=account.name, path=str(path),
                                   kind=name.removesuffix("_replay.dat"),
                                   importTarget=name == DEFAULT_GAME.import_file))
    return result
