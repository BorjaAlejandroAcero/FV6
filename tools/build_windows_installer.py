"""Build the graphical Windows app and the Inno Setup installer."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import sysconfig


from package_release import APP_BRAND, APP_NAME, PRIVATE_MODULES, ROOT, release_version, stage_sources


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", type=release_version)
    parser.add_argument("--edition", choices=("publica", "privada"), default="publica")
    parser.add_argument("--iscc", type=Path, help="Path to the Inno Setup compiler")
    args = parser.parse_args()

    if sys.platform != "win32" or sysconfig.get_platform() != "win-amd64":
        parser.error("Use x64 Python on Windows.")

    compiler = args.iscc
    if compiler is None:
        on_path = shutil.which("ISCC.exe")
        compiler = Path(on_path) if on_path else (
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
            / "Inno Setup 6" / "ISCC.exe"
        )
    if not compiler.is_file():
        parser.error("Inno Setup compiler not found. Pass --iscc with the path to ISCC.exe.")
    compiler = compiler.resolve()

    build = ROOT / "build" / "windows" / args.edition
    dist = ROOT / "dist"
    build.mkdir(parents=True, exist_ok=True)
    dist.mkdir(exist_ok=True)
    source = build / "source"
    if source.exists():
        shutil.rmtree(source)
    try:
        stage_sources(source, args.edition)
    except ValueError as exc:
        parser.error(str(exc))
    icon = source / 'vf5replays' / 'data' / 'FV6.ico'
    translations = source / 'vf5replays' / 'locales'
    translations_flag = ['--add-data', f'{translations}:vf5replays/locales'] if translations.is_dir() else []
    exclusions = []
    if args.edition == "publica":
        for module in PRIVATE_MODULES:
            exclusions.extend(("--exclude-module", f"vf5replays.{module}"))
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller",
            "--name", APP_NAME, "--onedir", "--windowed", "--noconfirm",
            "--icon", str(icon),
            "--paths", str(source),
            "--add-data", f"{source / 'vf5replays' / 'data'}:vf5replays/data",
            "--specpath", str(build),
            "--workpath", str(build / "work"),
            "--distpath", str(build / "frozen"),
            *translations_flag, *exclusions, str(source / "tools" / "windows_gui.py"),
        ],
        cwd=source,
        check=True,
    )

    private = args.edition == "privada"
    output_name = f"{APP_NAME}-Setup-{args.version}-{args.edition}-x64"
    subprocess.run(
        [
            str(compiler),
            f"/DReleaseVersion={args.version}",
            f"/DEditionAppId={'VF5ReplayToolsPrivate' if private else 'VF5ReplayTools'}",
            f"/DEditionAppName={APP_BRAND + ' (pruebas privadas)' if private else APP_BRAND}",
            f"/DEditionFolder={APP_NAME + 'Private' if private else APP_NAME}",
            f"/DEditionShortcut={'FV 6 (pruebas privadas)' if private else 'FV 6'}",
            f"/DExeName={APP_NAME}.exe",
            *([] if private else ["/DIncludePublicLicense"]),
            f"/DSetupIconPath={icon}",
            f"/DFrozenDir={build / 'frozen' / APP_NAME}",
            f"/O{dist}",
            f"/F{output_name}",
            str(source / "tools" / "windows_installer.iss"),
        ],
        cwd=source,
        check=True,
    )
    print(dist / f"{output_name}.exe")


if __name__ == "__main__":
    main()
