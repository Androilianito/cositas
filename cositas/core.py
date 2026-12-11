"""Núcleo común: rutas, configuración, interfaz de consola y utilidades.

Solo usa la librería estándar de Python, así funciona igual en Windows 10/11,
Linux y macOS.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from typing import Callable, Iterable, List, Optional, Sequence, Tuple

IS_WIN = os.name == "nt"
PKG_DIR = Path(__file__).resolve().parent


class Cancel(Exception):
    """El usuario quiere volver atrás (Ctrl+C, Ctrl+Z/Ctrl+D o fin de entrada)."""


# ---------------------------------------------------------------------------
# Colores / mensajes
# ---------------------------------------------------------------------------
_USE_COLOR = True


def init_console() -> None:
    """Prepara la consola: UTF-8 y secuencias ANSI (Windows 10 las soporta)."""
    global _USE_COLOR
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    if "NO_COLOR" in os.environ or not sys.stdout.isatty():
        _USE_COLOR = False
    elif IS_WIN:
        os.system("")  # truco clásico: activa el modo VT en conhost de Windows 10
    set_console_icon()


def set_console_icon() -> None:
    """Pone el icono de cositas en la ventana de consola de Windows (si se puede; si no, no hace nada).

    Funciona en la consola clásica de Windows 10. En Windows Terminal el icono lo controla la
    propia aplicación, así que ahí no tiene efecto (pero tampoco molesta).
    """
    if not IS_WIN:
        return
    ico = PKG_DIR / "cositas.ico"
    if not ico.is_file():
        return
    try:
        import ctypes

        hwnd = ctypes.windll.kernel32.GetConsoleWindow()  # type: ignore[attr-defined]
        if not hwnd:
            return
        user32 = ctypes.windll.user32  # type: ignore[attr-defined]
        image_icon, lr_loadfromfile, wm_seticon = 1, 0x10, 0x80
        for which, size in ((1, 32), (0, 16)):  # ICON_BIG, ICON_SMALL
            handle = user32.LoadImageW(None, str(ico), image_icon, size, size, lr_loadfromfile)
            if handle:
                user32.SendMessageW(hwnd, wm_seticon, which, handle)
    except Exception:
        pass


def _sgr(code: str) -> str:
    return f"\033[{code}m" if _USE_COLOR else ""


def bold(t: str) -> str:
    return f"{_sgr('1')}{t}{_sgr('22')}"


def dim(t: str) -> str:
    return f"{_sgr('2')}{t}{_sgr('22')}"


def _tag(rgb: str, label: str, msg: str) -> str:
    return f"{_sgr('1')}{_sgr('38;2;' + rgb)}[ {label} ]{_sgr('0')} {msg}"


def info(msg: str) -> None:
    print(_tag("138;173;244", "INF", msg))


def ok(msg: str) -> None:
    print(_tag("166;218;149", "SUC", msg))


def warn(msg: str) -> None:
    print(_tag("238;212;159", "WRN", msg))


def err(msg: str) -> None:
    print(_tag("237;135;150", "ERR", msg))


# ---------------------------------------------------------------------------
# Rutas y configuración
# ---------------------------------------------------------------------------
DEFAULT_CONFIG = {
    "music_dir": "",  # vacío = <home>/music
    "videos_dir": "",  # vacío = <home>/videos
    "player": "auto",  # auto | ruta a mpv / vlc / ffplay
    "cookies_browser": "",  # firefox | edge | chrome | brave ... (para cuando YouTube pide verificación)
    "ytdlp_path": "",  # ruta a un yt-dlp.exe concreto (p. ej. el oficial, que trae curl_cffi)
    "ytdlp_python": False,  # True = usar `python -m yt_dlp` (versión de pip con curl_cffi)
    "cookies_file": "",  # ruta a un cookies.txt exportado (alternativa)
}


def home() -> Path:
    """Carpeta de datos del usuario. Cambiable con la variable COSITAS_HOME."""
    env = os.environ.get("COSITAS_HOME")
    return Path(env).expanduser() if env else Path.home() / "Cositas"


def config_path() -> Path:
    return home() / "config.json"


def load_config() -> dict:
    data = dict(DEFAULT_CONFIG)
    try:
        data.update(json.loads(config_path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return data


def save_config(data: dict) -> None:
    config_path().parent.mkdir(parents=True, exist_ok=True)
    config_path().write_text(
        json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def music_dir() -> Path:
    custom = load_config().get("music_dir")
    return Path(custom).expanduser() if custom else home() / "music"


def videos_dir() -> Path:
    custom = load_config().get("videos_dir")
    return Path(custom).expanduser() if custom else home() / "videos"


def playlists_dir() -> Path:
    return home() / "playlists"


def setup() -> None:
    """Crea las carpetas necesarias y el archivo de configuración."""
    for d in (home(), music_dir(), videos_dir(), playlists_dir()):
        d.mkdir(parents=True, exist_ok=True)
    if not config_path().exists():
        save_config(DEFAULT_CONFIG)


# ---------------------------------------------------------------------------
# Entrada de usuario
# ---------------------------------------------------------------------------
def ask(prompt: str, default: str = "") -> str:
    """input() que lanza Cancel con Ctrl+C / fin de entrada."""
    suffix = f" [{default}]" if default else ""
    try:
        value = input(f"{bold(prompt)}{suffix} ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        raise Cancel()
    return value or default


def confirm(prompt: str, default: bool = False) -> bool:
    hint = "S/n" if default else "s/N"
    value = ask(f"{prompt} ({hint})").lower()
    if not value:
        return default
    return value in ("s", "si", "sí", "y", "yes")


def menu(title: str, options: Sequence[str], back: str = "Volver") -> Optional[int]:
    """Muestra un menú numerado. Devuelve el índice (0-based) o None si elige volver."""
    while True:
        print()
        print(bold(title))
        for i, opt in enumerate(options, 1):
            print(f"  {i}. {opt}")
        print(f"  0. {back}")
        raw = ask(">")
        if raw in ("0", ""):
            return None
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return int(raw) - 1
        warn("Opción inválida.")


def screen(title: str, entries: Sequence[Tuple[str, Callable[[], None]]], back: str = "Volver") -> None:
    """Bucle de pantalla: ejecuta la acción elegida hasta que el usuario vuelva."""
    while True:
        try:
            idx = menu(title, [label for label, _ in entries], back)
        except Cancel:
            return
        if idx is None:
            return
        try:
            entries[idx][1]()
        except Cancel:
            continue
        except KeyboardInterrupt:
            print()


def _parse_numbers(raw: str, limit: int) -> Optional[List[int]]:
    result: List[int] = []
    for token in re.split(r"[\s,]+", raw.strip()):
        if not token:
            continue
        m = re.fullmatch(r"(\d+)(?:-(\d+))?", token)
        if not m:
            return None
        a = int(m.group(1))
        b = int(m.group(2)) if m.group(2) else a
        if a < 1 or b < a or b > limit:
            return None
        result.extend(range(a, b + 1))
    return result or None


def choose(
    items: Iterable[str],
    title: str = "",
    multi: bool = False,
    page_size: int = 20,
) -> List[str]:
    """Selector interactivo con filtro (sustituto de fzf).

    - Escribe texto para filtrar; ``/texto`` fuerza filtrar con texto numérico; ``/`` limpia el filtro.
    - Escribe número(s) para elegir (``2``, ``1 3 5``, ``4-9``; varios solo en modo multi).
    - ``>`` / ``<`` cambian de página; ``*`` elige todo lo filtrado (modo multi).
    - Enter o ``0`` cancela y devuelve una lista vacía.
    """
    items = list(items)
    if not items:
        warn("No hay elementos para elegir.")
        return []
    flt, page = "", 0
    while True:
        words = flt.lower().split()
        shown = [it for it in items if all(w in it.lower() for w in words)]
        pages = max(1, -(-len(shown) // page_size))
        page = max(0, min(page, pages - 1))
        print()
        if title:
            print(bold(title))
        if not shown:
            print(dim("  (sin coincidencias)"))
        start = page * page_size
        for i, it in enumerate(shown[start : start + page_size], start + 1):
            print(f"  {dim(f'{i:>3}')}  {it}")
        status = f"{len(shown)}/{len(items)}"
        if flt:
            status += f" filtro='{flt}'"
        if pages > 1:
            status += f" pág {page + 1}/{pages} (> <)"
        help_txt = "números" + (" (ej: 1 3 5-8, * = todo)" if multi else "") + ", texto = filtrar, Enter = cancelar"
        print(dim(f"  {status} | {help_txt}"))
        raw = ask(">")
        if raw in ("", "0"):
            return []
        if raw == ">":
            page = (page + 1) % pages
        elif raw == "<":
            page = (page - 1) % pages
        elif raw == "/":
            flt, page = "", 0
        elif multi and raw == "*":
            if shown:
                return shown
        elif raw.startswith("/") and len(raw) > 1:
            flt, page = raw[1:].strip(), 0
        elif re.fullmatch(r"[\d\s,\-]+", raw):
            nums = _parse_numbers(raw, len(shown))
            if nums is None:
                warn("Selección inválida.")
            elif not multi and len(nums) > 1:
                warn("Elige solo un elemento.")
            else:
                return [shown[n - 1] for n in nums]
        else:
            flt, page = raw, 0


# ---------------------------------------------------------------------------
# Utilidades varias
# ---------------------------------------------------------------------------
def slug(text: str) -> str:
    """Igual que slug.sh: minúsculas, sin tildes (conserva ñ), '_' como separador."""
    text = text.lower().replace("'", "").replace("ñ", "\x00")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).replace("\x00", "ñ")
    text = re.sub(r"[^a-z0-9@ñ]+", "_", text)
    return text.strip("_")


def safe_filename(name: str) -> str:
    """Quita caracteres prohibidos en Windows (<>:"/\\|?*) y espacios sobrantes."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .")
    return name or "sin_nombre"


_RESERVED = {"CON", "PRN", "AUX", "NUL"} | {f"COM{i}" for i in range(1, 10)} | {f"LPT{i}" for i in range(1, 10)}


def windows_filename(name: str, max_len: int = 150) -> str:
    """Nombre de archivo válido en Windows: ELIMINA los caracteres no permitidos
    (< > : " / \\ | ? *), junta espacios, quita puntos/espacios finales y evita
    nombres reservados (CON, NUL, COM1...)."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name or "")
    name = re.sub(r"\s+", " ", name).strip(" .")
    name = name[:max_len].rstrip(" .")
    if name.split(".")[0].upper() in _RESERVED:
        name += "_"
    return name or "video"


def which_any(*names: str) -> Optional[str]:
    for n in names:
        found = shutil.which(n)
        if found:
            return found
    return None


def copy_to_clipboard(text: str) -> bool:
    """Copia texto al portapapeles (Windows: clip; macOS: pbcopy; Linux: wl-copy/xclip/xsel)."""
    try:
        if IS_WIN:
            # clip entiende Unicode si la entrada es UTF-16 LE con BOM
            subprocess.run(["clip"], input=b"\xff\xfe" + text.encode("utf-16le"), check=True)
            return True
        if sys.platform == "darwin":
            subprocess.run(["pbcopy"], input=text.encode("utf-8"), check=True)
            return True
        for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"], ["xsel", "--clipboard", "--input"]):
            if shutil.which(cmd[0]):
                subprocess.run(cmd, input=text.encode("utf-8"), check=True)
                return True
    except (OSError, subprocess.SubprocessError):
        pass
    return False


def open_path(path: "Path | str") -> None:
    """Abre un archivo o carpeta con la aplicación predeterminada del sistema."""
    path = str(path)
    try:
        if IS_WIN:
            os.startfile(path)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except OSError as e:
        err(f"No se pudo abrir '{path}': {e}")
