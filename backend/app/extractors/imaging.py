"""Prepare uploads for the model: PDF pages become images, big photos shrink (Requirements 6.9, 6.10)."""

from __future__ import annotations

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from app.extractors.base import ImageInput

MAX_LONG_SIDE = 2000  # pixels
MAX_PDF_PAGES = 20
PDF_MEDIA_TYPE = "application/pdf"

_PDF_MAGIC = b"%PDF-"
_JPEG = "image/jpeg"
_PNG = "image/png"
_PDF_BASE_DPI = 200
_EXIF_ORIENTATION = 0x0112


class ImageError(ValueError):
    """The file cannot be turned into an image."""


def resized_size(width: int, height: int, max_side: int = MAX_LONG_SIDE) -> tuple[int, int]:
    """Return the size with the long side at most ``max_side``, keeping the aspect ratio.

    A size that already fits is returned unchanged. A scaled side never drops below 1 pixel.
    """
    if width < 1 or height < 1 or max_side < 1:
        raise ValueError("width, height and max_side must be at least 1")
    long_side = max(width, height)
    if long_side <= max_side:
        return width, height
    if width >= height:
        return max_side, max(1, round(height * max_side / width))
    return max(1, round(width * max_side / height)), max_side


def resize_image(
    data: bytes, media_type: str, max_side: int = MAX_LONG_SIDE
) -> tuple[bytes, str]:
    """Shrink an image so its long side is at most ``max_side``.

    Images that already fit are returned as they are. Resized images keep their format (PNG stays
    PNG, everything else becomes JPEG) and are turned upright using their EXIF tag.
    """
    try:
        with Image.open(io.BytesIO(data)) as opened:
            opened.load()
            needs_rotation = opened.getexif().get(_EXIF_ORIENTATION, 1) != 1
            image = ImageOps.exif_transpose(opened)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ImageError("The file is not a readable image.") from exc

    new_size = resized_size(image.width, image.height, max_side)
    if new_size == image.size and not needs_rotation:
        return data, media_type

    resized = image.resize(new_size, Image.Resampling.LANCZOS) if new_size != image.size else image
    out = io.BytesIO()
    if media_type == _PNG:
        resized.save(out, format="PNG", optimize=True)
        return out.getvalue(), _PNG
    if resized.mode not in ("RGB", "L"):
        resized = resized.convert("RGB")
    resized.save(out, format="JPEG", quality=90)
    return out.getvalue(), _JPEG


def is_pdf(item: ImageInput) -> bool:
    return item.data[:5] == _PDF_MAGIC or item.media_type == PDF_MEDIA_TYPE


def pdf_to_images(
    data: bytes, max_side: int = MAX_LONG_SIDE, max_pages: int = MAX_PDF_PAGES
) -> list[ImageInput]:
    """Render each PDF page as a PNG whose long side is at most ``max_side`` pixels."""
    import fitz  # PyMuPDF

    try:
        document = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several error types for broken files
        raise ImageError("The PDF cannot be opened.") from exc
    with document:
        if document.needs_pass:
            raise ImageError("The PDF is password protected.")
        if document.page_count == 0:
            raise ImageError("The PDF has no pages.")
        if document.page_count > max_pages:
            raise ImageError(f"The PDF has more than {max_pages} pages.")
        pages: list[ImageInput] = []
        for number, page in enumerate(document, start=1):
            rect = page.rect
            zoom = min(_PDF_BASE_DPI / 72, max_side / max(rect.width, rect.height))
            pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
            pages.append(ImageInput(pixmap.tobytes("png"), _PNG, f"page-{number}.png"))
    return pages


def pdf_first_page(data: bytes, max_side: int = MAX_LONG_SIDE) -> ImageInput:
    """Render only page 1 of a PDF as a PNG. Used for the preview shown next to a bill."""
    import fitz  # PyMuPDF

    try:
        document = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # PyMuPDF raises several error types for broken files
        raise ImageError("The PDF cannot be opened.") from exc
    with document:
        if document.needs_pass:
            raise ImageError("The PDF is password protected.")
        if document.page_count == 0:
            raise ImageError("The PDF has no pages.")
        page = document[0]
        rect = page.rect
        zoom = min(_PDF_BASE_DPI / 72, max_side / max(rect.width, rect.height))
        pixmap = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        return ImageInput(pixmap.tobytes("png"), _PNG, "page-1.png")


def prepare_images(inputs: list[ImageInput], max_side: int = MAX_LONG_SIDE) -> list[ImageInput]:
    """Turn uploads into model-ready images: PDFs split into pages, photos resized."""
    prepared: list[ImageInput] = []
    for item in inputs:
        if is_pdf(item):
            prepared.extend(pdf_to_images(item.data, max_side))
            continue
        data, media_type = resize_image(item.data, item.media_type, max_side)
        prepared.append(ImageInput(data, media_type, item.filename))
    return prepared
