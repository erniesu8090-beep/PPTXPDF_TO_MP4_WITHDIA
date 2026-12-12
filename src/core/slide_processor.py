"""PDF 拆頁渲染、dHash 重複頁偵測、Canvas 補丁壓圖合成與最終 PDF/PPTX 匯出。"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pymupdf as fitz  # PyMuPDF
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

WIN_FONTS_DIR = Path("C:/Windows/Fonts")
FONT_REGISTRY: dict[str, tuple[str, str]] = {
    "Microsoft JhengHei": ("msjh.ttc", "msjhbd.ttc"),
    "Noto Sans TC": ("NotoSansTC-VF.ttf", "NotoSansTC-VF.ttf"),
    "Noto Serif TC": ("NotoSerifTC-VF.ttf", "NotoSerifTC-VF.ttf"),
    "DFKai-SB": ("kaiu.ttf", "kaiu.ttf"),
    "MingLiU": ("mingliu.ttc", "mingliu.ttc"),
    "Microsoft YaHei": ("msyh.ttc", "msyhbd.ttc"),
}
DHASH_THRESHOLD = 16


def compute_dhash(img: Image.Image, hash_size: int = 8) -> int:
    """計算 64-bit 差異感知雜湊（dHash），用於偵測高度相似的重複頁。"""
    gray = img.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    pixels = list(gray.getdata())
    bits = 0
    for row in range(hash_size):
        row_start = row * (hash_size + 1)
        for col in range(hash_size):
            bits = (bits << 1) | (1 if pixels[row_start + col] > pixels[row_start + col + 1] else 0)
    return bits


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def _parse_hex_rgb(hex_color: str, default: tuple[int, int, int] = (255, 255, 255)) -> tuple[int, int, int]:
    cleaned = (hex_color or "").strip().lstrip("#")
    if len(cleaned) == 6:
        try:
            return (int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16))
        except ValueError:
            pass
    return default


def _load_cjk_font(
    size_px: int, font_family: str = "Microsoft JhengHei", bold: bool = False
) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    normal_name, bold_name = FONT_REGISTRY.get(font_family, ("msjh.ttc", "msjhbd.ttc"))
    candidates = [
        WIN_FONTS_DIR / (bold_name if bold else normal_name),
        WIN_FONTS_DIR / normal_name,
        WIN_FONTS_DIR / "msjh.ttc",
    ]
    for path in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size=max(12, size_px))
            except OSError:
                continue
    return ImageFont.load_default()


def extract_slides_from_batches(
    project_dir: Path,
    batches: list[dict[str, Any]],
    dhash_threshold: int = DHASH_THRESHOLD,
) -> list[dict[str, Any]]:
    """將各批次已下載或匯入的 PDF 拆成高解析原圖與縮圖，並自動標記重複錨點頁。"""
    raw_dir = project_dir / "slides" / "raw"
    thumb_dir = project_dir / "slides" / "thumbs"
    raw_dir.mkdir(parents=True, exist_ok=True)
    thumb_dir.mkdir(parents=True, exist_ok=True)

    slides: list[dict[str, Any]] = []
    # 只在不同批次（不同 PDF）之間比較，絕不與同一份 PDF 內的頁面互比
    prev_batches_hashes: list[tuple[str, int]] = []

    for batch in batches:
        if batch.get("status") != "done" or not batch.get("pdf_file"):
            continue
        pdf_path = project_dir / batch["pdf_file"]
        if not pdf_path.exists():
            continue

        part_num = int(batch.get("part_num", 1))
        dup_indices = set(batch.get("duplicate_indices") or [])
        current_batch_hashes: list[tuple[str, int]] = []

        with fitz.open(str(pdf_path)) as doc:
            for idx, page in enumerate(doc):
                orig_page = idx + 1
                slide_id = f"b{part_num:02d}_p{orig_page:02d}"
                zoom = max(1920.0 / max(page.rect.width, 1.0), 1.5)
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)

                raw_rel = f"slides/raw/{slide_id}.png"
                thumb_rel = f"slides/thumbs/{slide_id}.jpg"
                raw_abs = project_dir / raw_rel
                thumb_abs = project_dir / thumb_rel
                pix.save(str(raw_abs))

                with Image.open(raw_abs) as img:
                    rgb = img.convert("RGB")
                    width, height = rgb.size
                    thumb_h = max(1, int(round(height * (480.0 / max(width, 1)))))
                    rgb.resize((480, thumb_h), Image.Resampling.LANCZOS).save(
                        thumb_abs, format="JPEG", quality=82
                    )
                    dhash = compute_dhash(rgb)

                closest_slide_id: str | None = None
                closest_distance: int | None = None
                if prev_batches_hashes:
                    best_sid, best_h = min(
                        prev_batches_hashes, key=lambda item: hamming_distance(dhash, item[1])
                    )
                    closest_slide_id = best_sid
                    closest_distance = hamming_distance(dhash, best_h)

                is_anchor_dup = idx in dup_indices
                is_duplicate = False
                duplicate_reason = ""
                if is_anchor_dup:
                    is_duplicate = True
                    duplicate_reason = "組別風格錨點／銜接參考頁"
                elif closest_distance is not None and closest_distance <= dhash_threshold:
                    is_duplicate = True
                    duplicate_reason = f"疑似與 {closest_slide_id} 重複（差異 {closest_distance}）"

                if not is_duplicate:
                    current_batch_hashes.append((slide_id, dhash))

                slides.append(
                    {
                        "slide_id": slide_id,
                        "batch_num": part_num,
                        "orig_page": orig_page,
                        "raw_image": raw_rel,
                        "thumb_image": thumb_rel,
                        "width": width,
                        "height": height,
                        "is_anchor_dup": is_anchor_dup,
                        "closest_slide_id": closest_slide_id,
                        "closest_distance": closest_distance,
                        "is_duplicate": is_duplicate,
                        "duplicate_reason": duplicate_reason,
                        "excluded": is_duplicate,
                    }
                )

        prev_batches_hashes.extend(current_batch_hashes)

    return slides


def render_patched_image(raw_path: Path, patches: list[dict[str, Any]]) -> Image.Image:
    """依正規化相對座標 [0.0, 1.0] 將遮罩色塊與疊字補丁壓繪至投影片原圖。"""
    with Image.open(raw_path) as src:
        img = src.convert("RGB")

    if not patches:
        return img

    draw = ImageDraw.Draw(img)
    w_img, h_img = img.size

    for patch in patches:
        x = max(0.0, min(1.0, float(patch.get("x", 0.0))))
        y = max(0.0, min(1.0, float(patch.get("y", 0.0))))
        w = max(0.005, min(1.0 - x, float(patch.get("w", 0.1))))
        h = max(0.005, min(1.0 - y, float(patch.get("h", 0.05))))

        x0 = int(round(x * w_img))
        y0 = int(round(y * h_img))
        x1 = int(round((x + w) * w_img))
        y1 = int(round((y + h) * h_img))

        bg_rgb = _parse_hex_rgb(patch.get("bg_color", "#FFFFFF"), (255, 255, 255))
        draw.rectangle([x0, y0, x1, y1], fill=bg_rgb)

        text = str(patch.get("text") or "")
        if not text:
            continue

        font_ratio = float(patch.get("font_size_ratio", 0.032))
        font_px = max(12, int(round(font_ratio * h_img)))
        font_family = str(patch.get("font_family") or "Microsoft JhengHei")
        bold = str(patch.get("font_weight", "normal")).lower() == "bold"
        font = _load_cjk_font(font_px, font_family=font_family, bold=bold)
        text_rgb = _parse_hex_rgb(patch.get("text_color", "#1E2022"), (30, 32, 34))
        align = str(patch.get("align", "left")).lower()

        lines = text.splitlines() or [text]
        line_step = int(round(font_px * 1.25))
        total_h = line_step * len(lines)
        cur_y = y0 + max(2, (y1 - y0 - total_h) // 2)

        for line in lines:
            bbox = draw.textbbox((0, 0), line, font=font)
            line_w = bbox[2] - bbox[0]
            if align == "center":
                cur_x = x0 + max(0, (x1 - x0 - line_w) // 2)
            elif align == "right":
                cur_x = max(x0, x1 - line_w - 4)
            else:
                cur_x = x0 + 4
            draw.text((cur_x, cur_y), line, fill=text_rgb, font=font)
            cur_y += line_step

    return img


def export_final_pdf_and_pptx(
    project_dir: Path,
    slides: list[dict[str, Any]],
    patches_map: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    """依最終排序與非破壞性補丁，匯出高解析 PDF 與含可編輯文字方塊的 PPTX 備份。"""
    kept = [s for s in slides if not s.get("excluded")]
    if not kept:
        raise ValueError("沒有任何保留的投影片頁面，無法匯出。")

    out_dir = project_dir / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_rel = "outputs/final_slides.pdf"
    pptx_rel = "outputs/final_slides.pptx"
    pdf_abs = project_dir / pdf_rel
    pptx_abs = project_dir / pptx_rel

    # 1. 合成最終 PDF（壓圖確保像素級對齊）
    pdf_doc = fitz.open()
    try:
        for s in kept:
            raw_abs = project_dir / s["raw_image"]
            patches = patches_map.get(s["slide_id"], [])
            patched = render_patched_image(raw_abs, patches)
            buf = io.BytesIO()
            patched.save(buf, format="JPEG", quality=90)
            img_bytes = buf.getvalue()
            w_pt = patched.width * 72.0 / 150.0
            h_pt = patched.height * 72.0 / 150.0
            page = pdf_doc.new_page(width=w_pt, height=h_pt)
            page.insert_image(fitz.Rect(0, 0, w_pt, h_pt), stream=img_bytes)
        pdf_doc.save(str(pdf_abs))
    finally:
        pdf_doc.close()

    # 2. 合成 PPTX 備份（底圖 + 原生可編輯遮罩文字方塊）
    first_w = float(kept[0].get("width") or 1920)
    first_h = float(kept[0].get("height") or 1080)
    slide_w_in = 13.333
    slide_h_in = slide_w_in * (first_h / max(first_w, 1.0))

    prs = Presentation()
    prs.slide_width = Inches(slide_w_in)
    prs.slide_height = Inches(slide_h_in)
    blank_layout = prs.slide_layouts[6]

    align_map = {
        "left": PP_ALIGN.LEFT,
        "center": PP_ALIGN.CENTER,
        "right": PP_ALIGN.RIGHT,
    }

    for s in kept:
        raw_abs = project_dir / s["raw_image"]
        slide = prs.slides.add_slide(blank_layout)
        slide.shapes.add_picture(str(raw_abs), Inches(0), Inches(0), width=prs.slide_width, height=prs.slide_height)

        for patch in patches_map.get(s["slide_id"], []):
            x = float(patch.get("x", 0.0))
            y = float(patch.get("y", 0.0))
            w = max(0.005, float(patch.get("w", 0.1)))
            h = max(0.005, float(patch.get("h", 0.05)))

            shape = slide.shapes.add_shape(
                MSO_SHAPE.RECTANGLE,
                Inches(x * slide_w_in),
                Inches(y * slide_h_in),
                Inches(w * slide_w_in),
                Inches(h * slide_h_in),
            )
            bg_rgb = _parse_hex_rgb(patch.get("bg_color", "#FFFFFF"), (255, 255, 255))
            shape.fill.solid()
            shape.fill.fore_color.rgb = RGBColor(*bg_rgb)
            shape.line.fill.background()

            text = str(patch.get("text") or "")
            if text:
                tf = shape.text_frame
                tf.word_wrap = True
                p = tf.paragraphs[0]
                p.text = text
                p.alignment = align_map.get(str(patch.get("align", "left")).lower(), PP_ALIGN.LEFT)
                p.font.name = str(patch.get("font_family") or "Microsoft JhengHei")
                p.font.bold = str(patch.get("font_weight", "normal")).lower() == "bold"
                font_ratio = float(patch.get("font_size_ratio", 0.032))
                p.font.size = Pt(max(8.0, font_ratio * slide_h_in * 72.0))
                t_rgb = _parse_hex_rgb(patch.get("text_color", "#1E2022"), (30, 32, 34))
                p.font.color.rgb = RGBColor(*t_rgb)

    prs.save(str(pptx_abs))

    return {
        "pdf_path": pdf_rel,
        "pptx_path": pptx_rel,
        "page_count": len(kept),
    }
