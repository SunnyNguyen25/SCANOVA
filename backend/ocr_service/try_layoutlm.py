"""Try LayoutLMv3 on one certificate and see what it found.

Usage (from backend/ocr_service):
    .venv\\Scripts\\python.exe try_layoutlm.py path\\to\\certificate.jpg
    .venv\\Scripts\\python.exe try_layoutlm.py cert.pdf --model models\\layoutlmv3-ielts

Writes two files next to the input:
    <name>.layoutlm.png   the page with a colored box per labelled word
    <name>.layoutlm.json  every word, its label and confidence, plus the fields
"""

import argparse
import colorsys
import json
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from layoutlm_extractor import default_model, extract_images, prepare_image, schema_fields
from run_ocr import load_images


def label_color(label: str) -> tuple[int, int, int]:
    """A stable, distinct color per entity type."""
    hue = (sum(ord(char) * (index + 1) for index, char in enumerate(label)) % 360) / 360
    red, green, blue = colorsys.hsv_to_rgb(hue, 0.85, 0.85)
    return int(red * 255), int(green * 255), int(blue * 255)


def draw_page(image: Image.Image, page: dict) -> Image.Image:
    canvas = prepare_image(image).copy()
    draw = ImageDraw.Draw(canvas, "RGBA")
    font = ImageFont.load_default()
    for item in page["predictions"]:
        if item["label"] == "O":
            draw.rectangle(item["box"], outline=(160, 160, 160, 120))
            continue
        color = label_color(item["label"].split("-", 1)[-1])
        draw.rectangle(item["box"], outline=color + (255,), fill=color + (40,), width=2)
    for entity in page["entities"]:
        x0, y0, _, _ = entity["box"]
        color = label_color(entity["label"])
        text = f"{entity['label']} {entity['score']:.2f}"
        text_box = draw.textbbox((x0, max(0, y0 - 12)), text, font=font)
        draw.rectangle(text_box, fill=color + (230,))
        draw.text((x0, max(0, y0 - 12)), text, fill=(255, 255, 255), font=font)
    return canvas


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LayoutLMv3 on one certificate.")
    parser.add_argument("input", type=Path, help="JPG, PNG, WEBP, or PDF certificate.")
    parser.add_argument("--model", help=f"Model id or folder. Default: {default_model()}")
    parser.add_argument("--all", action="store_true", help="Also print every labelled word group, not just the fields.")
    args = parser.parse_args()

    source = args.input.expanduser().resolve()
    if not source.is_file():
        raise SystemExit(f"Input file not found: {source}")

    images = load_images(source)
    started = time.perf_counter()
    result = extract_images([image.copy() for image in images], args.model)
    elapsed = time.perf_counter() - started

    print(f"Model:  {result['model']}  ({result['device']})")
    print(f"Time:   {elapsed:.1f}s (includes loading the model the first time)")
    for number, page in enumerate(result["pages"], start=1):
        skipped = page["word_count"] - page["labelled_word_count"]
        print(f"Page {number}: {page['word_count']} words" + (f", {skipped} beyond the 512-token limit" if skipped else ""))
        if args.all:
            print("  Everything the model labelled:")
            for entity in page["entities"]:
                print(f"    {entity['label']:<26} {entity['score']:.2f}  {entity['text']}")
            for pair in page.get("pairs", []):
                print(f"    {pair['question']:<30} -> {pair['answer']}")

    labels = {field["key"]: field["label"] for field in schema_fields()}
    issues = result["validation"]["issues"]
    marks = {"corrected": "fixed", "computed": "filled", "invalid": "CHECK", "inconsistent": "CHECK",
             "missing": "CHECK", "unrecognized": "CHECK"}
    print("\nIELTS fields (after validation):")
    for key, value in result["result"].items():
        issue = issues.get(key)
        line = f"  {labels[key]:<26} {value if value is not None else '-':<22}"
        if issue:
            line += f" [{marks[issue['status']]}] {issue['message']}"
            if issue.get("suggestions"):
                line += f" Try: {', '.join(issue['suggestions'])}"
        print(line)
    print(
        "\nNeeds a person to check: "
        + ("YES (fields marked CHECK)" if result["validation"]["needs_review"] else "no")
    )
    if result.get("note"):
        print(f"\nNote: {result['note']}")

    stem = source.with_suffix("")
    json_path = Path(f"{stem}.layoutlm.json")
    json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for number, (image, page) in enumerate(zip(images, result["pages"]), start=1):
        suffix = "" if len(images) == 1 else f".page{number}"
        image_path = Path(f"{stem}{suffix}.layoutlm.png")
        draw_page(image, page).save(image_path)
        print(f"\nPicture: {image_path}")
    print(f"Details: {json_path}")


if __name__ == "__main__":
    main()
