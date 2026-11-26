# FV // 6 quick start

FV // 6 manages Virtua Fighter 5 R.E.V.O. World Stage replays for PC/Steam.
The app follows your system language. You can explicitly select English
or Spanish at launch.

The packages include no sample replay files. On first launch, the app can
import downloaded replays from an existing Steam installation.

## Windows

If you have the standalone installer, run it and follow the setup wizard.
Open **FV 6** from the Start menu. The installer includes Python and Tcl/Tk.
Your library and local data are stored in `%LOCALAPPDATA%\FV6_Replays\VF5REVO`.

The portable ZIP requires Python 3.10 or later with Tcl/Tk. Extract the ZIP and open
**Open-FV6-English.cmd**. Alternatively,
open PowerShell in the extracted folder, and use these commands for English:

```powershell
$env:VF5REPLAYS_LANGUAGE = "en"
py -3 -m vf5replays gui
```

Use `"es"` for Spanish. To build the standalone installer, follow the
[Windows build guide](Build-FV6-on-Windows.pdf).

## Linux

Extract the ZIP. Install Python 3.10 or later with Tkinter (on Debian and
Ubuntu, the Tkinter package is `python3-tk`). From the extracted folder:

```bash
VF5REPLAYS_LANGUAGE=en python3 -m vf5replays gui
```

Change `en` to `es` for Spanish.

## Replays

- **Open** reads a DAT file or a replay bundle. **Go to Library** returns to
  your saved replays, results, and notes.
- **VF Downloads** opens the game's downloaded replays. Select a match and use
  **Save to Library** to keep a copy in FV // 6.
- **Search** accepts a player or character name. The normal search and the
  offline kana converter work without a bundled Japanese player catalog.
- **Export** writes selected replays to a bundle or a DAT file. A bundle can
  carry results and notes.
- **Add to Game** adds selected replays to Steam's downloaded replays after
  confirmation. Test with a copy first, keep a backup, and close the game and
  Steam or pause Steam Cloud before writing to the game's files.
- **Create Training** is available in the private test edition.
