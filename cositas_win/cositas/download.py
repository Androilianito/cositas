"""Descargas con yt-dlp: audio, video y GIF desde YouTube y cientos de sitios más.

- Audio (mp3, m4a, wav, flac, opus, ogg) -> carpeta de música, ``titulo@artista.ext``.
- Video (mp4, mkv) y GIF               -> carpeta de videos, con el título del video
  (sin los caracteres que Windows no admite).

Requiere yt-dlp y ffmpeg instalados (``winget install yt-dlp`` / ``winget install ffmpeg``).
"""
from __future__ import annotations

import difflib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from datetime import datetime
from typing import Dict, List, NamedTuple, Optional, Tuple
from urllib.error import URLError
from urllib.parse import urlparse, urlunparse
from urllib.request import Request, urlopen

from . import core
from .core import ask, choose, confirm, err, info, ok, warn

# (extensión, tipo, descripción). El orden es el del menú.
FORMATS: List[Tuple[str, str, str]] = [
    ("mp4", "video", "Video MP4 (el más compatible)"),
    ("mp3", "audio", "Audio MP3"),
    ("mkv", "video", "Video MKV"),
    ("m4a", "audio", "Audio M4A (AAC)"),
    ("wav", "audio", "Audio WAV (sin compresión, pesa mucho)"),
    ("gif", "gif", "GIF animado"),
    ("flac", "audio", "Audio FLAC (sin pérdida)"),
    ("opus", "audio", "Audio OPUS"),
    ("ogg", "audio", "Audio OGG (Vorbis)"),
]
KIND: Dict[str, str] = {ext: kind for ext, kind, _ in FORMATS}
NO_METADATA = {"wav"}  # contenedores que no admiten metadatos embebidos


# ---------------------------------------------------------------------------
# Localizar programas (también los recién instalados con winget, sin reiniciar)
# ---------------------------------------------------------------------------
def _extra_path_dirs() -> List[str]:
    """Carpetas donde winget/Deno suelen dejar ejecutables aunque el PATH aún no se haya refrescado."""
    dirs: List[str] = []
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(str(Path(local) / "Microsoft" / "WinGet" / "Links"))
    dirs.append(str(Path.home() / ".deno" / "bin"))
    return [x for x in dirs if Path(x).is_dir()]


def _which(*names: str) -> Optional[str]:
    found = core.which_any(*names)
    if found:
        return found
    for folder in _extra_path_dirs():
        for n in names:
            p = Path(folder) / n
            if p.is_file():
                return str(p)
    return None


def deno_exe() -> Optional[str]:
    """Deno: componente que yt-dlp necesita para que YouTube entregue los formatos."""
    return _which("deno", "deno.exe")


# ---------------------------------------------------------------------------
# Herramientas externas
# ---------------------------------------------------------------------------
_IMP_CACHE: Dict[Tuple[str, ...], Tuple[bool, str]] = {}
_PY_YTDLP: Dict[Tuple[str, ...], bool] = {}
_LAST_STDERR = ""


def _python_has_ytdlp(py: List[str]) -> bool:
    key = tuple(py)
    if key not in _PY_YTDLP:
        try:
            _PY_YTDLP[key] = subprocess.run(py + ["-c", "import yt_dlp"], capture_output=True,
                                            timeout=60).returncode == 0
        except (OSError, subprocess.SubprocessError):
            _PY_YTDLP[key] = False
    return _PY_YTDLP[key]


def ytdlp_cmd() -> Optional[List[str]]:
    custom = str(core.load_config().get("ytdlp_path") or "").strip()
    if custom and Path(custom).is_file():  # yt-dlp.exe oficial elegido por el usuario (trae curl_cffi)
        return [custom]
    if core.load_config().get("ytdlp_python"):  # el usuario instaló la versión de pip (con curl_cffi)
        py = _python_cmd()
        if py and _python_has_ytdlp(py):
            return py + ["-m", "yt_dlp"]
    exe = _which("yt-dlp", "yt-dlp.exe")
    if exe:
        return [exe]
    if importlib.util.find_spec("yt_dlp"):
        return [sys.executable, "-m", "yt_dlp"]
    return None


def ffmpeg_exe() -> Optional[str]:
    return _which("ffmpeg", "ffmpeg.exe")


def _utf8_env() -> Dict[str, str]:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    extra = _extra_path_dirs()
    if extra:  # para que yt-dlp encuentre Deno aunque el PATH de esta ventana esté viejo
        env["PATH"] = os.pathsep.join(extra) + os.pathsep + env.get("PATH", "")
    return env


# ---------------------------------------------------------------------------
# Deno (necesario para YouTube)
# ---------------------------------------------------------------------------
_JS_ASKED = False


def is_youtube(url: str) -> bool:
    return bool(re.search(r"(youtube\.com|youtu\.be|youtube-nocookie\.com)", url, re.I))


def install_deno() -> bool:
    winget = _which("winget")
    if not winget:
        err("No encontré winget. Instala Deno a mano desde https://deno.com  (en PowerShell: irm https://deno.land/install.ps1 | iex)")
        return False
    info("Instalando Deno con winget...")
    _run_show([winget, "install", "--id=DenoLand.Deno", "-e",
               "--accept-source-agreements", "--accept-package-agreements"])
    if deno_exe():
        ok("Deno instalado.")
        return True
    err("No pude instalar Deno. Prueba en la terminal:  winget install --id=DenoLand.Deno")
    warn("Si winget dijo que se instaló, cierra y vuelve a abrir el programa para que lo detecte.")
    return False


def _js_preflight(url: str) -> None:
    """Antes de una descarga de YouTube: si falta Deno, avisa y ofrece instalarlo (una vez por sesión)."""
    global _JS_ASKED
    if _JS_ASKED or deno_exe() or not is_youtube(url):
        return
    _JS_ASKED = True
    warn("YouTube ahora exige Deno (un componente pequeño) para entregar los formatos de descarga.")
    info("Sin él suele fallar con 'Requested format is not available'.")
    if sys.stdin.isatty() and confirm("¿Instalar Deno ahora con winget?", default=True):
        install_deno()


# ---------------------------------------------------------------------------
# Suplantación de navegador (TikTok y otros sitios que responden 403)
# ---------------------------------------------------------------------------
_BLOCK_KEYS = ("http error 403", "forbidden", "impersonat", "http error 429", "too many requests")


def _is_block_error(low: str) -> bool:
    return any(k in low for k in _BLOCK_KEYS)


def impersonation_status(cmd: List[str]) -> Tuple[bool, str]:
    """(¿puede yt-dlp suplantar un navegador?, tipo de instalación: pip / win_exe / zip ...)"""
    key = tuple(cmd)
    if key in _IMP_CACHE:
        return _IMP_CACHE[key]
    try:
        res = subprocess.run(cmd + ["-v", "--list-impersonate-targets"], capture_output=True, text=True,
                             encoding="utf-8", errors="replace", env=_utf8_env(), timeout=60)
        text = res.stdout + "\n" + res.stderr
    except (OSError, subprocess.SubprocessError):
        text = ""
    m = re.search(r"yt-dlp version .*\(([\w\-]+)\)\s*$", text, re.M)
    build = m.group(1) if m else ""
    handlers = re.search(r"Request Handlers:\s*(.+)", text)
    if handlers:  # lo más fiable: ¿se cargó el manejador curl_cffi?
        available = "curl_cffi" in handlers.group(1)
    else:
        available = any(
            re.match(r"\s*(chrome|edge|safari|firefox|opera|tor)\b", line, re.I)
            and "curl_cffi" in line and not re.search(r"not available|unavailable", line, re.I)
            for line in text.splitlines()
        )
    _IMP_CACHE[key] = (available, build)
    return available, build


def _install_official_exe() -> bool:
    """Instala el yt-dlp.exe oficial con winget (ya incluye curl_cffi) y hace que el programa lo use."""
    winget = _which("winget")
    if not winget:
        err("No encontré winget. Descarga yt-dlp.exe desde https://github.com/yt-dlp/yt-dlp/releases (trae curl_cffi incluido).")
        return False
    info("Instalando el yt-dlp.exe oficial con winget (incluye soporte de suplantación de navegador)...")
    _run_show([winget, "install", "yt-dlp", "--accept-source-agreements", "--accept-package-agreements"])
    exe = None
    for folder in _extra_path_dirs():
        cand = Path(folder) / "yt-dlp.exe"
        if cand.is_file():
            exe = str(cand)
            break
    exe = exe or _which("yt-dlp.exe")
    if not exe:
        err("No encontré el yt-dlp.exe instalado. Cierra y vuelve a abrir el programa e inténtalo de nuevo.")
        return False
    _IMP_CACHE.clear()
    available, _ = impersonation_status([exe])
    if not available:
        warn("Ese yt-dlp.exe tampoco muestra curl_cffi. Prueba a actualizarlo: winget upgrade yt-dlp")
        return False
    cfg = core.load_config()
    cfg["ytdlp_path"] = exe
    cfg["ytdlp_python"] = False
    core.save_config(cfg)
    ok(f"Listo: el programa usará {exe}")
    return True


def install_impersonation() -> bool:
    """Da soporte de suplantación de navegador: 1) pip install curl-cffi; 2) si no se puede, el .exe oficial."""
    py = _python_cmd()
    if py:
        info("Instalando yt-dlp con soporte de suplantación de navegador (curl_cffi). Puede tardar un minuto...")
        code, _ = _run_show(py + ["-m", "pip", "install", "-U", "yt-dlp[default,curl-cffi]"])
        _IMP_CACHE.clear()
        _PY_YTDLP.clear()
        if code == 0:
            available, _ = impersonation_status(py + ["-m", "yt_dlp"])
            if available:
                cfg = core.load_config()
                cfg["ytdlp_python"] = True
                cfg["ytdlp_path"] = ""
                core.save_config(cfg)
                ok("Listo: el programa usará esta versión de yt-dlp (con suplantación de navegador).")
                return True
            warn("Se instaló con pip, pero yt-dlp sigue sin cargar curl_cffi.")
        else:
            warn("pip no pudo instalar curl_cffi (pasa con versiones de Python muy nuevas, que aún no tienen paquete).")
    else:
        warn("No encontré Python con pip.")
    info("Alternativa: el yt-dlp.exe oficial ya trae curl_cffi incluido y no depende de tu versión de Python.")
    if sys.stdin.isatty() and confirm("¿Instalarlo con winget y usarlo?", default=True):
        return _install_official_exe()
    info('Para hacerlo a mano:  winget install yt-dlp   o   pip install -U "yt-dlp[default,curl-cffi]"')
    return False


def impersonation_menu() -> None:
    cmd = ytdlp_cmd()
    if not cmd:
        err("Falta yt-dlp. Usa «Actualizar yt-dlp» para instalarlo.")
        return
    available, build = impersonation_status(cmd)
    if available:
        ok("Tu yt-dlp ya puede suplantar un navegador (TikTok y sitios similares).")
        return
    info("A tu yt-dlp le falta la «suplantación de navegador» (curl_cffi). Algunos sitios, como TikTok, dan error 403 sin ella.")
    if confirm("¿Instalarla ahora? (usa pip)", default=True):
        install_impersonation()


def _run_dl(args: List[str]) -> "subprocess.CompletedProcess[str]":
    """Ejecuta yt-dlp dejando el progreso en pantalla y guardando los errores (stderr) para analizarlos."""
    global _LAST_STDERR
    res = subprocess.run(args, env=_utf8_env(), stderr=subprocess.PIPE, text=True,
                         encoding="utf-8", errors="replace")
    _LAST_STDERR = res.stderr or ""
    if _LAST_STDERR.strip():
        print(core.dim(_LAST_STDERR.strip()))
    return res


def _recover_from_block(p: "Prepared") -> Optional["Prepared"]:
    """Tras un 403 durante la descarga: ofrece instalar curl_cffi o reintenta suplantando a Chrome."""
    available, _ = impersonation_status(p.cmd)
    if not available:
        warn("El sitio bloqueó la descarga (403) y a tu yt-dlp le falta la «suplantación de navegador» (curl_cffi).")
        if sys.stdin.isatty() and confirm("¿Instalarla ahora y reintentar? (usa pip)", default=True):
            if install_impersonation():
                cmd = ytdlp_cmd()
                if cmd:
                    return p._replace(cmd=cmd)
        else:
            info("Puedes hacerlo luego desde Herramientas > Instalar soporte para TikTok y similares.")
        return None
    if "--impersonate" in p.access:
        _explain_still_blocked()
        return None
    info("El sitio bloqueó la descarga; reintento suplantando un navegador (Chrome)...")
    return p._replace(access=p.access + ["--impersonate", "chrome"])


def _explain_still_blocked() -> None:
    info("Tu yt-dlp ya suplanta un navegador y el sitio sigue bloqueando. Prueba, en este orden:")
    info(" - Apaga la VPN o cambia de red (muchos sitios bloquean IP de VPN o de centros de datos).")
    info(" - Inicia sesión en el sitio con Firefox y usa Herramientas > Configurar cookies.")
    info(" - Espera unos minutos y reintenta: TikTok y otros limitan las peticiones seguidas.")
    info(" - Actualiza yt-dlp (Herramientas > Actualizar yt-dlp): estos sitios cambian seguido.")


# ---------------------------------------------------------------------------
# Actualizar / instalar yt-dlp
# ---------------------------------------------------------------------------
def _python_cmd() -> Optional[List[str]]:
    """Python del sistema (si corremos como .exe, sys.executable es el propio programa)."""
    if not getattr(sys, "frozen", False):
        return [sys.executable]
    py = _which("py")
    if py:
        return [py, "-3"]
    other = _which("python", "python3")
    return [other] if other else None


def ytdlp_version(cmd: List[str]) -> str:
    try:
        res = subprocess.run(cmd + ["--version"], capture_output=True, text=True,
                             timeout=60, env=_utf8_env())
        return res.stdout.strip() if res.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _run_show(args: List[str]) -> Tuple[int, str]:
    """Ejecuta, muestra la salida y devuelve (código, texto)."""
    try:
        res = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                             errors="replace", env=_utf8_env())
    except OSError as e:
        err(f"No pude ejecutar {args[0]}: {e}")
        return 1, ""
    out = (res.stdout + res.stderr).strip()
    if out:
        print(core.dim(out))
    return res.returncode, out


def _check_deno_after_update() -> None:
    if deno_exe():
        info("Deno: instalado (necesario para YouTube).")
        return
    warn("Deno NO está instalado: sin él, YouTube suele fallar con 'Requested format is not available'.")
    if confirm("¿Instalar Deno ahora?", default=True):
        install_deno()


def update_ytdlp() -> bool:
    """Actualiza yt-dlp (o lo instala si falta). Devuelve True si terminó sin error."""
    winget = _which("winget")
    py = _python_cmd()
    cmd = ytdlp_cmd()

    if not cmd:
        warn("yt-dlp no está instalado.")
        if not confirm("¿Instalarlo ahora?", default=True):
            return False
        if winget:
            code, _ = _run_show([winget, "install", "yt-dlp", "--accept-source-agreements",
                                 "--accept-package-agreements"])
        elif py:
            code, _ = _run_show(py + ["-m", "pip", "install", "-U", "yt-dlp[default,curl-cffi]"])
        else:
            err("No encontré winget ni Python. Descarga yt-dlp.exe desde https://github.com/yt-dlp/yt-dlp/releases")
            return False
        if code == 0:
            ok("yt-dlp instalado. Si el programa no lo detecta, cierra y vuelve a abrir la terminal.")
            _check_deno_after_update()
        else:
            err("La instalación falló.")
        return code == 0

    _IMP_CACHE.clear()
    before = ytdlp_version(cmd)
    info(f"Versión actual de yt-dlp: {before or 'desconocida'}")
    info("Buscando actualizaciones...")

    code, out = (1, "pip") if "-m" in cmd and "yt_dlp" in cmd else _run_show(cmd + ["-U"])
    if code != 0:
        warn("yt-dlp no pudo actualizarse solo (suele pasar si se instaló con pip o winget). Pruebo con el gestor.")
        pip_first = "pip" in out.lower()
        options: List[Tuple[str, List[str]]] = []
        if winget:
            options.append(("winget", [winget, "upgrade", "yt-dlp", "--accept-source-agreements",
                                       "--accept-package-agreements"]))
        if py:
            options.append(("pip", py + ["-m", "pip", "install", "-U", "yt-dlp[default,curl-cffi]"]))
        if pip_first:
            options.reverse()
        if not options:
            err("No encontré winget ni pip. Descarga la última versión de https://github.com/yt-dlp/yt-dlp/releases")
            return False
        for name, args in options:
            info(f"Probando con {name}...")
            code, _ = _run_show(args)
            if code == 0:
                break

    after = ytdlp_version(ytdlp_cmd() or cmd)
    if after and after != before:
        ok(f"yt-dlp actualizado: {before or '?'} -> {after}")
    elif code == 0:
        ok(f"Ya tienes la última versión ({after or before}).")
    else:
        err("No se pudo actualizar. Prueba manualmente en la terminal:  winget upgrade yt-dlp")
        return False
    _check_deno_after_update()
    return True


# ---------------------------------------------------------------------------
# Enlaces y nombres
# ---------------------------------------------------------------------------
def normalize_url(token: str) -> Optional[str]:
    """Acepta cualquier enlace http(s) o ``dominio.com/ruta`` sin esquema."""
    token = token.strip().strip("<>\"'")
    if re.match(r"https?://\S+", token, re.I):
        return token
    if re.match(r"^(?:[\w-]+\.)+[a-z]{2,}/\S+", token, re.I):
        return "https://" + token
    return None


def _clean_artist(text: str) -> str:
    """'Artista - Topic' -> 'Artista'; 'A, B' -> 'A'."""
    text = re.sub(r"\s*-\s*Topic$", "", text or "", flags=re.I)
    return text.split(",")[0].strip()


def _escape_template(path: str) -> str:
    """yt-dlp interpreta '%' en -o; hay que duplicarlo para nombres literales."""
    return path.replace("%", "%%")


def _cookie_args() -> List[str]:
    cfg = core.load_config()
    path = str(cfg.get("cookies_file") or "").strip().strip('"')
    if path:
        return ["--cookies", path]
    browser = str(cfg.get("cookies_browser") or "").strip()
    return ["--cookies-from-browser", browser] if browser else []


def configure_cookies() -> bool:
    """Elige de dónde tomar las cookies de YouTube. Devuelve True si quedó configurado."""
    print()
    info("YouTube a veces pide 'confirmar que no eres un bot'. Usar la sesión de tu navegador lo evita.")
    info("Debes tener la sesión de YouTube iniciada en ese navegador.")
    idx = core.menu(
        "¿De dónde tomo las cookies?",
        ["Firefox (recomendado: funciona bien en Windows)",
         "Edge (suele fallar: 'Failed to decrypt with DPAPI')",
         "Chrome (suele fallar: 'Failed to decrypt with DPAPI')",
         "Brave (suele fallar: 'Failed to decrypt with DPAPI')",
         "Archivo cookies.txt (exportado con una extensión; también funciona)",
         "Dejar de usar cookies"],
        back="Cancelar",
    )
    if idx is None:
        return False
    cfg = core.load_config()
    if idx == 5:
        cfg["cookies_browser"], cfg["cookies_file"] = "", ""
        core.save_config(cfg)
        ok("Cookies desactivadas.")
        return False
    if idx == 4:
        path = ask("Ruta del archivo cookies.txt:").strip('"')
        if not path or not Path(path).is_file():
            err("No encontré ese archivo.")
            return False
        cfg["cookies_file"], cfg["cookies_browser"] = path, ""
    else:
        cfg["cookies_browser"] = ["firefox", "edge", "chrome", "brave"][idx]
        cfg["cookies_file"] = ""
        if idx in (1, 2, 3):
            warn("Chrome/Edge/Brave cifran sus cookies y yt-dlp suele fallar con 'Failed to decrypt with DPAPI'.")
            warn("Si te pasa, vuelve aquí y elige Firefox o un archivo cookies.txt.")
    core.save_config(cfg)
    ok("Cookies configuradas.")
    return True


_FORMAT_ERRORS = ("requested format is not available", "only images are available", "no video formats found")


def _variants(url: str, cmd: Optional[List[str]] = None) -> List[Tuple[str, List[str]]]:
    """Métodos para pedir el video a YouTube, del más normal al más insistente.

    YouTube entrega los formatos según el 'cliente' que use yt-dlp. Con cookies se descartan
    los clientes móviles (android_vr no admite cookies) y a veces los restantes solo devuelven
    imágenes; por eso se prueban alternativas: el cliente web_embedded (con cookies) y, por último,
    sin cookies (así sí se puede usar android_vr).
    """
    base = _cookie_args()
    out: List[Tuple[str, List[str]]] = [("normal", base)]
    if is_youtube(url):
        out.append(("cliente web_embedded",
                    base + ["--extractor-args", "youtube:player_client=default,web_embedded"]))
        if base:
            out.append(("sin cookies", []))
    else:
        c = cmd or ytdlp_cmd()
        if c and impersonation_status(c)[0]:
            out.append(("suplantando un navegador (Chrome)", base + ["--impersonate", "chrome"]))
    return out


def _usable(data: dict, url: str) -> bool:
    """¿Hay al menos un formato de audio o video real (no solo miniaturas/storyboards)?"""
    if not is_youtube(url):
        return True  # en otros sitios, que decida la descarga
    return any(
        f.get("acodec") not in (None, "none") or f.get("vcodec") not in (None, "none")
        for f in (data.get("formats") or [])
    )


def _run_info(cmd: List[str], url: str, extra: List[str]) -> "subprocess.CompletedProcess[str]":
    return subprocess.run(
        cmd + extra + ["--dump-single-json", "--no-playlist", "--ignore-no-formats-error", url],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_utf8_env(),
    )


def fetch_info(cmd: List[str], url: str, retry: bool = True) -> Optional[Tuple[dict, List[str]]]:
    """Lee los datos del enlace. Devuelve (datos, argumentos_de_acceso) del método que funcionó."""
    variants = _variants(url, cmd)
    no_formats = False
    blocked: Optional["subprocess.CompletedProcess[str]"] = None
    for i, (name, extra) in enumerate(variants):
        res = _run_info(cmd, url, extra)
        low = res.stderr.lower()
        more = i + 1 < len(variants)
        if res.returncode == 0:
            try:
                data = json.loads(res.stdout)
            except ValueError:
                err("Respuesta inesperada de yt-dlp.")
                return None
            if _usable(data, url):
                if i > 0:
                    ok(f"Funcionó con el método alternativo: {name}.")
                return data, extra
            no_formats = True
        elif any(k in low for k in _FORMAT_ERRORS):
            no_formats = True
        elif "impersonate target" in low and "not available" in low:
            _IMP_CACHE[tuple(cmd)] = (False, "")  # la detección se equivocó: marcarlo como no disponible
            if not is_youtube(url):
                blocked = res
            continue
        elif _is_block_error(low) and not is_youtube(url):
            blocked = res
            if more:
                info(f"El sitio bloqueó la petición (403) con el método «{name}»; pruebo otro...")
            continue
        elif i == 0:
            return _explain_failure(cmd, url, res, retry)
        else:
            continue  # un método alternativo falló por otra razón: sigue con el siguiente
        if more:
            info(f"YouTube no entregó formatos con el método «{name}»; pruebo otro...")

    if blocked is not None:
        return _explain_block(cmd, url, blocked, retry)
    if no_formats:
        err("YouTube no entregó formatos de audio ni video para este enlace (probé varios métodos).")
        if not deno_exe():
            info("Falta Deno, que YouTube exige hoy.")
            if retry and sys.stdin.isatty() and confirm("¿Instalar Deno ahora con winget?", default=True):
                if install_deno():
                    return fetch_info(cmd, url, retry=False)
        else:
            info("Deno ya está instalado, así que no es eso. Causas posibles:")
            info(" - Las cookies pueden estar vencidas: vuelve a exportarlas con la sesión iniciada (o usa Firefox).")
            info(" - YouTube limita los formatos de algunos videos/IP (exige 'PO tokens'); cambia seguido.")
            info(" - El video tiene restricción de edad, región o es solo para miembros/Premium.")
            if sys.stdin.isatty() and confirm("¿Ejecutar el diagnóstico y guardar un informe?", default=True):
                diagnose(url)
    return None


def _explain_block(cmd: List[str], url: str, res: "subprocess.CompletedProcess[str]",
                   retry: bool) -> Optional[Tuple[dict, List[str]]]:
    lines = [l.strip() for l in res.stderr.splitlines() if l.strip()]
    errors = [l for l in lines if l.startswith("ERROR")]
    err("No pude leer el enlace: " + (errors[-1] if errors else lines[-1] if lines else "el sitio bloqueó la petición"))
    available, _ = impersonation_status(cmd)
    if available:
        _explain_still_blocked()
        return None
    info("El sitio rechaza programas que no parecen un navegador (error 403). A tu yt-dlp le falta la «suplantación de navegador» (curl_cffi).")
    if retry and sys.stdin.isatty():
        if confirm("¿Instalarla ahora? (usa pip, tarda un minuto)", default=True):
            if install_impersonation():
                new = ytdlp_cmd()
                if new:
                    return fetch_info(new, url, retry=False)
            return None
    info("Puedes hacerlo luego desde Herramientas > Instalar soporte para TikTok y similares.")
    return None


def _explain_failure(cmd: List[str], url: str, res: "subprocess.CompletedProcess[str]",
                     retry: bool) -> Optional[Tuple[dict, List[str]]]:
    lines = [l.strip() for l in res.stderr.strip().splitlines() if l.strip()]
    low = res.stderr.lower()
    if re.search(r"\bdrm\b", low):
        err("Este contenido está protegido con DRM (cifrado) y no se puede descargar.")
        info("Pasa con Spotify, Netflix, Disney+, Prime Video, Apple Music y alquileres/compras de YouTube.")
        info("Si es una canción, escribe su nombre en vez del enlace y la busco en YouTube.")
        return None
    errors = [l for l in lines if l.startswith("ERROR")]
    err("No pude leer el enlace: " + (errors[-1] if errors else lines[-1] if lines else "error desconocido"))
    if "not a bot" in low or "sign in to confirm" in low:
        info("YouTube bloqueó la petición (suele pasar con VPN, redes compartidas o muchas descargas).")
        info("Soluciones: 1) actualiza yt-dlp (menú: Herramientas > Actualizar yt-dlp)  2) apaga la VPN  3) usa cookies de tu navegador.")
        if retry and sys.stdin.isatty() and confirm("¿Configurar cookies ahora?", default=True):
            if configure_cookies():
                return fetch_info(cmd, url, retry=False)
    elif _cookie_args() and any(k in low for k in ("dpapi", "decrypt", "cookie")):
        info("No pude leer las cookies del navegador elegido (esto NO se arregla actualizando yt-dlp).")
        if "dpapi" in low or "decrypt" in low:
            info("Chrome/Edge/Brave cifran sus cookies de una forma que yt-dlp no puede abrir en Windows.")
        info("Usa Firefox (con la sesión de YouTube iniciada) o un archivo cookies.txt.")
        if retry and sys.stdin.isatty() and confirm("¿Cambiar la configuración de cookies ahora?", default=True):
            if configure_cookies():
                return fetch_info(cmd, url, retry=False)
    else:
        info("Si el sitio debería funcionar, actualiza yt-dlp (menú: Herramientas > Actualizar yt-dlp).")
    return None


# ---------------------------------------------------------------------------
# Diagnóstico
# ---------------------------------------------------------------------------
_WARN_KEYS = ("skipping client", "sabr", "only images", "javascript", "po token", "cookies",
              "sign in", "missing a url", "unavailable", "private", "age")


def _summarize_listing(res: "subprocess.CompletedProcess[str]") -> Tuple[int, int, List[str]]:
    table = res.stdout.splitlines()
    audio = sum("audio only" in l for l in table)
    video = sum(
        1 for l in table
        if re.search(r"\b\d{3,4}x\d{3,4}\b", l) and "storyboard" not in l and "images" not in l
    )
    warns: List[str] = []
    for l in res.stderr.splitlines():
        if l.startswith(("WARNING", "ERROR")) and any(k in l.lower() for k in _WARN_KEYS):
            short = l[:220]
            if short not in warns:
                warns.append(short)
    return audio, video, warns[:6]


def diagnose(url: Optional[str] = None) -> None:
    """Prueba cada método con `yt-dlp -v -F`, resume qué formatos ve y guarda el informe completo."""
    cmd = ytdlp_cmd()
    if not cmd:
        err("Falta yt-dlp.")
        return
    if url is None:
        raw = ask("Enlace a diagnosticar:")
        url = normalize_url(raw) if raw else None
        if not url:
            return
    from . import __version__

    report = [f"cositas {__version__} | {datetime.now():%Y-%m-%d %H:%M} | {url}",
              f"yt-dlp: {ytdlp_version(cmd) or '?'} | Deno: {deno_exe() or 'NO'} | ffmpeg: {ffmpeg_exe() or 'NO'}",
              f"suplantación de navegador: {'sí' if impersonation_status(cmd)[0] else 'NO'}",
              f"cookies: {'archivo' if core.load_config().get('cookies_file') else core.load_config().get('cookies_browser') or 'no'}",
              ""]
    print()
    imp_ok, build = impersonation_status(cmd)
    info(f"yt-dlp {ytdlp_version(cmd) or '?'} ({build or '?'}) | Deno: {'sí' if deno_exe() else 'NO'} | "
         f"suplantación de navegador: {'sí' if imp_ok else 'NO'}")
    js_line = ""
    for name, extra in _variants(url, cmd):
        info(f"Probando método «{name}»...")
        try:
            res = subprocess.run(cmd + extra + ["-v", "-F", "--no-playlist", url], capture_output=True,
                                 text=True, encoding="utf-8", errors="replace", env=_utf8_env(), timeout=240)
        except subprocess.TimeoutExpired:
            warn("  tardó demasiado (timeout).")
            report.append(f"== {name}: TIMEOUT")
            continue
        audio, video, warns = _summarize_listing(res)
        if not js_line:
            js_line = next((l.strip() for l in res.stderr.splitlines() if "JS runtimes" in l), "")
            if js_line:
                info(js_line.replace("[debug] ", ""))
        verdict = "OK" if (audio or video) else "SIN FORMATOS UTILIZABLES"
        (ok if (audio or video) else warn)(f"  «{name}»: audio={audio}, video={video} -> {verdict}")
        for w in warns:
            print(core.dim("    " + w))
        report += [f"== {name}: audio={audio} video={video} rc={res.returncode}", "-- stdout", res.stdout,
                   "-- stderr", res.stderr, ""]
    path = core.home() / "diagnostico.txt"
    try:
        path.write_text("\n".join(report), encoding="utf-8")
        info(f"Informe completo guardado en: {path}")
        info("Contiene rutas de tu equipo; revísalo antes de compartirlo. Con el resumen de arriba suele bastar.")
    except OSError as e:
        warn(f"No pude guardar el informe: {e}")


# ---------------------------------------------------------------------------
# Buscar por nombre y enlaces de Spotify
# ---------------------------------------------------------------------------
SPOTIFY_RE = re.compile(
    r"open\.spotify\.com/(?:intl-[\w-]+/)?(track|album|playlist|episode|show|artist)/([A-Za-z0-9]+)", re.I)
Hint = Optional[Tuple[str, str]]  # (título, artista) para nombrar el archivo


def is_spotify(url: str) -> bool:
    return bool(SPOTIFY_RE.search(url))


def _fmt_duration(seconds: object) -> str:
    try:
        s = int(float(seconds))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return "?:??"
    return f"{s // 60}:{s % 60:02d}"


def search_youtube(query: str, count: int = 5) -> List[dict]:
    cmd = ytdlp_cmd()
    if not cmd:
        err("Falta yt-dlp. Usa Herramientas > Actualizar yt-dlp para instalarlo.")
        return []
    try:
        res = subprocess.run(
            cmd + _cookie_args() + ["--flat-playlist", "--dump-single-json", "--no-warnings", f"ytsearch{count}:{query}"],
            capture_output=True, text=True, encoding="utf-8", errors="replace", env=_utf8_env(), timeout=120,
        )
        data = json.loads(res.stdout) if res.returncode == 0 else {}
    except (subprocess.TimeoutExpired, ValueError, OSError):
        data = {}
    return [e for e in (data.get("entries") or []) if e and e.get("id")]


def pick_from_search(query: str, interactive: bool) -> Optional[str]:
    """Busca en YouTube y devuelve el enlace elegido (el primero si no hay terminal interactiva)."""
    results = search_youtube(query)
    if not results:
        warn(f"No encontré resultados para «{query}».")
        return None
    urls = [e.get("url") or f"https://www.youtube.com/watch?v={e['id']}" for e in results]
    if not interactive:
        return urls[0]
    labels: List[str] = []
    for i, e in enumerate(results, 1):
        who = e.get("channel") or e.get("uploader") or ""
        labels.append(f"{e.get('title', '?')}  |  {who}  |  {_fmt_duration(e.get('duration'))}")
        if labels.count(labels[-1]) > 1:
            labels[-1] += f"  (#{i})"
    pick = choose(labels, f"Resultados para «{query}»  (elige uno; Enter = cancelar)")
    return urls[labels.index(pick[0])] if pick else None


def _parse_spotify_html(html_text: str) -> Optional[Tuple[str, str]]:
    """(título, artista) a partir de la página pública de una canción de Spotify."""
    import html as htmllib

    title_tag = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.S | re.I)
    if title_tag:
        t = htmllib.unescape(title_tag.group(1)).strip()
        m = re.match(r"(.+?)\s+-\s+(?:song|single|album|EP)(?:\s+and\s+lyrics)?\s+by\s+(.+?)\s*\|\s*Spotify", t, re.I)
        if m:
            return m.group(1).strip(), m.group(2).split(",")[0].strip()
    og_title = re.search(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"', html_text, re.I)
    og_desc = re.search(r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"', html_text, re.I)
    if og_title and og_desc:
        title = htmllib.unescape(og_title.group(1)).strip()
        parts = [p.strip() for p in htmllib.unescape(og_desc.group(1)).split("·")]
        if title and parts and parts[0]:
            return title, parts[0].split(",")[0].strip()
    return None


def _spotify_meta(url: str) -> Optional[Tuple[str, str]]:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; cositas/1.0)", "Accept-Language": "en-US,en;q=0.9"}
    try:
        with urlopen(Request(url, headers=headers), timeout=20) as r:
            return _parse_spotify_html(r.read(800_000).decode("utf-8", "replace"))
    except (URLError, OSError, ValueError):
        return None


def resolve_source(url: str, interactive: bool) -> Optional[Tuple[str, Hint]]:
    """Devuelve (enlace_descargable, pista_de_nombre). Los enlaces de Spotify se buscan en YouTube."""
    m = SPOTIFY_RE.search(url)
    if not m:
        return url, None
    kind, sid = m.group(1).lower(), m.group(2)
    info("Spotify cifra su audio con DRM, así que no se puede descargar de ahí.")
    if kind != "track":
        warn("Solo puedo buscar canciones sueltas (enlaces /track/). Para álbumes o playlists, descarga canción por canción.")
        return None
    info("Busco la misma canción en YouTube...")
    meta = _spotify_meta(f"https://open.spotify.com/track/{sid}")
    if meta:
        title, artist = meta
        info(f"Spotify: {title} - {artist}")
        picked = pick_from_search(f"{artist} {title}", interactive)
        return (picked, (title, artist)) if picked else None
    warn("No pude leer los datos de la canción desde Spotify.")
    if not interactive:
        return None
    query = ask("Escribe «artista canción» para buscarla en YouTube:")
    picked = pick_from_search(query, interactive) if query else None
    return (picked, None) if picked else None


def resolve_inputs(raw: str, interactive: bool) -> List[Tuple[str, Hint]]:
    """Convierte lo que escribió el usuario en enlaces descargables.

    Enlaces normales se usan tal cual; enlaces de Spotify se buscan en YouTube;
    si no hay ningún enlace, el texto se toma como búsqueda por nombre.
    """
    urls = [u for u in (normalize_url(t) for t in raw.split()) if u]
    out: List[Tuple[str, Hint]] = []
    if urls:
        for u in urls:
            r = resolve_source(u, interactive)
            if r:
                out.append(r)
    elif raw.strip():
        info(f"No es un enlace: busco «{raw.strip()}» en YouTube.")
        picked = pick_from_search(raw.strip(), interactive)
        if picked:
            out.append((picked, None))
    return out


# ---------------------------------------------------------------------------
# Descarga
# ---------------------------------------------------------------------------
def _format_args(fmt: str) -> List[str]:
    if fmt == "mp4":
        return ["-f", "bv*[vcodec^=avc1]+ba[ext=m4a]/bv*+ba/b",
                "--merge-output-format", "mp4", "--remux-video", "mp4"]
    if fmt == "mkv":
        return ["-f", "bv*+ba/b", "--merge-output-format", "mkv", "--remux-video", "mkv"]
    args = ["-f", "bestaudio/best", "--extract-audio", "--audio-format", fmt, "--audio-quality", "0"]
    if fmt not in NO_METADATA:
        args.append("--embed-metadata")
    return args


def _ask_float(prompt: str, default: float) -> float:
    raw = ask(prompt, str(int(default)) if default == int(default) else str(default))
    try:
        value = float(raw.replace(",", "."))
        return value if value >= 0 else default
    except ValueError:
        warn("Valor inválido, uso el predeterminado.")
        return default


# ---------------------------------------------------------------------------
# Tiempos e intervalos
# ---------------------------------------------------------------------------
Clip = Tuple[float, Optional[float]]  # (inicio, fin) en segundos; fin None = hasta el final
_NUM = r"\d+(?:\.\d+)?"


def parse_time(text: str) -> Optional[float]:
    """'3:00', '03:00', '1:02:03', '90', '90.5', '1h2m3s', '5m23s' -> segundos. None si no es válido."""
    t = text.strip().lower().replace(",", ".")
    if not t:
        return None
    if re.fullmatch(_NUM, t):
        return float(t)
    if ":" in t:
        parts = t.split(":")
        if len(parts) not in (2, 3) or not all(re.fullmatch(_NUM, p) for p in parts):
            return None
        nums = [float(p) for p in parts]
        if nums[-1] >= 60:
            return None
        if len(parts) == 3:
            return None if nums[1] >= 60 else nums[0] * 3600 + nums[1] * 60 + nums[2]
        return nums[0] * 60 + nums[1]
    m = re.fullmatch(rf"(?:(\d+)h)?(?:(\d+)m)?(?:({_NUM})s)?", t)
    if m and any(m.groups()):
        h, mi, s = (float(x) if x else 0.0 for x in m.groups())
        return h * 3600 + mi * 60 + s
    return None


def fmt_time(seconds: float) -> str:
    """Para mostrar: 3:00, 1:02:03, 0:05.5"""
    t = round(max(0.0, float(seconds)), 1)
    whole = int(t)
    tenth = int(round((t - whole) * 10))
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    frac = f".{tenth}" if tenth else ""
    return f"{h}:{m:02d}:{s:02d}{frac}" if h else f"{m}:{s:02d}{frac}"


def _hms_arg(seconds: float) -> str:
    """Para yt-dlp: H:MM:SS(.mmm)"""
    t = round(max(0.0, float(seconds)), 3)
    whole = int(t)
    frac = t - whole
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    out = f"{h}:{m:02d}:{s:02d}"
    if frac >= 0.0005:
        out += f"{frac:.3f}"[1:]
    return out


def _name_label(seconds: float) -> str:
    """Para nombres de archivo: 3m00s, 1h02m03s"""
    whole = int(round(seconds))
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    return f"{h}h{m:02d}m{s:02d}s" if h else f"{m}m{s:02d}s"


def _clip_suffix(clip: Clip) -> str:
    start, end = clip
    if end is None:
        return f" (desde {_name_label(start)})"
    return f" ({_name_label(start)} a {_name_label(end)})"


def parse_interval(start_text: str, end_text: Optional[str], duration: float) -> Optional[Clip]:
    """Valida un intervalo escrito por el usuario (uso desde la línea de comandos)."""
    start = 0.0
    if start_text and start_text.strip() not in ("", "-"):
        parsed = parse_time(start_text)
        if parsed is None:
            err(f"Inicio no válido: «{start_text}». Usa 3:00, 1:02:03, 90 (segundos) o 1h2m3s.")
            return None
        start = parsed
    end: Optional[float] = None
    if end_text and end_text.strip() not in ("", "-"):
        end = parse_time(end_text)
        if end is None:
            err(f"Final no válido: «{end_text}». Usa 5:23, 1:02:03, 90 (segundos) o 1h2m3s.")
            return None
    if duration and start >= duration:
        err(f"El video dura {fmt_time(duration)}; el inicio debe ser menor.")
        return None
    if end is not None and end <= start:
        err("El final debe ser mayor que el inicio.")
        return None
    if end is not None and duration and end > duration:
        info(f"El video termina en {fmt_time(duration)}; llegaré hasta ahí.")
        end = duration
    return start, end


# ---------------------------------------------------------------------------
# Descarga
# ---------------------------------------------------------------------------
_COMMON = ["--no-overwrites", "--no-playlist", "--no-warnings", "--progress", "--no-mtime"]

# Codificación al recortar con ffmpeg (método de respaldo)
_TRIM_CODECS: Dict[str, List[str]] = {
    "mp3": ["-vn", "-c:a", "libmp3lame", "-q:a", "0"],
    "m4a": ["-vn", "-c:a", "aac", "-b:a", "256k"],
    "wav": ["-vn", "-c:a", "pcm_s16le"],
    "flac": ["-vn", "-c:a", "flac"],
    "opus": ["-vn", "-c:a", "libopus", "-b:a", "160k"],
    "ogg": ["-vn", "-c:a", "libvorbis", "-q:a", "6"],
    "mp4": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart"],
    "mkv": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-c:a", "aac", "-b:a", "192k"],
}


class Prepared(NamedTuple):
    """Enlace ya leído: herramientas, datos del video y método de acceso que funcionó."""
    url: str
    cmd: List[str]
    ffmpeg: str
    data: dict
    access: List[str]


_KNOWN_HOSTS = ["tiktok.com", "youtube.com", "youtu.be", "instagram.com", "facebook.com", "twitter.com",
                "vimeo.com", "soundcloud.com", "twitch.tv", "reddit.com", "dailymotion.com", "bandcamp.com",
                "spotify.com", "pinterest.com", "tumblr.com"]


def _fix_typo_host(url: str, interactive: bool) -> str:
    """Si el dominio se parece mucho a una plataforma conocida (p. ej. tnktok.com), avisa y ofrece corregirlo."""
    try:
        parts = urlparse(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return url
    bare = re.sub(r"^(?:www|m|vm|vt|music|open|mobile)\.", "", host)
    if len(bare) < 7 or any(bare == k or bare.endswith("." + k) for k in _KNOWN_HOSTS):
        return url
    close = difflib.get_close_matches(bare, _KNOWN_HOSTS, n=1, cutoff=0.85)
    if not close:
        return url
    warn(f"«{host}» se parece a «{close[0]}». ¿Está bien escrito el enlace?")
    if interactive and confirm(f"¿Usar {close[0]} en su lugar?", default=True):
        port = f":{parts.port}" if parts.port else ""
        return urlunparse(parts._replace(netloc=host.replace(bare, close[0], 1) + port))
    return url


def prepare(url: str) -> Optional[Prepared]:
    url = _fix_typo_host(url, sys.stdin.isatty())
    cmd = ytdlp_cmd()
    if not cmd:
        err("Falta yt-dlp. Instálalo con:  winget install yt-dlp   (o: pip install yt-dlp)")
        return None
    ffmpeg = ffmpeg_exe()
    if not ffmpeg:
        err("Falta ffmpeg. Instálalo con:  winget install ffmpeg   (luego reinicia la terminal)")
        return None
    _js_preflight(url)
    info("Leyendo datos del enlace...")
    got = fetch_info(cmd, url)
    if not got:
        return None
    data, access = got
    return Prepared(url, cmd, ffmpeg, data, access)


def _pick_output(folder: str, fmt: str) -> Optional[Path]:
    """El archivo final dentro de la carpeta temporal (ignora restos .part)."""
    files = [f for f in Path(folder).iterdir()
             if f.is_file() and not f.name.endswith((".part", ".ytdl", ".temp"))]
    pool = [f for f in files if f.suffix.lower() == f".{fmt}"] or files
    return max(pool, key=lambda f: f.stat().st_size) if pool else None


def _clear(folder: str) -> None:
    for f in Path(folder).iterdir():
        try:
            f.unlink() if f.is_file() else shutil.rmtree(f, ignore_errors=True)
        except OSError:
            pass


def _trim_with_ffmpeg(ffmpeg: str, src: Path, target: Path, fmt: str, clip: Clip) -> bool:
    start, end = clip
    args = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-ss", f"{start:.3f}"]
    if end is not None:
        args += ["-t", f"{end - start:.3f}"]
    args += ["-map_metadata", "0"] + _TRIM_CODECS[fmt] + [str(target)]
    return subprocess.run(args).returncode == 0 and target.exists()


def _download_clip(p: Prepared, fmt: str, target: Path, clip: Clip) -> bool:
    """Descarga solo el intervalo. 1) yt-dlp baja únicamente ese tramo; 2) si no puede, baja todo y recorta."""
    start, end = clip
    kind = KIND[fmt]
    with tempfile.TemporaryDirectory(prefix="cositas_") as tmp:
        section = f"*{_hms_arg(start)}-{_hms_arg(end) if end is not None else 'inf'}"
        extra = ["--download-sections", section]
        if kind == "video":
            extra.append("--force-keyframes-at-cuts")  # corte exacto (recodifica solo los bordes)
        res = _run_dl(
            p.cmd + p.access + _COMMON + _format_args(fmt) + extra
            + ["-o", _escape_template(os.path.join(tmp, "clip")) + ".%(ext)s", p.url]
        )
        produced = _pick_output(tmp, fmt) if res.returncode == 0 else None
        if produced:
            shutil.move(str(produced), str(target))
            return target.exists()

        warn("No pude bajar solo el tramo. Descargo el video completo y lo recorto con ffmpeg (tarda más)...")
        _clear(tmp)
        res = _run_dl(
            p.cmd + p.access + _COMMON + _format_args(fmt)
            + ["-o", _escape_template(os.path.join(tmp, "full")) + ".%(ext)s", p.url]
        )
        full = _pick_output(tmp, fmt) if res.returncode == 0 else None
        if not full:
            return False
        info("Recortando con ffmpeg...")
        return _trim_with_ffmpeg(p.ffmpeg, full, target, fmt, clip)


def _download_gif(p: Prepared, target: Path, clip: Optional[Clip] = None) -> bool:
    duration = float(p.data.get("duration") or 0)
    if clip:
        start = clip[0]
        length = (clip[1] - clip[0]) if clip[1] is not None else (max(0.0, duration - start) or 10.0)
        if length > 30:
            warn(f"Un GIF de {int(length)} s puede pesar cientos de MB.")
    else:
        start, length = 0.0, 10.0
        if duration == 0 or duration > 15:
            shown = f"El video dura {int(duration)} s. " if duration else ""
            info(shown + "Un GIF largo pesa muchísimo; elige el fragmento.")
            start = _ask_float("¿Desde qué segundo?", 0)
            length = _ask_float("¿Cuántos segundos?", 10)
            if length <= 0:
                return False
        else:
            length = duration

    with tempfile.TemporaryDirectory(prefix="cositas_") as tmp:
        info("Descargando video temporal...")
        res = subprocess.run(
            p.cmd + p.access + ["--no-playlist", "--no-warnings", "--progress", "--no-mtime",
                                "-f", "bv*[height<=480]/b[height<=480]/bv*/b",
                                "-o", _escape_template(os.path.join(tmp, "v")) + ".%(ext)s", p.url],
            env=_utf8_env(),
        )
        files = [f for f in Path(tmp).iterdir() if f.is_file() and not f.name.endswith(".part")]
        if res.returncode != 0 or not files:
            return False
        info("Creando GIF...")
        vf = ("fps=12,scale='min(480,iw)':-1:flags=lanczos,"
              "split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse")
        conv = subprocess.run(
            [p.ffmpeg, "-y", "-hide_banner", "-loglevel", "error",
             "-ss", str(start), "-t", str(length), "-i", str(files[0]),
             "-vf", vf, "-loop", "0", str(target)]
        )
        return conv.returncode == 0 and target.exists()


def _download_prepared(p: Prepared, fmt: str, hint: Hint, clip: Optional[Clip]) -> Optional[Path]:
    data = p.data
    if clip and clip[0] <= 0 and clip[1] is None:
        clip = None  # sin intervalo real = video completo
    suffix = _clip_suffix(clip) if clip else ""

    kind = KIND[fmt]
    if kind == "audio":
        title = (data.get("track") or data.get("title") or "").strip()
        artist = _clean_artist(
            data.get("artist") or data.get("creator") or data.get("uploader") or data.get("channel") or ""
        )
        if hint:  # p. ej. el título y artista reales de Spotify
            title, artist = hint
        t_slug = core.slug(f"{title}{suffix}")[:100].strip("_")
        a_slug = core.slug(artist)[:60].strip("_") if artist else ""
        base = f"{t_slug}@{a_slug}" if (t_slug and a_slug) else (t_slug or a_slug)
        base = base or core.slug(str(data.get("id") or "cancion"))
        out_dir = core.music_dir()
        shown = f"{title} - {artist}" if artist else title
    else:
        title = (hint[0] if hint else data.get("title") or "").strip()
        out_dir = core.videos_dir()
        room = max(30, min(150, 240 - len(str(out_dir)) - 8))
        base = core.windows_filename(f"{title or str(data.get('id') or 'video')}{suffix}", max_len=room)
        shown = title

    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{base}.{fmt}"
    if target.exists():
        warn(f"Ya existe: {target.name}")
        return None

    if clip:
        end_txt = fmt_time(clip[1]) if clip[1] is not None else "el final"
        info(f"Descargando ({fmt.upper()}): {shown}  [{fmt_time(clip[0])} -> {end_txt}]")
    else:
        info(f"Descargando ({fmt.upper()}): {shown}")

    def attempt(pp: Prepared) -> bool:
        global _LAST_STDERR
        _LAST_STDERR = ""
        if kind == "gif":
            return _download_gif(pp, target, clip)
        if clip:
            return _download_clip(pp, fmt, target, clip)
        res = _run_dl(
            pp.cmd + pp.access + _COMMON + _format_args(fmt)
            + ["-o", _escape_template(str(out_dir / base)) + ".%(ext)s", pp.url]
        )
        return res.returncode == 0 and target.exists()

    done = attempt(p)
    if not done and not is_youtube(p.url) and _is_block_error(_LAST_STDERR.lower()):
        retry_p = _recover_from_block(p)
        if retry_p:
            done = attempt(retry_p)
            if not done and "impersonate target" in _LAST_STDERR.lower():
                _IMP_CACHE[tuple(p.cmd)] = (False, "")  # no estaba disponible: ofrecer instalarlo
                retry_p = _recover_from_block(p)
                if retry_p:
                    done = attempt(retry_p)

    if not done:
        err("La descarga falló.")
        return None
    ok(f"Guardado: {target}")
    return target


def download_link(url: str, fmt: str, hint: Hint = None, clip: Optional[Clip] = None,
                  prepared: Optional[Prepared] = None) -> Optional[Path]:
    """Descarga ``url`` en el formato ``fmt`` (ver FORMATS). ``clip`` = (inicio, fin) para bajar solo un tramo."""
    if fmt not in KIND:
        err(f"Formato desconocido: {fmt}")
        return None
    if prepared is None:
        if is_spotify(url):
            resolved = resolve_source(url, sys.stdin.isatty())
            if not resolved:
                return None
            url, hint = resolved
        prepared = prepare(url)
        if not prepared:
            return None
    return _download_prepared(prepared, fmt, hint, clip)


# ---------------------------------------------------------------------------
# Flujos interactivos
# ---------------------------------------------------------------------------
def _choose_format() -> Optional[str]:
    print()
    print(core.bold("Formato"))
    for i, (ext, _, desc) in enumerate(FORMATS, 1):
        print(f"  {i}. {ext.upper():<5} {core.dim(desc)}")
    print("  0. Cancelar")
    while True:
        choice = ask(">")
        if choice in ("0", ""):
            return None
        if choice.isdigit() and 1 <= int(choice) <= len(FORMATS):
            return FORMATS[int(choice) - 1][0]
        warn("Opción inválida.")


def interactive() -> None:
    raw = ask("Enlace(s) o nombre de la canción:")
    if not raw:
        return
    sources = resolve_inputs(raw, interactive=True)
    if not sources:
        warn("No hay nada que descargar.")
        return
    fmt = _choose_format()
    if not fmt:
        return
    for u, hint in sources:
        try:
            download_link(u, fmt, hint)
        except KeyboardInterrupt:
            print()
            warn("Descarga cancelada.")
            break


_TIME_HELP = "Usa 3:00, 1:02:03, 90 (segundos) o 1h2m3s."


def _ask_interval(duration: float) -> Optional[Clip]:
    """Pregunta inicio y fin. Devuelve None si el usuario deja ambos vacíos (= video completo)."""
    while True:
        raw = ask("Desde (ej. 3:00; Enter = inicio):")
        if not raw:
            start = 0.0
            break
        v = parse_time(raw)
        if v is None:
            warn("Tiempo no válido. " + _TIME_HELP)
        elif duration and v >= duration:
            warn(f"El video dura {fmt_time(duration)}; elige un inicio menor.")
        else:
            start = v
            break
    while True:
        raw = ask("Hasta (ej. 5:23; Enter = hasta el final):")
        if not raw:
            end: Optional[float] = None
            break
        v = parse_time(raw)
        if v is None:
            warn("Tiempo no válido. " + _TIME_HELP)
        elif v <= start:
            warn(f"El final debe ser mayor que el inicio ({fmt_time(start)}).")
        else:
            if duration and v > duration:
                info(f"El video termina en {fmt_time(duration)}; llegaré hasta ahí.")
                v = duration
            end = v
            break
    if start <= 0 and end is None:
        info("Sin intervalo: se descargará el video completo.")
        return None
    return start, end


def interactive_clip() -> None:
    """Menú: descargar solo un intervalo de tiempo de un video o canción."""
    raw = ask("Enlace o nombre (uno solo):")
    if not raw:
        return
    sources = resolve_inputs(raw, interactive=True)
    if not sources:
        warn("No hay nada que descargar.")
        return
    if len(sources) > 1:
        warn("Un fragmento por vez: uso solo el primer enlace.")
    url, hint = sources[0]
    prepared = prepare(url)
    if not prepared:
        return
    duration = float(prepared.data.get("duration") or 0)
    name = str(prepared.data.get("title") or "")
    info(f"{name}  |  dura {fmt_time(duration)}" if duration else f"{name}  |  duración desconocida")

    fmt = _choose_format()
    if not fmt:
        return
    print()
    info("Escribe los tiempos como 3:00, 1:02:03, 90 (segundos) o 1h2m3s.")
    clip = _ask_interval(duration)
    if clip:
        end_txt = fmt_time(clip[1]) if clip[1] is not None else "el final"
        length = f" ({fmt_time(clip[1] - clip[0])})" if clip[1] is not None else ""
        info(f"Fragmento: {fmt_time(clip[0])} -> {end_txt}{length}")
    try:
        download_link(url, fmt, hint, clip, prepared)
    except KeyboardInterrupt:
        print()
        warn("Descarga cancelada.")
