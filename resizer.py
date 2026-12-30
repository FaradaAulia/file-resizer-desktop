"""Core file resizing and compression logic for images and PDFs."""

from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Callable

import fitz  # PyMuPDF
from PIL import Image, ImageOps

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".tif"}
PDF_EXTENSIONS = {".pdf"}
SUPPORTED_EXTENSIONS = IMAGE_EXTENSIONS | PDF_EXTENSIONS


def format_size(num_bytes: int) -> str:
    """Format byte count into a human-readable string."""
    if num_bytes < 1024:
        return f"{num_bytes} B"
    if num_bytes < 1024 * 1024:
        return f"{num_bytes / 1024:.1f} KB"
    return f"{num_bytes / (1024 * 1024):.2f} MB"


def _save_image_to_bytes(
    img: Image.Image,
    ext: str,
    quality: int,
) -> tuple[bytes, str]:
    """Encode a PIL Image into bytes for the given extension."""
    buf = io.BytesIO()
    ext_lower = ext.lower()

    if ext_lower in {".jpg", ".jpeg"}:
        if img.mode in ("RGBA", "LA", "P"):
            img = img.convert("RGB")
        img.save(buf, format="JPEG", quality=quality, optimize=True)
        return buf.getvalue(), ".jpg"

    if ext_lower == ".webp":
        img.save(buf, format="WEBP", quality=quality, method=6)
        return buf.getvalue(), ".webp"

    if ext_lower == ".png":
        if quality < 90:
            # Quantize to reduce PNG size when compression is requested
            colors = max(16, int(256 * (quality / 100)))
            quantized = img.convert("P", palette=Image.Palette.ADAPTIVE, colors=colors)
            quantized.save(buf, format="PNG", optimize=True)
        else:
            img.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), ".png"

    # Fallback for BMP, TIFF, etc.: save as JPEG if heavily compressed, else original format
    fmt = "TIFF" if ext_lower in {".tif", ".tiff"} else "BMP"
    img.save(buf, format=fmt)
    return buf.getvalue(), ext_lower


def resize_image(
    input_path: Path,
    output_path: Path,
    *,
    mode: str = "manual",
    quality: int = 80,
    scale_percent: int = 100,
    max_dimension: int = 0,
    target_kb: int = 500,
) -> tuple[int, int]:
    """Resize/compress an image file and return (original_bytes, output_bytes)."""
    original_size = input_path.stat().st_size

    with Image.open(input_path) as raw_img:
        img = ImageOps.exif_transpose(raw_img)
        ext = input_path.suffix.lower()

        if mode == "manual":
            if max_dimension > 0 and max(img.size) > max_dimension:
                img.thumbnail((max_dimension, max_dimension), Image.Resampling.LANCZOS)
            elif 0 < scale_percent < 100:
                new_w = max(1, int(img.width * scale_percent / 100))
                new_h = max(1, int(img.height * scale_percent / 100))
                img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

            data, _ = _save_image_to_bytes(img, ext, quality)
            output_path.write_bytes(data)
            return original_size, len(data)

        # Target KB mode: binary search quality, then downscale if still too large
        target_bytes = target_kb * 1024
        best_data: bytes | None = None

        for scale in (100, 85, 70, 55, 40, 25):
            if scale == 100:
                candidate = img
            else:
                new_w = max(1, int(img.width * scale / 100))
                new_h = max(1, int(img.height * scale / 100))
                candidate = img.resize((new_w, new_h), Image.Resampling.LANCZOS)

            low, high = 15, 95
            while low <= high:
                mid = (low + high) // 2
                data, _ = _save_image_to_bytes(candidate, ext, mid)
                if len(data) <= target_bytes:
                    best_data = data
                    low = mid + 1
                else:
                    high = mid - 1

            if best_data is not None:
                break

        if best_data is None:
            # Fallback to smallest attempted
            new_w = max(1, int(img.width * 0.25))
            new_h = max(1, int(img.height * 0.25))
            smallest = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            best_data, _ = _save_image_to_bytes(smallest, ext, 15)

        output_path.write_bytes(best_data)
        return original_size, len(best_data)


def _compress_pdf_pass(
    input_path: Path,
    output_path: Path,
    dpi: int,
    quality: int,
) -> int:
    """Recompress images inside a PDF and save with deflate + garbage collection."""
    doc = fitz.open(input_path)
    try:
        for page in doc:
            for img_info in page.get_images(full=True):
                xref = img_info[0]
                try:
                    base_img = doc.extract_image(xref)
                    img_bytes = base_img["image"]
                    with Image.open(io.BytesIO(img_bytes)) as pil_img:
                        if pil_img.mode in ("RGBA", "LA", "P"):
                            pil_img = pil_img.convert("RGB")
                        # Downscale large embedded images based on target DPI ratio
                        max_px = max(400, int(dpi * 11))
                        if max(pil_img.size) > max_px:
                            pil_img.thumbnail((max_px, max_px), Image.Resampling.LANCZOS)
                        buf = io.BytesIO()
                        pil_img.save(buf, format="JPEG", quality=quality, optimize=True)
                        page.replace_image(xref, stream=buf.getvalue())
                except Exception:
                    continue

        doc.save(
            output_path,
            garbage=4,
            deflate=True,
            clean=True,
        )
    finally:
        doc.close()

    return output_path.stat().st_size


def resize_pdf(
    input_path: Path,
    output_path: Path,
    *,
    mode: str = "manual",
    quality: int = 75,
    scale_percent: int = 100,
    target_kb: int = 500,
) -> tuple[int, int]:
    """Compress a PDF file and return (original_bytes, output_bytes)."""
    original_size = input_path.stat().st_size

    if mode == "manual":
        dpi = max(72, int(150 * (scale_percent / 100)))
        out_size = _compress_pdf_pass(input_path, output_path, dpi=dpi, quality=quality)
        return original_size, out_size

    target_bytes = target_kb * 1024
    presets = [
        (150, 80),
        (120, 65),
        (96, 50),
        (72, 35),
        (60, 25),
    ]
    out_size = original_size
    for dpi, q in presets:
        out_size = _compress_pdf_pass(input_path, output_path, dpi=dpi, quality=q)
        if out_size <= target_bytes:
            break

    return original_size, out_size


def process_file(
    input_path: Path,
    output_dir: Path,
    *,
    mode: str = "manual",
    quality: int = 80,
    scale_percent: int = 100,
    max_dimension: int = 0,
    target_kb: int = 500,
    progress_callback: Callable[[str], None] | None = None,
) -> tuple[Path, int, int]:
    """Process a single image or PDF file into output_dir."""
    output_dir.mkdir(parents=True, exist_ok=True)
    ext = input_path.suffix.lower()
    output_path = output_dir / f"{input_path.stem}_resized{ext}"

    if progress_callback:
        progress_callback(f"Memproses {input_path.name}...")

    if ext in IMAGE_EXTENSIONS:
        orig, new = resize_image(
            input_path,
            output_path,
            mode=mode,
            quality=quality,
            scale_percent=scale_percent,
            max_dimension=max_dimension,
            target_kb=target_kb,
        )
        return output_path, orig, new

    if ext in PDF_EXTENSIONS:
        orig, new = resize_pdf(
            input_path,
            output_path,
            mode=mode,
            quality=quality,
            scale_percent=scale_percent,
            target_kb=target_kb,
        )
        return output_path, orig, new

    raise ValueError(f"Format file tidak didukung: {ext}")
