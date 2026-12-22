from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ASSETS = ROOT / "assets"
S = 4
SIZE = 256
OUT = SIZE * S


def font(size: int) -> ImageFont.FreeTypeFont:
    for name in ("simhei.ttf", "msyhbd.ttc", "msyh.ttc"):
        path = Path("C:/Windows/Fonts") / name
        if path.exists():
            return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def main() -> None:
    image = Image.new("RGBA", (OUT, OUT), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (10 * S, 10 * S, (SIZE - 10) * S, (SIZE - 10) * S),
        radius=34 * S,
        fill="#FFFDF8",
        outline="#B59A63",
        width=6 * S,
    )
    draw.rounded_rectangle(
        (19 * S, 19 * S, (SIZE - 19) * S, (SIZE - 19) * S),
        radius=27 * S,
        outline="#E8DCC6",
        width=2 * S,
    )
    draw.text(
        (SIZE * S / 2, SIZE * S / 2 - 4 * S),
        "金",
        font=font(132 * S),
        fill="#8D7045",
        anchor="mm",
    )
    # 手绘小星点
    cx, cy = 202 * S, 54 * S
    draw.line(
        [(cx, cy - 13 * S), (cx + 4 * S, cy - 4 * S), (cx + 13 * S, cy), (cx + 4 * S, cy + 4 * S),
         (cx, cy + 13 * S), (cx - 4 * S, cy + 4 * S), (cx - 13 * S, cy), (cx - 4 * S, cy - 4 * S),
         (cx, cy - 13 * S)],
        fill="#C7AD7A",
        width=2 * S,
    )
    icon = image.resize((SIZE, SIZE), Image.Resampling.LANCZOS)
    ASSETS.mkdir(exist_ok=True)
    icon.save(ASSETS / "icon.png")
    icon.save(
        ASSETS / "icon.ico",
        format="ICO",
        sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
    )
    print("saved", ASSETS / "icon.ico")


if __name__ == "__main__":
    main()
