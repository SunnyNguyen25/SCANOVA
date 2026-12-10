"""Build draft LayoutLMv3 training labels from certificate images.

For each image this:
1. runs PaddleOCR to get words and boxes;
2. asks the existing Gemini extractor for the IELTS field values;
3. finds those values among the OCR words and tags them B-/I-<FIELD>.

The labels are a DRAFT. Check every preview picture and fix the JSON by hand
before training: the model learns exactly what these files say.

Usage (from backend/ocr_service):
    .venv\\Scripts\\python.exe make_layoutlm_dataset.py path\\to\\certificates
    .venv\\Scripts\\python.exe make_layoutlm_dataset.py certs --no-gemini   (all words O; label by hand)

Output (layoutlm_data/ by default, ignored by git because it holds personal data):
    images/<name>.png           the resized page the boxes refer to
    annotations/<name>.json     words, boxes, labels  <- edit this
    previews/<name>.png         labelled words drawn on the page
Existing annotations are never overwritten unless --overwrite is given,
so hand corrections are safe.
"""

import argparse
import json
import math
import re
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from layoutlm_extractor import SERVICE_DIR, ocr_words, prepare_image, schema_fields
from run_ocr import load_images

SUPPORTED = {".jpg", ".jpeg", ".png", ".webp", ".pdf"}
# Words in field labels that do not help locate a value.
STOP_WORDS = {"band", "the", "of"}


def norm(text: str) -> str:
    return re.sub(r"[^0-9a-z]", "", text.lower())


def find_spans(norm_words: list[str], value: str, taken: list[bool]) -> list[tuple[int, int]]:
    """Every free word range whose text equals the value, ignoring spacing
    and punctuation (so OCR splits like "7 . 0" still match "7.0")."""
    target = norm(value)
    if not target:
        return []
    spans = []
    for start in range(len(norm_words)):
        joined = ""
        for end in range(start, min(start + 12, len(norm_words))):
            if taken[end]:
                break
            joined += norm_words[end]
            if joined == target:
                if norm_words[start]:
                    spans.append((start, end + 1))
                break
            if not target.startswith(joined):
                break
    return spans


def anchor_box(norm_words: list[str], boxes: list[list[int]], label: str) -> list[int] | None:
    """Box of the printed field name (e.g. "Listening"), used to choose between
    several matches of the same value (several bands can all be "7.0")."""
    keywords = [norm(word) for word in label.split() if norm(word) and norm(word) not in STOP_WORDS]
    if not keywords:
        return None
    for start in range(len(norm_words) - len(keywords) + 1):
        if norm_words[start : start + len(keywords)] == keywords:
            return boxes[start + len(keywords) - 1]
    for index, word in enumerate(norm_words):
        if word == keywords[0]:
            return boxes[index]
    return None


def distance(anchor: list[int], box: list[int]) -> float:
    """Values usually sit to the right of or below their field name."""
    dx = box[0] - anchor[2]
    dy = box[1] - anchor[1]
    penalty = 2000 if dx < -20 and dy < -5 else 0
    return math.hypot(dx, dy) + penalty


def auto_label(
    words: list[str], boxes: list[list[int]], values: dict[str, str | None]
) -> tuple[list[str], list[str], list[str]]:
    labels = ["O"] * len(words)
    taken = [False] * len(words)
    norm_words = [norm(word) for word in words]
    unmatched, ambiguous = [], []
    # Longer values first, so "7.0" cannot steal words from a longer match.
    fields = sorted(schema_fields(), key=lambda field: -len(values.get(field["key"]) or ""))
    for field in fields:
        key, value = field["key"], values.get(field["key"])
        if not value:
            continue
        spans = find_spans(norm_words, value, taken)
        if not spans:
            unmatched.append(key)
            continue
        if len(spans) > 1:
            anchor = anchor_box(norm_words, boxes, field["label"])
            if anchor is None:
                ambiguous.append(key)
            else:
                spans.sort(key=lambda span: distance(anchor, boxes[span[0]]))
        start, end = spans[0]
        for index in range(start, end):
            labels[index] = f"{'B' if index == start else 'I'}-{key.upper()}"
            taken[index] = True
    return labels, unmatched, ambiguous


def draw_preview(image: Image.Image, words: list[str], boxes: list[list[int]], labels: list[str]) -> Image.Image:
    from try_layoutlm import label_color

    canvas = image.copy()
    draw = ImageDraw.Draw(canvas, "RGBA")
    font = ImageFont.load_default()
    for index, (box, label) in enumerate(zip(boxes, labels)):
        if label == "O":
            draw.rectangle(box, outline=(160, 160, 160, 120))
            continue
        kind = label.split("-", 1)[1]
        color = label_color(kind)
        draw.rectangle(box, outline=color + (255,), fill=color + (40,), width=2)
        if label.startswith("B-"):
            text = f"{index}:{kind}"
            text_box = draw.textbbox((box[0], max(0, box[1] - 12)), text, font=font)
            draw.rectangle(text_box, fill=color + (230,))
            draw.text((box[0], max(0, box[1] - 12)), text, fill=(255, 255, 255), font=font)
    return canvas


def main() -> None:
    parser = argparse.ArgumentParser(description="Create draft LayoutLMv3 labels for IELTS certificates.")
    parser.add_argument("inputs", type=Path, help="A certificate file or a folder of them.")
    parser.add_argument("--out", type=Path, default=SERVICE_DIR / "layoutlm_data")
    parser.add_argument("--no-gemini", action="store_true", help="Skip Gemini; every word starts as O.")
    parser.add_argument("--overwrite", action="store_true", help="Replace existing annotations.")
    args = parser.parse_args()

    source = args.inputs.expanduser().resolve()
    files = [source] if source.is_file() else sorted(p for p in source.rglob("*") if p.suffix.lower() in SUPPORTED)
    if not files:
        raise SystemExit(f"No certificate images found in {source}")

    out = args.out.expanduser().resolve()
    for folder in ("images", "annotations", "previews"):
        (out / folder).mkdir(parents=True, exist_ok=True)

    for path in files:
        stem = re.sub(r"[^\w.-]", "_", path.stem)
        annotation_path = out / "annotations" / f"{stem}.json"
        if annotation_path.exists() and not args.overwrite:
            print(f"skip  {path.name} (annotation exists; use --overwrite to redo)")
            continue

        # Certificates are one page; only the first page of a PDF is used.
        image = prepare_image(load_images(path)[0])
        words, boxes, lines = ocr_words(image)
        values: dict[str, str | None] = {}
        if not args.no_gemini and lines:
            from ielts_extractor import extract_ielts_text

            try:
                values = extract_ielts_text("\n".join(lines))
            except Exception as exc:
                print(f"warn  {path.name}: Gemini failed ({exc}); labels start as O")
        labels, unmatched, ambiguous = auto_label(words, boxes, values)

        image.save(out / "images" / f"{stem}.png")
        annotation = {
            "image": f"images/{stem}.png",
            "source": path.name,
            "reviewed": False,
            "words": words,
            "boxes": boxes,
            "labels": labels,
            "gemini_values": values,
            "unmatched_fields": unmatched,
            "ambiguous_fields": ambiguous,
        }
        annotation_path.write_text(json.dumps(annotation, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        draw_preview(image, words, boxes, labels).save(out / "previews" / f"{stem}.png")

        tagged = len({label[2:] for label in labels if label.startswith("B-")})
        notes = []
        if unmatched:
            notes.append(f"not found: {', '.join(unmatched)}")
        if ambiguous:
            notes.append(f"check: {', '.join(ambiguous)}")
        print(f"done  {path.name}: {len(words)} words, {tagged} fields tagged" + (f" ({'; '.join(notes)})" if notes else ""))

    print(f"\nNext: open {out / 'previews'}, fix labels in {out / 'annotations'},")
    print('set "reviewed": true in each file you checked, then run train_layoutlm.py.')


if __name__ == "__main__":
    main()
