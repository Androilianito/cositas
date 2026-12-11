"""Convierte una imagen PNG en un icono de Windows (.ico) con varios tamaños.

Uso (necesita Pillow:  pip install pillow):
    python crear_icono.py                      -> cositas/cositas.ico  (desde icono_blanco.png)
    python crear_icono.py otra.png             -> usa otra imagen
    python crear_icono.py --placa              -> variante con placa oscura redondeada detrás
                                                  (cositas_fondo_oscuro.ico; se ve también sobre fondos claros)

Si la imagen tiene un contorno negro, se refuerza en los tamaños chicos para que no se desvanezca.
"""
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

HERE = Path(__file__).resolve().parent
SIZES = [16, 24, 32, 48, 64, 128, 256]
CANVAS = 1024      # lienzo de trabajo (cuadrado)
MIN_LINE_PX = {16: 1.8, 24: 2.0, 32: 2.2, 48: 2.6, 64: 2.0}  # grosor mínimo del contorno negro, en píxeles finales
PLATE_COLOR = (30, 30, 34, 255)


def square_canvas(img: Image.Image, margin: float) -> Image.Image:
    """Recorta al dibujo y lo centra en un lienzo cuadrado transparente."""
    img = img.convert("RGBA")
    box = img.getchannel("A").getbbox()
    if box:
        img = img.crop(box)
    target = int(CANVAS * (1 - 2 * margin))
    scale = target / max(img.size)
    img = img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.LANCZOS)
    canvas = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    canvas.paste(img, ((CANVAS - img.width) // 2, (CANVAS - img.height) // 2), img)
    return canvas


def with_plate(canvas: Image.Image) -> Image.Image:
    """Dibuja una placa oscura redondeada detrás del dibujo."""
    plate = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    m = int(CANVAS * 0.03)
    ImageDraw.Draw(plate).rounded_rectangle([m, m, CANVAS - m, CANVAS - m], radius=int(CANVAS * 0.2), fill=PLATE_COLOR)
    plate.alpha_composite(canvas)
    return plate


def _is_dark_opaque(px) -> bool:
    r, g, b, a = px
    return a > 128 and r < 100


def has_dark_outline(canvas: Image.Image) -> bool:
    small = canvas.resize((128, 128), Image.LANCZOS)
    px = small.load()
    return any(_is_dark_opaque(px[x, y]) for y in range(128) for x in range(128))


def line_width_px(canvas: Image.Image) -> float:
    """Grosor aproximado del contorno negro (en píxeles del lienzo)."""
    px = canvas.load()
    y = int(CANVAS * 0.30)
    runs, run = [], 0
    for x in range(CANVAS):
        if _is_dark_opaque(px[x, y]):
            run += 1
        elif run:
            runs.append(run)
            run = 0
    return min(runs) if runs else 40.0


def thicken(canvas: Image.Image, extra_px: int) -> Image.Image:
    if extra_px <= 0:
        return canvas
    px = canvas.load()
    mask = Image.new("L", canvas.size, 0)
    mp = mask.load()
    for y in range(CANVAS):
        for x in range(CANVAS):
            if _is_dark_opaque(px[x, y]):
                mp[x, y] = 255
    grown = mask.filter(ImageFilter.MaxFilter(2 * extra_px + 1))
    out = canvas.copy()
    out.paste(Image.new("RGBA", canvas.size, (0, 0, 0, 255)), (0, 0), grown)
    return out


def render(canvas: Image.Image, size: int, base_line) -> Image.Image:
    work = canvas
    want = MIN_LINE_PX.get(size)
    if want and base_line:
        current = base_line * size / CANVAS
        if current < want:
            work = thicken(canvas, round(((want - current) / 2) * CANVAS / size))
    return work.resize((size, size), Image.LANCZOS)


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    plate = "--placa" in sys.argv[1:]
    src = Path(args[0]) if args else HERE / "icono_blanco.png"
    out = HERE / "cositas_fondo_oscuro.ico" if plate else HERE.parent / "cositas" / "cositas.ico"

    # con placa el dibujo se achica un poco para dejar aire dentro de la placa
    canvas = square_canvas(Image.open(src), margin=0.17 if plate else 0.05)
    outline = has_dark_outline(canvas)
    base = line_width_px(canvas) if outline else None
    if plate:
        canvas = with_plate(canvas)
    frames = {s: render(canvas, s, base) for s in SIZES}
    biggest = frames[max(SIZES)]
    biggest.save(out, format="ICO", sizes=[(s, s) for s in SIZES],
                 append_images=[frames[s] for s in SIZES if s != max(SIZES)])
    print(f"Listo: {out}  | contorno negro detectado: {'sí' if outline else 'no'}  | placa: {'sí' if plate else 'no'}")


if __name__ == "__main__":
    main()
