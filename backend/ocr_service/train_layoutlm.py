"""Fine-tune LayoutLMv3 to tag IELTS fields.

Usage (from backend/ocr_service):
    .venv\\Scripts\\python.exe train_layoutlm.py
    .venv\\Scripts\\python.exe train_layoutlm.py --epochs 40 --batch-size 1 --include-unreviewed

Reads layoutlm_data/annotations/*.json (see make_layoutlm_dataset.py), holds
some certificates back for validation, and saves the best model to
models/layoutlmv3-ielts. The API and try_layoutlm.py use that folder
automatically once it exists.
"""

import argparse
import json
import random
import re
import time
from pathlib import Path

import torch
from PIL import Image
from transformers import LayoutLMv3ForTokenClassification

from layoutlm_extractor import (
    BASE_MODEL,
    SERVICE_DIR,
    TRAINED_MODEL_DIR,
    entities_to_fields,
    field_keys,
    group_entities,
    ielts_labels,
    load_processor,
    normalize_boxes,
    predict_with,
)


def load_documents(data_dir: Path, include_unreviewed: bool) -> list[dict]:
    labels = set(ielts_labels())
    documents, skipped = [], 0
    for path in sorted((data_dir / "annotations").glob("*.json")):
        document = json.loads(path.read_text(encoding="utf-8"))
        if not document.get("reviewed") and not include_unreviewed:
            skipped += 1
            continue
        lengths = {len(document["words"]), len(document["boxes"]), len(document["labels"])}
        if len(lengths) != 1:
            raise SystemExit(f"{path.name}: words, boxes and labels must have the same length.")
        unknown = sorted(set(document["labels"]) - labels)
        if unknown:
            raise SystemExit(f"{path.name}: unknown labels {unknown}. Allowed: {sorted(labels)}")
        document["name"] = path.stem
        document["image_path"] = data_dir / document["image"]
        documents.append(document)
    if skipped:
        print(f'Skipped {skipped} annotation(s) without "reviewed": true (use --include-unreviewed to use drafts).')
    return documents


class CertificateDataset(torch.utils.data.Dataset):
    def __init__(self, documents: list[dict], processor, label2id: dict[str, int]) -> None:
        self.documents, self.processor, self.label2id = documents, processor, label2id

    def __len__(self) -> int:
        return len(self.documents)

    def __getitem__(self, index: int) -> dict[str, torch.Tensor]:
        document = self.documents[index]
        image = Image.open(document["image_path"]).convert("RGB")
        encoding = self.processor(
            image,
            document["words"],
            boxes=normalize_boxes(document["boxes"], *image.size),
            word_labels=[self.label2id[label] for label in document["labels"]],
            truncation=True,
            padding="max_length",
            max_length=512,
            return_tensors="pt",
        )
        return {key: value.squeeze(0) for key, value in encoding.items()}


def norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def evaluate(model, processor, device: str, documents: list[dict]) -> dict:
    """Field-level exact match against the hand-checked labels."""
    model.eval()
    per_field = {key: [0, 0] for key in field_keys()}  # [correct, present in gold]
    for document in documents:
        image = Image.open(document["image_path"]).convert("RGB")
        gold_items = [
            {"word": word, "box": box, "label": label, "score": 1.0}
            for word, box, label in zip(document["words"], document["boxes"], document["labels"])
        ]
        gold = entities_to_fields(group_entities(gold_items))
        predicted = entities_to_fields(
            group_entities(predict_with(processor, model, device, image, document["words"], document["boxes"]))
        )
        for key, value in gold.items():
            if value is None:
                continue
            per_field[key][1] += 1
            per_field[key][0] += int(norm(predicted[key]) == norm(value))
    correct = sum(counts[0] for counts in per_field.values())
    total = sum(counts[1] for counts in per_field.values())
    return {
        "field_accuracy": correct / total if total else 0.0,
        "per_field": {key: f"{c}/{t}" for key, (c, t) in per_field.items() if t},
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Fine-tune LayoutLMv3 on IELTS certificates.")
    parser.add_argument("--data", type=Path, default=SERVICE_DIR / "layoutlm_data")
    parser.add_argument("--out", type=Path, default=TRAINED_MODEL_DIR)
    parser.add_argument("--base-model", default=BASE_MODEL)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--batch-size", type=int, default=2, help="Use 1 if the GPU runs out of memory.")
    parser.add_argument("--lr", type=float, default=3e-5)
    parser.add_argument("--val-ratio", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--include-unreviewed", action="store_true", help="Also train on unchecked drafts.")
    args = parser.parse_args()

    random.seed(args.seed)
    torch.manual_seed(args.seed)
    documents = load_documents(args.data.expanduser().resolve(), args.include_unreviewed)
    if not documents:
        raise SystemExit("No annotations to train on. Run make_layoutlm_dataset.py and review the results first.")
    random.shuffle(documents)
    val_count = int(len(documents) * args.val_ratio)
    if val_count == 0 or len(documents) - val_count == 0:
        print("Warning: too few certificates for a separate validation set; validating on the training set.")
        train_docs, val_docs = documents, documents
    else:
        train_docs, val_docs = documents[val_count:], documents[:val_count]
    print(f"Train: {len(train_docs)} certificates, validation: {len(val_docs)}")

    labels = ielts_labels()
    label2id = {label: index for index, label in enumerate(labels)}
    id2label = {index: label for label, index in label2id.items()}
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"Device: {torch.cuda.get_device_name(0) if device == 'cuda' else 'CPU (slow)'}")

    processor = load_processor(args.base_model)
    model = LayoutLMv3ForTokenClassification.from_pretrained(
        args.base_model, num_labels=len(labels), id2label=id2label, label2id=label2id, use_safetensors=True
    ).to(device)

    loader = torch.utils.data.DataLoader(
        CertificateDataset(train_docs, processor, label2id), batch_size=args.batch_size, shuffle=True
    )
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=0.01)
    total_steps = max(1, args.epochs * len(loader))
    scheduler = torch.optim.lr_scheduler.LambdaLR(
        optimizer, lambda step: min(1.0, (step + 1) / max(1, total_steps // 10)) * max(0.0, 1 - step / total_steps)
    )
    use_amp = device == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    out = args.out.expanduser().resolve()
    best = -1.0
    history = []
    for epoch in range(1, args.epochs + 1):
        model.train()
        started, running = time.perf_counter(), 0.0
        for batch in loader:
            batch = {key: value.to(device) for key, value in batch.items()}
            with torch.autocast(device_type="cuda", dtype=torch.float16, enabled=use_amp):
                loss = model(**batch).loss
            optimizer.zero_grad()
            scaler.scale(loss).backward()
            scaler.unscale_(optimizer)
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            scaler.step(optimizer)
            scaler.update()
            scheduler.step()
            running += loss.item()

        metrics = evaluate(model, processor, device, val_docs)
        loss_value = running / len(loader)
        history.append({"epoch": epoch, "loss": round(loss_value, 4), **metrics})
        improved = metrics["field_accuracy"] > best
        print(
            f"epoch {epoch:>3}/{args.epochs}  loss {loss_value:.4f}  "
            f"val field accuracy {metrics['field_accuracy']:.1%}  ({time.perf_counter() - started:.0f}s)"
            + ("  * saved" if improved else "")
        )
        if improved:
            best = metrics["field_accuracy"]
            out.mkdir(parents=True, exist_ok=True)
            model.save_pretrained(out)
            processor.save_pretrained(out)

    (out / "training_history.json").write_text(json.dumps(history, indent=2) + "\n", encoding="utf-8")
    best_epoch = max(history, key=lambda row: row["field_accuracy"])
    print(f"\nBest validation field accuracy: {best:.1%} (epoch {best_epoch['epoch']})")
    for key, score in best_epoch["per_field"].items():
        print(f"  {key:<26} {score}")
    print(f"Model saved to {out}")


if __name__ == "__main__":
    main()
