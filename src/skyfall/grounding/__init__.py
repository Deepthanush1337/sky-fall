"""Local label grounding helpers (AX + OCR fusion)."""

from .ocr import (
    AmbiguousLabelError,
    LabelNotFoundError,
    OcrReader,
    TextBox,
    ax_boxes,
    matching_labels,
    merge_boxes,
    read_tesseract_tsv,
    recognize_local_ocr,
    resolve_label,
    validate_language,
)

__all__ = [
    "AmbiguousLabelError",
    "LabelNotFoundError",
    "OcrReader",
    "TextBox",
    "ax_boxes",
    "matching_labels",
    "merge_boxes",
    "read_tesseract_tsv",
    "recognize_local_ocr",
    "resolve_label",
    "validate_language",
]
