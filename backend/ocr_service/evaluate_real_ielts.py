"""Run the hybrid extractor on real IELTS images and retain diagnostic evidence."""

import argparse
import json
import os
import re
import time
from pathlib import Path

from PIL import Image

from hybrid_extractor import extract_hybrid_images, score_model_name, score_words

def normalize(value):
    return "".join(re.findall(r"[a-z0-9]+", str(value).casefold())) if value is not None else ""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path)
    parser.add_argument("--truth-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--exclude", action="append", default=[], metavar="FILENAME",
                        help="Skip a named image; repeat for multiple files")
    args = parser.parse_args()
    excluded = set(args.exclude)
    images = sorted((p for p in args.images.iterdir() if re.fullmatch(r"\d+\.(?:jpe?g|png|webp)", p.name, re.I)
                     and p.name not in excluded),
                    key=lambda p: int(p.stem))
    truth = {}
    for path in args.truth_dir.glob("*ground_truth.json"):
        truth.update(json.loads(path.read_text()))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    out = args.output_dir / "results.jsonl"
    for name in sorted(excluded):
        if (args.images / name).is_file():
            print(f"Excluded {name}", flush=True)
    print(f"Images: {len(images)}; verified references: {len(truth)}; model: {score_model_name()}", flush=True)
    with out.open("w") as handle:
        for i, path in enumerate(images, 1):
            start = time.monotonic()
            row = {"image": str(path), "reference_status": "visual_verified" if path.name in truth else "unverified"}
            try:
                with Image.open(path) as im:
                    image = im.convert("RGB")
                result = extract_hybrid_images([image])
                row.update({"status": "ok", "models": result["models"], "result": result["result"],
                            "raw_result": result["raw_result"], "form_raw_result": result["form_raw_result"],
                            "sources": result["sources"], "validation": result["validation"],
                            "rereads": result["rereads"], "score_ocr_supplemental": result["score_ocr_supplemental"]})
                if path.name in truth:
                    row["ground_truth"] = truth[path.name]
                    row["comparison"] = {key: {"expected": expected, "actual": result["result"].get(key),
                                               "correct": normalize(result["result"].get(key)) == normalize(expected),
                                               "exact": result["result"].get(key) == expected}
                                         for key, expected in truth[path.name].items() if expected is not None}
                    wrong = [key for key, item in row["comparison"].items() if not item["correct"]]
                    if wrong:
                        words, boxes, recovered = score_words(image)
                        row["ocr_evidence"] = [{"word": word, "box": box} for word, box in zip(words, boxes)]
                else:
                    wrong = []
                print(f"[{i}/{len(images)}] {path.name}: OK, {len(wrong)} mismatches, {time.monotonic()-start:.1f}s", flush=True)
            except Exception as exc:
                row.update({"status": "error", "error": f"{type(exc).__name__}: {exc}"})
                print(f"[{i}/{len(images)}] {path.name}: ERROR {row['error']}", flush=True)
            row["seconds"] = round(time.monotonic()-start, 2)
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
    print(f"Saved: {out}", flush=True)


if __name__ == "__main__":
    main()
