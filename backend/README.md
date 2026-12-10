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

The upload page uses LayoutLMv3 for IELTS when it is installed, and falls back to
Gemini when it is not (the endpoint answers 503). Set `VITE_IELTS_EXTRACTOR=gemini`
in `.env` and rebuild to always use Gemini. When validation flags a value,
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

   Gemini drafts the labels into `layoutlm_data/`. Check every picture in
   `layoutlm_data/previews`, fix wrong labels in `layoutlm_data/annotations/*.json`
   (labels are `O`, `B-FAMILY_NAME`, `I-FAMILY_NAME`, ...; field names come from
   `frontend/schemas/ielts-fields.json`), then set `"reviewed": true`.
   Re-running never overwrites existing annotations unless `--overwrite` is given.

3. **Train** (uses the NVIDIA GPU when available):

   ```powershell
   .\.venv\Scripts\python.exe train_layoutlm.py
   ```

   The best model is saved to `models/layoutlmv3-ielts`. From then on
   `try_layoutlm.py` and `POST /extract/layoutlm` use it automatically and return
   the same field keys as `/extract/ielts`.

`layoutlm_data/` and `models/` are git-ignored: they contain personal data and
large files. Settings in `.env`: `LAYOUTLM_MODEL` (model id or folder) and
`LAYOUTLM_OCR_MODELS` (`mobile`, the default, or the slower `medium`).
