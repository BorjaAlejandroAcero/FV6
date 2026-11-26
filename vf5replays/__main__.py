from .i18n import gettext as tr
import argparse
import json
from pathlib import Path
import sys
import sqlite3

from .core import ReplayError, export_replay, listing
from .discovery import discover_replays
from .metadata import matches


def main() -> int:
    parser = argparse.ArgumentParser(description=tr('Repeticiones VF5WS para PC/Steam: herramienta experimental.'))
    commands = parser.add_subparsers(dest="command", required=True)
    gui = commands.add_parser("gui", help=tr('Abrir la aplicación de escritorio.'))
    gui.add_argument("--library", type=Path)
    discover = commands.add_parser("discover", help=tr('Buscar archivos por cuenta de Steam (solo lectura).'))
    discover.add_argument("--steam-root", type=Path, action="append",
                          help=tr('Carpeta Steam que contiene userdata; se puede repetir.'))
    ls = commands.add_parser("list", help=tr('Enumerar bloques (índices desde 0).'))
    ls.add_argument("source", type=Path)
    ls.add_argument("--user", default="")
    ls.add_argument("--character", default="")
    ls.add_argument("--stage", help=tr('Escenario: nombre, personaje asociado, código o unknown.'))
    export = commands.add_parser("export", help=tr('Exportar un bloque sin modificarlo.'))
    export.add_argument("source", type=Path)
    export.add_argument("index", type=int)
    export.add_argument("output", type=Path)
    export.add_argument("--game-build", required=True)
    batch = commands.add_parser("export-selection", help=tr('Exportar una selección a un paquete para otro PC.'))
    batch.add_argument("source", type=Path)
    batch.add_argument("output", type=Path)
    batch.add_argument("--game-build", required=True)
    batch.add_argument("--indices", nargs="+", type=int)
    batch.add_argument("--user", default="")
    batch.add_argument("--character", default="")
    batch.add_argument("--stage", help=tr('Escenario: nombre, personaje asociado, código o unknown.'))
    try:
        from .training_cli import add_command
    except ModuleNotFoundError as exc:
        if exc.name != f'{__package__}.training_cli':
            raise
    else:
        add_command(commands)
    store = commands.add_parser("store", help=tr('Guardar un paquete recibido en el almacén local.'))
    store.add_argument("package", type=Path)
    store.add_argument("--library", type=Path)
    library = commands.add_parser("library", help=tr('Consultar el almacén local.'))
    library.add_argument("--library", type=Path)
    library.add_argument("--user", default="")
    library.add_argument("--character", default="")
    library.add_argument("--stage", help=tr('Escenario: nombre, personaje asociado, código o unknown.'))
    library.add_argument("--round-time", type=int, help=tr('Segundos configurados por round (lectura provisional).'))
    library.add_argument("--rounds-to-win", type=int, help=tr('Rounds necesarios para ganar (lectura provisional).'))
    library.add_argument("--recorded-rounds", type=int, help=tr('Rounds realmente registrados.'))
    inspect = commands.add_parser("inspect", help=tr('Validar un paquete y mostrar su manifiesto.'))
    inspect.add_argument("package", type=Path)
    imp = commands.add_parser("import", help=tr('Anexar una repetición con respaldo.'))
    imp.add_argument("package", type=Path)
    imp.add_argument("target", type=Path)
    imp.add_argument("--game-build", required=True)
    imp.add_argument("--game-closed", action="store_true", help=tr('Confirmar que VF5WS está cerrado.'))
    imp.add_argument("--dry-run", action="store_true")
    csv_export = commands.add_parser('export-csv', help=tr('Crear CSV de resultados y notas.'))
    csv_export.add_argument('output', type=Path)
    csv_export.add_argument('--source', type=Path, help=tr('DAT o bundle de origen; si se omite, usa el almacén.'))
    csv_export.add_argument('--library', type=Path)
    csv_export.add_argument('--game-build', help=tr('Necesario si el origen es un .dat.'))
    csv_export.add_argument('--indices', nargs='+', type=int)
    csv_import = commands.add_parser('import-csv', help=tr('Incorporar resultados y notas al almacén.'))
    csv_import.add_argument('source', type=Path)
    csv_import.add_argument('--library', type=Path)
    csv_import.add_argument('--dry-run', action='store_true')
    csv_import.add_argument('--overwrite', action='store_true', help=tr('Sustituir explícitamente los datos en conflicto.'))
    players_import = commands.add_parser('import-players', help=tr('Importar un lote documentado de jugadores.'))
    players_import.add_argument('source', type=Path)
    players_import.add_argument('--dry-run', action='store_true')
    players_import.add_argument('--catalog', type=Path)
    transcribe = commands.add_parser('transcribe-player', help=tr('Proponer lecturas de un nombre sin conexión.'))
    transcribe.add_argument('text')
    transcribe.add_argument('--language', default='ja')
    transcribe.add_argument('--system', default='hepburn')
    verify = commands.add_parser('verify-transcription', help=tr('Confirmar una lectura revisada con su fuente.'))
    verify.add_argument('id', type=int)
    verify.add_argument('--source', required=True)
    verify.add_argument('--locator', default='')
    verify.add_argument('--catalog', type=Path)
    args = parser.parse_args()
    try:
        if args.command == "gui":
            try:
                from .gui import launch
            except ModuleNotFoundError as exc:
                if exc.name not in ("tkinter", "_tkinter"):
                    raise
                raise ReplayError(tr('La interfaz necesita Tkinter. En Windows instala Python con Tcl/Tk; en Linux instala el paquete python3-tk de tu distribución.')) from exc
            launch(args.library)
            return 0
        elif args.command == "discover":
            result = discover_replays(args.steam_root)
        elif args.command == "list":
            from .stages import matches_stage
            from .player_search import ranked_players
            result = ranked_players(
                (row for row in listing(args.source) if matches(row, character=args.character)
                 and matches_stage(row, args.stage)), args.user)
        elif args.command == "export-selection":
            from .exchange import entries_from_dat, write_collection
            from .stages import matches_stage
            entries = entries_from_dat(args.source, args.game_build)
            if args.indices is not None and any(i < 0 or i >= len(entries) for i in args.indices):
                raise ReplayError(tr('Índice fuera de rango (el primer bloque es 0).'))
            from .player_search import ranked_players
            entries = ranked_players(
                (entry for i, entry in enumerate(entries) if (args.indices is None or i in args.indices)
                 and matches(entry[0], character=args.character) and matches_stage(entry[0], args.stage)),
                args.user, manifest=lambda entry: entry[0])
            write_collection(args.output, entries)
            result = dict(output=str(args.output), count=len(entries))
        elif args.command == 'export-csv':
            from .review_csv import write_csv
            from .exchange import entries_from_dat, read_collection
            from .library import Library, default_library_path
            if args.source:
                entries = (entries_from_dat(args.source, args.game_build or '')
                           if args.source.suffix.lower() == '.dat' else read_collection(args.source))
            else:
                library = Library(args.library or default_library_path())
                entries = library.entries([m['sha256'] for m in library.list()])
            if args.indices is not None:
                if any(index < 0 or index >= len(entries) for index in args.indices):
                    raise ReplayError(tr('Índice fuera de rango (el primer bloque es 0).'))
                entries = [entry for index, entry in enumerate(entries) if index in args.indices]
            write_csv(args.output, entries)
            result = dict(output=str(args.output), count=len(entries))
        elif args.command == 'import-csv':
            from .review_csv import load_csv
            from .library import Library, default_library_path
            library = Library(args.library or default_library_path())
            result = library.import_reviews(load_csv(args.source), str(args.source),
                                            overwrite=args.overwrite, dry_run=args.dry_run)
        elif hasattr(args, 'training_handler'):
            result = args.training_handler(args)
        elif args.command in ("store", "library"):
            from .library import Library, default_library_path
            from .exchange import read_collection
            library = Library(args.library or default_library_path())
            result = (library.save(read_collection(args.package), str(args.package))
                      if args.command == "store" else library.list(args.user, args.character,
                          round_time=args.round_time, rounds_to_win=args.rounds_to_win,
                          recorded_rounds=args.recorded_rounds, stage=args.stage))
        elif args.command == 'import-players':
            from .player_catalog import PlayerCatalog, default_catalog_path
            try:
                document = json.loads(args.source.read_text(encoding='utf-8'))
            except (ValueError, UnicodeError) as exc:
                raise ReplayError(tr('El lote de jugadores debe ser JSON UTF-8 válido.')) from exc
            catalog = PlayerCatalog(args.catalog or default_catalog_path())
            result = catalog.import_document(document, dry_run=args.dry_run)
        elif args.command == 'transcribe-player':
            from dataclasses import asdict
            from .phonetic import convert
            result = [asdict(candidate) for candidate in convert(args.text, args.language, args.system)]
        elif args.command == 'verify-transcription':
            from .player_catalog import PlayerCatalog, default_catalog_path
            if not args.source.strip():
                raise ReplayError(tr('Indica una fuente para confirmar la transcripción.'))
            catalog = PlayerCatalog(args.catalog or default_catalog_path())
            result = catalog.verify_transcription(args.id, dict(url=args.source, locator=args.locator))
        elif args.command == "export":
            print("Privacidad: el bloque contiene nombres e IDs públicos de jugadores. "
                  "Inspecciona el manifiesto antes de compartirlo.", file=sys.stderr)
            result = export_replay(args.source, args.index, args.output, args.game_build)
        elif args.command == "inspect":
            from .exchange import read_collection
            result = [m for m, _ in read_collection(args.package)]
            if len(result) == 1:
                result = result[0]
        else:
            from .exchange import read_collection
            from .core import import_entries
            print("Experimental: compatibilidad real pendiente. Cierra el juego y pausa Steam Cloud "
                  "o cierra Steam antes de escribir.", file=sys.stderr)
            result = import_entries(read_collection(args.package), args.target, args.game_build,
                                    game_closed=args.game_closed, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (ReplayError, OSError, sqlite3.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
