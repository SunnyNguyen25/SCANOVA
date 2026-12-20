# SCANOVA

SCANOVA reads English certificates (IELTS, TOEFL, TOEIC and others), extracts
their fields with OCR and LayoutLMv3, and stores them in Supabase.

The production server is a single FastAPI process that serves the built React
application and the OCR endpoints on the same port (`4173`).

## Project layout

- `frontend/` — React user interface.
  - `frontend/components/` — reusable UI components.
  - `frontend/lib/` — browser-side OCR API and Supabase helpers.
  - `frontend/schemas/ielts-fields.json` — shared IELTS field contract for the UI and LayoutLMv3 extractors.
- `backend/ocr_service/` — FastAPI app, PaddleOCR / Tesseract / LayoutLMv3 extractors, optional training scripts, and the bundled IELTS checkpoint under `models/layoutlmv3-ielts-trf-preserved/`.
- `backend/supabase/migrations/` — SQL schema and Storage policies for Supabase.
- `scripts/` — one-command setup (`setup.sh`, `setup.ps1`) and the server launcher (`serve.mjs`).
- `public/` — static assets served by Vite.

## Requirements

- **Node.js** 20 or newer and **pnpm** (tested with Node 25 and pnpm 10).
  Enable pnpm with `corepack enable && corepack prepare pnpm@latest --activate`,
  or install it from https://pnpm.io/installation.
- **Python 3.10+** with `venv` and `pip` (tested with Python 3.13).
- **Git** and **Git LFS** — the IELTS checkpoint (`model.safetensors`, ~480 MB)
  is stored with Git LFS.
- A **Supabase project** with the migrations from `backend/supabase/migrations/`
  applied, plus its project URL and anon key.
- Optional: **Tesseract** only if you set `OCR_ENGINE=tesseract`.

## First-time setup

### 1. Clone the repository (including Git LFS files)

```bash
git lfs install
git clone https://github.com/SunnyNguyen25/SCANOVA.git
cd SCANOVA
git lfs pull
```

Check that the checkpoint was really downloaded:

```bash
ls -lh backend/ocr_service/models/layoutlmv3-ielts-trf-preserved/model.safetensors
```

The size must be about **480 MB**. If it is only a few bytes, it is still a Git
LFS pointer — run `git lfs install && git lfs pull`.

### 2. Install frontend and OCR dependencies

macOS / Linux:

```bash
./scripts/setup.sh
```

Windows PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1
```

The script:

1. runs `pnpm install --frozen-lockfile`;
2. creates the Python virtual environment at `backend/ocr_service/.venv`;
3. installs `backend/ocr_service/requirements.txt` (FastAPI, Uvicorn, PaddleOCR, PyMuPDF, Pillow, ...);
4. copies `.env.example` to `.env` if `.env` does not exist yet.

No AI API key is required: IELTS extraction runs locally.

### 3. Configure `.env`

Open `.env` in the project root and fill in the Supabase values:

```dotenv
VITE_SUPABASE_URL=https://<your-project-ref>.supabase.co
VITE_SUPABASE_ANON_KEY=<your-anon-key>
OCR_ENGINE=paddle
```

You can copy both values from the Supabase Dashboard → **Project Settings → API**
(Project URL and `anon` public key). Never put the `service_role` key in `.env`:
every `VITE_*` value is bundled into the browser code. `.env` is git-ignored.

Optional settings:

- `VITE_IELTS_EXTRACTOR=hybrid` — use the hybrid IELTS extractor (bundled score
  checkpoint + FUNSD for non-score fields). Leave unset to use `layoutlm`.
- `LAYOUTLM_MODEL`, `LAYOUTLM_OCR_MODELS` — see `backend/README.md`.

> Vite inlines `VITE_*` variables at **build** time. After changing any `VITE_*`
> value in `.env`, restart with `pnpm start` (or rebuild with `pnpm build`).

### 4. Enable LayoutLMv3 / hybrid IELTS extraction

PaddleOCR OCR alone only needs `requirements.txt`. To run IELTS extraction
(`/extract/layoutlm`, `/extract/hybrid`, and the default upload flow), also
install PyTorch and Transformers:

macOS / Linux:

```bash
backend/ocr_service/.venv/bin/python -m pip install -r backend/ocr_service/requirements-layoutlm.txt
```

Windows PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r backend\ocr_service\requirements-layoutlm.txt
```

`requirements-layoutlm.txt` starts with an `--extra-index-url` pointing at
PyTorch CUDA 12.6 wheels for NVIDIA GPUs. On machines **without an NVIDIA GPU**
(including macOS), remove that `--extra-index-url` line before installing so pip
uses the regular PyPI / CPU build.

On first use, PaddleOCR weights and the public FUNSD model
(`nielsr/layoutlmv3-finetuned-funsd`) are downloaded automatically, so an
internet connection is needed. The IELTS score checkpoint is already bundled in
the repository and is loaded from
`backend/ocr_service/models/layoutlmv3-ielts-trf-preserved/`.

### 5. Start the application

```bash
pnpm start
```

`pnpm start` builds the React app (`vite build` → `dist/`) and starts Uvicorn
from `backend/ocr_service` on `http://127.0.0.1:4173`.

Open <http://localhost:4173> in a browser, and check the health endpoint:

```bash
curl http://localhost:4173/health
# {"status":"ok"}
```

## Manual setup (without the setup scripts)

macOS / Linux equivalents of what `scripts/setup.sh` does:

```bash
git lfs install && git lfs pull
pnpm install --frozen-lockfile

python3 -m venv backend/ocr_service/.venv
backend/ocr_service/.venv/bin/python -m pip install --upgrade pip
backend/ocr_service/.venv/bin/python -m pip install -r backend/ocr_service/requirements.txt

cp .env.example .env   # then fill in the Supabase values
pnpm start
```

`scripts/serve.mjs` looks for the interpreter at
`backend/ocr_service/.venv/bin/python` on macOS/Linux and
`backend/ocr_service/.venv/Scripts/python.exe` on Windows; `pnpm start` fails with
"OCR environment is missing" if that virtual environment was not created.

## Environment variables

| Variable | Required | Default | Purpose |
| --- | --- | --- | --- |
| `VITE_SUPABASE_URL` | yes | — | Supabase Project URL (Dashboard → Project Settings → API). |
| `VITE_SUPABASE_ANON_KEY` | yes | — | Supabase `anon` public key. |
| `OCR_ENGINE` | no | `paddle` | Backend OCR engine: `paddle` or `tesseract`. |
| `VITE_IELTS_EXTRACTOR` | no | `layoutlm` | IELTS extractor: `layoutlm` or `hybrid`. |
| `VITE_OCR_API_URL` | no | same origin | Base URL of the OCR API when the UI and API are served from different origins. |
| `LAYOUTLM_MODEL` | no | bundled / FUNSD | Hugging Face id or local folder for LayoutLMv3. |
| `LAYOUTLM_OCR_MODELS` | no | `mobile` | Paddle OCR models for LayoutLMv3: `mobile` or `medium`. |

## Database (Supabase)

The backend uses Supabase Auth, Postgres and private Storage. Apply the SQL
migrations in `backend/supabase/migrations/` **in order** on the target project:

1. `0001_initial_schema.sql` — tables (`users`, `roles`, `user_roles`, `batches`,
   `certificates`), helper functions (`has_role`, `set_updated_at`,
   `set_updated_by`, `handle_new_user`), triggers and row-level security policies.
2. `0002_certificate_storage.sql` — private `certificate-files` bucket and its
   Storage policies.

You can paste each file into the Supabase SQL Editor, or use the Supabase CLI
(`supabase db push`) if the project is linked. Do **not** re-run them on a
project where they are already applied. New sign-ups automatically receive the
`user` role; see the comment at the end of `0001_initial_schema.sql` for
promoting an account to `admin`.

## OCR engines

- `OCR_ENGINE=paddle` (default) — PaddleOCR, installed by `requirements.txt`.
- `OCR_ENGINE=tesseract` — requires the Tesseract binary:

  ```bash
  # macOS
  brew install tesseract
  ```

  ```powershell
  # Windows PowerShell
  winget install --id UB-Mannheim.TesseractOCR -e
  ```

## API endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | `/health` | Health check (`{"status":"ok"}`). |
| POST | `/ocr` | OCR an image/PDF with the configured `OCR_ENGINE`. |
| POST | `/ocr/fast` | Fast text read (Tesseract). |
| POST | `/extract/layoutlm` | LayoutLMv3 IELTS field extraction (needs `requirements-layoutlm.txt`). |
| POST | `/extract/hybrid` | Hybrid IELTS extraction using the bundled score checkpoint. |
| GET | `/*` | Serves the built React app from `dist/`. |

## Commands

```bash
pnpm build     # build the React application into dist/
pnpm start     # build, then run the single FastAPI server on port 4173
pnpm format    # format frontend source
```

## Troubleshooting

- **`503 {"detail":"Web build not found. Run: pnpm build"}`** — `dist/index.html`
  is missing. Run `pnpm build` (or `pnpm start`, which builds first).
- **`OCR environment is missing. Run the platform setup command first.`** —
  `backend/ocr_service/.venv` was not created. Run `./scripts/setup.sh`
  (macOS/Linux) or `.\scripts\setup.ps1` (Windows), or follow "Manual setup".
- **`model.safetensors` is only a few bytes** — Git LFS files were not pulled.
  Run `git lfs install && git lfs pull`, then start again.
- **`LayoutLMv3 needs PyTorch and transformers...`** — install
  `backend/ocr_service/requirements-layoutlm.txt` (step 4).
- **`Missing VITE_SUPABASE_URL or VITE_SUPABASE_ANON_KEY`** — `.env` is missing or
  empty. Fill it in and rebuild with `pnpm start`.
- **Port `4173` already in use** — stop the other process listening on 4173
  (`lsof -i :4173` on macOS/Linux) and run `pnpm start` again.
- **First extraction is slow / needs network** — PaddleOCR and FUNSD weights are
  downloaded on first use and cached locally.
