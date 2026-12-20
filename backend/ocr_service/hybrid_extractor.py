"""IELTS hybrid: FUNSD form fields plus IELTS-trained score fields."""

import asyncio
import os
import re
import threading
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import APIRouter, File, HTTPException, UploadFile
from PIL import Image

from layoutlm_extractor import (
    DEMO_MODEL,
    SERVICE_DIR,
    SUPPORTED_CONTENT_TYPES,
    entities_to_fields,
    extract_images,
    group_entities,
    is_ielts_model,
    load_model,
    predict_with,
    prepare_image,
    validate_with_reread,
)

router = APIRouter()
SCORE_FIELDS = ("listening_band", "reading_band", "writing_band", "speaking_band", "overall_band")
SCORE_MODEL_DIR = SERVICE_DIR / "models" / "layoutlmv3-ielts-trf-preserved"
_medium_ocr: Any = None
_lock = threading.Lock()


def score_model_name() -> str:
    required = (
        "config.json",
        "model.safetensors",
        "tokenizer.json",
        "tokenizer_config.json",
        "special_tokens_map.json",
        "vocab.json",
        "merges.txt",
    )
    missing = [name for name in required if not (SCORE_MODEL_DIR / name).is_file()]
    if missing:
        raise FileNotFoundError(
            f"IELTS score checkpoint is incomplete at {SCORE_MODEL_DIR}: missing {', '.join(missing)}. "
            "If you cloned the repository, run: git lfs pull"
        )
    weights = SCORE_MODEL_DIR / "model.safetensors"
    if weights.stat().st_size < 1024:
        raise FileNotFoundError(
            f"IELTS score checkpoint weights at {weights} look like a Git LFS pointer. "
            "Run: git lfs pull"
        )
    return str(SCORE_MODEL_DIR)


def score_words(image: Image.Image) -> tuple[list[str], list[list[int]], list[dict[str, Any]]]:
    """Use Paddle's actual word boxes, matching the IELTS training OCR path."""
    global _medium_ocr
    if _medium_ocr is None:
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        from paddleocr import PaddleOCR

        _medium_ocr = PaddleOCR(
            lang="en", use_doc_orientation_classify=False, use_doc_unwarping=False,
            use_textline_orientation=False, enable_mkldnn=False,
            text_detection_model_name="PP-OCRv6_medium_det",
            text_recognition_model_name="PP-OCRv6_medium_rec",
        )
    words, boxes = [], []
    for page in _medium_ocr.predict(np.asarray(image), return_word_box=True) or []:
        for line_words, line_boxes in zip(page.get("text_word", []), page.get("text_word_boxes", [])):
            for word, box in zip(line_words, line_boxes):
                word = str(word).strip()
                coords = box.tolist() if hasattr(box, "tolist") else box
                if word and len(coords) == 4:
                    words.append(word)
                    boxes.append([round(float(value)) for value in coords])
    recovered = []
    width, height = image.size
    score_labels = (("listen", "listening_band"), ("reading", "reading_band"),
                    ("writing", "writing_band"), ("speaking", "speaking_band"),
                    ("overall", "overall_band"))
    for anchor_index, label in enumerate(list(words)):
        field = next((key for prefix, key in score_labels if label.casefold().startswith(prefix)), None)
        if field is None:
            continue
        left = boxes[anchor_index]
        label_y = (left[1] + left[3]) / 2
        next_indices = [i for i, word in enumerate(words)
                           if any(word.casefold().startswith(prefix) for prefix, _ in score_labels)
                           and boxes[i][0] > left[2]
                           and abs((boxes[i][1] + boxes[i][3]) / 2 - label_y) < height * 0.025
                           and boxes[i][0] - left[2] < width * 0.30]
        if not next_indices:
            continue
        right = boxes[min(next_indices, key=lambda i: boxes[i][0])]
        if any(valid_funsd_band(word) is not None and box[0] > left[2]
               and box[2] < right[0]
               and abs((box[1] + box[3]) / 2 - label_y) < height * 0.03
               for word, box in zip(words, boxes)):
            continue
        x0 = max(0, round(left[2] + width * 0.005))
        x1 = min(width, round(right[0] - width * 0.008), round(left[2] + width * 0.10))
        y0 = max(0, round(label_y - height * 0.026))
        y1 = min(height, round(label_y + height * 0.026))
        if x1 <= x0 or y1 <= y0:
            continue
        crop = image.crop((x0, y0, x1, y1))
        crop = crop.resize((crop.width * 4, crop.height * 4), Image.Resampling.LANCZOS)
        candidates = []
        for page in _medium_ocr.predict(np.asarray(crop), return_word_box=True) or []:
            for line_words, line_boxes in zip(page.get("text_word", []), page.get("text_word_boxes", [])):
                for word, box in zip(line_words, line_boxes):
                    band = valid_funsd_band(str(word))
                    coords = box.tolist() if hasattr(box, "tolist") else box
                    if band is not None and len(coords) == 4:
                        mapped = [round(x0 + coords[0] / 4), round(y0 + coords[1] / 4),
                                  round(x0 + coords[2] / 4), round(y0 + coords[3] / 4)]
                        candidates.append((band, mapped))
        if len(candidates) == 1:
            band, mapped = candidates[0]
            words.append(band)
            boxes.append(mapped)
            recovered.append({"field": field, "value": band, "box": mapped})
    return words, boxes, recovered


def valid_funsd_band(value: str | None) -> str | None:
    """Accept only an unambiguous IELTS band, not OCR text such as 'Band'."""
    if value is None or not re.fullmatch(r"[0-9](?:\.[05])?", value.strip()):
        return None
    return f"{float(value):.1f}"


def names_from_printed_labels(
    words: list[str], boxes: list[list[int]], width: int, height: int,
) -> dict[str, tuple[str, list[int]]]:
    """Read the two name rows beside their printed labels when OCR sees them."""
    if len(words) != len(boxes):
        return {}
    centers = [((b[0] + b[2]) / 2, (b[1] + b[3]) / 2) for b in boxes]
    family_indices = [i for i, word in enumerate(words) if word.casefold() == "family"]
    for family_index in family_indices:
        family_y = centers[family_index][1]
        name_labels = [i for i, word in enumerate(words) if word.casefold() == "name"
                       and boxes[i][0] > boxes[family_index][0]
                       and abs(centers[i][1] - family_y) <= height * 0.02
                       and boxes[i][0] - boxes[family_index][2] < width * 0.10]
        if not name_labels:
            continue
        family_label_end = boxes[min(name_labels, key=lambda i: boxes[i][0])][2]
        first_indices = [i for i, word in enumerate(words) if word.casefold() == "first"
                         and family_y + height * 0.015 < centers[i][1] < family_y + height * 0.11]
        if not first_indices:
            continue
        first_index = min(first_indices, key=lambda i: centers[i][1])
        first_y = centers[first_index][1]

        def row_value(y: float, x_min: float) -> tuple[str, list[int]] | None:
            indices = [i for i, (x, cy) in enumerate(centers)
                       if abs(cy - y) <= height * 0.022 and boxes[i][0] >= x_min
                       and boxes[i][0] < width * 0.75 and words[i].replace("-", "").isalpha()]
            if not indices:
                return None
            indices.sort(key=lambda i: boxes[i][0])
            value = " ".join(words[i] for i in indices)
            box = [min(boxes[i][0] for i in indices), min(boxes[i][1] for i in indices),
                   max(boxes[i][2] for i in indices), max(boxes[i][3] for i in indices)]
            return (value, box) if 2 <= len(value) <= 60 else None

        family = row_value(family_y, family_label_end + width * 0.02)
        if not family:
            continue
        first = row_value(first_y, max(boxes[first_index][2] + width * 0.05,
                                     family[1][0] - width * 0.01))
        if first:
            return {"family_name": family, "given_name": first}
    return {}


def extract_hybrid_images(images: list[Image.Image]) -> dict[str, Any]:
    model_name = score_model_name()
    with _lock:
        # The existing FUNSD path supplies form fields and their source boxes.
        form = extract_images([image.copy() for image in images], DEMO_MODEL, validate=False)
        processor, model, device = load_model(model_name)
        if not is_ielts_model(model):
            raise ValueError("The score model must have IELTS field labels, not FUNSD labels.")

        prepared = [prepare_image(image) for image in images]
        fields = dict(form["raw_result"])
        form_boxes = {
            key: (entry["page"], entry["box"])
            for key, entry in form["field_boxes"].items()
        }
        field_boxes = dict(form_boxes)
        sources = {key: "funsd" for key in fields}
        # Scores always belong to the IELTS model, including a missing score.
        # Clear FUNSD scores before merging, so a guessed score cannot survive.
        for key in SCORE_FIELDS:
            fields[key] = None
            field_boxes.pop(key, None)
            sources[key] = "ielts"
        score_word_counts = []
        score_ocr_supplemental = []
        for page_number, image in enumerate(prepared):
            words, boxes, recovered = score_words(image)
            score_word_counts.append(len(words))
            score_ocr_supplemental.append(recovered)
            names = names_from_printed_labels(words, boxes, *image.size)
            for key, (value, box) in names.items():
                if page_number == 0 or not fields.get(key):
                    fields[key] = value
                    field_boxes[key] = (page_number, box)
                    sources[key] = "ocr_spatial"
            score_boxes = {}
            predicted = entities_to_fields(
                group_entities(predict_with(processor, model, device, image, words, boxes)), score_boxes
            )
            for key in SCORE_FIELDS:
                if fields[key] is None and predicted.get(key) is not None:
                    fields[key] = predicted[key]
                    if key in score_boxes:
                        field_boxes[key] = (page_number, score_boxes[key])
        # A valid FUNSD score can fill a gap; it never replaces an IELTS value.
        for key in SCORE_FIELDS:
            if fields[key] is None:
                fallback = valid_funsd_band(form["raw_result"].get(key))
                if fallback is not None:
                    fields[key] = fallback
                    sources[key] = "funsd_fallback"
                    if key in form_boxes:
                        field_boxes[key] = form_boxes[key]
        cleaned, validation, rereads = validate_with_reread(prepared, fields, field_boxes)
        return {
            "engine": "hybrid", "models": {"form": DEMO_MODEL, "scores": model_name},
            "sources": sources,
            "form_raw_result": form["raw_result"],
            "raw_result": fields, "result": cleaned, "validation": validation,
            "rereads": rereads, "score_ocr_word_counts": score_word_counts,
            "score_ocr_supplemental": score_ocr_supplemental,
        }


@router.post("/extract/hybrid")
async def extract_hybrid(file: UploadFile = File(...)) -> dict[str, Any]:
    from tesseract_ocr import _load_images

    if file.content_type not in SUPPORTED_CONTENT_TYPES:
        raise HTTPException(415, "Only PDF, JPG, PNG, and WEBP files are supported.")
    content = await file.read()
    if not content:
        raise HTTPException(400, "The uploaded file is empty.")
    try:
        images = _load_images(content, file.content_type)
        return await asyncio.to_thread(extract_hybrid_images, images)
    except FileNotFoundError as exc:
        raise HTTPException(503, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except Exception as exc:
        raise HTTPException(500, f"Hybrid extraction failed: {exc}") from exc
