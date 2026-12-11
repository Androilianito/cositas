"""Música: biblioteca local, playlists .m3u, reproducción y descargas con yt-dlp.

Convención de nombres (igual que el original): ``titulo@artista.m4a``.
Las descargas viven en download.py (se llaman desde el menú de aquí).
Reproduce con mpv, VLC o ffplay (lo que haya instalado); si no hay ninguno,
abre la canción con el reproductor predeterminado de Windows.
"""
from __future__ import annotations

import os
import random
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import core, download
from .core import ask, choose, confirm, err, info, ok, warn

AUDIO_EXTS = {".mp3", ".m4a", ".flac", ".ogg", ".opus", ".wav", ".aac", ".wma"}


# ---------------------------------------------------------------------------
# Biblioteca
# ---------------------------------------------------------------------------
def list_songs() -> List[str]:
    """Rutas relativas (con '/') de todas las canciones de la carpeta de música."""
    root = core.music_dir()
    if not root.is_dir():
        return []
    found = [
        p.relative_to(root).as_posix()
        for p in root.rglob("*")
        if p.is_file() and p.suffix.lower() in AUDIO_EXTS
    ]
    return sorted(found, key=str.lower)


def labels(names: List[str]) -> Dict[str, str]:
    """Etiqueta -> nombre real. Sin extensión salvo que haya duplicados."""
    base: Dict[str, int] = {}
    for n in names:
        key = str(Path(n).with_suffix(""))
        base[key] = base.get(key, 0) + 1
    out: Dict[str, str] = {}
    for n in names:
        key = str(Path(n).with_suffix(""))
        out[key if base[key] == 1 else n] = n
    return out


def pick_songs(title: str = "Elige canciones", multi: bool = True) -> List[str]:
    mapping = labels(list_songs())
    if not mapping:
        warn(f"No hay canciones en {core.music_dir()}")
        info("Copia tus archivos de audio ahí o usa 'Descargar canción'.")
        return []
    return [mapping[l] for l in choose(mapping.keys(), title, multi=multi)]


def artist_of(name: str) -> str:
    stem = Path(name).stem
    return stem.rsplit("@", 1)[1] if "@" in stem else ""


# ---------------------------------------------------------------------------
# Reproductor
# ---------------------------------------------------------------------------
def find_player() -> Tuple[str, Optional[str]]:
    """Devuelve (tipo, ejecutable). tipo: mpv | vlc | ffplay | system."""
    custom = str(core.load_config().get("player", "auto"))
    if custom and custom != "auto":
        exe = custom if Path(custom).exists() else core.which_any(custom)
        if exe:
            low = Path(exe).stem.lower()
            kind = "mpv" if "mpv" in low else "vlc" if "vlc" in low else "ffplay" if "ffplay" in low else "system"
            return kind, exe
        core.warn(f"No encuentro el reproductor configurado: {custom}")

    exe = core.which_any("mpv", "mpv.exe")
    if exe:
        return "mpv", exe
    exe = core.which_any("vlc", "vlc.exe")
    if not exe and core.IS_WIN:
        for var in ("ProgramFiles", "ProgramFiles(x86)"):
            cand = Path(os.environ.get(var, "")) / "VideoLAN" / "VLC" / "vlc.exe"
            if cand.is_file():
                exe = str(cand)
                break
    if exe:
        return "vlc", exe
    exe = core.which_any("ffplay", "ffplay.exe")
    if exe:
        return "ffplay", exe
    return "system", None


def play(names: List[str], shuffle: bool = False) -> None:
    root = core.music_dir()
    files: List[Path] = []
    for n in names:
        p = root / n
        if p.is_file():
            files.append(p)
        else:
            warn(f"No existe: {n}")
    if not files:
        return
    if shuffle:
        random.shuffle(files)

    kind, exe = find_player()
    queue = core.home() / "queue.m3u"
    queue.write_text("#EXTM3U\n" + "\n".join(str(f) for f in files) + "\n", encoding="utf-8")

    try:
        if kind == "mpv" and exe:
            info(f"Reproduciendo {len(files)} canción(es) con mpv  (q = salir, > / < = siguiente/anterior)")
            subprocess.run([exe, "--no-video", f"--playlist={queue}"])
        elif kind == "vlc" and exe:
            info(f"Abriendo {len(files)} canción(es) en VLC")
            subprocess.Popen([exe, str(queue)])
        elif kind == "ffplay" and exe:
            info(f"Reproduciendo {len(files)} canción(es) con ffplay (Ctrl+C para detener)")
            for f in files:
                print(f"  ♪ {f.stem}")
                subprocess.run([exe, "-nodisp", "-autoexit", "-loglevel", "quiet", str(f)])
        else:
            warn("No encontré mpv, VLC ni ffplay; abro la primera canción con tu reproductor predeterminado.")
            info("Para cola/playlists instala mpv (https://mpv.io) o VLC.")
            core.open_path(files[0])
    except KeyboardInterrupt:
        print()
    except OSError as e:
        err(f"No se pudo iniciar el reproductor: {e}")


# ---------------------------------------------------------------------------
# Playlists (.m3u con rutas relativas a la carpeta de música)
# ---------------------------------------------------------------------------
def list_playlists() -> List[str]:
    d = core.playlists_dir()
    return sorted((p.stem for p in d.glob("*.m3u")), key=str.lower) if d.is_dir() else []


def read_playlist(name: str) -> List[str]:
    path = core.playlists_dir() / f"{name}.m3u"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [l.strip().replace("\\", "/") for l in lines if l.strip() and not l.startswith("#")]


def write_playlist(name: str, songs: List[str]) -> Path:
    core.playlists_dir().mkdir(parents=True, exist_ok=True)
    path = core.playlists_dir() / f"{core.safe_filename(name)}.m3u"
    tmp = path.with_suffix(".m3u.tmp")
    tmp.write_text("#EXTM3U\n" + "".join(f"{s}\n" for s in songs), encoding="utf-8")
    os.replace(tmp, path)
    return path


def generate_artist_playlists() -> int:
    """Crea una playlist por artista (parte tras '@' del nombre) y una con todo."""
    songs = list_songs()
    by_artist: Dict[str, List[str]] = {}
    for s in songs:
        a = artist_of(s)
        if a:
            by_artist.setdefault(a, []).append(s)
    for a, items in by_artist.items():
        write_playlist(a, items)
    if songs:
        write_playlist("todas", songs)
    return len(by_artist)


# ---------------------------------------------------------------------------
# Menús
# ---------------------------------------------------------------------------
def _listen() -> None:
    names = pick_songs("Escuchar canciones")
    if names:
        play(names)


def _shuffle_all() -> None:
    names = list_songs()
    if not names:
        warn(f"No hay canciones en {core.music_dir()}")
        return
    play(names, shuffle=True)


def _play_playlist() -> None:
    chosen = choose(list_playlists(), "Playlists a reproducir", multi=True)
    if not chosen:
        return
    names: List[str] = []
    for pl in chosen:
        names += read_playlist(pl)
    play(list(dict.fromkeys(names)), shuffle=confirm("¿Aleatorio?"))


def _view_playlist() -> None:
    chosen = choose(list_playlists(), "Ver playlist")
    if chosen:
        print()
        for i, s in enumerate(read_playlist(chosen[0]), 1):
            print(f"  {i:>3}. {Path(s).with_suffix('')}")


def _create_playlist() -> None:
    names = pick_songs("Canciones para la nueva playlist")
    if not names:
        return
    title = ask("Nombre de la playlist:")
    if title:
        ok(f"Creada: {write_playlist(title, names)}")


def _delete_playlist() -> None:
    chosen = choose(list_playlists(), "Playlists a borrar", multi=True)
    if chosen and confirm(f"¿Borrar {len(chosen)} playlist(s)?"):
        for pl in chosen:
            (core.playlists_dir() / f"{pl}.m3u").unlink(missing_ok=True)
        ok("Listo.")


def _generate() -> None:
    if not list_songs():
        warn(f"No hay canciones en {core.music_dir()}")
        return
    n = generate_artist_playlists()
    ok(f"Playlists generadas: {n} por artista + 'todas'.")


def _set_folders() -> None:
    idx = core.menu("¿Qué carpeta quieres cambiar?", ["Música", "Videos"])
    if idx is None:
        return
    key, label, current = (
        ("music_dir", "música", core.music_dir()) if idx == 0 else ("videos_dir", "videos", core.videos_dir())
    )
    info(f"Carpeta de {label} actual: {current}")
    raw = ask(f"Nueva carpeta de {label} (Enter = no cambiar):")
    if not raw:
        return
    path = Path(raw.strip('"')).expanduser()
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        err(f"No pude usar esa carpeta: {e}")
        return
    cfg = core.load_config()
    cfg[key] = str(path)
    core.save_config(cfg)
    ok(f"Carpeta de {label}: {path}")


def _info() -> None:
    kind, exe = find_player()
    print()
    info(f"Carpeta de música : {core.music_dir()}  ({len(list_songs())} canciones)")
    info(f"Carpeta de videos : {core.videos_dir()}")
    info(f"Playlists         : {len(list_playlists())}")
    info(f"Reproductor       : {kind}{' (' + exe + ')' if exe else ''}")
    info(f"yt-dlp            : {'sí' if download.ytdlp_cmd() else 'NO'}   ffmpeg: {'sí' if download.ffmpeg_exe() else 'NO'}")
    _cmd = download.ytdlp_cmd()
    _imp = download.impersonation_status(_cmd)[0] if _cmd else False
    info(f"TikTok y similares: {'sí' if _imp else 'NO  <- instálalo: Herramientas > Instalar soporte para TikTok'}")
    info(f"Deno (YouTube)    : {'sí' if download.deno_exe() else 'NO  <- instálalo: Herramientas > Actualizar yt-dlp'}")


def _folders_menu() -> None:
    core.screen(
        "CARPETAS",
        [
            ("Abrir carpeta de música", lambda: core.open_path(core.music_dir())),
            ("Abrir carpeta de videos", lambda: core.open_path(core.videos_dir())),
            ("Cambiar carpetas (música / videos)", _set_folders),
        ],
    )


def _tools_menu() -> None:
    core.screen(
        "HERRAMIENTAS DE DESCARGA",
        [
            ("Actualizar yt-dlp (y revisar Deno)", download.update_ytdlp),
            ("Configurar cookies (si YouTube pide verificación)", download.configure_cookies),
            ("Instalar soporte para TikTok y similares (curl_cffi)", download.impersonation_menu),
            ("Diagnóstico: ¿por qué no descarga este enlace?", download.diagnose),
            ("Estado / información", _info),
        ],
    )


def menu(back: str = "Volver") -> None:
    core.screen(
        "MÚSICA",
        [
            ("Descargar (música, video, GIF...)", download.interactive),
            ("Descargar un fragmento (por ejemplo de 3:00 a 5:23)", download.interactive_clip),
            ("Carpetas (abrir / cambiar)", _folders_menu),
            ("Escuchar canciones (buscar y elegir)", _listen),
            ("Aleatorio (toda la biblioteca)", _shuffle_all),
            ("Reproducir playlist(s)", _play_playlist),
            ("Ver playlist", _view_playlist),
            ("Crear playlist", _create_playlist),
            ("Borrar playlist(s)", _delete_playlist),
            ("Generar playlists por artista", _generate),
            ("Herramientas de descarga (actualizar, cookies, diagnóstico)", _tools_menu),
        ],
        back=back,
    )
