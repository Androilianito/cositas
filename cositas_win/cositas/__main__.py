"""Punto de entrada:  python -m cositas   (o `cositas.exe`)."""
from __future__ import annotations

import argparse
import sys
from typing import List, Optional

from . import __version__, core, download, music


def show_where() -> None:
    print()
    core.info(f"Datos          : {core.home()}")
    core.info(f"Configuración  : {core.config_path()}")
    core.info(f"Música         : {core.music_dir()}")
    core.info(f"Videos         : {core.videos_dir()}")
    core.info(f"Playlists      : {core.playlists_dir()}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="cositas", description="Descarga y reproduce tu música.")
    p.add_argument("--version", action="version", version=f"cositas {__version__}")
    sub = p.add_subparsers(dest="cmd")

    dl = sub.add_parser("dl", help="descarga por enlace o por nombre (YouTube, Spotify->YouTube y muchos sitios más)")
    dl.add_argument("-f", "--formato", default="m4a", choices=[e for e, _, _ in download.FORMATS],
                    help="formato de salida (por defecto m4a)")
    dl.add_argument("enlaces", nargs="+")

    cp = sub.add_parser("clip", help="descarga solo un intervalo de tiempo (ej.: clip -f mp3 ENLACE 3:00 5:23)")
    cp.add_argument("-f", "--formato", default="m4a", choices=[e for e, _, _ in download.FORMATS],
                    help="formato de salida (por defecto m4a)")
    cp.add_argument("enlace", help="enlace (o nombre entre comillas)")
    cp.add_argument("desde", help="inicio: 3:00, 1:02:03, 90 (segundos), 1h2m3s; usa - para el inicio del video")
    cp.add_argument("hasta", nargs="?", help="final (opcional; sin él, hasta el final del video)")

    pl = sub.add_parser("play", help="reproduce canciones que coincidan con el texto")
    pl.add_argument("texto", nargs="+")
    pl.add_argument("-r", "--aleatorio", action="store_true", help="orden aleatorio")

    sub.add_parser("where", help="muestra dónde se guardan tus datos")
    return p


def run(args: argparse.Namespace) -> int:
    if args.cmd is None:
        music.menu(back="Salir")
    elif args.cmd == "dl":
        sources = download.resolve_inputs(" ".join(args.enlaces), sys.stdin.isatty())
        if not sources:
            core.err("No hay nada que descargar.")
            return 1
        failed = sum(1 for u, hint in sources if download.download_link(u, args.formato, hint) is None)
        return 1 if failed else 0
    elif args.cmd == "clip":
        sources = download.resolve_inputs(args.enlace, sys.stdin.isatty())
        if not sources:
            core.err("No hay nada que descargar.")
            return 1
        url, hint = sources[0]
        prepared = download.prepare(url)
        if not prepared:
            return 1
        clip = download.parse_interval(args.desde, args.hasta, float(prepared.data.get("duration") or 0))
        if not clip:
            return 1
        return 0 if download.download_link(url, args.formato, hint, clip, prepared) else 1
    elif args.cmd == "play":
        words = [w.lower() for w in args.texto]
        hits = [s for s in music.list_songs() if all(w in s.lower() for w in words)]
        if not hits:
            core.err("Sin coincidencias.")
            return 1
        music.play(hits, shuffle=args.aleatorio)
    elif args.cmd == "where":
        show_where()
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    core.init_console()
    args = build_parser().parse_args(argv)
    try:
        core.setup()
        return run(args)
    except (core.Cancel, KeyboardInterrupt):
        print()
        return 130
    except OSError as e:
        core.err(f"Error de sistema: {e}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
