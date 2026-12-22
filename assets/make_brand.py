# -*- coding: utf-8 -*-
"""生成品牌物料：封面多比例套图与图标。

输入为 assets/raw/ 下由图像模型生成的原图；本脚本只做背景重建、裁切、
去角标、叠加文字与导出，不重新生成画面。可重复运行。

产出：
  assets/cover.png               1200x630  （主封面）
  assets/covers/cover-16x9.png   1280x720
  assets/covers/cover-4x3.png    1200x900
  assets/covers/cover-1x1.png    1024x1024
  assets/covers/cover-3x4.png    1080x1440
  assets/icon.png / icon-512.png
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
RAW = ROOT / "raw"
COVERS = ROOT / "covers"

TEAL_DARK = (14, 63, 58)
TEAL = (15, 92, 85)
TEAL_SOFT = (47, 90, 85)
TEAL_MUTED = (91, 122, 118)
RED = (217, 83, 79)
WHITE = (255, 255, 255)

FONT_BOLD = r"C:\Windows\Fonts\msyhbd.ttc"
FONT_REG = r"C:\Windows\Fonts\msyh.ttc"
FONT_LATIN = r"C:\Windows\Fonts\segoeuib.ttf"

TAG = "PAPER-AUDIT  ·  SELF-CHECK SKILL"
TITLE = "论文体检"
EN = "Paper Audit"
SUB_FULL = "查重 · 引用剥离 · AI 痕迹 · 约束改写 · 自查报告"
SUB_A = "查重 · 引用剥离 · AI 痕迹"
SUB_B = "约束改写 · 自查报告"
NOTE_FULL = "投稿 / 提交前自查，不替代知网、维普、万方与 Turnitin"
NOTE_A = "投稿 / 提交前自查"
NOTE_B = "不替代知网、维普、万方与 Turnitin"


def font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size)


def raw_image() -> Image.Image:
    """原始插画，裁掉底部 134px 的生成水印带（1536x890）。"""
    src = next(RAW.glob("Flat_editorial*.png"))
    return Image.open(src).convert("RGB").crop((0, 0, 1536, 890))


def clean_plate(raw: Image.Image) -> Image.Image:
    """背景净板：把插画区域按左右背景色水平插值抹掉，得到无主体的渐变底。"""
    a = np.asarray(raw).astype(np.float32)
    h, w, _ = a.shape
    x0, x1, y0 = 700, 1500, 50
    left = a[:, 650:700].mean(axis=1)
    right = a[:, 1500:1530].mean(axis=1)
    for x in range(x0, x1):
        t = (x - x0) / (x1 - x0)
        a[y0:h, x] = left[y0:h] * (1 - t) + right[y0:h] * t
    return Image.fromarray(a.clip(0, 255).astype(np.uint8))


def bg_from_plate(plate: Image.Image, W: int, H: int, x_center: float = 0.5, grain: float = 1.5) -> Image.Image:
    """从净板裁出目标比例并缩放，补回轻微颗粒。"""
    pw, ph = plate.size
    target_ar = W / H
    if pw / ph > target_ar:
        cw = int(round(ph * target_ar))
        x0 = int(round((pw - cw) * x_center))
        box = (x0, 0, x0 + cw, ph)
    else:
        ch = int(round(pw / target_ar))
        y0 = (ph - ch) // 2
        box = (0, y0, pw, y0 + ch)
    bg = plate.crop(box).resize((W, H), Image.LANCZOS)
    if grain > 0:
        rng = np.random.default_rng(7)
        arr = np.asarray(bg).astype(np.float32)
        arr += rng.normal(0, grain, (H, W, 1)).astype(np.float32)
        bg = Image.fromarray(arr.clip(0, 255).astype(np.uint8))
    return bg


def art_cutout(raw: Image.Image, scale: float) -> tuple[Image.Image, Image.Image]:
    """裁出带羽化边缘的插画层（原图坐标 x700..1500, y40..890）。"""
    crop = raw.crop((700, 40, 1500, 890))
    if scale != 1.0:
        crop = crop.resize((int(round(crop.width * scale)), int(round(crop.height * scale))), Image.LANCZOS)
    w, h = crop.size
    xs = np.arange(w, dtype=np.float32)[None, :]
    ys = np.arange(h, dtype=np.float32)[:, None]
    fl, ft, fr, fb = 70 * scale, 58 * scale, 56 * scale, 38 * scale
    alpha = np.minimum.reduce([
        np.broadcast_to(xs / fl, (h, w)),
        np.broadcast_to((w - 1 - xs) / fr, (h, w)),
        np.broadcast_to(ys / ft, (h, w)),
        np.broadcast_to((h - 1 - ys) / fb, (h, w)),
    ]).clip(0, 1)
    alpha = alpha * alpha * (3 - 2 * alpha)
    mask = Image.fromarray((alpha * 255).astype(np.uint8))
    return crop, mask


def draw_pill(d: ImageDraw.ImageDraw, x: int, y: int, text: str, size: int, pad_x: int = 22, h: int | None = None) -> int:
    f = font(FONT_LATIN, size)
    bb = d.textbbox((0, 0), text, font=f)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    h = h or int(th + size * 0.95)
    w = int(tw + pad_x * 2)
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=TEAL + (255,))
    d.text((x + pad_x - bb[0], y + (h - th) // 2 - bb[1]), text, font=f, fill=WHITE + (255,))
    return w


def compose(
    W: int,
    H: int,
    plate: Image.Image,
    raw: Image.Image,
    art_scale: float,
    art_pos: tuple[int, int],
    text: dict,
    x_center: float = 0.5,
) -> Image.Image:
    """按给定画布、插画位置和文字版式合成一张封面。"""
    canvas = bg_from_plate(plate, W, H, x_center=x_center)
    art, mask = art_cutout(raw, art_scale)
    canvas.paste(art, art_pos, mask)

    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    x0 = text["x0"]

    draw_pill(d, x0, text["tag_y"], TAG, text["tag_size"], pad_x=text.get("pad_x", 22))

    ft = font(FONT_BOLD, text["title_size"])
    d.text((x0 - 4, text["title_y"]), TITLE, font=ft, fill=TEAL_DARK + (255,))

    fe = font(FONT_LATIN, text["en_size"])
    d.text((x0 + 2, text["en_y"]), EN, font=fe, fill=TEAL + (255,))

    bar_y = text["bar_y"]
    d.rounded_rectangle((x0 + 2, bar_y, x0 + text.get("bar_w", 72), bar_y + 6), radius=3, fill=RED + (255,))

    fs = font(FONT_REG, text["sub_size"])
    for i, line in enumerate(text["sub"]):
        d.text((x0 + 2, text["sub_y"] + i * int(text["sub_size"] * 1.5)), line, font=fs, fill=TEAL_SOFT + (255,))

    fn = font(FONT_REG, text["note_size"])
    for i, line in enumerate(text["note"]):
        d.text((x0 + 2, text["note_y"] + i * int(text["note_size"] * 1.5)), line, font=fn, fill=TEAL_MUTED + (255,))

    return Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")


def build_main_cover(raw: Image.Image) -> Path:
    """1200x630 主封面：整幅插画等比缩放，左侧叠加文字（保持原有效果）。"""
    im = raw.resize((1200, 630), Image.LANCZOS)  # 1536x890 -> 1200x630（纵向压缩 9%，肉眼不可见）
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    x0 = 78
    draw_pill(d, x0, 96, TAG, 21)
    d.text((x0 - 4, 168), TITLE, font=font(FONT_BOLD, 104), fill=TEAL_DARK + (255,))
    d.text((x0 + 2, 318), EN, font=font(FONT_LATIN, 44), fill=TEAL + (255,))
    d.rounded_rectangle((x0 + 2, 396, x0 + 74, 402), radius=3, fill=RED + (255,))
    d.text((x0 + 2, 424), SUB_FULL, font=font(FONT_REG, 27), fill=TEAL_SOFT + (255,))
    d.text((x0 + 2, 548), NOTE_FULL, font=font(FONT_REG, 20), fill=TEAL_MUTED + (255,))
    out = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
    dst = ROOT / "cover.png"
    out.save(dst, "PNG", optimize=True)
    return dst


def build_covers(raw: Image.Image, plate: Image.Image) -> list[Path]:
    COVERS.mkdir(exist_ok=True)
    outs: list[Path] = []

    # 16:9 1280x720 —— 与主封面同构图，整幅等比放大后微裁上下
    scaled = raw.resize((1280, round(890 * 1280 / 1536)), Image.LANCZOS)  # 1280x742
    top = (scaled.height - 720) // 2
    im = scaled.crop((0, top, 1280, top + 720))
    overlay = Image.new("RGBA", im.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    s = 1280 / 1200
    x0 = round(78 * s)
    draw_pill(d, x0, round(96 * s), TAG, round(21 * s))
    d.text((x0 - 4, round(168 * s)), TITLE, font=font(FONT_BOLD, round(104 * s)), fill=TEAL_DARK + (255,))
    d.text((x0 + 2, round(318 * s)), EN, font=font(FONT_LATIN, round(44 * s)), fill=TEAL + (255,))
    d.rounded_rectangle((x0 + 2, round(396 * s), x0 + round(74 * s), round(402 * s)), radius=3, fill=RED + (255,))
    d.text((x0 + 2, round(424 * s)), SUB_FULL, font=font(FONT_REG, round(27 * s)), fill=TEAL_SOFT + (255,))
    d.text((x0 + 2, round(548 * s)), NOTE_FULL, font=font(FONT_REG, round(20 * s)), fill=TEAL_MUTED + (255,))
    out = Image.alpha_composite(im.convert("RGBA"), overlay).convert("RGB")
    p = COVERS / "cover-16x9.png"
    out.save(p, "PNG", optimize=True)
    outs.append(p)

    # 4:3 1200x900 —— 插画原尺寸贴右，左侧文字区收窄，副标题与声明分两行
    out = compose(
        1200, 900, plate, raw,
        art_scale=1.0, art_pos=(420, 5),
        text=dict(
            x0=64, tag_y=146, tag_size=20, pad_x=20,
            title_size=92, title_y=210,
            en_size=42, en_y=342,
            bar_y=416, bar_w=68,
            sub_size=26, sub_y=442, sub=[SUB_A, SUB_B],
            note_size=19, note_y=668, note=[NOTE_A, NOTE_B],
        ),
    )
    p = COVERS / "cover-4x3.png"
    out.save(p, "PNG", optimize=True)
    outs.append(p)

    # 1:1 1024x1024 —— 插画缩到 0.8 贴右，左侧文字，底部留白放声明
    out = compose(
        1024, 1024, plate, raw,
        art_scale=0.80, art_pos=(392, 134), x_center=1.0,
        text=dict(
            x0=60, tag_y=118, tag_size=19, pad_x=20,
            title_size=86, title_y=186,
            en_size=40, en_y=308,
            bar_y=380, bar_w=64,
            sub_size=25, sub_y=404, sub=[SUB_A, SUB_B],
            note_size=19, note_y=924, note=[NOTE_FULL],
        ),
    )
    p = COVERS / "cover-1x1.png"
    out.save(p, "PNG", optimize=True)
    outs.append(p)

    # 3:4 1080x1440 —— 竖版：插画在上，文字块在下
    out = compose(
        1080, 1440, plate, raw,
        art_scale=1.0, art_pos=(280, 65), x_center=1.0,
        text=dict(
            x0=72, tag_y=972, tag_size=21, pad_x=22,
            title_size=100, title_y=1036,
            en_size=46, en_y=1182,
            bar_y=1260, bar_w=72,
            sub_size=28, sub_y=1288, sub=[SUB_FULL],
            note_size=21, note_y=1372, note=[NOTE_FULL],
        ),
    )
    p = COVERS / "cover-3x4.png"
    out.save(p, "PNG", optimize=True)
    outs.append(p)

    return outs


def build_icon() -> Path:
    src = next(RAW.glob("Modern_flat_app_icon*.png"))
    im = Image.open(src).convert("RGB")
    w, h = im.size
    px = im.load()
    bg = (20, 96, 91)

    # 1) 用右下角纯色背景覆盖生成水印区域（原图该处为均匀底色）
    for y in range(896, h):
        for x in range(776, w):
            px[x, y] = bg

    # 2) 以 4x 超采样重绘圆角矩形蒙版，保证边缘平滑
    ss = 4
    mask_big = Image.new("L", (w * ss, h * ss), 0)
    md = ImageDraw.Draw(mask_big)
    md.rounded_rectangle((0, 0, w * ss - 1, h * ss - 1), radius=191 * ss, fill=255)
    mask = mask_big.resize((w, h), Image.LANCZOS)

    icon = im.convert("RGBA")
    icon.putalpha(mask)
    dst = ROOT / "icon.png"
    icon.save(dst, "PNG", optimize=True)
    icon.resize((512, 512), Image.LANCZOS).save(ROOT / "icon-512.png", "PNG", optimize=True)
    return dst


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    raw = raw_image()
    plate = clean_plate(raw)
    print(build_main_cover(raw))
    for p in build_covers(raw, plate):
        print(p)
    print(build_icon())
