"""Run the configured hybrid extractor on every labeled synthetic IELTS image.

The synthetic datasets were used in training, so this is an in-sample check,
not a held-out estimate of real-world accuracy.
"""

import argparse
import json
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image

from hybrid_extractor import SCORE_FIELDS, extract_hybrid_images, score_model_name


DATASETS = ("synthetic_ielts", "synthetic_ielts_v2", "synthetic_ielts_international")
VARIANTS = ("funsd_raw", "hybrid_raw", "hybrid_validated")


def normalize(value: object) -> str:
    return "".join(re.findall(r"[a-z0-9]+", str(value).casefold())) if value is not None else ""


def new_stats() -> dict[str, int]:
    return {"correct": 0, "total": 0}


def add_scores(stats: dict, group: str, variant: str, truth: dict, predicted: dict) -> dict:
    details = {}
    for field, expected in truth.items():
        actual = predicted.get(field)
        correct = normalize(actual) == normalize(expected)
        details[field] = {"expected": expected, "predicted": actual, "correct": correct}
        for bucket in ("all", "scores" if field in SCORE_FIELDS else "information"):
            counts = stats[group][variant][bucket]
            counts["total"] += 1
            counts["correct"] += int(correct)
    return details


def write_summary(output: Path, stats: dict, completed: int, errors: int) -> None:
    summary = {
        "completed": completed,
        "errors": errors,
        "warning": "In-sample synthetic images used during training; do not treat this as real-image accuracy.",
        "stats": stats,
    }
    output.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset-root", type=Path, required=True,
                        help="DACN/backend/ocr_service/evaluation")
    parser.add_argument("--output-dir", type=Path,
                        default=Path(__file__).resolve().parent / "evaluation" / "synthetic_hybrid_batch")
    args = parser.parse_args()

    samples = []
    for dataset in DATASETS:
        labels = args.dataset_root / dataset / "labeled.jsonl"
        if not labels.is_file():
            parser.error(f"Missing labels: {labels}")
        for line in labels.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                image = Path(row["image"])
                if not image.is_file():
                    parser.error(f"Missing image: {image}")
                samples.append((dataset, image, row["ground_truth_fields"]))

    args.output_dir.mkdir(parents=True, exist_ok=True)
    output = args.output_dir / "results.jsonl"
    summary_path = args.output_dir / "summary.json"
    stats = defaultdict(lambda: {variant: {bucket: new_stats() for bucket in
                                        ("all", "scores", "information")} for variant in VARIANTS})
    completed = errors = 0
    print(f"Running {len(samples)} images; score model: {score_model_name()}", flush=True)
    with output.open("w", encoding="utf-8") as handle:
        for number, (dataset, image_path, truth) in enumerate(samples, 1):
            started = time.monotonic()
            row = {"dataset": dataset, "image": str(image_path), "ground_truth_fields": truth}
            try:
                with Image.open(image_path) as opened:
                    result = extract_hybrid_images([opened.convert("RGB")])
                variants = {
                    "funsd_raw": result["form_raw_result"],
                    "hybrid_raw": result["raw_result"],
                    "hybrid_validated": result["result"],
                }
                row.update({"status": "ok", "models": result["models"],
                            "predictions": variants, "sources": result["sources"],
                            "validation": result["validation"],
                            "rereads": result["rereads"],
                            "score_ocr_word_counts": result["score_ocr_word_counts"]})
                row["comparison"] = {
                    variant: add_scores(stats, "overall", variant, truth, predicted)
                    for variant, predicted in variants.items()
                }
                for variant, predicted in variants.items():
                    add_scores(stats, dataset, variant, truth, predicted)
                completed += 1
                score = stats["overall"]["hybrid_validated"]["all"]
                print(f"[{number}/{len(samples)}] OK {dataset}/{image_path.name} "
                      f"({time.monotonic()-started:.1f}s); cumulative {score['correct']}/{score['total']}", flush=True)
            except Exception as exc:
                row.update({"status": "error", "error": f"{type(exc).__name__}: {exc}"})
                errors += 1
                print(f"[{number}/{len(samples)}] ERROR {dataset}/{image_path.name}: {row['error']}", flush=True)
            row["seconds"] = round(time.monotonic() - started, 2)
            row["finished_utc"] = datetime.now(timezone.utc).isoformat()
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
            handle.flush()
            write_summary(summary_path, stats, completed, errors)
    print(f"Done: {completed}/{len(samples)} successful. Results: {output}; summary: {summary_path}", flush=True)


if __name__ == "__main__":
    main()
