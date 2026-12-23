# MellowTuber Studio

A Windows desktop app (Python 3.14 + PySide6) that turns character artwork into a reactive "tuber" avatar: it listens to your microphone, switches character images based on status (silence / talking / blinking), shakes on voice peaks, and stays on top of other windows with a transparent or solid/image background.

> Detailed build, installer and data-storage documentation is available in Russian in [README_RU.md](README_RU.md).

## Features

- **Statuses & thresholds**: `idle` (silence), `talk1`…`talkN` (talking), `blink` (blink). Thresholds apply only to `talk` and are independent; the highest reached threshold wins; `talk` is held for 0.12 s; on silence, a missing microphone or an error the avatar smoothly returns to idle.
- **Status conflicts**: warnings and resolution when two statuses overlap.
- **Animation**: overlay blinking (including blinking while talking) and shaking with configurable amplitude (px) and speed (%).
- **Window background**: transparent, green, black, custom color or an image.
- **Characters & profiles**: multiple profiles, empty image slots, renaming and deleting; when a replacement image has a different format the old file is removed.
- **Starter character `example`**: installed automatically on the very first launch as a regular editable profile.
- **Welcome panel** on first launch (EN/RU), shown only once.
- **Languages**: EN / RU, all UI text is translated live, and the microphone is not restarted when switching language, settings or profile.
- **Usability**: smooth settings-panel animation, smooth wheel scrolling, avatar zoom with **Ctrl + mouse wheel**, no horizontal scrollbar.
- **Image formats**: PNG, JPG/JPEG, JFIF, BMP, WEBP, TIF/TIFF (PNG with transparency is recommended for characters).
- **Data storage**: only in `%APPDATA%\MellowTuber Studio` (`settings.json` is written atomically via `.json.tmp` → replace). No user data is ever written to the install folder or the source tree.

## Download & install

Ready-to-use builds are published under **[Releases](../../releases/latest)**:

- **`MellowTuberStudio-Setup-0.6.0.exe`** — Windows x64 installer (Inno Setup). Lets you choose the install folder (`Program Files` with admin rights or `%LOCALAPPDATA%\Programs` without admin), creates Start Menu and desktop shortcuts, registers in "Apps & features" and uninstalls cleanly.
- **`MellowTuberStudio-0.6.0-portable-win64.zip`** — portable onedir build: unzip and run `MellowTuberStudio\MellowTuberStudio.exe`.

Uninstalling the app **keeps** your settings and images in `%APPDATA%\MellowTuber Studio`. To remove them completely, delete that folder manually.

> The installer and build are not code-signed, so Windows SmartScreen may warn about an unknown publisher — choose "More info" → "Run anyway".

## Where settings and images are stored

```text
%APPDATA%\MellowTuber Studio\
├─ settings.json      settings, profiles, flags (onboarding_shown, etc.)
└─ images\
   ├─ example\        starter character (created on first launch)
   ├─ p1\             images of profile p1
   └─ …
```

- The folder is created automatically on first launch.
- On first launch without `settings.json`, the bundled `example` template is copied to `images\example` as a regular profile; existing settings are never overwritten.
- One-time migration: if an old portable `MellowTuberStudioData` folder with `settings.json` is found next to the app, its contents are copied to `%APPDATA%\MellowTuber Studio` (the source folder is kept).
- For tests and debugging the path can be overridden with the `MELLOWTUBER_DATA_DIR` environment variable (no migration is performed).
- Moving to another PC: copy the whole `%APPDATA%\MellowTuber Studio` folder.

## Run from source

Windows 10/11 x64 and Python 3.14 (3.12+ should also work) are required.

```bat
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

## Tests

```bat
python -m py_compile main.py
python test_statuses_offscreen.py
```

The offscreen tests (`QT_QPA_PLATFORM=offscreen`) use a temporary `APPDATA` and `MELLOWTUBER_DATA_DIR`; no user data is left in the project folder after a run. Expected result: `441 passed, 0 failed`.

## Build

```bat
:: onedir build → dist\MellowTuberStudio\
python -m PyInstaller --noconfirm --clean MellowTuberStudio.spec

:: installer → installer\MellowTuberStudio-Setup-0.6.0.exe (requires Inno Setup 6)
"%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" installer.iss
```

Build artifacts (`build\`, `dist\`, `installer\*.exe`) are not committed — they are attached to GitHub Releases. See [README_RU.md](README_RU.md) for details.

## Repository layout

```text
main.py                     application (single file)
test_statuses_offscreen.py  offscreen tests (441 checks)
MellowTuberStudio.spec      PyInstaller spec (onedir)
installer.iss               Inno Setup installer script
requirements.txt            pip dependencies
icon.ico                    application icon
Quicksand/                  Quicksand font (SIL OFL 1.1, see Quicksand/OFL.txt)
example/                    starter character template (profile.json + PNG)
README.md                   this file (English)
README_RU.md                detailed documentation (Russian)
LICENSE                     MIT license
THIRD_PARTY_NOTICES.md      third-party component licenses
```

## AI assistance

This project was developed with the help of AI coding assistants (used for code, documentation and release preparation). The repository owner reviews the changes and is responsible for all published content.

## License

The project code and assets are released under the **MIT License** — see [LICENSE](LICENSE).

The **Quicksand** font in `Quicksand/` is licensed under the **SIL Open Font License 1.1** — see [Quicksand/OFL.txt](Quicksand/OFL.txt). Third-party libraries (PySide6/Qt, numpy, sounddevice) are distributed under their own licenses — see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
