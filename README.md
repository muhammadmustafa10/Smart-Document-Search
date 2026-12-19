# Smart Document Search & Find All Occurrences

A local Streamlit MVP that indexes PDF, DOCX, XLSX, and TXT files in SQLite
and returns every literal occurrence of each entered keyword or phrase.

## Included in this version

- Multiple file upload
- PDF page, DOCX paragraph/table, XLSX worksheet/cell, and TXT line references
- SHA-256 duplicate detection
- SQLite metadata and extracted text storage
- Case-insensitive or case-sensitive exact phrase search
- Multiple search phrases (one per line)
- All matches returned; no top-10/top-20 truncation
- CSV and Excel export
- Document deletion and search history

## Not yet included

OCR for scanned PDFs, semantic search, Sentence Transformers, Groq explanations,
authentication, cloud object storage, and advanced document preview are future stages.
PDF page references are page-accurate, but extracted PDF text layout can vary.
DOCX references use paragraph/table positions; Excel references use worksheet/cell.

## Requirements

Python 3.11 or 3.12 recommended.

## Windows installation

```powershell
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

## macOS / Linux installation

```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

## Data location

SQLite database: `data/documents.sqlite3`
Original uploaded files: `data/uploads/`

These are local runtime files and are excluded from Git by `.gitignore`.

## Streamlit Community Cloud warning

Do not assume local SQLite files or uploaded files will persist across app
restarts, rebuilds, or redeployments. For a deployed production app, move
document blobs and the database to durable external storage (for example,
managed PostgreSQL plus object storage). Do not store secrets in source code.
If adding Groq later, put the API key in Streamlit secrets and never commit
`.streamlit/secrets.toml`.

## Search behavior

Each non-empty line in the search box is treated as one literal keyword or
phrase. Search is case-insensitive by default. The engine uses escaped regular
expressions and `finditer`, so repeated matches are counted separately.
Overlapping matches are not counted as separate occurrences.
