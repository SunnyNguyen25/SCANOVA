# SCANOVA backend

The backend follows Clean Architecture. Supabase is an infrastructure concern:
domain and application code expose repository contracts, while adapters in
`src/infrastructure` implement those contracts using Supabase.

## Database

The first schema migration is in `supabase/migrations/0001_initial_schema.sql`.
It defines one `certificates` table: every certificate belongs directly to an
authenticated user. Apart from processing metadata and the source file path,
all OCR data is stored in its extensible `result` JSONB field, so new extracted
fields do not require database migrations. Copy `.env.example` to `.env` and
provide the Supabase project URL and keys when the API server is configured.

Use the service-role key only in the backend. It must never be exposed to the
React client.

## OCR service

PaddleOCR runs as a separate Python API because it cannot run in the browser.
From `backend/ocr_service`, create a virtual environment, install
`requirements.txt`, then run `uvicorn main:app --reload --port 8000`.

## LayoutLMv3 extraction (optional)

[LayoutLMv3](https://github.com/microsoft/unilm/tree/master/layoutlmv3) reads the
words *and their positions* on the page, so it can learn where each IELTS field
sits. Pipeline: PaddleOCR words + boxes -> LayoutLMv3 labels each word -> fields.
The model weights are licensed CC BY-NC-SA 4.0: non-commercial use only.

The upload page uses LayoutLMv3 for IELTS (`layoutlm` by default, or `hybrid`
when `VITE_IELTS_EXTRACTOR=hybrid`). If LayoutLMv3 is not installed on the
server, the endpoint answers 503 and the upload reports that extraction is
unavailable. When validation flags a value,
LayoutLMv3 crops it from the image and reads it again with two OCR models; the
new value is kept only if the readings agree and it passes validation.

Install (from `backend/ocr_service`, after `requirements.txt`):

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-layoutlm.txt
```

1. **Try it** on one certificate. Before training, a public demo model marks
   field names (QUESTION) and values (ANSWER):

   ```powershell
   .\.venv\Scripts\python.exe try_layoutlm.py C:\path\to\certificate.jpg
   ```

   It writes `certificate.layoutlm.png` (colored boxes) and `.layoutlm.json`.

2. **Make training data.** Put certificates in one folder, then:

   ```powershell
   .\.venv\Scripts\python.exe make_layoutlm_dataset.py C:\path\to\certificates
   ```

   The script runs PaddleOCR and starts every word with the `O` label in
   `layoutlm_data/annotations/*.json`. Check every picture in
   `layoutlm_data/previews`, label the fields in each annotation JSON
   (labels are `O`, `B-FAMILY_NAME`, `I-FAMILY_NAME`, ...; field names come from
   `frontend/schemas/ielts-fields.json`), then set `"reviewed": true`.
   Re-running never overwrites existing annotations unless `--overwrite` is given.

3. **Train** (uses the NVIDIA GPU when available):

   ```powershell
   .\.venv\Scripts\python.exe train_layoutlm.py
   ```

   The best model is saved to `models/layoutlmv3-ielts`. From then on
   `try_layoutlm.py` and `POST /extract/layoutlm` use it automatically and return
   the same field keys as the other IELTS extractors.

`layoutlm_data/` and `models/` are git-ignored: they contain personal data and
large files. Settings in `.env`: `LAYOUTLM_MODEL` (model id or folder) and
`LAYOUTLM_OCR_MODELS` (`mobile`, the default, or the slower `medium`).

### Hybrid IELTS experiment

Set `VITE_IELTS_EXTRACTOR=hybrid`. The upload page then calls
`POST /extract/hybrid` using the bundled checkpoint at
`backend/ocr_service/models/layoutlmv3-ielts-trf-preserved/`.
FUNSD supplies the non-score fields; the configured IELTS model supplies only
listening, reading, writing, speaking and overall bands. The two paths use their
own OCR: FUNSD uses the fast mobile model, while the score path uses PaddleOCR v6
medium with real word boxes. The response includes `sources`, `raw_result`,
`result`, `validation` and `rereads` for debugging. This runs two models and two
OCR passes, so it will use more memory and take longer than either path alone.
When the IELTS model leaves a score empty, a valid numeric FUNSD score fills
that gap; it never overrides an IELTS score. The `sources` field records these
values as `funsd_fallback`.
When PaddleOCR sees the printed Family Name and First Name rows, the hybrid
reads the values beside those labels by position and records `ocr_spatial` as
their source. This prevents a second Family Name token from replacing the
actual surname on compact forms.
If the full-page OCR sees the Listening and Reading labels but no numeric score
between them, the hybrid rereads only that score cell at 4x resolution. A
recovered band is mapped back to its original image box before LayoutLMv3
labels it; `score_ocr_supplemental` records whether this happened. Invalid OCR
such as `76` is discarded rather than guessed as an IELTS band.
When the five score fields conflict with the IELTS overall-band calculation,
validation rereads the available score cells at 4x size with contrast and
sharpening variants using both OCR recognizers. It accepts a changed score only
when both recognizers support it and exactly one change restores consistency;
otherwise `rereads.score_consistency` records the evidence for manual review.

To check the hybrid on all 43 generated IELTS images, run from the SCANOVA root
on the machine that has the DACN datasets:

```bash
backend/ocr_service/.venv/bin/python backend/ocr_service/evaluate_synthetic_hybrid.py \
  --dataset-root /Users/nguyenthanhthao/Downloads/DACN/backend/ocr_service/evaluation
```

This runs every image afresh, saves each response and field-by-field comparison
to `backend/ocr_service/evaluation/synthetic_hybrid_batch/results.jsonl`, and
updates `summary.json` after each image. The summary compares FUNSD raw output,
hybrid raw output, and hybrid output after validation. These synthetic images
were included in training, so this measures fit to training examples, not
accuracy on unseen certificates.
