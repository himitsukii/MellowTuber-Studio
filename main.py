import sys, random, time, json, shutil, os, re
from pathlib import Path

import numpy as np
import sounddevice as sd
from PySide6.QtCore import (
    Qt, QTimer, QEvent, QPoint, QPointF, QRectF, QSize, Property,
    QPropertyAnimation, QVariantAnimation, QEasingCurve, QAbstractAnimation,
)
from PySide6.QtGui import (
    QPixmap, QPainter, QColor, QPen, QIcon, QFont, QPolygon, QFontMetrics,
    QFontDatabase,
)
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QLabel, QPushButton, QComboBox,
    QSlider, QSpinBox, QDoubleSpinBox, QFileDialog, QVBoxLayout, QHBoxLayout,
    QGridLayout, QGroupBox, QCheckBox, QMessageBox, QFrame, QProgressBar,
    QScrollArea, QColorDialog, QLineEdit, QSizePolicy, QInputDialog
)

APP_NAME = "MellowTuber Studio"
# Per-user data folder: %APPDATA%\MellowTuber Studio (settings.json + images/).
# The application never writes settings or pictures into its install folder
# (e.g. Program Files), so it works without administrator rights at runtime.
DATA_DIR_NAME = "MellowTuber Studio"
# Old portable folder that could sit next to the exe / main.py; it is only
# used once as a migration source (copied, never deleted).
PORTABLE_DATA_DIR_NAME = "MellowTuberStudioData"
DATA_DIR_ENV = "MELLOWTUBER_DATA_DIR"
# Bundled starter characters: every template folder contains profile.json
# (profile id/name/data: images, thresholds, shake, background) plus its
# picture files. On a fresh start (no settings.json) templates are copied
# into %APPDATA%\MellowTuber Studio\images\<id>\ as normal editable profiles.
STARTER_PROFILE_FILE = "profile.json"
STARTER_RESOURCE_DIR = "starter"


def default_data_dir():
    """Working data folder: %APPDATA%\\MellowTuber Studio (or the APPDATA
    fallback location when APPDATA is not set)."""
    root = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming"))
    return root / DATA_DIR_NAME


def legacy_data_dir():
    """Old portable data folder next to the application (exe dir when
    frozen, else next to main.py). Migration source only."""
    if getattr(sys, "frozen", False):
        base = Path(sys.executable).resolve().parent
    else:
        base = Path(__file__).resolve().parent
    return base / PORTABLE_DATA_DIR_NAME


def migrate_legacy_data(target_dir, legacy_dir=None):
    """One-time copy of an old portable MellowTuberStudioData folder into
    target_dir when target has no settings.json yet and the old folder has
    one. The old folder is kept untouched. Returns (migrated, error);
    errors are never raised."""
    target = Path(target_dir)
    legacy = Path(legacy_dir) if legacy_dir is not None else legacy_data_dir()
    try:
        if target.resolve() == legacy.resolve():
            return False, None
    except Exception:
        pass
    if (target / "settings.json").exists() or not (legacy / "settings.json").is_file():
        return False, None
    try:
        target.mkdir(parents=True, exist_ok=True)
        for entry in legacy.iterdir():
            destination = target / entry.name
            if entry.is_dir():
                shutil.copytree(entry, destination, dirs_exist_ok=True)
            elif entry.is_file():
                shutil.copy2(entry, destination)
        return True, None
    except Exception as exc:
        return False, exc


_UNSET = object()
APP_DIR = Path()
IMAGES_DIR = Path()
CONFIG_PATH = Path()
STORAGE_NOTICE = None


def configure_storage(legacy_dir=None, override=_UNSET):
    """Choose the data folder once at startup (before load_settings()).

    The only working storage is %APPDATA%\\MellowTuber Studio; the
    MELLOWTUBER_DATA_DIR environment variable overrides it for tests and
    debugging. Without an override, an old portable MellowTuberStudioData
    folder next to the app is copied once (when target has no settings.json
    yet). Updates APP_DIR / IMAGES_DIR / CONFIG_PATH and returns (dir, notice)."""
    global APP_DIR, IMAGES_DIR, CONFIG_PATH, STORAGE_NOTICE
    if override is _UNSET:
        override = os.environ.get(DATA_DIR_ENV)
    notice = None
    if override:
        # Explicit override (tests/debug): use it as-is, no migration.
        app_dir = Path(override)
    else:
        app_dir = default_data_dir()
        _migrated, error = migrate_legacy_data(app_dir, legacy_dir)
        if error is not None:
            notice = ("storage.migrate_error", {"e": error})
    try:
        app_dir.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass  # save_settings reports persistence errors in the status line
    APP_DIR = app_dir
    IMAGES_DIR = app_dir / "images"
    CONFIG_PATH = app_dir / "settings.json"
    STORAGE_NOTICE = notice
    return app_dir, notice


configure_storage()
# Debounce for settings writes triggered by continuous controls (sliders,
# spin boxes, threshold dragging); explicit save_settings() writes at once.
SAVE_DEBOUNCE_MS = 300
# Image formats accepted for character images and backgrounds.
IMAGE_FILE_FILTER = "Images (*.png *.jpg *.jpeg *.jfif *.bmp *.webp *.tif *.tiff)"
# Host API preference for the microphone list (one API only, so the same
# physical device is not shown several times). DirectSound/MME resample to
# 44.1 kHz reliably on Windows; WASAPI is kept as a fallback.
INPUT_HOSTAPI_PRIORITY = (
    "directsound", "coreaudio", "alsa", "pulseaudio", "mme", "wasapi", "wdm-ks",
)
# Width of the sliding settings panel inside the single main window.
PANEL_WIDTH = 520
# Welcome card (first launch): large centered card, shrinks only when the
# window itself is narrower than the card.
ONBOARDING_WIDTH = 760
ONBOARDING_MIN_WIDTH = 320
# UI font: Quicksand has no Cyrillic glyphs, so Segoe UI is the per-glyph fallback.
APP_FONT_FAMILIES = ["Quicksand", "Segoe UI"]
QUICKSAND_FONT_FILES = [
    "Quicksand-Regular.ttf", "Quicksand-Medium.ttf",
    "Quicksand-SemiBold.ttf", "Quicksand-Bold.ttf", "Quicksand-Light.ttf",
]
# --- Animation timings/steps (kept as constants so tests can wait for them) ---
PANEL_ANIM_MS = 220          # settings panel slide in/out
WHEEL_SCROLL_DURATION = 420  # smooth wheel scrolling of the settings panel
WHEEL_SCROLL_STEP = 120      # pixels per standard wheel notch (angleDelta 120)
# Character zoom (Ctrl + mouse wheel): the image is drawn into
# widget size * scale with aspect ratio kept, so scale <= 1.0 always fits
# completely inside the window and is never cropped by its edges.
ZOOM_MIN = 0.25
ZOOM_MAX = 1.0
ZOOM_STEP = 0.08             # relative change per standard wheel notch

# --- Localization: English by default, Russian via the language combo ---
LANGUAGE = "en"

TR = {
    "ui.settings.title": {"en": "SETTINGS", "ru": "НАСТРОЙКИ"},
    "ui.arrow.tooltip": {"en": "Open / close settings", "ru": "Открыть / закрыть настройки"},
    "ui.profile.title": {"en": "CHARACTER PROFILE", "ru": "ПРОФИЛЬ ПЕРСОНАЖА"},
    "ui.profile.default_name": {"en": "Character {n}", "ru": "Персонаж {n}"},
    "ui.profile.add": {"en": "New profile", "ru": "Новый профиль"},
    "ui.profile.rename": {"en": "Rename profile", "ru": "Переименовать профиль"},
    "ui.profile.delete": {"en": "Delete profile", "ru": "Удалить профиль"},
    "ui.profile.rename_title": {"en": "Rename profile", "ru": "Переименовать профиль"},
    "ui.profile.rename_prompt": {"en": "Profile name:", "ru": "Название профиля:"},
    "ui.profile.delete_title": {"en": "Delete profile", "ru": "Удалить профиль"},
    "ui.mic.title": {"en": "MICROPHONE", "ru": "МИКРОФОН"},
    "ui.mic.device": {"en": "Device", "ru": "Устройство"},
    "ui.mic.sensitivity": {"en": "Sensitivity", "ru": "Чувствительность"},
    "ui.mic.index": {"en": "Index: {v} / 1.00", "ru": "Индекс: {v} / 1.00"},
    "ui.images.title": {"en": "IMAGES", "ru": "ИЗОБРАЖЕНИЯ"},
    "ui.images.hint": {"en": "Images with a transparent background (PNG recommended), all the same size.",
                       "ru": "Картинки с прозрачным фоном (лучше PNG), одинакового размера."},
    "ui.images.add": {"en": "Add image", "ru": "Добавить картинку"},
    "ui.images.empty": {"en": "No images yet — click + to add one.",
                        "ru": "Картинок пока нет — нажмите +, чтобы добавить."},
    "ui.images.replace": {"en": "Replace", "ru": "Заменить"},
    "ui.images.delete": {"en": "Delete", "ru": "Удалить"},
    "ui.images.status": {"en": "Status", "ru": "Статус"},
    "ui.images.status_none": {"en": "Not assigned", "ru": "Не назначено"},
    "ui.images.status_idle": {"en": "Silence", "ru": "Тишина"},
    "ui.images.status_talk": {"en": "Talk {n}", "ru": "Разговор {n}"},
    "ui.images.status_blink": {"en": "Blink", "ru": "Моргание"},
    "ui.images.no_file": {"en": "No file selected", "ru": "Файл не выбран"},
    "ui.speech.title": {"en": "SPEECH", "ru": "РЕЧЬ"},
    "ui.speech.hint": {"en": "Drag each talk image's threshold marker under the loudness indicator.",
                       "ru": "Пороги разговорных картинок перетаскиваются прямо под индикатором громкости."},
    "ui.speech.thresholds": {"en": "Thresholds: {items}", "ru": "Пороги: {items}"},
    "ui.anim.title": {"en": "ANIMATION", "ru": "АНИМАЦИЯ"},
    "ui.anim.blink": {"en": "Blink", "ru": "Моргание"},
    "ui.anim.min_interval": {"en": "Min interval", "ru": "Мин. интервал"},
    "ui.anim.max_interval": {"en": "Max interval", "ru": "Макс. интервал"},
    "ui.anim.duration": {"en": "Duration", "ru": "Длительность"},
    "ui.anim.during_voice": {"en": "Blink while speaking", "ru": "Моргать во время речи"},
    "ui.anim.shake": {"en": "Shake", "ru": "Тряска"},
    "ui.anim.frame": {"en": "Frame", "ru": "Кадр"},
    "ui.anim.amplitude": {"en": "Amplitude", "ru": "Амплитуда"},
    "ui.anim.speed": {"en": "Speed", "ru": "Скорость"},
    "ui.bg.title": {"en": "BACKGROUND", "ru": "ФОН"},
    "ui.bg.mode": {"en": "Background mode", "ru": "Режим фона"},
    "ui.bg.transparent": {"en": "Transparent", "ru": "Прозрачный"},
    "ui.bg.green": {"en": "Green (chroma key)", "ru": "Зелёный (хромакей)"},
    "ui.bg.black": {"en": "Black", "ru": "Чёрный"},
    "ui.bg.custom": {"en": "Custom color", "ru": "Свой цвет"},
    "ui.bg.image": {"en": "Image", "ru": "Картинка"},
    "ui.bg.color_btn": {"en": "Background color…", "ru": "Цвет фона…"},
    "ui.bg.color_dialog": {"en": "Background color", "ru": "Цвет фона"},
    "ui.bg.image_none": {"en": "No image selected", "ru": "Картинка не выбрана"},
    "ui.bg.image_btn": {"en": "Image…", "ru": "Картинка…"},
    "ui.bg.choose_image": {"en": "Choose background image", "ru": "Выбрать картинку фона"},
    "ui.bg.note": {"en": "For a green background add a Chroma key filter to the window capture "
                         "in OBS and pick green. Do not use green elements in the PNG character "
                         "itself, or OBS will remove them too.",
                   "ru": "Для зелёного фона в OBS добавь фильтр «Хромакей» к захвату окна и "
                         "выбери зелёный цвет. Не используй зелёные элементы в самом PNG-персонаже, "
                         "иначе OBS тоже удалит их."},
    "ui.unit.s": {"en": " s", "ru": " с"},
    "ui.unit.ms": {"en": " ms", "ru": " мс"},
    "ui.unit.px": {"en": " px", "ru": " пикс."},
    "ui.unit.percent": {"en": " %", "ru": " %"},
    "audio.idle": {"en": "Microphone not started", "ru": "Микрофон не запущен"},
    "audio.active": {"en": "Microphone active", "ru": "Микрофон активен"},
    "audio.no_devices": {"en": "No microphones found", "ru": "Микрофоны не найдены"},
    "audio.no_device": {"en": "Input device not found", "ru": "Устройство ввода не найдено"},
    "audio.error": {"en": "Microphone error: {e}", "ru": "Ошибка микрофона: {e}"},
    "audio.devices_error": {"en": "Could not list devices: {e}", "ru": "Не удалось получить устройства: {e}"},
    "audio.inputs": {"en": "Inputs: {n}", "ru": "Входов: {n}"},
    "msg.settings": {"en": "Settings", "ru": "Настройки"},
    "msg.load_error": {"en": "Could not load settings:\n{e}", "ru": "Не удалось загрузить настройки:\n{e}"},
    "msg.save_error": {"en": "Could not save settings: {e}", "ru": "Ошибка сохранения настроек: {e}"},
    "msg.saved": {"en": "Settings saved: {path}", "ru": "Настройки сохранены: {path}"},
    "storage.migrate_error": {
        "en": "Could not copy old settings: {e}",
        "ru": "Не удалось скопировать старые настройки: {e}"},
    "onboarding.title": {
        "en": "Welcome to MellowTuber Studio!",
        "ru": "Добро пожаловать в MellowTuber Studio!"},
    "onboarding.arrow": {
        "en": "• Settings panel: click the arrow at the right edge of the window to open or hide it.",
        "ru": "• Панель настроек: нажми на стрелку у правого края окна, чтобы открыть или скрыть её."},
    "onboarding.zoom": {
        "en": "• Avatar size: hold Ctrl and scroll the mouse wheel to zoom in or out.",
        "ru": "• Размер аватара: удерживай Ctrl и крути колёсико мыши, чтобы увеличить или уменьшить его."},
    "onboarding.images": {
        "en": "• Status images: assign pictures to Silence, Talk and Blink, and drag each Talk image's threshold under the loudness bar.",
        "ru": "• Картинки статусов: назначь изображения на тишину, разговор и моргание, а пороги разговорных картинок перетаскивай под индикатором громкости."},
    "onboarding.anim": {
        "en": "• Animation and background: blink, shake, and a transparent, green chroma key, black, custom color or image background.",
        "ru": "• Анимация и фон: моргание, тряска и фон — прозрачный, зелёный хромакей, чёрный, свой цвет или картинка."},
    "onboarding.profiles": {
        "en": "• Character profiles: create several characters, each with its own images, thresholds, animation and background.",
        "ru": "• Профили персонажей: создавай несколько персонажей, у каждого свои картинки, пороги, анимация и фон."},
    "onboarding.storage": {
        "en": "• Storage: settings and pictures are kept in %APPDATA%\\MellowTuber Studio (settings.json and the images folder).",
        "ru": "• Хранение: настройки и картинки лежат в %APPDATA%\\MellowTuber Studio (settings.json и папка images)."},
    "onboarding.ok": {"en": "Got it", "ru": "Понятно"},
    "onboarding.close": {"en": "Close", "ru": "Закрыть"},
    "msg.error": {"en": "Error", "ru": "Ошибка"},
    "msg.image_open": {"en": "Could not open this image.", "ru": "Не удалось открыть это изображение."},
    "msg.image_save": {"en": "Could not save the image:\n{e}", "ru": "Не удалось сохранить изображение:\n{e}"},
    "msg.bg_save": {"en": "Could not save the background image:\n{e}",
                    "ru": "Не удалось сохранить картинку фона:\n{e}"},
    "msg.delete_title": {"en": "Delete image", "ru": "Удалить картинку"},
    "msg.delete_ask": {"en": 'Delete image "{name}"?', "ru": "Удалить картинку «{name}»?"},
    "msg.status_conflict_title": {"en": "Status already in use", "ru": "Статус уже занят"},
    "msg.status_conflict_ask": {
        "en": 'Status "{status}" is already assigned to image "{name}". Reassign?',
        "ru": "Статус «{status}» уже занят картинкой «{name}». Переназначить?"},
    "msg.dont_ask_again": {"en": "Don't ask again", "ru": "Больше не показывать"},
    "msg.yes": {"en": "Yes", "ru": "Да"},
    "msg.no": {"en": "No", "ru": "Нет"},
    "msg.profile_name_taken": {"en": 'A profile named "{name}" already exists.',
                               "ru": "Профиль с названием «{name}» уже существует."},
    "msg.profile_delete_ask": {
        "en": 'Delete profile "{name}" with all its images and settings?',
        "ru": "Удалить профиль «{name}» со всеми его картинками и настройками?"},
    "msg.profile_last": {"en": "The last profile cannot be deleted.",
                         "ru": "Последний профиль нельзя удалить."},
    "file.png": {"en": "Choose image", "ru": "Выбрать изображение"},
    "file.bg": {"en": "Choose background image", "ru": "Выбрать картинку фона"},
    "img.default_name": {"en": "Image {n}", "ru": "Картинка {n}"},
}

# Distinct marker colors on the threshold ruler, cycled per image.
MARKER_COLORS = ["#8e7cff", "#54a8ff", "#ff9a52", "#39d6a5", "#ff6fa5",
                 "#ffd166", "#6ee7b7", "#c78bff"]


def tr(key, **kwargs):
    """Translate a key in the current language (falls back to English)."""
    entry = TR.get(key, {})
    template = entry.get(LANGUAGE) or entry.get("en") or key
    try:
        return template.format(**kwargs)
    except Exception:
        return template


def set_language(lang):
    global LANGUAGE
    LANGUAGE = "ru" if lang == "ru" else "en"


# --- Fonts: Quicksand with a Segoe UI fallback for Cyrillic ----------------

_FONTS_LOADED = False


def _resource_base_dirs():
    """Folders that may contain bundled resources, in priority order:
    PyInstaller _MEIPASS (the _internal folder in a onedir build), the
    folder next to the exe (where the `resources` folder lives in the
    installed onedir layout, plus `_internal` explicitly), and the source
    folder (running from sources)."""
    dirs = []

    def add(path):
        path = Path(path)
        if path not in dirs:
            dirs.append(path)

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        add(meipass)
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        add(exe_dir)
        add(exe_dir / "_internal")
    add(Path(__file__).resolve().parent)
    return dirs


def _font_search_dirs():
    """Folders that may hold the bundled Quicksand TTFs: resources/Quicksand
    next to the exe (installed onedir layout), _MEIPASS/Quicksand (PyInstaller
    data), and the source tree variants."""
    dirs = []
    for base in _resource_base_dirs():
        dirs.append(base / "resources" / "Quicksand" / "static")
        dirs.append(base / "resources" / "Quicksand")
        dirs.append(base / "Quicksand" / "static")
        dirs.append(base / "Quicksand")
    return dirs


def load_application_fonts():
    """Register the bundled Quicksand static weights (idempotent)."""
    global _FONTS_LOADED
    if _FONTS_LOADED:
        return
    for directory in _font_search_dirs():
        if not directory.is_dir():
            continue
        for filename in QUICKSAND_FONT_FILES:
            candidate = directory / filename
            if candidate.is_file():
                QFontDatabase.addApplicationFont(str(candidate))
    _FONTS_LOADED = True


def ensure_application_font(app=None):
    """Load Quicksand and make it the application font once per process."""
    app = app or QApplication.instance()
    if app is None:
        return
    load_application_fonts()
    if getattr(app, "_mellow_font_applied", False):
        return
    font = QFont()
    font.setFamilies(APP_FONT_FAMILIES)
    font.setPointSize(10)
    app.setFont(font)
    app._mellow_font_applied = True


def ui_font(point_size, bold=False):
    """QFont for custom painting: Quicksand with a Cyrillic-capable fallback."""
    font = QFont()
    font.setFamilies(APP_FONT_FAMILIES)
    font.setPointSize(point_size)
    if bold:
        font.setWeight(QFont.Weight.Bold)
    return font


# --- Application icon (taskbar / window) -----------------------------------

WINDOWS_APP_ID = "MellowTuber.Studio"


def app_icon_path():
    """Path of the bundled icon.ico: resources/icon.ico next to the exe
    (installed onedir layout), _MEIPASS/icon.ico, or the source folder."""
    candidates = []
    for base in _resource_base_dirs():
        candidates.append(base / "resources" / "icon.ico")
        candidates.append(base / "icon.ico")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


# --- Bundled starter character profiles (generic template folders) ---------

def starter_profile_dirs():
    """Folders with bundled starter characters. Each folder holds
    profile.json and the images it references.

    Packaged build: <resources>/starter/<name>/ next to the exe, under
    _MEIPASS/_internal, etc. Source tree: any project-root subfolder that
    contains profile.json (e.g. example/). Nothing is hardcoded to a
    particular character name."""
    found = []
    seen = set()

    def add(path):
        path = Path(path)
        try:
            key = path.resolve()
        except Exception:
            key = path
        if key in seen or not (path / STARTER_PROFILE_FILE).is_file():
            return
        seen.add(key)
        found.append(path)

    for base in _resource_base_dirs():
        root = base / "resources" / STARTER_RESOURCE_DIR
        if root.is_dir():
            for entry in sorted(root.iterdir()):
                if entry.is_dir():
                    add(entry)
    if not getattr(sys, "frozen", False):
        project_root = Path(__file__).resolve().parent
        for entry in sorted(project_root.iterdir()):
            if entry.is_dir():
                add(entry)
    return found


def load_starter_profiles(images_dir=None, templates=None):
    """Install bundled starter characters into the user data folder.

    Reads profile.json from every template folder, copies its files into
    images/<id>/ and returns ready profile entries for settings.json. Used
    only on a fresh start (no settings.json yet); after that the profiles
    are ordinary user profiles stored in %APPDATA% and fully editable."""
    images = Path(images_dir) if images_dir is not None else IMAGES_DIR
    folders = list(templates) if templates is not None else starter_profile_dirs()
    profiles = []
    used_ids = set()
    for folder in folders:
        folder = Path(folder)
        try:
            raw = json.loads((folder / STARTER_PROFILE_FILE).read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(raw, dict):
            continue
        pid = str(raw.get("id") or folder.name)
        # Profile ids double as folder names (same rule as _normalize_profiles).
        if not re.match(r"^[A-Za-z0-9_-]+$", pid) or pid in used_ids:
            continue
        name = str(raw.get("name") or pid).strip() or pid
        raw_data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
        try:
            data = json.loads(json.dumps(raw_data))  # deep copy of the template
        except Exception:
            continue
        target = images / pid
        try:
            target.mkdir(parents=True, exist_ok=True)
            for src in sorted(folder.iterdir()):
                if src.is_file() and src.name != STARTER_PROFILE_FILE:
                    shutil.copy2(src, target / src.name)
        except Exception:
            continue
        # Keep only image slots whose file was actually copied.
        items = data.get("image_list")
        clean_items = []
        talk_keys = set()
        if isinstance(items, list):
            for item in items:
                if not isinstance(item, dict):
                    continue
                key = str(item.get("key") or "")
                filename = str(item.get("file") or "")
                if not key or not filename or not (target / filename).is_file():
                    continue
                if any(existing["key"] == key for existing in clean_items):
                    continue
                status = str(item.get("status") or "")
                clean_items.append({
                    "key": key,
                    "name": str(item.get("name") or filename),
                    "file": filename,
                    "status": status,
                })
                if re.match(r"talk\d+$", status):
                    talk_keys.add(key)
        data["image_list"] = clean_items
        saved_thresholds = data.get("thresholds")
        data["thresholds"] = {
            str(key): float(value)
            for key, value in (saved_thresholds.items()
                               if isinstance(saved_thresholds, dict) else ())
            if str(key) in talk_keys
        }
        if not isinstance(data.get("shake"), dict):
            data["shake"] = {}
        used_ids.add(pid)
        profiles.append({"id": pid, "name": name, "data": data})
    return profiles


def app_icon():
    path = app_icon_path()
    return QIcon(str(path)) if path is not None else QIcon()


def set_windows_app_user_model_id():
    """Give the process its own taskbar identity, so Windows shows the
    application's icon (not the generic python.exe one) and groups its
    windows correctly."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(WINDOWS_APP_ID)
    except Exception:
        pass


def apply_application_icon(app=None):
    """Set the icon on the application (dialogs, taskbar) and return it."""
    app = app or QApplication.instance()
    icon = app_icon()
    if app is not None and not icon.isNull():
        app.setWindowIcon(icon)
    return icon


def _migrate_statuses(items, keep_explicit_empty=False):
    """Assign a status to every image in a settings image_list.

    New-format entries already carry a status (duplicates keep the first
    occurrence). Legacy keys (idle/talk1/talk2/shout) keep their meaning.
    Everything left unassigned (v0.6 image_list without statuses) becomes
    the silence image for the first entry, the rest get the lowest free
    talk status in list order.

    With keep_explicit_empty (new profiles format) an entry that already has
    a "status" key is left alone even if that status is "" (not assigned, or
    an empty image slot); only entries without the key are migrated.
    """
    legacy_status = {"idle": "idle", "talk1": "talk1", "talk2": "talk2",
                     "shout": "talk3"}
    items[:] = [item for item in items if isinstance(item, dict)]
    decided = set()
    if keep_explicit_empty:
        for item in items:
            if "status" in item:
                item["status"] = str(item.get("status") or "")
                decided.add(id(item))
    used = set()
    for item in items:
        status = str(item.get("status") or "")
        if status and status in used:
            item["status"] = ""
        elif status:
            used.add(status)
    for item in items:
        if id(item) in decided or item.get("status"):
            continue
        mapped = legacy_status.get(str(item.get("key") or ""))
        if mapped and mapped not in used:
            item["status"] = mapped
            used.add(mapped)
    for item in items:
        if id(item) in decided or item.get("status"):
            continue
        if "idle" not in used:
            item["status"] = "idle"
            used.add("idle")
            continue
        number = 1
        while f"talk{number}" in used:
            number += 1
        item["status"] = f"talk{number}"
        used.add(f"talk{number}")
    return items


class _FitWidthWidget(QWidget):
    """Panel body that never demands more width than the scroll viewport,
    so the horizontal scrollbar can never appear."""

    def minimumSizeHint(self):
        hint = super().minimumSizeHint()
        return QSize(0, hint.height())


class AvatarView(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(420, 420)
        self.setWindowTitle("MellowTuber Preview")
        self.images = {}      # image key -> QPixmap; empty by default
        self.shake = {}       # image key -> {"amplitude":…, "speed":…}
        self.state = None     # base image key (talk or silence); None = background only
        self.blink_key = None    # image key drawn as the blink overlay (if any)
        self.blink_active = False  # True while the blink overlay is shown
        self.background_mode = "transparent"
        self.background_color = QColor("#151922")
        self.background_image = None
        self.side_button = None
        self.green = QColor(0, 255, 0)
        self.scale = 1.0
        # Caches for expensive SmoothTransformation scaled pixmaps.
        self._scaled_cache = {}
        self._bg_scaled = None

    def set_image(self, state, path):
        pix = QPixmap(path)
        if pix.isNull():
            return False
        self.images[state] = pix
        self._scaled_cache.clear()
        self.update()
        return True

    def zoom_by(self, notches):
        """Zoom the character in/out (positive = closer). The scale is clamped
        to [ZOOM_MIN, ZOOM_MAX]; ZOOM_MAX = 1.0 keeps the whole picture inside
        the view, so it is never cropped by the window edges."""
        factor = 1.0 + ZOOM_STEP * float(notches)
        if factor <= 0:
            new_scale = ZOOM_MIN
        else:
            new_scale = max(ZOOM_MIN, min(ZOOM_MAX, self.scale * factor))
        new_scale = round(new_scale, 4)
        if new_scale != self.scale:
            self.scale = new_scale
            self.update()
        return self.scale

    def wheelEvent(self, event):
        # Ctrl + wheel over the canvas zooms the character. A plain wheel is
        # left to the parent (the panel has its own smooth-scroll handling).
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            delta = event.angleDelta().y()
            if delta == 0:
                delta = event.pixelDelta().y()
            if delta:
                self.zoom_by(delta / 120.0)
                event.accept()
                return
        super().wheelEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if self.background_mode == "green":
            p.fillRect(self.rect(), self.green)
        elif self.background_mode == "black":
            p.fillRect(self.rect(), QColor(0, 0, 0))
        elif self.background_mode == "color":
            p.fillRect(self.rect(), self.background_color)
        elif self.background_mode == "image":
            image = self.background_image
            if image is not None and not image.isNull():
                fitted = self._fit_background(image)
                p.drawPixmap((self.width() - fitted.width()) // 2,
                             (self.height() - fitted.height()) // 2, fitted)
            else:
                p.fillRect(self.rect(), QColor("#11131a"))
        else:
            p.fillRect(self.rect(), Qt.GlobalColor.transparent)

        pix = self.images.get(self.state) if self.state else None
        if pix and not pix.isNull():
            cfg = self.shake.get(self.state, {"amplitude": 0, "speed": 0})
            self._draw_character(p, pix, cfg)
        # Blink overlay: drawn on top of the current image (talk or silence).
        if self.blink_active and self.blink_key:
            blink_pix = self.images.get(self.blink_key)
            if blink_pix and not blink_pix.isNull():
                cfg = self.shake.get(self.blink_key, {"amplitude": 0, "speed": 0})
                self._draw_character(p, blink_pix, cfg)
        p.end()

    def _fit_background(self, image):
        key = (image.cacheKey(), self.width(), self.height(),
               self.devicePixelRatioF())
        cached = self._bg_scaled
        if cached is not None and cached[0] == key:
            return cached[1]
        fitted = image.scaled(
            self.width(), self.height(),
            Qt.AspectRatioMode.KeepAspectRatioByExpanding,
            Qt.TransformationMode.SmoothTransformation
        )
        self._bg_scaled = (key, fitted)
        return fitted

    def _draw_character(self, p, pix, cfg):
        target_w = max(1, int(self.width() * self.scale))
        target_h = max(1, int(self.height() * self.scale))
        cache_key = (pix.cacheKey(), target_w, target_h,
                     self.devicePixelRatioF())
        target = self._scaled_cache.get(cache_key)
        if target is None:
            target = pix.scaled(
                target_w, target_h,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
            if len(self._scaled_cache) >= 16:
                self._scaled_cache.clear()
            self._scaled_cache[cache_key] = target
        amp = float(cfg.get("amplitude", 0))
        speed_pct = float(cfg.get("speed", 0))
        phase = time.monotonic() * (0.25 + speed_pct / 100.0 * 8.0) * 2.0 * np.pi
        dx = amp * np.sin(phase)
        dy = amp * 0.70 * np.sin(phase * 1.31 + 0.9)
        angle = np.sin(phase * 0.77) * min(amp * 0.10, 3.0)
        p.save()
        p.translate(self.width() / 2 + dx, self.height() / 2 + dy)
        p.rotate(angle)
        p.drawPixmap(-target.width() // 2, -target.height() // 2, target)
        p.restore()

    def resizeEvent(self, event):
        self._scaled_cache.clear()
        self._bg_scaled = None
        self._layout_side_button()
        super().resizeEvent(event)

    def _layout_side_button(self):
        """Keep the settings arrow pinned to the right edge of this view."""
        button = self.side_button
        if button is None:
            return
        button.move(self.width() - button.width() - 6,
                    (self.height() - button.height()) // 2)


class ThresholdScale(QWidget):
    """Draggable thresholds for talk images on a 0.00–1.00 loudness ruler.

    Only talk images (talk1, talk2, …) have markers here; each marker is
    numbered like its talk status. Thresholds are fully independent (no
    ordering/gap constraints between markers).
    """
    def __init__(self, on_change, parent=None):
        super().__init__(parent)
        self.values = {}    # image key -> threshold 0..1
        self.names = {}     # image key -> display name
        self.numbers = {}   # image key -> marker number (talk status number)
        self.order = []     # image keys in marker order
        self.on_change = on_change
        self.level = 0.0
        self.active_key = None
        self.hover_key = None
        self._font = ui_font(8)
        self._font_bold = ui_font(8, bold=True)
        self._last_painted_level = 0.0
        self.setMinimumHeight(118)
        self.setMouseTracking(True)

    def set_level(self, value):
        new_level = max(0.0, min(1.0, float(value)))
        self.level = new_level
        # Repaint only when visible and the shown value actually moved.
        if not self.isVisible():
            return
        if abs(new_level - self._last_painted_level) >= 0.005:
            self.update()

    def set_entries(self, entries):
        """entries: list of (key, name, threshold, number) in marker order."""
        self.order = [key for key, _name, _value, _number in entries]
        self.names = {key: name for key, name, _value, _number in entries}
        self.values = {key: float(value) for key, _name, value, _number in entries}
        self.numbers = {key: int(number) for key, _name, _value, number in entries}
        if self.active_key not in self.values:
            self.active_key = None
        if self.hover_key not in self.values:
            self.hover_key = None
        self.update()

    def set_values(self, values):
        self.values.update({k: float(v) for k, v in values.items() if k in self.values})
        self.update()

    def _x(self, value):
        left, right = 28, max(29, self.width() - 28)
        return left + value * (right - left)

    def _value(self, x):
        left, right = 28, max(29, self.width() - 28)
        return max(0.0, min(1.0, (x - left) / (right - left)))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        left, right = 28, self.width() - 28
        y = 58
        p.setPen(QColor("#3b4358"))
        p.drawLine(left, y, right, y)

        p.setFont(self._font)
        for value in (0.0, 0.25, 0.50, 0.75, 1.0):
            x = self._x(value)
            p.setPen(QColor("#8f9ab2"))
            p.drawLine(int(x), y - 7, int(x), y + 7)
            label = f"{value:.2f}"
            p.drawText(int(x - 18), y + 27, 36, 16, Qt.AlignmentFlag.AlignHCenter, label)

        # Live level indicator.
        lx = self._x(self.level)
        p.setPen(QColor("#39d6a5"))
        p.setBrush(QColor("#39d6a5"))
        p.drawLine(int(lx), 17, int(lx), y + 1)
        p.drawEllipse(int(lx - 4), 12, 8, 8)
        p.drawText(max(0, min(self.width() - 62, int(lx - 28))), 10, 58, 15,
                   Qt.AlignmentFlag.AlignHCenter, f"{self.level:.2f}")

        # One marker per talk image, numbered like its talk status; the name
        # is shown while hovering or dragging the marker.
        p.setFont(self._font_bold)
        for index, key in enumerate(self.order):
            if key not in self.values:
                continue
            x = self._x(self.values[key])
            color = QColor(MARKER_COLORS[index % len(MARKER_COLORS)])
            p.setPen(color)
            p.setBrush(color)
            points = [(int(x), y - 2), (int(x - 7), y - 14), (int(x + 7), y - 14)]
            p.drawPolygon(QPolygon([QPoint(a, b) for a, b in points]))
            number = self.numbers.get(key, index + 1)
            p.drawText(max(0, min(self.width() - 60, int(x - 30))), y - 32, 60, 16,
                       Qt.AlignmentFlag.AlignHCenter, str(number))
            if key in (self.active_key, self.hover_key):
                name = self.names.get(key, key)
                metrics = QFontMetrics(p.font())
                elided = metrics.elidedText(name, Qt.TextElideMode.ElideRight,
                                            self.width() - 8)
                p.drawText(max(0, min(self.width() - 100, int(x - 50))), y - 50,
                           100, 16, Qt.AlignmentFlag.AlignHCenter, elided)
        self._last_painted_level = self.level
        p.end()

    def _marker_at(self, x):
        candidates = sorted(
            ((abs(self._x(self.values[key]) - x), key)
             for key in self.order if key in self.values),
            key=lambda item: item[0]
        )
        if candidates and candidates[0][0] <= 24:
            return candidates[0][1]
        return None

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        key = self._marker_at(event.position().x())
        if key:
            self.active_key = key
            self._move_active(event.position().x())

    def mouseMoveEvent(self, event):
        if self.active_key:
            self._move_active(event.position().x())
            return
        # Hover feedback: show the image name above the nearest marker.
        hover = self._marker_at(event.position().x())
        if hover != self.hover_key:
            self.hover_key = hover
            self.update()
        if hover:
            number = self.numbers.get(hover, self.order.index(hover) + 1)
            value = self.values.get(hover, 0.0)
            self.setToolTip(f"{number}. {self.names.get(hover, hover)} — {value:.2f}")
        else:
            self.setToolTip("")

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.active_key = None

    def leaveEvent(self, event):
        if self.hover_key is not None:
            self.hover_key = None
            self.setToolTip("")
            self.update()
        super().leaveEvent(event)

    def _move_active(self, x):
        if not self.active_key:
            return
        # Fully independent thresholds: clamp only, no neighbour constraints.
        value = round(max(0.0, min(1.0, self._value(x))), 2)
        self.values[self.active_key] = value
        self.update()
        self.on_change(self.active_key, value)


class _ChevronButton(QPushButton):
    """Flat rounded button that paints a chevron itself (no font glyphs that
    Quicksand/Segoe UI might lack). Used for the spin box step buttons."""

    def __init__(self, direction, parent=None):
        super().__init__(parent)
        self._direction = direction
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRepeat(True)
        self.setAutoRepeatDelay(350)
        self.setAutoRepeatInterval(60)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if self.isDown():
            bg, fg = QColor("#7565e8"), QColor("#ffffff")
        elif self.underMouse() and self.isEnabled():
            bg, fg = QColor("#30394d"), QColor("#ffffff")
        else:
            bg, fg = None, QColor("#aeb8d0")
        if bg is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(rect, 5, 5)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        if self._direction == "up":
            pts = [QPointF(cx - 4, cy + 2), QPointF(cx, cy - 2.2), QPointF(cx + 4, cy + 2)]
        else:
            pts = [QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2.2), QPointF(cx + 4, cy - 2)]
        pen = QPen(fg, 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolyline(pts)
        p.end()


class _GlyphButton(QPushButton):
    """Small square icon button (pencil / cross) painted with QPainter, so it
    does not depend on font glyphs missing from Quicksand and its fallback."""

    def __init__(self, glyph, parent=None):
        super().__init__(parent)
        self._glyph = glyph
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if self.isDown():
            bg, fg = QColor("#7565e8"), QColor("#ffffff")
        elif self.underMouse() and self.isEnabled():
            bg, fg = QColor("#30394d"), QColor("#ffffff")
        else:
            bg, fg = QColor("#242a39"), QColor("#c7d0e6")
        p.setPen(QPen(QColor("#3b4358"), 1))
        p.setBrush(bg)
        p.drawRoundedRect(rect, 8, 8)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        pen = QPen(fg, 1.9)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        if self._glyph == "cross":
            p.drawLine(QPointF(cx - 4, cy - 4), QPointF(cx + 4, cy + 4))
            p.drawLine(QPointF(cx + 4, cy - 4), QPointF(cx - 4, cy + 4))
        elif self._glyph == "pencil":
            # Body, eraser cap and the nib at the lower-left end.
            p.drawLine(QPointF(cx - 3.5, cy + 3.5), QPointF(cx + 4, cy - 4))
            p.drawLine(QPointF(cx + 2.2, cy - 5.4), QPointF(cx + 5.4, cy - 2.2))
            p.drawLine(QPointF(cx - 4.8, cy + 4.8), QPointF(cx - 3.2, cy + 3.2))
        p.end()


class _Combo(QComboBox):
    """QComboBox with the native arrow replaced by a neat rounded drop-down
    button and a crisp painted chevron (visible in language, profile, device,
    status, background-mode combos alike)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)

    def enterEvent(self, event):
        super().enterEvent(event)
        self.update()

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self.update()

    def showPopup(self):
        super().showPopup()
        self.update()

    def hidePopup(self):
        super().hidePopup()
        self.update()

    def _drop_button_rect(self):
        width = min(24.0, max(10.0, self.width() - 6.0))
        height = min(22.0, max(10.0, self.height() - 8.0))
        x = self.width() - width - 3.0
        y = (self.height() - height) / 2.0
        return QRectF(x, y, width, height)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self._drop_button_rect()
        popup_open = self.view() is not None and self.view().isVisible()
        hovered = self.underMouse() and self.isEnabled()
        if not self.isEnabled():
            bg, fg = QColor("#232936"), QColor("#5c657a")
        elif popup_open:
            bg, fg = QColor("#7565e8"), QColor("#ffffff")
        elif hovered:
            bg, fg = QColor("#3a445c"), QColor("#ffffff")
        else:
            bg, fg = QColor("#2a3142"), QColor("#c7bfff")
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, 6, 6)
        cx, cy = rect.center().x(), rect.center().y()
        pen = QPen(fg, 1.8)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPolyline([QPointF(cx - 4, cy - 2), QPointF(cx, cy + 2.2),
                        QPointF(cx + 4, cy - 2)])
        p.end()


class _ArrowSpinBox(QSpinBox):
    """QSpinBox with native buttons hidden and two overlay arrow buttons.

    Keeps the normal QSpinBox API (value/setValue/valueChanged/setRange/
    setSuffix/stepUp/stepDown), so existing code works unchanged. The buttons
    auto-repeat while held; the mouse wheel never changes the value because
    the main window's application event filter redirects wheel events over
    the settings panel to smooth scrolling.
    """
    BTN_WIDTH = 22

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("arrowSpin")
        self.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
        self.setMinimumHeight(32)
        self.up_button = _ChevronButton("up", self)
        self.up_button.setObjectName("spinStepUp")
        self.down_button = _ChevronButton("down", self)
        self.down_button.setObjectName("spinStepDown")
        self.up_button.clicked.connect(self.stepUp)
        self.down_button.clicked.connect(self.stepDown)
        self._layout_buttons()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._layout_buttons()

    def _layout_buttons(self):
        width, height = self.width(), self.height()
        inset = 2
        available = max(2, height - 2 * inset)
        top_h = available // 2
        x = max(0, width - self.BTN_WIDTH - 1)
        self.up_button.setGeometry(x, inset, self.BTN_WIDTH, top_h)
        self.down_button.setGeometry(x, inset + top_h, self.BTN_WIDTH, available - top_h)
        self.up_button.raise_()
        self.down_button.raise_()


class AudioMeter:
    def __init__(self):
        self.stream = None
        self.level = 0.0
        self.device = None
        self.gain = 1.0

    def callback(self, indata, frames, timing, status):
        if indata.size:
            data = indata if indata.dtype == np.float32 else indata.astype(np.float32)
            rms = float(np.sqrt(np.mean(np.square(data))))
            self.level = min(1.0, rms * self.gain * 5.0)

    def stop(self):
        if self.stream:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
            self.stream = None

    def start(self, device):
        self.stop()
        self.device = device
        self.stream = sd.InputStream(
            device=device, channels=1, samplerate=44100,
            blocksize=1024, callback=self.callback
        )
        self.stream.start()


def _hostapi_priority(name):
    lowered = str(name or "").lower()
    for rank, token in enumerate(INPUT_HOSTAPI_PRIORITY):
        if token in lowered:
            return rank
    return len(INPUT_HOSTAPI_PRIORITY)


def _select_input_devices(devices, hostapis):
    """Input-capable devices without duplicates across host APIs.

    PortAudio lists the same physical microphone once per host API (MME,
    DirectSound, WASAPI, WDM-KS), which floods the device combo. We use the
    single most suitable host API that has inputs and drop repeated names."""
    hostapi_names = []
    for api in hostapis or []:
        hostapi_names.append(str(api.get("name") or "") if isinstance(api, dict) else "")
    groups = {}
    group_names = {}
    for index, dev in enumerate(devices or []):
        if not isinstance(dev, dict):
            continue
        try:
            channels = int(dev.get("max_input_channels", 0) or 0)
        except (TypeError, ValueError):
            channels = 0
        if channels <= 0:
            continue
        name = str(dev.get("name") or "").strip() or f"Input {index}"
        api_idx = dev.get("hostapi")
        api_name = (hostapi_names[api_idx]
                    if isinstance(api_idx, int) and 0 <= api_idx < len(hostapi_names)
                    else "")
        api_key = api_name if api_name else f"#{api_idx}"
        groups.setdefault(api_key, []).append({
            "index": index, "name": name, "channels": channels,
            "hostapi_name": api_name,
        })
        group_names.setdefault(api_key, api_name)
    if not groups:
        return []
    chosen_key = min(groups, key=lambda key: _hostapi_priority(group_names.get(key, "")))
    result = []
    seen = set()
    for entry in groups[chosen_key]:
        norm = entry["name"].casefold()
        if norm in seen:
            continue
        seen.add(norm)
        result.append(entry)
    return result


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        # Window/taskbar icon (the spec also embeds icon.ico into the exe).
        self.setWindowIcon(apply_application_icon())
        self.resize(1160, 740)
        self.audio = AudioMeter()
        self.view = AvatarView()
        # Debounced persistence for continuous controls (explicit
        # save_settings() still writes immediately and cancels the timer).
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DEBOUNCE_MS)
        self._save_timer.timeout.connect(self._write_settings)
        # Cached avatar lookups / last displayed values (see update_avatar).
        self._avatar_talks = []        # [(key, threshold), ...] in list order
        self._avatar_idle_key = None
        self._avatar_blink_key = None
        self._avatar_talk_keys = set()
        self._last_meter_pct = 0
        self._last_index_text = None
        self._last_readout_key = None
        self._last_readout_text = None
        self._last_view_paint_key = None
        self._overlay_synced = False
        self.talk_frame = 0
        self.last_talk_switch = time.monotonic()
        self.last_blink = time.monotonic()
        self.blink_until = 0
        self.blink_next = random.uniform(3.0, 6.0)
        self.current_state = None
        self.hold_until = 0
        # Image list: [{"key":…, "name":…, "file":…, "status":…}, …] — empty
        # by default. status: "" (not assigned), "idle", "talkN" or "blink";
        # only talk images take part in self.thresholds (same key).
        self.image_list = []
        self.thresholds = {}
        self.image_paths = {}      # key -> full path inside IMAGES_DIR
        self.status_conflict_warn = True   # "don't ask again" flag, saved
        self.status_combos = {}    # key -> status combo in the image row
        self.shake_widgets = {}    # key -> (amp spinbox, speed spinbox)
        # Character profiles: [{"id": "pN", "name": …, "data": {…}}, …].
        # Each profile owns its images, thresholds, shake, blink timing and
        # background; files live in IMAGES_DIR / <profile id>.
        self.profiles = []
        self.active_profile_id = None
        self._profile_dir = IMAGES_DIR   # folder of the active profile's files
        self._shake_values = {}    # key -> (amplitude, speed); survives rebuilds
        # Single-window UI state: sliding settings panel inside the canvas.
        self.panel_open = False
        self._panel_width = 0
        self._panel_anim = None
        self._scroll_anim = None
        self._scroll_target = 0
        self._scroll_applying = False
        self._window_active = False
        self._audio_status = ("audio.idle", {})
        self._device_channels = []  # input channel counts, for tooltips
        self._i18n = []             # (widget, key, property) for retranslation
        self.background_image_path = None
        # One-time welcome overlay (first launch only; flag kept in settings).
        self.onboarding = None
        self.onboarding_shown = False
        # Prevent UI signals (especially device refresh) from overwriting
        # the existing profile before it has been restored.
        self._loading_settings = True
        # Load Quicksand and make it the application font before any widget
        # (and the stylesheet) is created.
        ensure_application_font()
        self.build_ui()
        self._init_panel_animations()
        self.refresh_devices()
        self.load_settings()
        self._loading_settings = False
        # Create a profile on first launch, or normalize the restored profile.
        self.save_settings()
        if not self.onboarding_shown:
            self._show_onboarding()
        # The microphone starts automatically and keeps running until exit.
        self._auto_start_audio()
        if STORAGE_NOTICE:
            notice_key, notice_kwargs = STORAGE_NOTICE
            self._set_audio_status(notice_key, **notice_kwargs)

        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_avatar)
        self.timer.start(30)

        # Robust window-activation tracking (works together with changeEvent):
        # a periodic isActiveWindow() poll guarantees the arrow and the panel
        # never stay visible while the window (or the app) is inactive.
        self._activation_timer = QTimer(self)
        self._activation_timer.timeout.connect(self._refresh_activation)
        self._activation_timer.start(250)

        # Application-level focus tracking (best effort on top of changeEvent
        # and the poll timer above).
        app_instance = QApplication.instance()
        if app_instance is not None:
            app_instance.installEventFilter(self)

    def build_ui(self):
        self.setStyleSheet("""
            QMainWindow, QWidget { background: #11131a; color: #e8eaf2; font-family: "Quicksand", "Segoe UI"; }
            QGroupBox { border: 1px solid #303544; border-radius: 12px; margin-top: 12px; padding: 12px; font-weight: 600; }
            QGroupBox::title { subcontrol-origin: margin; left: 12px; padding: 0 6px; color: #aeb8d0; }
            QPushButton { background: #242a39; border: 1px solid #3b4358; border-radius: 8px; padding: 7px 11px; }
            QPushButton:hover { background: #30394d; }
            QPushButton#primary { background: #7565e8; border: 0; font-weight: 700; }
            QPushButton#sideArrow { background: #1b202c; border: 1px solid #3b4358; border-radius: 15px; color: #9c8cff; font-size: 17px; font-weight: 700; padding: 0; }
            QPushButton#sideArrow:hover { background: #30394d; color: #c7bfff; }
            QComboBox, QSpinBox, QDoubleSpinBox { background: #1b202c; border: 1px solid #343c4e; border-radius: 9px; padding: 6px; }
            QComboBox { padding: 6px 34px 6px 10px; }
            QComboBox:hover { border-color: #4a5570; }
            QComboBox:focus { border-color: #7565e8; }
            QComboBox::drop-down { border: 0; background: transparent; width: 32px; }
            QComboBox::down-arrow { image: none; width: 0px; height: 0px; }
            QComboBox QAbstractItemView { background: #1b202c; color: #e8eaf2; border: 1px solid #343c4e; outline: 0; selection-background-color: #7565e8; selection-color: #ffffff; }
            QSpinBox#arrowSpin { padding: 6px 26px 6px 8px; }
            QSlider::groove:horizontal { height: 6px; background: #343b4b; border-radius: 3px; }
            QSlider::handle:horizontal { background: #9c8cff; width: 16px; margin: -5px 0; border-radius: 8px; }
            QLabel#muted { color: #929bb0; }
            QScrollArea { border: 0; background: transparent; }
            QWidget#panelHost { border-left: 1px solid #303544; }
            QScrollBar:vertical { background: transparent; width: 14px; margin: 0; border: 0; }
            QScrollBar::groove:vertical { background: #272d3d; width: 4px; margin: 0 5px; border-radius: 2px; }
            QScrollBar::handle:vertical { background: #7565e8; min-height: 40px; margin: 0 2px; border-radius: 5px; }
            QScrollBar::handle:vertical:hover { background: #9c8cff; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { border: none; background: none; height: 0px; width: 0px; }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
            QScrollBar::up-arrow:vertical, QScrollBar::down-arrow:vertical { width: 0px; height: 0px; background: none; border: none; }
        """)
        # One window: the character always fills the canvas, the settings panel
        # overlays the right side and only appears while the window is active.
        canvas = QWidget()
        root = QHBoxLayout(canvas)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.view, 1)

        self.arrow = QPushButton("›", self.view)
        self.arrow.setObjectName("sideArrow")
        self.arrow.setFixedSize(30, 76)
        self.arrow.setCursor(Qt.CursorShape.PointingHandCursor)
        self.arrow.clicked.connect(self.toggle_panel)
        self.view.side_button = self.arrow
        self.arrow.hide()
        self._t(self.arrow, "ui.arrow.tooltip", "tooltip")

        self.panel = QWidget()
        self.panel.setObjectName("panelHost")
        panel_layout = QVBoxLayout(self.panel)
        panel_layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        # The horizontal scrollbar must never appear: content width is forced
        # to the viewport (_FitWidthWidget) and wide widgets are avoided.
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body_host = _FitWidthWidget()
        body_host.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        body = QVBoxLayout(body_host)
        body.setContentsMargins(14, 14, 14, 16)
        body.setSpacing(10)

        header = QHBoxLayout()
        panel_title = QLabel()
        panel_title.setStyleSheet("font-size:14px;font-weight:800;letter-spacing:1px;color:#aeb8d0")
        self._t(panel_title, "ui.settings.title", "text")
        header.addWidget(panel_title, 1)
        # Language switcher: English / Русский (items keep their native names).
        self.lang_combo = _Combo()
        self.lang_combo.addItem("English", "en")
        self.lang_combo.addItem("Русский", "ru")
        self.lang_combo.setMinimumContentsLength(6)
        self.lang_combo.currentIndexChanged.connect(self.on_language_changed)
        header.addWidget(self.lang_combo)
        body.addLayout(header)

        # --- Character profile: its own images and settings ---
        prof_group = QGroupBox()
        self._t(prof_group, "ui.profile.title", "title")
        pv = QVBoxLayout(prof_group)
        pv.setSpacing(7)
        prof_row = QHBoxLayout()
        prof_row.setSpacing(6)
        self.profile_combo = _Combo()
        # Long profile names elide instead of widening the panel.
        self.profile_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.profile_combo.setMinimumContentsLength(8)
        self.profile_combo.currentIndexChanged.connect(self.on_profile_changed)
        prof_row.addWidget(self.profile_combo, 1)
        self.profile_add_btn = QPushButton("+")
        self.profile_add_btn.setFixedSize(34, 30)
        self.profile_add_btn.clicked.connect(self.add_profile)
        self._t(self.profile_add_btn, "ui.profile.add", "tooltip")
        prof_row.addWidget(self.profile_add_btn)
        self.profile_rename_btn = _GlyphButton("pencil")
        self.profile_rename_btn.setFixedSize(34, 30)
        self.profile_rename_btn.clicked.connect(self.rename_profile)
        self._t(self.profile_rename_btn, "ui.profile.rename", "tooltip")
        prof_row.addWidget(self.profile_rename_btn)
        self.profile_delete_btn = _GlyphButton("cross")
        self.profile_delete_btn.setFixedSize(34, 30)
        self.profile_delete_btn.clicked.connect(self.delete_profile)
        self._t(self.profile_delete_btn, "ui.profile.delete", "tooltip")
        prof_row.addWidget(self.profile_delete_btn)
        pv.addLayout(prof_row)
        body.addWidget(prof_group)

        # --- Microphone ---
        mic_group = QGroupBox()
        self._t(mic_group, "ui.mic.title", "title")
        mg = QVBoxLayout(mic_group)
        mg.setSpacing(7)
        mg.addWidget(self._t(QLabel(), "ui.mic.device"))
        self.device_combo = _Combo()
        # Long device names must not force the panel wider than the window.
        self.device_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.device_combo.setMinimumContentsLength(8)
        mg.addWidget(self.device_combo)
        mg.addWidget(self._t(QLabel(), "ui.mic.sensitivity"))
        self.gain_slider = QSlider(Qt.Orientation.Horizontal)
        self.gain_slider.setRange(1, 500)
        self.gain_slider.setValue(100)
        mg.addWidget(self.gain_slider)
        self.meter = QProgressBar()
        self.meter.setRange(0, 100)
        self.meter.setValue(0)
        self.meter.setTextVisible(False)
        self.meter.setFixedHeight(14)
        self.meter.setStyleSheet("""
            QProgressBar { background:#252b39; border:0; border-radius:7px; }
            QProgressBar::chunk { background:#8e7cff; border-radius:7px; }
        """)
        mg.addWidget(self.meter)
        self.level_readout = QLabel("0.0%  |  -∞ dBFS")
        self.level_readout.setObjectName("muted")
        self.level_readout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mg.addWidget(self.level_readout)
        self.level_index = QLabel(tr("ui.mic.index", v="0.00"))
        self.level_index.setStyleSheet("color:#c7bfff;font-weight:700")
        self.level_index.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._t(self.level_index, "ui.mic.index", "text", v="0.00")
        mg.addWidget(self.level_index)
        self.audio_status = QLabel()
        self.audio_status.setObjectName("muted")
        self.audio_status.setWordWrap(True)
        self._set_audio_status("audio.idle")
        mg.addWidget(self.audio_status)
        body.addWidget(mic_group)

        # --- Images: unlimited, empty by default ---
        img_group = QGroupBox()
        self._t(img_group, "ui.images.title", "title")
        ig = QVBoxLayout(img_group)
        ig.setSpacing(7)
        img_header = QHBoxLayout()
        info = QLabel()
        info.setObjectName("muted")
        info.setWordWrap(True)
        self._t(info, "ui.images.hint")
        img_header.addWidget(info, 1)
        self.add_image_btn = QPushButton("+")
        self.add_image_btn.setObjectName("primary")
        self.add_image_btn.setFixedSize(34, 30)
        self.add_image_btn.clicked.connect(self.add_image)
        self._t(self.add_image_btn, "ui.images.add", "tooltip")
        img_header.addWidget(self.add_image_btn, 0, Qt.AlignmentFlag.AlignTop)
        ig.addLayout(img_header)
        # Rows are rebuilt from self.image_list via _rebuild_image_rows().
        self.image_rows_host = QWidget()
        self.image_rows = QVBoxLayout(self.image_rows_host)
        self.image_rows.setContentsMargins(0, 0, 0, 0)
        self.image_rows.setSpacing(6)
        ig.addWidget(self.image_rows_host)
        self._rebuild_image_rows()
        body.addWidget(img_group)

        # --- Speech: independent per-image thresholds ---
        speech_group = QGroupBox()
        self._t(speech_group, "ui.speech.title", "title")
        spg = QVBoxLayout(speech_group)
        spg.setSpacing(7)
        hint = QLabel()
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        self._t(hint, "ui.speech.hint")
        spg.addWidget(hint)
        self.threshold_scale = ThresholdScale(self.on_threshold_drag)
        spg.addWidget(self.threshold_scale)
        self.threshold_values_label = QLabel()
        self.threshold_values_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.threshold_values_label.setWordWrap(True)
        self.threshold_values_label.setStyleSheet(
            "color:#c7bfff;font-weight:700;font-size:11px"
        )
        spg.addWidget(self.threshold_values_label)
        body.addWidget(speech_group)

        # --- Animation ---
        # Blink and shake live in separate grids: a shared3-column grid
        # would add all column widths together (long RU labels + spinboxes)
        # and blow past the panel width.
        anim_group = QGroupBox()
        self._t(anim_group, "ui.anim.title", "title")
        av = QVBoxLayout(anim_group)
        av.setSpacing(7)
        ag = QGridLayout()
        ag.setHorizontalSpacing(8)
        ag.setVerticalSpacing(7)
        self._anim_grid = ag

        def anim_label(key):
            """Grid label that wraps so long words never widen the panel."""
            label = QLabel()
            label.setWordWrap(True)
            return self._t(label, key)

        blink_title = QLabel()
        blink_title.setStyleSheet("color:#aeb8d0;font-weight:600")
        self._t(blink_title, "ui.anim.blink")
        ag.addWidget(blink_title, 0, 0, 1, 2)
        ag.addWidget(anim_label("ui.anim.min_interval"), 1, 0)
        self.blink_min = _ArrowSpinBox(); self.blink_min.setRange(1, 60); self.blink_min.setValue(3)
        self._t(self.blink_min, "ui.unit.s", "suffix"); self.blink_min.setFixedWidth(120)
        ag.addWidget(self.blink_min, 1, 1)
        ag.addWidget(anim_label("ui.anim.max_interval"), 2, 0)
        self.blink_max = _ArrowSpinBox(); self.blink_max.setRange(1, 120); self.blink_max.setValue(7)
        self._t(self.blink_max, "ui.unit.s", "suffix"); self.blink_max.setFixedWidth(120)
        ag.addWidget(self.blink_max, 2, 1)
        ag.addWidget(anim_label("ui.anim.duration"), 3, 0)
        self.blink_duration = _ArrowSpinBox(); self.blink_duration.setRange(50, 1500); self.blink_duration.setValue(160)
        self._t(self.blink_duration, "ui.unit.ms", "suffix"); self.blink_duration.setFixedWidth(120)
        ag.addWidget(self.blink_duration, 3, 1)
        self.blink_during_voice = QCheckBox()
        self._t(self.blink_during_voice, "ui.anim.during_voice")
        self.blink_during_voice.setChecked(True)
        ag.addWidget(self.blink_during_voice, 4, 0, 1, 2)
        av.addLayout(ag)

        shake_title = QLabel()
        shake_title.setStyleSheet("color:#aeb8d0;font-weight:600;margin-top:6px")
        self._t(shake_title, "ui.anim.shake")
        av.addWidget(shake_title)
        sg = QGridLayout()
        sg.setHorizontalSpacing(8)
        sg.setVerticalSpacing(7)
        sg.addWidget(anim_label("ui.anim.frame"), 0, 0)
        sg.addWidget(anim_label("ui.anim.amplitude"), 0, 1)
        sg.addWidget(anim_label("ui.anim.speed"), 0, 2)
        # Per-image shake rows live below row 0 and are rebuilt dynamically.
        self._shake_grid = sg
        self._shake_dynamic = []
        self._rebuild_shake_rows()
        av.addLayout(sg)
        body.addWidget(anim_group)

        # --- Background ---
        bg_group = QGroupBox()
        self._t(bg_group, "ui.bg.title", "title")
        bgv = QVBoxLayout(bg_group)
        bgv.setSpacing(7)
        bg_mode_label = QLabel()
        bg_mode_label.setWordWrap(True)
        bgv.addWidget(self._t(bg_mode_label, "ui.bg.mode"))
        self.bg_combo = _Combo()
        for mode_key, mode_data in (
            ("ui.bg.transparent", "transparent"), ("ui.bg.green", "green"),
            ("ui.bg.black", "black"), ("ui.bg.custom", "color"),
            ("ui.bg.image", "image"),
        ):
            self.bg_combo.addItem(tr(mode_key), mode_data)
        self.bg_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.bg_combo.setMinimumContentsLength(8)
        self._bg_mode_keys = ["ui.bg.transparent", "ui.bg.green", "ui.bg.black",
                              "ui.bg.custom", "ui.bg.image"]
        self.bg_combo.currentIndexChanged.connect(self.change_background)
        bgv.addWidget(self.bg_combo)
        self.bg_color_btn = QPushButton()
        self._t(self.bg_color_btn, "ui.bg.color_btn")
        self.bg_color_btn.clicked.connect(self.choose_background_color)
        bgv.addWidget(self.bg_color_btn)
        image_row = QHBoxLayout()
        self.bg_image_label = QLabel()
        self.bg_image_label.setObjectName("muted")
        self.bg_image_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                          QSizePolicy.Policy.Preferred)
        self._t(self.bg_image_label, "ui.bg.image_none")
        self._bg_image_text = None  # stored filename, None = not selected
        bg_image_btn = QPushButton()
        self._t(bg_image_btn, "ui.bg.image_btn")
        bg_image_btn.clicked.connect(self.choose_background_image)
        image_row.addWidget(self.bg_image_label, 1)
        image_row.addWidget(bg_image_btn)
        bgv.addLayout(image_row)
        note = QLabel()
        note.setWordWrap(True); note.setObjectName("muted")
        self._t(note, "ui.bg.note")
        bgv.addWidget(note)
        body.addWidget(bg_group)
        body.addStretch()

        scroll.setWidget(body_host)
        self.panel_scroll = scroll
        panel_layout.addWidget(scroll)
        root.addWidget(self.panel)
        self._set_panel_width(0)
        self.panel.hide()
        self.setCentralWidget(canvas)
        self._build_onboarding()

        # Continuous controls schedule a debounced save; explicit actions
        # (profile switch, language/device change, close) write immediately.
        self.gain_slider.valueChanged.connect(self._schedule_save)
        for widget in (self.blink_min, self.blink_max, self.blink_duration):
            widget.valueChanged.connect(self._schedule_save)
        self.blink_during_voice.stateChanged.connect(self._schedule_save)
        self.bg_combo.currentIndexChanged.connect(self._schedule_save)
        self.device_combo.currentIndexChanged.connect(self.on_device_changed)

    # --- One-time welcome overlay (first launch) -------------------------

    def _build_onboarding(self):
        """Dark info card shown inside the window on the very first launch."""
        card = QFrame(self.view)
        card.setObjectName("onboarding")
        card.setStyleSheet("""
            QFrame#onboarding { background: #1b202c; border: 1px solid #3b4358; border-radius: 18px; }
            QLabel#onboardingTitle { background: transparent; border: none; color: #c7bfff; font-size: 24px; font-weight: 800; }
            QLabel#onboardingText { background: transparent; border: none; color: #e8eaf2; font-size: 15px; }
            QPushButton#onboardingClose { background: transparent; border: none; padding: 0; }
            QPushButton#onboardingClose:hover { background: #30394d; border-radius: 16px; }
            QPushButton#onboardingOk { background: #7565e8; border: 0; border-radius: 9px; font-size: 15px; font-weight: 700; padding: 9px 22px; }
            QPushButton#onboardingOk:hover { background: #8577f0; }
            QComboBox#onboardingLang { font-size: 14px; }
        """)
        card.setFixedWidth(ONBOARDING_WIDTH)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(32, 26, 32, 28)
        layout.setSpacing(12)
        head = QHBoxLayout()
        head.setSpacing(10)
        title = QLabel()
        title.setObjectName("onboardingTitle")
        title.setWordWrap(True)
        self._t(title, "onboarding.title")
        head.addWidget(title, 1)
        # Language switcher right inside the card (kept in sync with the
        # panel's language combo; items keep their native names).
        lang_combo = _Combo()
        lang_combo.setObjectName("onboardingLang")
        lang_combo.addItem("English", "en")
        lang_combo.addItem("Русский", "ru")
        lang_combo.setMinimumContentsLength(6)
        lang_combo.setFixedWidth(128)
        lang_combo.currentIndexChanged.connect(self.on_onboarding_language_changed)
        head.addWidget(lang_combo, 0, Qt.AlignmentFlag.AlignVCenter)
        close_btn = _GlyphButton("cross")
        close_btn.setObjectName("onboardingClose")
        close_btn.setFixedSize(32, 32)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._t(close_btn, "onboarding.close", "tooltip")
        close_btn.clicked.connect(self._dismiss_onboarding)
        head.addWidget(close_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addLayout(head)
        for key in ("onboarding.arrow", "onboarding.zoom", "onboarding.images",
                    "onboarding.anim", "onboarding.profiles", "onboarding.storage"):
            line = QLabel()
            line.setObjectName("onboardingText")
            line.setWordWrap(True)
            self._t(line, key)
            layout.addWidget(line)
        footer = QHBoxLayout()
        footer.addStretch(1)
        ok_btn = QPushButton()
        ok_btn.setObjectName("onboardingOk")
        ok_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._t(ok_btn, "onboarding.ok")
        ok_btn.clicked.connect(self._dismiss_onboarding)
        footer.addWidget(ok_btn)
        layout.addLayout(footer)
        card.hide()
        self.onboarding = card
        self.onboarding_title_label = title
        self.onboarding_text_labels = [
            w for w in card.findChildren(QLabel) if w.objectName() == "onboardingText"
        ]
        self.onboarding_lang_combo = lang_combo
        self.onboarding_close_btn = close_btn
        self.onboarding_ok_btn = ok_btn

    def on_onboarding_language_changed(self, index):
        """Language combo inside the welcome card: same path as the panel one."""
        lang = self.onboarding_lang_combo.itemData(index)
        if not lang:
            return
        set_language(str(lang))
        self.apply_language()
        self.save_settings()

    def _sync_language_combos(self):
        """Show the current language in both language combos without signals."""
        for combo in (getattr(self, "lang_combo", None),
                      getattr(self, "onboarding_lang_combo", None)):
            if combo is None:
                continue
            idx = combo.findData(LANGUAGE)
            if idx >= 0 and combo.currentIndex() != idx:
                combo.blockSignals(True)
                combo.setCurrentIndex(idx)
                combo.blockSignals(False)

    def _position_onboarding(self):
        card = self.onboarding
        if card is None:
            return
        target_width = max(ONBOARDING_MIN_WIDTH,
                           min(ONBOARDING_WIDTH, self.view.width() - 48))
        if card.width() != target_width:
            card.setFixedWidth(target_width)
        card.adjustSize()
        x = max(8, (self.view.width() - card.width()) // 2)
        y = max(8, (self.view.height() - card.height()) // 2)
        card.move(x, y)

    def _show_onboarding(self):
        """Show the welcome card once and remember that it was shown."""
        self.onboarding_shown = True
        if self.onboarding is not None:
            self._position_onboarding()
            self.onboarding.show()
            self.onboarding.raise_()
        self.save_settings()

    def _dismiss_onboarding(self):
        if self.onboarding is not None:
            self.onboarding.hide()
        if not self.onboarding_shown:
            self.onboarding_shown = True
            self.save_settings()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self, "onboarding", None) is not None:
            self._position_onboarding()

    # --- Animations: panel slide + smooth wheel scrolling -----------------

    def _get_panel_width(self):
        return int(self._panel_width)

    def _set_panel_width(self, width):
        self._panel_width = max(0, int(width))
        if hasattr(self, "panel"):
            self.panel.setFixedWidth(self._panel_width)

    panelWidth = Property(int, _get_panel_width, _set_panel_width)

    def _init_panel_animations(self):
        # Slide in/out of the settings panel: animates its fixed width.
        self._panel_anim = QPropertyAnimation(self, b"panelWidth", self)
        self._panel_anim.setDuration(PANEL_ANIM_MS)
        self._panel_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._panel_anim.finished.connect(self._on_panel_animation_finished)
        # Smooth wheel scrolling of the panel's vertical scrollbar.
        bar = self.panel_scroll.verticalScrollBar()
        self._scroll_target = int(bar.value())
        self._scroll_applying = False
        self._scroll_anim = QVariantAnimation(self)
        self._scroll_anim.setDuration(WHEEL_SCROLL_DURATION)
        self._scroll_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._scroll_anim.valueChanged.connect(self._apply_scroll_anim_value)
        self._scroll_anim.finished.connect(self._on_scroll_anim_finished)
        bar.valueChanged.connect(self._on_scroll_value_changed)
        bar.sliderPressed.connect(self._stop_scroll_animation)

    def _on_panel_animation_finished(self):
        if self.panel_open:
            self._set_panel_width(PANEL_WIDTH)
            self.panel.setVisible(True)
        else:
            self._set_panel_width(0)
            self.panel.setVisible(False)

    def _animate_panel_to(self, target):
        if self._panel_anim is None:
            self._set_panel_width(target)
            self.panel.setVisible(bool(self.panel_open))
            return
        self._panel_anim.stop()
        self._panel_anim.setStartValue(int(self._panel_width))
        self._panel_anim.setEndValue(int(target))
        self._panel_anim.start()

    def _apply_scroll_anim_value(self, value):
        bar = self.panel_scroll.verticalScrollBar()
        self._scroll_applying = True
        try:
            bar.setValue(int(round(float(value))))
        finally:
            self._scroll_applying = False

    def _on_scroll_anim_finished(self):
        self._scroll_target = int(self.panel_scroll.verticalScrollBar().value())

    def _stop_scroll_animation(self):
        if self._scroll_anim is not None and \
                self._scroll_anim.state() == QAbstractAnimation.State.Running:
            self._scroll_anim.stop()
        if hasattr(self, "panel_scroll"):
            self._scroll_target = int(self.panel_scroll.verticalScrollBar().value())

    def _on_scroll_value_changed(self, value):
        # Value changes that do not come from our own animation (slider drag,
        # direct setValue, keyboard, scrollbar click) are immediate and win
        # over a running animation.
        if self._scroll_applying:
            return
        if self._scroll_anim is not None and \
                self._scroll_anim.state() == QAbstractAnimation.State.Running:
            self._scroll_anim.stop()
        self._scroll_target = int(value)

    def _wheel_over_panel(self, obj):
        """True for wheel events over the panel or any of its descendants
        (but not over an open QComboBox popup, which is its own window)."""
        if not isinstance(obj, QWidget) or not hasattr(self, "panel"):
            return False
        if not self.panel.isVisible():
            return False
        try:
            if obj.window() is not self:
                return False
            return obj is self.panel or self.panel.isAncestorOf(obj)
        except RuntimeError:
            return False

    def _handle_panel_wheel(self, event):
        """Scroll the settings panel smoothly; never touch control values."""
        bar = self.panel_scroll.verticalScrollBar()
        angle = event.angleDelta().y()
        if angle:
            step = -angle / 120.0 * WHEEL_SCROLL_STEP
        else:
            pixel = event.pixelDelta().y()
            if not pixel:
                return
            step = -pixel * 2.0
        maximum = bar.maximum()
        if maximum <= bar.minimum():
            self._stop_scroll_animation()
            return
        running = (self._scroll_anim is not None and
                   self._scroll_anim.state() == QAbstractAnimation.State.Running)
        base = self._scroll_target if running else bar.value()
        target = int(round(base + step))
        target = max(bar.minimum(), min(maximum, target))
        self._scroll_target = target
        if self._scroll_anim is None:
            bar.setValue(target)
            return
        if target == bar.value():
            self._scroll_anim.stop()
            self._scroll_target = int(bar.value())
            return
        self._scroll_anim.stop()
        self._scroll_anim.setStartValue(int(bar.value()))
        self._scroll_anim.setEndValue(target)
        self._scroll_anim.start()

    def load_settings(self):
        """Restore settings; migrates legacy single-profile files (v0.6 and
        earlier) into the first character profile."""
        if not CONFIG_PATH.exists():
            # Fresh start: install bundled starter characters (e.g. example)
            # as ordinary profiles; without templates fall back to an empty
            # default profile.
            starter = load_starter_profiles(IMAGES_DIR)
            if starter:
                self.profiles = starter
            else:
                self.profiles = [{
                    "id": "p1",
                    "name": tr("ui.profile.default_name", n=1),
                    "data": self._default_profile_data(),
                }]
            self.active_profile_id = self.profiles[0]["id"]
            self._profile_dir = IMAGES_DIR / self.active_profile_id
            previous = self._loading_settings
            self._loading_settings = True
            try:
                self._apply_profile_data(self._active_profile()["data"])
            finally:
                self._loading_settings = previous
            self._rebuild_profile_combo()
            self._sync_image_ui()
            return
        try:
            data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
            data.setdefault("language", "en")
            # --- Language first: every label below is built in this language ---
            set_language(data.get("language", "en"))
            idx = self.lang_combo.findData(LANGUAGE)
            if idx >= 0:
                self.lang_combo.blockSignals(True)
                self.lang_combo.setCurrentIndex(idx)
                self.lang_combo.blockSignals(False)

            self.panel_open = bool(data.get("panel_open", False))
            self.status_conflict_warn = bool(data.get("status_conflict_warn", True))
            self.onboarding_shown = bool(data.get("onboarding_shown", False))

            # --- Character profiles ---
            profiles = data.get("profiles")
            profiles = self._normalize_profiles(profiles) \
                if isinstance(profiles, list) else []
            if not profiles:
                # Old flat settings (one character) -> the first profile.
                profiles = self._migrate_flat_settings(data)
            self.profiles = profiles
            active = str(data.get("active_profile") or "")
            if not any(p["id"] == active for p in self.profiles):
                active = self.profiles[0]["id"]
            self.active_profile_id = active
            self._profile_dir = IMAGES_DIR / active
            self._rebuild_profile_combo()

            previous = self._loading_settings
            self._loading_settings = True
            try:
                self._apply_profile_data(self._active_profile()["data"])
            finally:
                self._loading_settings = previous

            wanted_device = data.get("device_name")
            if wanted_device:
                for i in range(self.device_combo.count()):
                    if self.device_combo.itemText(i).split("  (входов:")[0] == wanted_device:
                        self.device_combo.setCurrentIndex(i)
                        break

            self._sync_image_ui()
            self.apply_language()
            self.view.update()
        except Exception as exc:
            QMessageBox.warning(self, tr("msg.settings"), tr("msg.load_error", e=exc))

    # --- Character profiles ----------------------------------------------

    def _default_profile_data(self):
        return {
            "image_list": [], "thresholds": {}, "shake": {},
            "gain": 100, "blink_min": 3, "blink_max": 7, "blink_duration": 160,
            "blink_during_voice": True, "background": "transparent",
            "background_color": "#151922", "background_image": None,
        }

    def _active_profile(self):
        for profile in self.profiles:
            if profile["id"] == self.active_profile_id:
                return profile
        return self.profiles[0] if self.profiles else None

    def _ensure_profile_dir(self):
        """Folder holding the active profile's image files."""
        if self._profile_dir is None:
            self._profile_dir = IMAGES_DIR
        self._profile_dir.mkdir(parents=True, exist_ok=True)
        return self._profile_dir

    def _normalize_profiles(self, entries):
        clean = []
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            pid = str(entry.get("id") or "")
            # Profile ids double as folder names: keep them filesystem-safe.
            if not re.match(r"^[A-Za-z0-9_-]+$", pid) or pid in seen:
                continue
            seen.add(pid)
            name = str(entry.get("name") or "").strip() or \
                tr("ui.profile.default_name", n=len(clean) + 1)
            data = entry.get("data") if isinstance(entry.get("data"), dict) else {}
            if isinstance(data.get("image_list"), list):
                _migrate_statuses(data["image_list"], keep_explicit_empty=True)
            clean.append({"id": pid, "name": name, "data": data})
        return clean

    def _migrate_flat_settings(self, data):
        """Old single-profile settings (flat top-level keys) -> one profile.

        Handles both the v0.6 flat format (image_list without statuses +
        thresholds + blink_file) and the older "images" dict format; the
        shared image files are moved into the profile's own folder.
        """
        if "image_list" not in data:
            # --- Migration: legacy "images" dict -> image_list + blink_file ---
            legacy_names = {
                "idle": ("Silence", "Молчание"),
                "talk1": ("Speech A", "Речь A"),
                "talk2": ("Speech B", "Речь B"),
                "shout": ("Shout", "Крик"),
            }
            legacy_images = data.get("images") or {}
            legacy_thresholds = data.get("thresholds") or {}
            defaults = {"idle": 0.0, "talk1": 0.08, "talk2": 0.25, "shout": 0.60}
            image_list = []
            for key in ("idle", "talk1", "talk2", "shout"):
                filename = legacy_images.get(key)
                if not filename:
                    continue
                en_name, ru_name = legacy_names[key]
                image_list.append({
                    "key": key,
                    "name": ru_name if LANGUAGE == "ru" else en_name,
                    "file": filename,
                    "threshold": float(legacy_thresholds.get(key, defaults.get(key, 0.10))),
                })
            data["image_list"] = image_list
            data["blink_file"] = legacy_images.get("blink")
            data.setdefault("thresholds", {})
        image_list = data.get("image_list")
        if not isinstance(image_list, list):
            image_list = []
        # --- Status migration: every image without a status gets one ---
        # (v0.6 image_list had no statuses; legacy keys keep their meaning:
        # idle/talk1/talk2/shout.)
        _migrate_statuses(image_list)

        pid = "p1"
        target = IMAGES_DIR / pid
        try:
            if IMAGES_DIR.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                for path in list(IMAGES_DIR.iterdir()):
                    if path.is_file():
                        destination = target / path.name
                        if destination.exists():
                            destination.unlink()
                        shutil.move(str(path), str(destination))
        except Exception:
            pass  # files stay where they are; the profile just won't see them

        profile_data = {
            "image_list": image_list,
            "thresholds": data.get("thresholds") or {},
            "gain": data.get("gain", 100),
            "shake": data.get("shake") or {},
            "blink_min": data.get("blink_min", 3),
            "blink_max": data.get("blink_max", 7),
            "blink_duration": data.get("blink_duration", 160),
            "blink_during_voice": data.get("blink_during_voice", True),
            "background": data.get("background", "transparent"),
            "background_color": data.get("background_color"),
            "background_image": data.get("background_image"),
        }
        if data.get("blink_file"):
            # Consumed by _apply_profile_data (old overlay -> blink image).
            profile_data["blink_file"] = data.get("blink_file")
        return [{"id": pid, "name": tr("ui.profile.default_name", n=1),
                 "data": profile_data}]

    def _apply_profile_data(self, data):
        """Apply one profile's settings to the widgets/state (no disk I/O)."""
        items = data.get("image_list")
        if not isinstance(items, list):
            items = []
        # Thresholds exist only for talk images; silence/blink/unassigned
        # images never appear on the ruler (old idle thresholds are dropped).
        self.thresholds = {}
        for item in items:
            if isinstance(item, dict) and item.get("key") \
                    and re.match(r"talk\d+$", str(item.get("status") or "")):
                self.thresholds[str(item["key"])] = float(item.get("threshold", 0.10))
        saved_thresholds = data.get("thresholds")
        if isinstance(saved_thresholds, dict):
            for key, value in saved_thresholds.items():
                if key in self.thresholds:
                    self.thresholds[key] = float(value)

        self.gain_slider.setValue(int(data.get("gain", 100)))
        # Shake values are kept raw here; spinboxes are (re)built later by
        # _sync_image_ui() once the image list is known.
        saved_shake = data.get("shake")
        self._shake_values = {
            key: (int(values.get("amplitude", 0)), int(values.get("speed", 0)))
            for key, values in (saved_shake or {}).items()
            if isinstance(values, dict)
        } if isinstance(saved_shake, dict) else {}
        self.blink_min.setValue(int(data.get("blink_min", 3)))
        self.blink_max.setValue(int(data.get("blink_max", 7)))
        self.blink_duration.setValue(int(data.get("blink_duration", 160)))
        self.blink_during_voice.setChecked(bool(data.get("blink_during_voice", True)))
        bg = data.get("background", "transparent")
        idx = self.bg_combo.findData(bg)
        self.bg_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.view.background_mode = self.bg_combo.currentData()
        color = data.get("background_color")
        picked = QColor(color) if color else QColor("#151922")
        if not picked.isValid():
            picked = QColor("#151922")
        self.view.background_color = picked
        self._apply_bg_color_button(picked)
        # Background image: always reset first so a profile without one does
        # not inherit the previous profile's picture.
        self.view.background_image = None
        self.background_image_path = None
        self._bg_image_text = None
        self.bg_image_label.setText(tr("ui.bg.image_none"))
        bg_image = data.get("background_image")
        if bg_image:
            stored = self._profile_dir / str(bg_image)
            if stored.is_file():
                pix = QPixmap(str(stored))
                if not pix.isNull():
                    self.view.background_image = pix
                    self.background_image_path = str(stored)
                    self._bg_image_text = str(bg_image)
                    self.bg_image_label.setText(str(bg_image))

        # Images: restore files, names, statuses and order. Entries without a
        # file (or whose file is missing) are kept as empty slots: they stay
        # in the list, can be renamed / assigned / replaced / deleted, and
        # simply have no pixmap until a PNG is chosen via "Replace".
        self.view.images.clear()
        self.image_list = []
        self.image_paths = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "")
            if not key:
                continue
            filename = str(item.get("file") or "")
            loaded = False
            if filename:
                image_path = self._profile_dir / filename
                if image_path.is_file() and self.view.set_image(key, str(image_path)):
                    loaded = True
                    self.image_paths[key] = str(image_path)
            name = str(item.get("name") or filename
                       or tr("img.default_name", n=len(self.image_list) + 1))
            self.image_list.append({
                "key": key,
                "name": name,
                "file": filename if loaded else "",
                "status": str(item.get("status") or ""),
            })
        # Old "blink_file" overlay becomes a regular image with the blink
        # status. It keeps the "blink" key so the shake setup saved for the
        # old overlay in older profiles still applies to it.
        blink_file = data.get("blink_file")
        if blink_file and not any(i.get("status") == "blink"
                                  for i in self.image_list):
            blink_full = self._profile_dir / str(blink_file)
            if blink_full.is_file():
                key = "blink" if all(i["key"] != "blink"
                                     for i in self.image_list) \
                    else self._next_image_key()[0]
                if self.view.set_image(key, str(blink_full)):
                    self.image_list.append({
                        "key": key,
                        "name": tr("ui.images.status_blink"),
                        "file": str(blink_file),
                        "status": "blink",
                    })
                    self.image_paths[key] = str(blink_full)

        self.current_state = None
        self.view.state = None
        self.view.blink_key = None
        self.view.blink_active = False
        self.hold_until = 0
        self.blink_until = 0
        self._refresh_avatar_cache()

    def _collect_profile_data(self):
        """Current per-profile settings from the live widgets/state."""
        image_list = []
        for item in self.image_list:
            # Empty slots (no file yet / file missing) are saved with file ""
            # and restored as empty slots.
            path = self.image_paths.get(item["key"])
            has_file = bool(path and Path(path).is_file())
            image_list.append({
                "key": item["key"],
                "name": item["name"],
                "file": Path(path).name if has_file else "",
                "status": item.get("status") or "",
            })
        talk_keys = {item["key"] for item in self.image_list
                     if re.match(r"talk\d+$", item.get("status") or "")}
        thresholds = {key: float(value)
                      for key, value in self.thresholds.items()
                      if key in talk_keys}
        valid_keys = {item["key"] for item in image_list}
        return {
            "image_list": image_list,
            "thresholds": thresholds,
            "gain": self.gain_slider.value(),
            "shake": {key: {"amplitude": int(values[0]), "speed": int(values[1])}
                      for key, values in self._shake_values.items()
                      if key in valid_keys},
            "blink_min": self.blink_min.value(),
            "blink_max": self.blink_max.value(),
            "blink_duration": self.blink_duration.value(),
            "blink_during_voice": self.blink_during_voice.isChecked(),
            "background": self.bg_combo.currentData(),
            "background_color": self.view.background_color.name(),
            "background_image": (
                Path(self.background_image_path).name
                if self.background_image_path and Path(self.background_image_path).is_file()
                else None
            ),
        }

    def _store_current_profile_data(self):
        """Snapshot the live widgets into the active profile entry."""
        if not self.active_profile_id:
            return
        profile = self._active_profile()
        if profile is not None and profile["id"] == self.active_profile_id:
            profile["data"] = self._collect_profile_data()

    def _rebuild_profile_combo(self):
        self.profile_combo.blockSignals(True)
        self.profile_combo.clear()
        current = -1
        for i, profile in enumerate(self.profiles):
            self.profile_combo.addItem(profile["name"], profile["id"])
            if profile["id"] == self.active_profile_id:
                current = i
        if current >= 0:
            self.profile_combo.setCurrentIndex(current)
        self.profile_combo.blockSignals(False)

    def _activate_profile(self, pid, store_current=True):
        """Switch to another profile: keep the old one's state, load the new."""
        if pid == self.active_profile_id:
            return
        if store_current:
            self._store_current_profile_data()
        profile = next((p for p in self.profiles if p["id"] == pid), None)
        if profile is None:
            return
        self.active_profile_id = pid
        self._profile_dir = IMAGES_DIR / pid
        self._rebuild_profile_combo()
        previous = self._loading_settings
        self._loading_settings = True
        try:
            self._apply_profile_data(profile["data"])
            self._sync_image_ui()
        finally:
            self._loading_settings = previous
        self.view.update()
        # Only profile data changes: the microphone stream is left untouched.
        self.save_settings()

    def on_profile_changed(self, index):
        if getattr(self, "_loading_settings", False):
            return
        pid = self.profile_combo.itemData(index)
        if pid and str(pid) != self.active_profile_id:
            self._activate_profile(str(pid))

    def add_profile(self):
        """Create an empty profile with default settings and switch to it."""
        self._store_current_profile_data()
        used_ids = {p["id"] for p in self.profiles}
        used_names = {p["name"] for p in self.profiles}
        n = 1
        while f"p{n}" in used_ids:
            n += 1
        number = 1
        while tr("ui.profile.default_name", n=number) in used_names:
            number += 1
        pid = f"p{n}"
        self.profiles.append({
            "id": pid,
            "name": tr("ui.profile.default_name", n=number),
            "data": self._default_profile_data(),
        })
        self._activate_profile(pid)

    def rename_profile(self):
        profile = self._active_profile()
        if profile is None:
            return
        text, ok = QInputDialog.getText(
            self, tr("ui.profile.rename_title"), tr("ui.profile.rename_prompt"),
            text=profile["name"])
        if not ok:
            return
        name = str(text).strip()
        if not name or name == profile["name"]:
            return
        if any(p["name"] == name for p in self.profiles):
            QMessageBox.warning(self, tr("ui.profile.rename_title"),
                                tr("msg.profile_name_taken", name=name))
            return
        profile["name"] = name
        self._rebuild_profile_combo()
        self.save_settings()

    def delete_profile(self):
        profile = self._active_profile()
        if profile is None:
            return
        if len(self.profiles) <= 1:
            QMessageBox.warning(self, tr("ui.profile.delete_title"),
                                tr("msg.profile_last"))
            return
        answer = QMessageBox.question(
            self, tr("ui.profile.delete_title"),
            tr("msg.profile_delete_ask", name=profile["name"]),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        index = self.profiles.index(profile)
        self.profiles.remove(profile)
        try:
            shutil.rmtree(IMAGES_DIR / profile["id"])
        except Exception:
            pass
        neighbour = self.profiles[min(index, len(self.profiles) - 1)]["id"]
        self._activate_profile(neighbour, store_current=False)

    def _schedule_save(self, *_):
        """Debounce frequent control changes; explicit save_settings() flushes."""
        if getattr(self, "_loading_settings", False):
            return
        timer = getattr(self, "_save_timer", None)
        if timer is not None:
            timer.start()

    def save_settings(self, *_):
        """Write settings immediately and cancel any pending debounced save."""
        if getattr(self, "_loading_settings", False):
            return
        timer = getattr(self, "_save_timer", None)
        if timer is not None and timer.isActive():
            timer.stop()
        self._write_settings()

    def _write_settings(self):
        """Persist globals and all profiles (images are stored per profile)."""
        if getattr(self, "_loading_settings", False):
            return
        try:
            APP_DIR.mkdir(parents=True, exist_ok=True)
            self._store_current_profile_data()
            self._ensure_profile_dir()
            device_name = None
            if self.device_combo.currentIndex() >= 0:
                device_name = self.device_combo.currentText().split("  (входов:")[0]
            data = {
                "language": LANGUAGE,
                "active_profile": self.active_profile_id,
                "profiles": [
                    {"id": p["id"], "name": p["name"], "data": p["data"]}
                    for p in self.profiles
                ],
                "status_conflict_warn": bool(self.status_conflict_warn),
                "panel_open": bool(self.panel_open),
                "onboarding_shown": bool(getattr(self, "onboarding_shown", False)),
                "device_name": device_name,
            }
            # Atomic replace avoids leaving a half-written JSON file if the app
            # closes or Windows interrupts the write.
            temp_path = CONFIG_PATH.with_suffix(".json.tmp")
            temp_path.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8"
            )
            temp_path.replace(CONFIG_PATH)
            self._set_audio_status("msg.saved", path=str(CONFIG_PATH), tooltip=True)
        except Exception as exc:
            # Keep the app running, but make persistence failures visible.
            if hasattr(self, "audio_status"):
                self.audio_status.setText(tr("msg.save_error", e=exc))
                self.audio_status.setToolTip(str(CONFIG_PATH))

    def on_threshold_drag(self, key, value):
        self.thresholds[key] = value
        self._refresh_avatar_cache()
        self._update_threshold_label()
        self._schedule_save()

    # --- Statuses: each image gets exactly one ---------------------------

    def _status_key(self, status):
        """Image key currently holding the given status (or None)."""
        for item in self.image_list:
            if (item.get("status") or "") == status:
                return item["key"]
        return None

    def _has_image(self, key):
        """True if the image key currently has a loaded, paintable pixmap."""
        if not key:
            return False
        pix = self.view.images.get(key)
        return pix is not None and not pix.isNull()

    def _is_talk_key(self, key):
        if not key:
            return False
        return key in self._avatar_talk_keys

    def _refresh_avatar_cache(self):
        """Precompute status lookups used on every update_avatar tick."""
        talks = []
        idle_key = None
        blink_key = None
        talk_keys = set()
        for item in self.image_list:
            key = item["key"]
            status = str(item.get("status") or "")
            if re.match(r"talk\d+$", status):
                talk_keys.add(key)
                if key in self.thresholds:
                    talks.append((key, self.thresholds[key]))
            elif status == "idle":
                if idle_key is None:
                    idle_key = key
            elif status == "blink":
                if blink_key is None:
                    blink_key = key
        self._avatar_talks = talks
        self._avatar_idle_key = idle_key
        self._avatar_blink_key = blink_key
        self._avatar_talk_keys = talk_keys

    def _status_label(self, status):
        if not status:
            return tr("ui.images.status_none")
        if status == "idle":
            return tr("ui.images.status_idle")
        if status == "blink":
            return tr("ui.images.status_blink")
        match = re.match(r"talk(\d+)$", status)
        if match:
            return tr("ui.images.status_talk", n=int(match.group(1)))
        return status

    def _status_options(self):
        """Statuses offered in a row combo: enough talk slots for every image
        to hold a distinct one, plus silence / blink / not assigned."""
        max_talk = 0
        for item in self.image_list:
            match = re.match(r"talk(\d+)$", item.get("status") or "")
            if match:
                max_talk = max(max_talk, int(match.group(1)))
        count = max(len(self.image_list), max_talk)
        return (["", "idle"]
                + [f"talk{n}" for n in range(1, count + 1)]
                + ["blink"])

    def _talk_entries(self):
        """Ruler entries (key, name, threshold, marker number) — talk only."""
        entries = []
        for item in self.image_list:
            match = re.match(r"talk(\d+)$", item.get("status") or "")
            if not match:
                continue
            entries.append((int(match.group(1)), item["key"], item["name"],
                            float(self.thresholds.get(item["key"], 0.10))))
        entries.sort(key=lambda entry: entry[0])
        return [(key, name, value, number)
                for number, key, name, value in entries]

    def _set_combo_status(self, combo, status):
        index = combo.findData(status or "")
        if index < 0:
            return
        combo.blockSignals(True)
        combo.setCurrentIndex(index)
        combo.blockSignals(False)

    def _on_status_combo(self, key, combo):
        if getattr(self, "_loading_settings", False):
            return
        item = next((i for i in self.image_list if i["key"] == key), None)
        if item is None:
            return
        new_status = str(combo.currentData() or "")
        old_status = item.get("status") or ""
        if new_status == old_status:
            return
        occupant = None
        if new_status:
            occupant = next((i for i in self.image_list
                             if i["key"] != key
                             and (i.get("status") or "") == new_status), None)
        if occupant is not None:
            allowed = True
            if self.status_conflict_warn:
                allowed = self._status_conflict_dialog(new_status, occupant["name"])
            if not allowed:
                self._set_combo_status(combo, old_status)  # revert choice
                return
            # The status moves here; the previous owner stays without a
            # status until the user assigns it another one.
            occupant["status"] = ""
            occupant_combo = self.status_combos.get(occupant["key"])
            if occupant_combo is not None:
                self._set_combo_status(occupant_combo, "")
        item["status"] = new_status
        if re.match(r"talk\d+$", new_status) and key not in self.thresholds:
            talk_values = [self.thresholds[i["key"]] for i in self.image_list
                           if re.match(r"talk\d+$", i.get("status") or "")
                           and i["key"] in self.thresholds]
            current_max = max(talk_values, default=-0.10)
            self.thresholds[key] = round(
                min(1.0, max(0.10, current_max + 0.10)), 2)
        self._refresh_avatar_cache()
        self.threshold_scale.set_entries(self._talk_entries())
        self._update_threshold_label()
        self.save_settings()

    def _build_status_conflict_dialog(self, status, occupant_name):
        box = QMessageBox(self)
        box.setWindowTitle(tr("msg.status_conflict_title"))
        box.setIcon(QMessageBox.Icon.Warning)
        box.setText(tr("msg.status_conflict_ask",
                       status=self._status_label(status), name=occupant_name))
        checkbox = QCheckBox(tr("msg.dont_ask_again"))
        box.setCheckBox(checkbox)
        box._mt_checkbox = checkbox
        yes = box.addButton(tr("msg.yes"), QMessageBox.ButtonRole.YesRole)
        no = box.addButton(tr("msg.no"), QMessageBox.ButtonRole.NoRole)
        box.setDefaultButton(no)
        box._mt_yes = yes
        box._mt_no = no
        return box

    def _status_conflict_dialog(self, status, occupant_name):
        """Confirm stealing an occupied status; True = proceed."""
        box = self._build_status_conflict_dialog(status, occupant_name)
        box.exec()
        if box._mt_checkbox.isChecked() and self.status_conflict_warn:
            self.status_conflict_warn = False
            self.save_settings()
        return box.clickedButton() is box._mt_yes

    def _update_threshold_label(self):
        items = "  ".join(
            f"{number}:{value:.2f}"
            for key, _name, value, number in self._talk_entries()
        )
        self.threshold_values_label.setText(tr("ui.speech.thresholds", items=items or "—"))

    def _sync_image_ui(self):
        """Refresh threshold ruler, labels and rows after image-list changes."""
        self._refresh_avatar_cache()
        self.threshold_scale.set_entries(self._talk_entries())
        self._update_threshold_label()
        self._rebuild_image_rows()
        self._rebuild_shake_rows()
        if self.current_state is not None and \
                self.current_state not in {i["key"] for i in self.image_list}:
            self.current_state = None
            self.view.state = None

    def refresh_devices(self):
        self.device_combo.clear()
        self._device_channels = []
        try:
            devices = sd.query_devices()
            try:
                hostapis = sd.query_hostapis()
            except Exception:
                hostapis = []
            for entry in _select_input_devices(devices, hostapis):
                # Short item text keeps the combo (and the panel) compact;
                # the channel count moves to the tooltip.
                index = entry["index"]
                channels = entry["channels"]
                self.device_combo.addItem(entry["name"], index)
                self._device_channels.append(channels)
                self.device_combo.setItemData(
                    self.device_combo.count() - 1,
                    tr("audio.inputs", n=channels),
                    Qt.ItemDataRole.ToolTipRole,
                )
        except Exception as e:
            self._set_audio_status("audio.devices_error", e=e)

    def _start_audio(self, device=None):
        """(Re)start the capture stream on the given (or currently selected) device."""
        if device is None:
            device = self.device_combo.currentData()
        if device is None:
            self._set_audio_status("audio.no_device")
            return False
        try:
            self.audio.gain = self.gain_slider.value() / 100.0
            self.audio.start(device)
            self._set_audio_status("audio.active")
            return True
        except Exception as exc:
            self._set_audio_status("audio.error", e=exc)
            return False

    def _auto_start_audio(self):
        """The microphone starts automatically on application launch."""
        if self.device_combo.count() == 0:
            self._set_audio_status("audio.no_devices")
            return
        self._start_audio()

    def on_device_changed(self):
        if getattr(self, "_loading_settings", False):
            return
        self.save_settings()
        # Only the audio stream is restarted here; the UI stays untouched.
        self._start_audio()

    # --- Localization helpers -------------------------------------------

    def _t(self, widget, key, prop="text", **fmt):
        """Register a widget property for retranslation and apply it now."""
        self._i18n.append((widget, key, prop, fmt))
        self._apply_t(widget, key, prop, fmt)
        return widget

    @staticmethod
    def _apply_t(widget, key, prop, fmt):
        value = tr(key, **fmt)
        if prop == "text":
            widget.setText(value)
        elif prop == "title":
            widget.setTitle(value)
        elif prop == "tooltip":
            widget.setToolTip(value)
        elif prop == "suffix":
            widget.setSuffix(value)

    def apply_language(self):
        """Update every registered label without rebuilding the window."""
        for widget, key, prop, fmt in self._i18n:
            if widget is None:
                continue
            try:
                self._apply_t(widget, key, prop, fmt)
            except RuntimeError:
                pass  # widget already deleted
        # Combos keep their data, only display text changes.
        for i, key in enumerate(self._bg_mode_keys):
            if i < self.bg_combo.count():
                self.bg_combo.setItemText(i, tr(key))
        if getattr(self, "_bg_image_text", None):
            self.bg_image_label.setText(self._bg_image_text)
        for i in range(self.device_combo.count()):
            channels = self._device_channels[i] if i < len(self._device_channels) else None
            if channels is not None:
                self.device_combo.setItemData(
                    i, tr("audio.inputs", n=channels), Qt.ItemDataRole.ToolTipRole)
        self._sync_language_combos()
        key, kwargs = self._audio_status
        self._set_audio_status(key, **kwargs)
        self._last_index_text = None  # re-render the live index in the new language
        self._sync_image_ui()
        self.view.update()

    def on_language_changed(self, index):
        if getattr(self, "_loading_settings", False):
            return
        lang = self.lang_combo.itemData(index)
        if not lang:
            return
        set_language(str(lang))
        # Only texts change: the microphone stream is left untouched.
        self.apply_language()
        self.save_settings()

    def language(self):
        return LANGUAGE

    def _set_audio_status(self, key, tooltip=False, **kwargs):
        if tooltip:
            if hasattr(self, "audio_status"):
                self.audio_status.setToolTip(tr(key, **kwargs))
            return
        self._audio_status = (key, kwargs)
        if hasattr(self, "audio_status"):
            self.audio_status.setText(tr(key, **kwargs))

    # --- Unlimited images -----------------------------------------------

    def _next_image_key(self):
        numbers = set()
        for item in self.image_list:
            m = re.match(r"img(\d+)$", item["key"])
            if m:
                numbers.add(int(m.group(1)))
        if self._profile_dir is not None and self._profile_dir.is_dir():
            for path in self._profile_dir.glob("image*.*"):
                m = re.match(r"image(\d+)\.", path.name)
                if m:
                    numbers.add(int(m.group(1)))
        n = 1
        while n in numbers:
            n += 1
        return f"img{n}", f"image{n}"

    def add_image(self):
        """Add an empty image slot (no dialog, no file). The PNG is chosen
        later with the row's "Replace" button (replace_image)."""
        key, _stem = self._next_image_key()
        number = len(self.image_list) + 1
        name = tr("img.default_name", n=number)
        # A new slot starts WITHOUT a status ("Not assigned"): it must never
        # take over a status another image already holds, and it is not
        # shown / not on the threshold ruler until the user picks a status.
        self.image_list.append({"key": key, "name": name, "file": "",
                                "status": ""})
        self.image_paths.pop(key, None)
        self.view.images.pop(key, None)
        self._sync_image_ui()
        self.save_settings()

    def _image_row(self, item):
        """One settings row: editable name + status combo on top, file +
        actions below. The combo is compact (elides) so it never widens the
        panel."""
        key = item["key"]
        row = QWidget()
        rw = QVBoxLayout(row)
        rw.setContentsMargins(0, 0, 0, 0)
        rw.setSpacing(4)
        top = QHBoxLayout()
        top.setSpacing(6)
        name_edit = QLineEdit(item["name"])
        name_edit.setMinimumWidth(90)
        name_edit.setPlaceholderText(tr("ui.images.no_file"))
        name_edit.setToolTip(tr("ui.images.no_file"))
        name_edit.editingFinished.connect(
            lambda k=key, e=name_edit: self.rename_image(k, e.text()))
        top.addWidget(name_edit, 1)
        status_combo = _Combo()
        status_combo.setToolTip(tr("ui.images.status"))
        status_combo.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        status_combo.setMinimumContentsLength(13)
        for status in self._status_options():
            status_combo.addItem(self._status_label(status), status)
        self._set_combo_status(status_combo, item.get("status") or "")
        status_combo.currentIndexChanged.connect(
            lambda _index, k=key, c=status_combo: self._on_status_combo(k, c))
        self.status_combos[key] = status_combo
        top.addWidget(status_combo)
        rw.addLayout(top)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        path_label = QLabel(Path(self.image_paths.get(key, "")).name
                            if key in self.image_paths else tr("ui.images.no_file"))
        path_label.setObjectName("muted")
        path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        replace_btn = QPushButton()
        self._t(replace_btn, "ui.images.replace")
        replace_btn.clicked.connect(lambda checked=False, k=key: self.replace_image(k))
        delete_btn = _GlyphButton("cross")
        delete_btn.setFixedWidth(34)
        delete_btn.setToolTip(tr("ui.images.delete"))
        self._t(delete_btn, "ui.images.delete", "tooltip")
        delete_btn.clicked.connect(lambda checked=False, k=key: self.delete_image(k))
        actions.addWidget(path_label, 1)
        actions.addWidget(replace_btn)
        actions.addWidget(delete_btn)
        rw.addLayout(actions)
        return row

    def _forget_i18n_widgets(self, widgets):
        """Drop retranslation entries of widgets removed from the UI.

        Image rows and shake rows are rebuilt often; without this their
        entries (and Python wrappers of deleted widgets) would pile up in
        self._i18n forever, leaking memory over long sessions."""
        if not widgets:
            return
        removed = {id(widget) for widget in widgets}
        self._i18n = [entry for entry in self._i18n
                      if id(entry[0]) not in removed]

    def _rebuild_image_rows(self):
        if not hasattr(self, "image_rows"):
            return
        self.status_combos = {}
        old_widgets = []
        while self.image_rows.count():
            child = self.image_rows.takeAt(0).widget()
            if child is not None:
                old_widgets.append(child)
                old_widgets.extend(child.findChildren(QWidget))
                # Detach immediately: deleteLater() alone would leave the old
                # row painted on top until the event loop runs deferred deletes.
                child.hide()
                child.setParent(None)
                child.deleteLater()
        self._forget_i18n_widgets(old_widgets)
        if not self.image_list:
            empty = QLabel()
            empty.setObjectName("muted")
            empty.setWordWrap(True)   # never widen the panel for empty state
            self._t(empty, "ui.images.empty")
            self.image_rows.addWidget(empty)
            return
        for item in self.image_list:
            self.image_rows.addWidget(self._image_row(item))

    def rename_image(self, key, text):
        text = text.strip()
        for item in self.image_list:
            if item["key"] == key and text and item["name"] != text:
                item["name"] = text
                self._sync_image_ui()
                self.save_settings()
                return

    def _pick_png(self):
        # Kept the historical method name; accepts any supported image format.
        path, _ = QFileDialog.getOpenFileName(
            self, tr("file.png"), "", IMAGE_FILE_FILTER)
        return path

    def replace_image(self, key):
        path = self._pick_png()
        if not path:
            return
        try:
            images_dir = self._ensure_profile_dir()
            source = Path(path)
            old_path = self.image_paths.get(key)
            suffix = source.suffix.lower() or ".png"
            if old_path:
                destination = Path(old_path).with_suffix(suffix)
            else:
                _, stem = self._next_image_key()
                destination = images_dir / f"{stem}{suffix}"
            shutil.copy2(source, destination)
            if not self.view.set_image(key, str(destination)):
                QMessageBox.warning(self, tr("msg.error"), tr("msg.image_open"))
                return
            if old_path and Path(old_path) != destination:
                try:
                    old_file = Path(old_path)
                    if old_file.is_file():
                        old_file.unlink()
                except Exception:
                    pass  # stale copy is harmless; settings point to the new file
            self.image_paths[key] = str(destination)
            for item in self.image_list:
                if item["key"] == key:
                    item["file"] = destination.name
            self._sync_image_ui()
            self.save_settings()
        except Exception as exc:
            QMessageBox.warning(self, tr("msg.error"), tr("msg.image_save", e=exc))

    def delete_image(self, key):
        item = next((i for i in self.image_list if i["key"] == key), None)
        if item is None:
            return
        answer = QMessageBox.question(
            self, tr("msg.delete_title"), tr("msg.delete_ask", name=item["name"]),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.image_list = [i for i in self.image_list if i["key"] != key]
        self.image_paths.pop(key, None)
        self.view.images.pop(key, None)
        self.thresholds.pop(key, None)
        if self.current_state == key:
            self.current_state = None
            self.view.state = None
        self._sync_image_ui()
        self.save_settings()

    def _rebuild_shake_rows(self):
        """One shake row per image; rebuilt on changes."""
        grid = getattr(self, "_shake_grid", None)
        if grid is None:
            return
        old_widgets = [widget for widget, _row, _col in self._shake_dynamic]
        for widget, _row, _col in self._shake_dynamic:
            grid.removeWidget(widget)
            # Detach right away so old spin boxes/labels cannot linger as
            # stray visible children until deleteLater() is processed.
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        self._forget_i18n_widgets(old_widgets)
        self._shake_dynamic = []
        self.shake_widgets = {}
        new_shake = {}
        row = 1  # row 0 holds the Frame/Amplitude/Speed headers
        rows = [(item["key"], item["name"]) for item in self.image_list]
        for key, label in rows:
            amp_value, speed_value = self._shake_values.get(key, (0, 0))
            name_label = QLabel(label)
            name_label.setWordWrap(True)
            name_label.setSizePolicy(QSizePolicy.Policy.Ignored,
                                     QSizePolicy.Policy.Preferred)
            amp = _ArrowSpinBox(); amp.setRange(0, 40); amp.setValue(amp_value)
            self._t(amp, "ui.unit.px", "suffix")
            amp.setFixedWidth(120)
            speed = _ArrowSpinBox(); speed.setRange(0, 100); speed.setValue(speed_value)
            self._t(speed, "ui.unit.percent", "suffix")
            speed.setFixedWidth(120)
            self._shake_values.setdefault(key, (amp_value, speed_value))
            self.shake_widgets[key] = (amp, speed)
            new_shake[key] = {"amplitude": amp_value, "speed": speed_value}
            grid.addWidget(name_label, row, 0)
            grid.addWidget(amp, row, 1)
            grid.addWidget(speed, row, 2)
            self._shake_dynamic.extend(
                [(name_label, row, 0), (amp, row, 1), (speed, row, 2)]
            )
            amp.valueChanged.connect(lambda v, k=key: self._on_shake_changed(k))
            speed.valueChanged.connect(lambda v, k=key: self._on_shake_changed(k))
            row += 1
        self.view.shake = new_shake

    def _on_shake_changed(self, key):
        pair = self.shake_widgets.get(key)
        if pair:
            values = (pair[0].value(), pair[1].value())
            self._shake_values[key] = values
            self.view.shake[key] = {"amplitude": values[0], "speed": values[1]}
        self._schedule_save()

    def change_background(self):
        self.view.background_mode = self.bg_combo.currentData()
        self.view.update()

    def _apply_bg_color_button(self, color):
        luminance = 0.299 * color.red() + 0.587 * color.green() + 0.114 * color.blue()
        foreground = "#000000" if luminance > 150 else "#ffffff"
        self.bg_color_btn.setStyleSheet(
            f"QPushButton {{ background:{color.name()}; color:{foreground};"
            " border:1px solid #3b4358; border-radius:10px;"
            " padding:8px 12px; font-weight:600; }"
            " QPushButton:hover { border:1px solid #9c8cff; }"
            " QPushButton:pressed { border:1px solid #7565e8; }"
        )

    def choose_background_color(self):
        color = QColorDialog.getColor(self.view.background_color, self,
                                      tr("ui.bg.color_dialog"))
        if not color.isValid():
            return
        self.view.background_color = color
        self._apply_bg_color_button(color)
        idx = self.bg_combo.findData("color")
        if idx >= 0 and self.bg_combo.currentIndex() != idx:
            self.bg_combo.setCurrentIndex(idx)  # change_background + save_settings
        self.view.background_mode = "color"
        self.view.update()
        self.save_settings()

    def choose_background_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("file.bg"), "", IMAGE_FILE_FILTER
        )
        if not path:
            return
        try:
            images_dir = self._ensure_profile_dir()
            source = Path(path)
            old_bg_path = self.background_image_path
            # Keep a copy so the background survives moving the original file.
            destination = images_dir / f"background{source.suffix.lower()}"
            shutil.copy2(source, destination)
            pix = QPixmap(str(destination))
            if pix.isNull():
                QMessageBox.warning(self, tr("msg.error"), tr("msg.image_open"))
                return
            if old_bg_path and Path(old_bg_path) != destination:
                try:
                    old_bg = Path(old_bg_path)
                    if old_bg.is_file():
                        old_bg.unlink()
                except Exception:
                    pass
            self.view.background_image = pix
            self.background_image_path = str(destination)
            self._bg_image_text = destination.name
            self.bg_image_label.setText(destination.name)
            idx = self.bg_combo.findData("image")
            if idx >= 0 and self.bg_combo.currentIndex() != idx:
                self.bg_combo.setCurrentIndex(idx)  # change_background + save_settings
            self.view.background_mode = "image"
            self.view.update()
            self.save_settings()
        except Exception as exc:
            QMessageBox.warning(self, tr("msg.error"), tr("msg.bg_save", e=exc))

    # --- Window chrome: arrow only while active; an open panel stays visible ---

    def eventFilter(self, obj, event):
        etype = event.type()
        # The avatar view changes size on show and while the settings panel
        # animates; keep the welcome card sized and centered inside it.
        if etype == QEvent.Type.Resize and obj is getattr(self, "view", None):
            self._position_onboarding()
        # Application-level focus changes (covers cases where
        # WindowActivate/WindowDeactivate are not delivered reliably).
        if etype == QEvent.Type.ApplicationDeactivate:
            self._window_active = False
            self._sync_overlay()
        elif etype == QEvent.Type.ApplicationActivate:
            QTimer.singleShot(0, self._refresh_activation)
        elif etype == QEvent.Type.Wheel and self._wheel_over_panel(obj):
            # Ctrl + wheel anywhere over the panel zooms the character, the
            # same way as over the canvas.
            if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                delta = event.angleDelta().y()
                if delta == 0:
                    delta = event.pixelDelta().y()
                if delta:
                    self.view.zoom_by(delta / 120.0)
                return True
            # Wheel over the settings panel (including closed combos, spin
            # boxes, sliders, labels, empty space) never changes values: it
            # scrolls the panel smoothly instead. Combo popups are separate
            # windows and keep their normal wheel behaviour.
            self._handle_panel_wheel(event)
            return True
        elif etype == QEvent.Type.KeyPress and self._wheel_over_panel(obj):
            # Keyboard navigation (arrows / PageUp / PageDown) is immediate:
            # stop an in-flight smooth scroll so it cannot override the key.
            self._stop_scroll_animation()
        return super().eventFilter(obj, event)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowActivate:
            self._window_active = True
            self._sync_overlay()
        elif event.type() == QEvent.Type.WindowDeactivate:
            self._window_active = False
            self._sync_overlay()

    def showEvent(self, event):
        super().showEvent(event)
        QTimer.singleShot(0, self._refresh_activation)
        QTimer.singleShot(0, self._position_onboarding)

    def _refresh_activation(self):
        # isActiveWindow() is authoritative for the closed-panel arrow: it is
        # False while a modal dialog (e.g. the image file picker) is open or
        # another app has focus. An open settings panel is never hidden
        # because of that (see _sync_overlay).
        active = self.isActiveWindow()
        if active == self._window_active and self._overlay_synced:
            return  # nothing changed: skip redundant overlay work
        self._window_active = active
        self._sync_overlay()

    def _sync_overlay(self):
        if not hasattr(self, "arrow") or not hasattr(self, "panel"):
            return
        self._overlay_synced = True
        arrow_text = "‹" if self.panel_open else "›"
        if self.arrow.text() != arrow_text:
            self.arrow.setText(arrow_text)
        # The arrow follows window activation, but once the settings panel is
        # open it (and its arrow) stays visible even when the window becomes
        # inactive — e.g. while a file dialog is open. Only toggle_panel() or
        # a change of panel_open animates the panel; activation changes never
        # restart or reverse a running slide.
        self.arrow.setVisible(self._window_active or self.panel_open)
        if self._panel_anim is None:
            self._set_panel_width(PANEL_WIDTH if self.panel_open else 0)
            self.panel.setVisible(self.panel_open)
            return
        running = self._panel_anim.state() == QAbstractAnimation.State.Running
        target = int(self._panel_anim.endValue()) if running else int(self._panel_width)
        if self.panel_open:
            self.panel.setVisible(True)
            if target == PANEL_WIDTH or (not running and self._panel_width == PANEL_WIDTH):
                return  # already open or already sliding open
            self._animate_panel_to(PANEL_WIDTH)
        else:
            if not self.panel.isVisible():
                return
            if target == 0 and running:
                return  # already sliding closed
            if not running and self._panel_width <= 0:
                self.panel.setVisible(False)
                return
            self._animate_panel_to(0)

    def toggle_panel(self):
        self.panel_open = not self.panel_open
        self._sync_overlay()
        self.save_settings()

    def update_avatar(self):
        gain = self.gain_slider.value() / 100.0
        if gain != self.audio.gain:
            self.audio.gain = gain
        level = self.audio.level if self.audio.stream else 0.0
        now = time.monotonic()

        # Active talk image: the highest threshold among the talk images the
        # level already reaches. Below every threshold -> no talk image.
        state = None
        best_threshold = None
        for key, threshold in self._avatar_talks:
            # Empty slots (and files that failed to load) have no pixmap:
            # they must never become the active talk image, otherwise the
            # avatar would look stuck on an empty picture. The marker still
            # stays on the threshold ruler and works once a PNG is chosen.
            if not self._has_image(key):
                continue
            if level >= threshold and (best_threshold is None or threshold >= best_threshold):
                best_threshold = threshold
                state = key

        if state is not None:
            self.hold_until = now + 0.12
        elif now < self.hold_until and self._is_talk_key(self.current_state) \
                and self._has_image(self.current_state):
            state = self.current_state  # keep the talk image during short gaps

        # No active talk image -> silence image (if assigned and loaded). It
        # is shown regardless of the microphone state; without one (or with
        # an empty silence slot) the background stays empty, as before.
        if state is None:
            idle_key = self._avatar_idle_key
            state = idle_key if self._has_image(idle_key) else None

        if state != self.current_state:
            self.current_state = state
            self.view.state = state

        # Blink overlay: scheduled by the blink timers and drawn on top of
        # the current image (talk or silence) while a blink image is assigned.
        blink_key = self._avatar_blink_key
        talking = self._is_talk_key(state)
        if now >= self.last_blink + self.blink_next:
            if not talking or self.blink_during_voice.isChecked():
                self.blink_until = now + self.blink_duration.value() / 1000.0
                self.last_blink = now
                lo = min(self.blink_min.value(), self.blink_max.value())
                hi = max(self.blink_min.value(), self.blink_max.value())
                self.blink_next = random.uniform(lo, hi)

        blink_on = (now < self.blink_until and blink_key is not None
                    and bool(self.view.images.get(blink_key)))
        self.view.blink_key = blink_key if blink_on else None
        self.view.blink_active = blink_on

        # Repaint only when the visible picture changed or a visible character
        # is actually shaking (shake amplitude > 0).
        def _shake_sig(key):
            cfg = self.view.shake.get(key) if key else None
            if not cfg:
                return (0.0, 0.0)
            return (float(cfg.get("amplitude", 0)), float(cfg.get("speed", 0)))

        shown_blink = blink_key if blink_on else None
        base_sig = _shake_sig(state)
        blink_sig = _shake_sig(shown_blink)
        bg_image = self.view.background_image
        bg_key = (bg_image.cacheKey()
                  if bg_image is not None and not bg_image.isNull() else None)
        paint_sig = (
            state, shown_blink, blink_on,
            self.view.background_mode, self.view.background_color.rgba(),
            bg_key, self.view.scale, self.view.width(), self.view.height(),
            base_sig, blink_sig,
        )
        animated = (
            (base_sig[0] > 0 and state is not None and self._has_image(state))
            or (blink_sig[0] > 0 and shown_blink is not None
                and self._has_image(shown_blink))
        )
        if animated or paint_sig != self._last_view_paint_key:
            self._last_view_paint_key = paint_sig
            self.view.update()

        pct = int(min(100, level * 100))
        if pct != self._last_meter_pct:
            self._last_meter_pct = pct
            self.meter.setValue(pct)
        index_text = f"{level:.2f}"
        if index_text != self._last_index_text:
            self._last_index_text = index_text
            self.level_index.setText(tr("ui.mic.index", v=index_text))
        self.threshold_scale.set_level(level)
        readout_key = (level, self.audio.gain)
        if readout_key != self._last_readout_key:
            self._last_readout_key = readout_key
            if level > 0:
                raw_level = max(level / max(self.audio.gain * 5.0, 1e-9), 1e-9)
                dbfs = 20.0 * np.log10(raw_level)
                readout = f"{pct:.1f}%  |  {dbfs:.1f} dBFS"
            else:
                readout = "0.0%  |  -∞ dBFS"
            if readout != self._last_readout_text:
                self._last_readout_text = readout
                self.level_readout.setText(readout)

    def closeEvent(self, event):
        if self._panel_anim is not None:
            self._panel_anim.stop()
        if self._scroll_anim is not None:
            self._scroll_anim.stop()
        self.save_settings()
        self.audio.stop()
        event.accept()


def main():
    set_windows_app_user_model_id()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    ensure_application_font(app)
    apply_application_icon(app)
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
