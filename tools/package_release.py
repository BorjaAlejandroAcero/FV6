"""Create a clean portable source ZIP for one release edition."""
import argparse
from pathlib import Path
import re
import shutil
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
APP_NAME = 'FV6'
APP_BRAND = 'FV // 6'
PRIVATE_MODULES = ('training', 'training_cli', 'training_ui')


def release_version(value):
    if not re.fullmatch(r'\d+\.\d+\.\d+(?:-[a-zA-Z0-9]+)?', value, flags=re.ASCII):
        raise argparse.ArgumentTypeError('Use a version like 0.1.0-beta2.')
    return value


def stage_sources(destination: Path, edition: str) -> None:
    package = ROOT / 'vf5replays'
    modules = sorted(package.glob('*.py'))
    if edition == 'privada':
        if any(not (package / f'{module}.py').is_file() for module in PRIVATE_MODULES):
            raise ValueError('La edición privada requiere el código de entrenamiento del proyecto de desarrollo.')
    else:
        modules = [path for path in modules if path.stem not in PRIVATE_MODULES]
    data = sorted(path for path in (package / 'data').iterdir()
                  if path.is_file() and path.suffix in ('.json', '.ico', '.png')
                  and (edition == 'privada' or path.name != 'japanese_players.json'))
    translations = sorted(path for path in (package / 'locales').glob('*/LC_MESSAGES/*')
                          if path.is_file() and path.suffix in ('.mo', '.po'))
    files = modules + data + translations + [
        ROOT / 'Abrir-Repeticiones.cmd', ROOT / 'pyproject.toml', ROOT / 'docs' / 'localizacion.md',
        ROOT / 'Open-FV6-English.cmd',
        ROOT / 'docs' / 'Compilar-FV6-en-Windows.pdf',
        ROOT / 'docs' / 'Build-FV6-on-Windows.pdf',
        ROOT / 'docs' / 'QUICKSTART-EN.md',
        ROOT / 'tools' / 'package_release.py', ROOT / 'tools' / 'build_windows_installer.py',
        ROOT / 'tools' / 'windows_installer.iss', ROOT / 'tools' / 'windows_gui.py',
    ]
    for source in files:
        output = destination / source.relative_to(ROOT)
        output.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, output)

    if edition == 'publica':
        legal = ROOT / 'publicacion' if (ROOT / 'publicacion').is_dir() else ROOT
        for name in ('LICENSE', 'README.md', 'AVISO-DE-USO.md', 'AVISOS-DE-TERCEROS.md'):
            shutil.copyfile(legal / name, destination / name)

    lines = [
        f'{APP_BRAND} · edición {edition}',
        'Ficheros Versus: Sistema de Estadísticas e Intercambio de Sesiones',
        'Fight Vault + SIX (Stats, Improvement, eXchange)',
        '',
        'Linux: ejecuta python3 -m vf5replays gui desde esta carpeta.',
        'Windows: abre Abrir-Repeticiones.cmd desde la carpeta extraída.',
        'El ZIP requiere Python 3.10 o posterior con Tcl/Tk.',
        'Guía del instalador autónomo: docs/Compilar-FV6-en-Windows.pdf',
        'English quick start: docs/QUICKSTART-EN.md',
        'English installer guide: docs/Build-FV6-on-Windows.pdf',
        '',
        'En el primer arranque, la aplicación abre el almacén predeterminado',
        'y puede importar las repeticiones descargadas que detecte en Steam.',
    ]
    if edition == 'privada':
        lines.extend(['', 'Incluye Crear entrenamiento. Comparte esta edición solo con los probadores elegidos.'])
    else:
        lines.extend(['', 'Código propio bajo AGPL-3.0-only. Consulta LICENSE y AVISO-DE-USO.md.',
                      'El ZIP público se distribuye sin el catálogo japonés.'])
    (destination / 'LEEME.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('version', type=release_version)
    parser.add_argument('--edition', choices=('publica', 'privada'), default='publica')
    args = parser.parse_args()
    name = f'{APP_NAME}-{args.version}-{args.edition}'
    output = ROOT / 'dist' / f'{name}.zip'
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory) / name
        try:
            stage_sources(stage, args.edition)
        except ValueError as exc:
            parser.error(str(exc))
        with ZipFile(output, 'w', ZIP_DEFLATED) as archive:
            for path in sorted(stage.rglob('*')):
                if path.is_file():
                    archive.write(path, Path(name) / path.relative_to(stage))
    print(output)


if __name__ == '__main__':
    main()
