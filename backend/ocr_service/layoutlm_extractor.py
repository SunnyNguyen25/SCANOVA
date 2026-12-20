"""LayoutLMv3 extraction: PaddleOCR words + boxes -> token classification -> fields.

Pipeline
1. PaddleOCR finds text lines and their boxes; lines are split into words.
2. LayoutLMv3 reads the image, the words, and their positions together and
   gives every word a label (for example B-FAMILY_NAME, I-FAMILY_NAME, or O).
3. Words with the same label are joined into entities and then into fields.

OCR models: LAYOUTLM_OCR_MODELS=mobile (default, faster) or medium.

Which model is used:
- LAYOUTLM_MODEL in .env, when set (a Hugging Face id or a local folder);
- otherwise models/layoutlmv3-ielts, once train_layoutlm.py has produced it;
- otherwise the public FUNSD demo model, which only knows HEADER / QUESTION /
  ANSWER. It is useful to see how LayoutLMv3 reads a certificate before training.

LayoutLMv3 weights are licensed CC BY-NC-SA 4.0 (non-commercial use only).
"""

from __future__ import annotations

import asyncio
from difflib import SequenceMatcher
import json
import os
import re
import threading
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import APIRouter, File, HTTPException, UploadFile
import numpy as np
from PIL import Image

SERVICE_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SERVICE_DIR.parents[1]
load_dotenv(PROJECT_DIR / ".env", override=False)
# transformers 5 otherwise downloads unverified "hub kernels" code when a model
# switches to training mode. LayoutLMv3 does not need them.
os.environ.setdefault("USE_HUB_KERNELS", "NO")

SCHEMA_PATH = PROJECT_DIR / "frontend" / "schemas" / "ielts-fields.json"
BASE_MODEL = "microsoft/layoutlmv3-base"
DEMO_MODEL = "nielsr/layoutlmv3-finetuned-funsd"
TRAINED_MODEL_DIR = SERVICE_DIR / "models" / "layoutlmv3-ielts"
MAX_IMAGE_SIDE = 1600
SUPPORTED_CONTENT_TYPES = {"image/jpeg", "image/png", "image/webp", "application/pdf"}

router = APIRouter()

# PaddleOCR and the model are loaded once and shared. Inference runs one
# request at a time because PaddleOCR is not thread-safe.
_lock = threading.Lock()
_paddle: Any = None
_models: dict[str, tuple[Any, Any, str]] = {}


# --- Labels -----------------------------------------------------------------


def schema_fields() -> list[dict[str, str]]:
    return json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))["fields"]


def field_keys() -> list[str]:
    return [field["key"] for field in schema_fields()]


def ielts_labels() -> list[str]:
    """BIO labels for every IELTS field: O, B-FAMILY_NAME, I-FAMILY_NAME, ..."""
    labels = ["O"]
    for key in field_keys():
        labels += [f"B-{key.upper()}", f"I-{key.upper()}"]
    return labels


# --- OCR: words and boxes ---------------------------------------------------


def prepare_image(image: Image.Image) -> Image.Image:
    """RGB copy no larger than MAX_IMAGE_SIDE; boxes are relative to this image."""
    image = image.convert("RGB")
    image.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
    return image


def _paddle_ocr() -> Any:
    global _paddle
    if _paddle is None:
        # Skip PaddleX's slow online check once its models are downloaded.
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        from paddleocr import PaddleOCR

        # Orientation correction and unwarping would change the page geometry,
        # so the boxes would no longer line up with the input image.
        # oneDNN is off: PaddlePaddle 3.3 crashes with it on Windows CPUs.
        # Without it the default v6 "medium" models take about a minute per page,
        # so the ~3x faster v5 "mobile" models are the default here.
        # Keep the same setting for building training data and for inference.
        models = {}
        if os.getenv("LAYOUTLM_OCR_MODELS", "mobile").strip().lower() == "mobile":
            models = {
                "text_detection_model_name": "PP-OCRv5_mobile_det",
                "text_recognition_model_name": "PP-OCRv5_mobile_rec",
            }
        _paddle = PaddleOCR(
            lang="en",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
            enable_mkldnn=False,
            **models,
        )
    return _paddle


def ocr_lines(image: Image.Image) -> list[tuple[str, list[int]]]:
    """Text lines with pixel boxes [x0, y0, x1, y1], in PaddleOCR reading order."""
    lines: list[tuple[str, list[int]]] = []
    for page in _paddle_ocr().predict(np.asarray(image)) or []:
        for text, box in zip(page.get("rec_texts", []), page.get("rec_boxes", [])):
            text = str(text).strip()
            if text:
                lines.append((text, [int(value) for value in box]))
    return lines


def split_line(text: str, box: list[int]) -> tuple[list[str], list[list[int]]]:
    """Split an OCR line into words, sharing its width by character count."""
    tokens = text.split()
    x0, y0, x1, y1 = box
    total = sum(len(token) for token in tokens) + len(tokens) - 1
    words, boxes, cursor = [], [], 0
    for token in tokens:
        start = x0 + (x1 - x0) * cursor / total
        end = x0 + (x1 - x0) * (cursor + len(token)) / total
        words.append(token)
        boxes.append([int(start), y0, max(int(end), int(start) + 1), y1])
        cursor += len(token) + 1
    return words, boxes


def ocr_words(image: Image.Image) -> tuple[list[str], list[list[int]], list[str]]:
    """Return words, their pixel boxes, and the raw OCR lines."""
    words: list[str] = []
    boxes: list[list[int]] = []
    lines = ocr_lines(image)
    for text, box in lines:
        line_words, line_boxes = split_line(text, box)
        words += line_words
        boxes += line_boxes
    return words, boxes, [text for text, _ in lines]


def normalize_boxes(boxes: list[list[int]], width: int, height: int) -> list[list[int]]:
    """LayoutLMv3 expects boxes on a 0-1000 scale."""

    def scale(value: int, size: int) -> int:
        return max(0, min(1000, int(1000 * value / size)))

    return [[scale(x0, width), scale(y0, height), scale(x1, width), scale(y1, height)] for x0, y0, x1, y1 in boxes]


# --- Model ------------------------------------------------------------------


def default_model() -> str:
    configured = os.getenv("LAYOUTLM_MODEL", "").strip()
    if configured:
        return configured
    if (TRAINED_MODEL_DIR / "config.json").is_file():
        return str(TRAINED_MODEL_DIR)
    return DEMO_MODEL


def load_processor(name: str) -> Any:
    """Image processor + word/box-aware tokenizer, with our own OCR (apply_ocr=False).

    Built explicitly because AutoProcessor in transformers 5 picks a plain
    RobertaTokenizer for these checkpoints, which cannot take word boxes.
    """
    import transformers
    from transformers import LayoutLMv3Processor, LayoutLMv3TokenizerFast

    # The PIL image processor avoids needing torchvision (transformers 5+).
    image_processor = getattr(transformers, "LayoutLMv3ImageProcessorPil", transformers.LayoutLMv3ImageProcessor)
    return LayoutLMv3Processor(
        image_processor=image_processor(apply_ocr=False),
        tokenizer=LayoutLMv3TokenizerFast.from_pretrained(name),
    )


def load_model(name: str) -> tuple[Any, Any, str]:
    """Load (processor, model, device) once per model name."""
    if name not in _models:
        import torch
        from transformers import LayoutLMv3ForTokenClassification

        processor = load_processor(name)
        model = LayoutLMv3ForTokenClassification.from_pretrained(name, use_safetensors=True)
        device = "cuda" if torch.cuda.is_available() else "cpu"
        model.to(device).eval()
        _models[name] = (processor, model, device)
    return _models[name]


def predict_with(
    processor: Any,
    model: Any,
    device: str,
    image: Image.Image,
    words: list[str],
    boxes: list[list[int]],
) -> list[dict[str, Any]]:
    """Label every word. Words past the 512-token limit are left out."""
    import torch

    if not words:
        return []
    width, height = image.size
    encoding = processor(
        image,
        words,
        boxes=normalize_boxes(boxes, width, height),
        truncation=True,
        max_length=512,
        return_tensors="pt",
    )
    word_ids = encoding.word_ids(0)
    inputs = {key: value.to(device) for key, value in encoding.items()}
    with torch.no_grad():
        probabilities = model(**inputs).logits[0].softmax(-1).cpu()

    id2label = model.config.id2label
    predictions: list[dict[str, Any]] = []
    seen: set[int] = set()
    for token_index, word_index in enumerate(word_ids):
        # Use the first sub-word token of each word, as during training.
        if word_index is None or word_index in seen:
            continue
        seen.add(word_index)
        score, label_id = probabilities[token_index].max(-1)
        predictions.append(
            {
                "word": words[word_index],
                "box": boxes[word_index],
                "label": id2label[int(label_id)],
                "score": round(float(score), 4),
            }
        )
    return predictions


# --- Turning word labels into fields ----------------------------------------


def _next_on_same_line(previous: list[int], box: list[int]) -> bool:
    height = max(previous[3] - previous[1], box[3] - box[1], 1)
    same_line = min(previous[3], box[3]) - max(previous[1], box[1]) > 0.5 * height
    return same_line and -0.5 * height <= box[0] - previous[2] <= 1.5 * height


def group_entities(predictions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Join consecutive words that share a label. I- continues an entity; so
    does B- when the word directly follows on the same line (some models tag
    every word B-)."""
    groups: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for item in predictions:
        tag, _, kind = item["label"].partition("-")
        if not kind:
            current = None
            continue
        continues = (
            current is not None
            and current["label"] == kind
            and (tag == "I" or _next_on_same_line(current["items"][-1]["box"], item["box"]))
        )
        if not continues:
            current = {"label": kind, "items": []}
            groups.append(current)
        current["items"].append(item)

    entities = []
    for group in groups:
        items = group["items"]
        entities.append(
            {
                "label": group["label"],
                "text": " ".join(item["word"] for item in items),
                "box": [
                    min(item["box"][0] for item in items),
                    min(item["box"][1] for item in items),
                    max(item["box"][2] for item in items),
                    max(item["box"][3] for item in items),
                ],
                "score": round(sum(item["score"] for item in items) / len(items), 4),
            }
        )
    return entities


def entities_to_fields(
    entities: list[dict[str, Any]], boxes_out: dict[str, list[int]] | None = None
) -> dict[str, str | None]:
    """One value per IELTS field: the most confident entity with that label.
    boxes_out, when given, receives the image box each value came from."""
    fields: dict[str, str | None] = {}
    for key in field_keys():
        matches = [entity for entity in entities if entity["label"] == key.upper()]
        best = max(matches, key=lambda entity: entity["score"]) if matches else None
        fields[key] = best["text"] if best else None
        if best and boxes_out is not None:
            boxes_out[key] = best["box"]
    return fields


# --- Demo model: from QUESTION / ANSWER entities to the IELTS fields ----------
#
# The FUNSD demo model only knows "this is a field name" (QUESTION) and "this is
# a value" (ANSWER). These helpers pair names with values and keep only the
# names that mean one of the IELTS fields, so the output has the same keys as
# the review screen. A trained IELTS model does not need any of this.

# Printed names for each field, besides the schema label. Matching tolerates
# OCR typos ("Cerire Number"), so only list genuinely different wordings.
FIELD_ALIASES: dict[str, list[str]] = {
    "test_report_form_number": ["Test Report Form Number", "TRF Number", "Form Number"],
    "centre_number": ["Centre Number", "Center Number"],
    "test_date": ["Test Date", "Date"],
    "candidate_number": ["Candidate Number"],
    "candidate_id": ["Candidate ID"],
    "family_name": ["Family Name", "Surname", "Last Name"],
    "given_name": ["First Name(s)", "First Name", "Given Name(s)", "Given Name"],
    "date_of_birth": ["Date of Birth"],
    "sex": ["Sex (M/F)", "Sex", "Gender"],
    "nationality": ["Country of Nationality", "Nationality", "Country or Region of Origin"],
    "first_language": ["First Language"],
    "listening_band": ["Listening"],
    "reading_band": ["Reading"],
    "writing_band": ["Writing"],
    "speaking_band": ["Speaking"],
    "overall_band": ["Overall Band Score", "Overall Band", "Overall"],
}
CERTIFICATE_TYPES = ("IELTS", "TOEFL", "TOEIC", "CAMBRIDGE")
TEST_TYPES = ("ACADEMIC", "GENERAL TRAINING")
MATCH_THRESHOLD = 0.8


def _normalize_label(text: str) -> str:
    return " ".join(re.sub(r"[^0-9a-z]+", " ", text.lower()).split())


def _similarity(first: str, second: str) -> float:
    return SequenceMatcher(None, _normalize_label(first), _normalize_label(second)).ratio()


def merge_stacked_questions(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Join field names printed over several lines ("Overall / Band / Score")."""
    questions = sorted((e for e in entities if e["label"] == "QUESTION"), key=lambda e: e["box"][1])
    merged: list[dict[str, Any]] = []
    for question in questions:
        x0, y0, x1, y1 = question["box"]
        height = max(y1 - y0, 1)
        target = next(
            (
                group
                for group in reversed(merged)
                if abs(group["box"][0] - x0) <= height
                and -0.5 * height <= y0 - group["box"][3] <= 0.3 * height
            ),
            None,
        )
        if target is None:
            merged.append(dict(question))
            continue
        gx0, gy0, gx1, gy1 = target["box"]
        target["text"] = f"{target['text']} {question['text']}"
        target["box"] = [min(gx0, x0), gy0, max(gx1, x1), max(gy1, y1)]
    return merged


def _answer_distance(question: dict[str, Any], answer: dict[str, Any]) -> float | None:
    """How far an answer is from a field name: to its right on the same line
    is best, just below it is second best, anywhere else does not count."""
    qx0, qy0, qx1, qy1 = question["box"]
    ax0, ay0, ax1, ay1 = answer["box"]
    q_height = max(qy1 - qy0, 1)
    overlap = min(qy1, ay1) - max(qy0, ay0)
    if overlap > 0.5 * min(q_height, max(ay1 - ay0, 1)) and ax0 >= qx1 - q_height:
        return ax0 - qx1
    if 0 <= ay0 - qy1 + q_height <= 3 * q_height and ax1 > qx0 and ax0 < qx1 + 4 * q_height:
        return 2 * (ay0 - qy1) + abs(ax0 - qx0) + q_height
    return None


def link_question_answers(entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pair field names with values, closest pairs first, each value used once."""
    questions = merge_stacked_questions(entities)
    answers = [entity for entity in entities if entity["label"] == "ANSWER"]
    candidates = sorted(
        (distance, q_index, a_index)
        for q_index, question in enumerate(questions)
        for a_index, answer in enumerate(answers)
        if (distance := _answer_distance(question, answer)) is not None
    )
    answer_for: dict[int, int] = {}
    used: set[int] = set()
    for _, q_index, a_index in candidates:
        if q_index not in answer_for and a_index not in used:
            answer_for[q_index] = a_index
            used.add(a_index)
    return [
        {
            "question": question["text"],
            "answer": answers[answer_for[index]]["text"] if index in answer_for else None,
            "box": question["box"],
            "answer_box": answers[answer_for[index]]["box"] if index in answer_for else None,
        }
        for index, question in enumerate(questions)
    ]


def _match_field(question: str) -> tuple[str | None, float, str | None]:
    """Which IELTS field a printed name means: (key, similarity, inline value).
    The inline value covers OCR lines like "Sex (M/F) F" that hold both."""
    if _normalize_label(question) == "candidate":
        return None, 0.0, None
    sex_inline = re.search(r"^sex\s*\(?\s*m\s*/?\s*f\s*\)?\s+([mf])$", question, re.I)
    if sex_inline:
        return "sex", 1.0, sex_inline.group(1).upper()
    best: tuple[str | None, float, str | None] = (None, 0.0, None)
    tokens = _normalize_label(question).split()
    for key, aliases in FIELD_ALIASES.items():
        for rank, alias in enumerate(aliases):
            # Earlier aliases win ties, e.g. "Country of Nationality" over "Country or Region of Origin".
            score = _similarity(question, alias) - 0.001 * rank
            inline = None
            alias_length = len(_normalize_label(alias).split())
            rest = tokens[alias_length:]
            if rest and len("".join(rest)) <= 3:
                prefix_score = _similarity(" ".join(tokens[:alias_length]), alias) - 0.001 * rank
                if prefix_score >= 0.9 and prefix_score > score:
                    score, inline = prefix_score, " ".join(rest).upper()
            if score > best[1]:
                best = (key, score, inline)
    return best if best[1] >= MATCH_THRESHOLD else (None, best[1], None)


def demo_fields(
    entities: list[dict[str, Any]],
    pairs: list[dict[str, Any]],
    boxes_out: dict[str, list[int]] | None = None,
    predictions: list[dict[str, Any]] | None = None,
) -> dict[str, str | None]:
    """The IELTS fields read from a demo-model page; everything else is dropped.
    boxes_out, when given, receives the image box each value came from."""
    found: dict[str, tuple[tuple[int, float, int], str | None, list[int] | None]] = {}
    for pair in pairs:
        key, score, inline = _match_field(pair["question"])
        if key is None:
            continue
        value = pair["answer"] or inline
        box = pair.get("answer_box") if pair["answer"] else (pair["box"] if inline else None)
        # Prefer a name that has a value, then the closest wording, then the
        # one nearest the top (the test "Date" is above the issue date).
        rank = (int(value is not None), score, -pair["box"][1])
        if key not in found or rank > found[key][0]:
            found[key] = (rank, value, box)

    fields: dict[str, str | None] = {key: None for key in field_keys()}
    for key, (_, value, box) in found.items():
        fields[key] = value
        if box and boxes_out is not None:
            boxes_out[key] = box

    # FUNSD may call the printed "ID" an ANSWER. Read the full Candidate ID
    # row before accepting a value from its question/answer pairs.
    for question in entities:
        if question["label"] != "QUESTION" or _normalize_label(question["text"]) != "candidate":
            continue
        qbox = question["box"]
        height = max(qbox[3] - qbox[1], 1)
        ids = [entity for entity in entities
               if entity["text"].strip().upper() == "ID"
               and 0 <= entity["box"][0] - qbox[2] <= 2 * height
               and abs(entity["box"][1] - qbox[1]) <= height]
        if not ids:
            continue
        label = min(ids, key=lambda entity: entity["box"][0])
        values = [entity for entity in entities
                  if entity["label"] == "ANSWER"
                  and re.fullmatch(r"[A-Za-z0-9-]{5,30}", entity["text"].strip())
                  and 0 <= entity["box"][0] - label["box"][2] <= 5 * height
                  and abs(entity["box"][1] - qbox[1]) <= height]
        if values:
            value = min(values, key=lambda entity: entity["box"][0])
            fields["candidate_id"] = value["text"]
            if boxes_out is not None:
                boxes_out["candidate_id"] = value["box"]
            break

    if fields["sex"] not in {"M", "F"}:
        for question in entities:
            if question["label"] != "QUESTION" or not _normalize_label(question["text"]).startswith("sex"):
                continue
            qbox = question["box"]
            height = max(qbox[3] - qbox[1], 1)
            values = [entity for entity in entities
                      if entity["text"].strip().upper() in {"M", "F"}
                      and 0 <= entity["box"][0] - qbox[2] <= 5 * height
                      and abs(entity["box"][1] - qbox[1]) <= height]
            if values:
                value = min(values, key=lambda entity: entity["box"][0])
                fields["sex"] = value["text"].strip().upper()
                if boxes_out is not None:
                    boxes_out["sex"] = value["box"]
                break

    if fields["candidate_number"] is None:
        centre = next((entity for entity in entities if entity["label"] == "QUESTION"
                       and _normalize_label(entity["text"]).startswith(("centre number", "cente number"))), None)
        date_label = next((entity for entity in entities if entity["label"] == "QUESTION"
                           and _normalize_label(entity["text"]).startswith(("date", "dati"))), None)
        if centre and date_label:
            row_height = max(centre["box"][3] - centre["box"][1], 1)
            if abs(date_label["box"][1] - centre["box"][1]) <= row_height:
                candidates = [entity for entity in entities
                              if entity["label"] == "ANSWER"
                              and re.fullmatch(r"\d{6}", entity["text"].strip())
                              and entity["box"][0] > date_label["box"][2] + row_height
                              and abs(entity["box"][1] - centre["box"][1]) <= row_height]
                if len(candidates) == 1:
                    fields["candidate_number"] = candidates[0]["text"].strip()
                    if boxes_out is not None:
                        boxes_out["candidate_number"] = candidates[0]["box"]

    if predictions and any(_normalize_label(item["word"]) == "ielts" for item in predictions):
        fields["certificate_type"] = "IELTS"
    elif any("IELTS" in _normalize_label(entity["text"]).upper().split() for entity in entities):
        fields["certificate_type"] = "IELTS"

    for entity in entities:
        text = _normalize_label(entity["text"]).upper()
        if fields["certificate_type"] is None and entity["label"] == "HEADER":
            fields["certificate_type"] = next((name for name in CERTIFICATE_TYPES if name in text.split()), None)
        if fields["test_type"] is None:
            fields["test_type"] = next(
                (name for name in TEST_TYPES if _similarity(text, name) >= 0.85), None
            )
    return fields


# --- Second look: re-read doubtful values from the image ---------------------
#
# Reading a whole page at once sometimes garbles a small value ("7.0" -> "7.9").
# When validation flags a field, crop just that value from the image, enlarge
# it, and read it again several ways with the more accurate OCR model. A new
# value is accepted only if the readings agree and it removes validation
# problems; otherwise the field stays flagged for a person.

# Two different recognizers: agreement between them is stronger evidence than
# one model agreeing with itself. The medium model is ~5x slower per reading
# on CPU, so it reads only the first 3 versions of the crop.
REREAD_MODELS = {"PP-OCRv5_mobile_rec": 12, "PP-OCRv6_medium_rec": 3}
REREAD_AGREEMENT = 0.7
MAX_REREADS = 6  # per certificate, about 7 s each on CPU
REREAD_STATUSES = {"invalid", "inconsistent", "unrecognized"}
REVIEW_STATUSES = {"invalid", "inconsistent", "missing", "unrecognized"}
# Fields that are checked against each other: when one is flagged, the culprit
# may be another one in the group, so all of them get a second look.
REREAD_GROUPS = [
    {"test_report_form_number", "candidate_number", "centre_number", "test_type",
     "family_name", "given_name", "test_date"},
]
_recognizers: dict[str, Any] = {}


def _text_recognizer(name: str) -> Any:
    if name not in _recognizers:
        os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
        from paddleocr import TextRecognition

        _recognizers[name] = TextRecognition(model_name=name, enable_mkldnn=False)
    return _recognizers[name]


def reread_box(image: Image.Image, box: list[int]) -> list[tuple[str, float]]:
    """Read one value again from versions of its crop (margin, size, contrast)
    with each model in REREAD_MODELS."""
    from PIL import ImageOps

    x0, y0, x1, y1 = box
    height = max(y1 - y0, 1)
    variants = []
    for pad in (0.15, 0.5):
        crop = image.crop((
            max(0, x0 - pad * height), max(0, y0 - pad * height),
            min(image.width, x1 + pad * height), min(image.height, y1 + pad * height),
        ))
        for scale in (1, 3):
            big = crop.resize((crop.width * scale, crop.height * scale), Image.Resampling.LANCZOS)
            gray = ImageOps.autocontrast(big.convert("L"))
            variants += [big, gray.convert("RGB"), gray.point(lambda v: 255 if v > 140 else 0).convert("RGB")]
    reads = []
    for name, count in REREAD_MODELS.items():
        results = _text_recognizer(name).predict([np.asarray(variant) for variant in variants[:count]])
        reads += [(str(r["rec_text"]).strip(), float(r["rec_score"])) for r in results if str(r["rec_text"]).strip()]
    return reads


def _review_count(report: dict[str, Any]) -> int:
    return sum(issue["status"] in REVIEW_STATUSES for issue in report["issues"].values())


SCORE_FIELDS = ("listening_band", "reading_band", "writing_band", "speaking_band", "overall_band")


def reread_score_box(image: Image.Image, box: list[int]) -> dict[str, Any]:
    """Read a score cell with two OCR recognizers and several image treatments."""
    from PIL import ImageEnhance, ImageFilter, ImageOps
    from ielts_validation import format_band, parse_band

    x0, y0, x1, y1 = box
    height = max(y1 - y0, 1)
    variants = []
    for pad in (0.2, 0.5):
        crop = image.crop((max(0, round(x0 - pad * height)), max(0, round(y0 - pad * height)),
                           min(image.width, round(x1 + pad * height)),
                           min(image.height, round(y1 + pad * height))))
        if crop.width < 2 or crop.height < 2:
            continue
        big = crop.resize((crop.width * 4, crop.height * 4), Image.Resampling.LANCZOS)
        gray = ImageOps.autocontrast(big.convert("L")).convert("RGB")
        sharp = ImageEnhance.Contrast(big.filter(ImageFilter.UnsharpMask(radius=1.2, percent=140)))
        variants.extend((big, gray, sharp.enhance(1.5)))

    votes: dict[str, dict[str, list[float]]] = {}
    for model_name in REREAD_MODELS:
        votes[model_name] = {}
        if not variants:
            continue
        for result in _text_recognizer(model_name).predict([np.asarray(v) for v in variants]):
            raw = str(result["rec_text"]).strip()
            band = parse_band(raw)
            confidence = float(result["rec_score"])
            if band is not None and confidence >= 0.65:
                votes[model_name].setdefault(format_band(band), []).append(confidence)

    stable = []
    for band in sorted({band for model_votes in votes.values() for band in model_votes}):
        if all(len(model_votes.get(band, [])) >= 2
               and sum(model_votes.get(band, [])) >= 0.6 * sum(
                   sum(scores) for scores in model_votes.values())
               for model_votes in votes.values()):
            stable.append(band)
    return {"stable_candidates": stable,
            "votes": {model: {band: {"count": len(scores), "mean_confidence": round(sum(scores) / len(scores), 3)}
                               for band, scores in model_votes.items()}
                      for model, model_votes in votes.items()}}


def resolve_score_rereads(
    pages: list[Image.Image], fields: dict[str, str | None],
    field_boxes: dict[str, tuple[int, list[int]]],
) -> tuple[dict[str, str | None], dict[str, Any]]:
    """Change one score only when OCR evidence uniquely restores IELTS consistency."""
    from ielts_validation import overall_from_sections, parse_band

    parsed = {key: parse_band(fields.get(key)) for key in SCORE_FIELDS}
    unknown = [key for key, value in parsed.items() if value is None]
    if len(unknown) > 1 or (unknown and unknown[0] not in field_boxes):
        return fields, {"accepted": False, "reason": "missing_or_invalid_cells_without_boxes"}
    if all(value is not None for value in parsed.values()) and overall_from_sections(
            [parsed[key] for key in SCORE_FIELDS[:-1]]) == parsed["overall_band"]:
        return fields, {}

    evidence = {}
    proposals = []
    for key in SCORE_FIELDS:
        if key not in field_boxes:
            continue
        page_index, box = field_boxes[key]
        reading = reread_score_box(pages[page_index], box)
        evidence[key] = reading
        for candidate in reading["stable_candidates"]:
            if candidate == fields.get(key):
                continue
            trial = dict(fields, **{key: candidate})
            trial_bands = {field: parse_band(trial.get(field)) for field in SCORE_FIELDS}
            if all(value is not None for value in trial_bands.values()) and overall_from_sections(
                    [trial_bands[field] for field in SCORE_FIELDS[:-1]]) == trial_bands["overall_band"]:
                proposals.append((key, candidate))

    detail: dict[str, Any] = {"cells": evidence, "consistent_proposals": proposals, "accepted": False}
    if len(proposals) == 1:
        key, candidate = proposals[0]
        detail["original"] = fields.get(key)
        fields = dict(fields, **{key: candidate})
        detail["accepted"] = True
    return fields, detail


def validate_with_reread(
    pages: list[Image.Image], fields: dict[str, str | None], field_boxes: dict[str, tuple[int, list[int]]]
) -> tuple[dict[str, str | None], dict[str, Any], dict[str, Any]]:
    """Validate; give flagged fields a second look; validate again.
    Returns (cleaned fields, validation report, details of each re-read)."""
    from ielts_validation import validate_ielts

    fields = dict(fields)
    fields, score_detail = resolve_score_rereads(pages, fields, field_boxes)
    _, report = validate_ielts(fields)
    flagged = {key for key, issue in report["issues"].items() if issue["status"] in REREAD_STATUSES}
    # A value that is wrong on its own (invalid, unknown word) only needs its own
    # second look. A conflict between fields may come from any field in its group.
    conflicts = {key for key, issue in report["issues"].items() if issue["status"] == "inconsistent"}
    to_check = set(flagged)
    for group in REREAD_GROUPS:
        if group & conflicts:
            to_check |= group
    # Score cells have already been considered together with stricter evidence.
    to_check -= set(SCORE_FIELDS)
    # Flagged fields first, so they get the first chance to fix the problem.
    order = sorted((key for key in to_check if key in field_boxes), key=lambda key: key not in flagged)
    order = order[:MAX_REREADS]

    rereads: dict[str, Any] = {"score_consistency": score_detail} if score_detail else {}
    for key in order:
        if not any(issue["status"] in REREAD_STATUSES for issue in report["issues"].values()):
            break  # Everything that could be fixed by re-reading is fixed.
        page_index, box = field_boxes[key]
        reads = reread_box(pages[page_index], box)
        totals: dict[str, float] = {}
        for text, score in reads:
            totals[text] = totals.get(text, 0.0) + score
        if not totals:
            continue
        winner, weight = max(totals.items(), key=lambda item: item[1])
        agreement = weight / sum(totals.values())
        detail = {"first_read": fields[key], "reread": winner, "agreement": round(agreement, 2),
                  "readings": len(reads), "accepted": False}
        rereads[key] = detail
        corroborated_trf = False
        if key == "test_report_form_number" and agreement >= 0.5:
            match = re.fullmatch(r"(\d{2})([A-Z]{2})(\d{6})([A-Z]{2,4})(\d{3})([AG])", winner)
            if match:
                _, centre_letters, candidate, _, centre_digits, _ = match.groups()
                corroborated_trf = (candidate == fields.get("candidate_number")
                                    and centre_letters + centre_digits == fields.get("centre_number"))
        detail["corroborated_by_fields"] = corroborated_trf
        if winner == fields[key] or (agreement < REREAD_AGREEMENT and not corroborated_trf):
            continue
        trial = dict(fields, **{key: winner})
        _, trial_report = validate_ielts(trial)
        if _review_count(trial_report) < _review_count(report) and key not in {
            k for k, issue in trial_report["issues"].items() if issue["status"] in REVIEW_STATUSES
        }:
            fields, report = trial, trial_report
            detail["accepted"] = True

    cleaned, report = validate_ielts(fields)
    if score_detail.get("accepted"):
        score_key, score_value = score_detail["consistent_proposals"][0]
        report["issues"][score_key] = {
            "status": "corrected",
            "message": "Both OCR recognizers agreed on this score; the five bands now satisfy IELTS rounding.",
            "original": score_detail["original"],
        }
    for key, detail in rereads.items():
        if key != "score_consistency" and detail["accepted"] and key not in report["issues"]:
            report["issues"][key] = {
                "status": "corrected",
                "message": (f"First read as {detail['first_read']}; reading the box again "
                            f"{detail['readings']} times gave {detail['reread']} "
                            f"({detail['agreement']:.0%} agreement)."),
                "original": detail["first_read"],
            }
    report["issues"] = {key: report["issues"][key] for key in field_keys() if key in report["issues"]}
    report["needs_review"] = _review_count(report) > 0
    return cleaned, report, rereads


def is_ielts_model(model: Any) -> bool:
    return bool(set(model.config.id2label.values()) & set(ielts_labels()[1:]))


def extract_images(
    images: list[Image.Image], model_name: str | None = None, *, validate: bool = True
) -> dict[str, Any]:
    """Run the full pipeline on one or more pages."""
    name = model_name or default_model()
    with _lock:
        processor, model, device = load_model(name)
        pages = []
        prepared = []
        for image in images:
            image = prepare_image(image)
            prepared.append(image)
            words, boxes, _ = ocr_words(image)
            predictions = predict_with(processor, model, device, image, words, boxes)
            pages.append(
                {
                    "size": list(image.size),
                    "word_count": len(words),
                    "labelled_word_count": len(predictions),
                    "predictions": predictions,
                    "entities": group_entities(predictions),
                }
            )

    result: dict[str, Any] = {"engine": "layoutlmv3", "model": name, "device": device, "pages": pages}
    # Value and (page number, image box) per field; the first page with a value wins.
    fields: dict[str, str | None] = {key: None for key in field_keys()}
    field_boxes: dict[str, tuple[int, list[int]]] = {}
    ielts_model = is_ielts_model(model)
    for page_index, page in enumerate(pages):
        boxes: dict[str, list[int]] = {}
        if ielts_model:
            page_fields = entities_to_fields(page["entities"], boxes)
        else:
            # Demo model: match printed field names to the IELTS fields.
            page["pairs"] = link_question_answers(page["entities"])
            page_fields = demo_fields(page["entities"], page["pairs"], boxes, page["predictions"])
        for key, value in page_fields.items():
            if fields[key] is None and value is not None:
                fields[key] = value
                if key in boxes:
                    field_boxes[key] = (page_index, boxes[key])
    if not ielts_model:
        result["note"] = (
            "Demo model: fields were matched from printed field names, so check them. "
            "Train an IELTS model with make_layoutlm_dataset.py and train_layoutlm.py "
            "for direct field extraction."
        )

    result["raw_result"] = fields
    result["field_boxes"] = {key: {"page": page, "box": box} for key, (page, box) in field_boxes.items()}
    if validate:
        with _lock:
            result["result"], result["validation"], result["rereads"] = validate_with_reread(
                prepared, fields, field_boxes
            )
    return result


# --- API --------------------------------------------------------------------


@router.post("/extract/layoutlm")
async def extract_layoutlm(file: UploadFile = File(...)) -> dict[str, Any]:
    """Extract IELTS fields from a certificate image or PDF with LayoutLMv3."""
    from tesseract_ocr import _load_images

    if file.content_type not in SUPPORTED_CONTENT_TYPES:
        raise HTTPException(415, "Only PDF, JPG, PNG, and WEBP files are supported.")
    content = await file.read()
    if not content:
        raise HTTPException(400, "The uploaded file is empty.")
    try:
        images = _load_images(content, file.content_type)
    except Exception as exc:
        raise HTTPException(422, f"Could not open this document: {exc}") from exc

    try:
        result = await asyncio.to_thread(extract_images, images)
    except ImportError as exc:
        raise HTTPException(
            503,
            "LayoutLMv3 needs PyTorch and transformers. Install backend/ocr_service/requirements-layoutlm.txt.",
        ) from exc
    except Exception as exc:
        raise HTTPException(500, f"LayoutLMv3 extraction failed: {exc}") from exc

    # Word-level predictions are for the CLI and debugging; keep the API small.
    for page in result["pages"]:
        page.pop("predictions", None)
    return result
