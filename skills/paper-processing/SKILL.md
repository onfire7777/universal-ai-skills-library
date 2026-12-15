---
name: paper-processing
description: >
  Use when decomposing downloaded academic paper directories, PDFs, or
  supplementary files (.xlsx, .xls, .csv, .tsv, .docx, .doc, .zip) into
  structured text segments, high-resolution figure images, tabular schemas, and
  bounding-box coordinates for provenance tracking and sidecar highlighting. Do
  NOT use for searching literature databases or downloading papers from external
  URLs.
metadata:
  publisher: google
---

# Paper Processing Skill

Decomposes a downloaded paper directory or individual PDF/supplement files into
grounded text segments, layout-preserved tables, cropped figure PNGs, and a
unified `paper_manifest.json` containing normalized `[0, 1]` bounding boxes
(`box: {x, y, width, height}`) and spreadsheet cell coordinates (`_row_index`,
`_cell_coords`) for the Antigravity for Science sidecar viewer.

## Prerequisites

1.  **`uv`**: Read the `uv` skill and follow its Setup instructions to ensure
    `uv` is installed and on `PATH`.

## 1. Decompose a Paper Directory or Single File (`process_paper.py`)

Run `process_paper.py` on a downloaded paper directory (containing PDFs and
supplementary files) or on a single PDF / supplement file:

```bash
uv run <SKILL_DIR>/scripts/process_paper.py \
  --paper_dir /path/to/downloads/<paper_id> \
  --output_dir /path/to/downloads/<paper_id>/processed
```

To process a single PDF or supplement file directly:

```bash
uv run <SKILL_DIR>/scripts/process_paper.py \
  --input_file /path/to/main.pdf \
  --output_dir /path/to/output_dir
```

-   **Always execute `process_paper.py` synchronously in the foreground** and
    wait for the command to finish before proceeding. NEVER run it in the
    background (do not use `&`, `nohup`, or async task waiting), and do not emit
    interim status messages while waiting for processing to complete.
-   **Never open raw `.pdf` files with a file-reading tool.** Read the extracted
    `<pdf_basename>.txt` and page PNGs instead. For a standalone PDF file (e.g.
    downloaded via `paper-finder` or provided in the workspace), run
    `process_paper.py --input_file` on it before using it.
-   **Fake PDFs are set aside automatically:** `process_paper.py` checks every
    `.pdf` for the `%PDF-` header. Files that are really HTML pages (paywall,
    login, CAPTCHA or error pages), empty, or other non-PDF content are renamed
    to `<name>.pdf.html` or `<name>.pdf.not_pdf` and listed in
    `paper_manifest.json` under `pdfs` with an `error` field. Treat such files
    as not downloaded and get the paper from another source.

### Generated Outputs in `--output_dir`

-   **`paper_manifest.json`**: Unified JSON index of all processed PDFs,
    extracted tables, cropped figures, unpacked archives, tabular supplement
    sheets (including `page_number`, normalized `[0, 1]`
    `box: {x, y, width, height}` for every figure and PDF table, and column
    headers / row counts / sample rows for every Excel/CSV sheet). Inspect this
    file using `jq` or `python3` to plan your extraction.
-   **`<pdf_basename>.txt`**: Full extracted text with explicit page markers
    (`--- PAGE <N> START ---` ... `--- PAGE <N> END ---`), inline structured
    table blocks (`<TABLE id="PAGE_N_TABLE_T" page="N" box='...'>`), and figure
    markers (`<IMAGE_M page="N" file="..." box='...'>`).
    -   **If your goal is comprehensive extraction, read the full text in
        chunks; DO NOT rely solely on grep.**
-   **`<pdf_basename>_page<N>.png`**: 150 PPI full-page PNG render for every PDF
    page. Inspect these directly with `view_file` whenever text or complex
    layout is ambiguous. **Always examine PNGs yourself; DO NOT use OCR
    software.**
-   **`<pdf_basename>_img<M>.png`**: 300 PPI cropped PNG for each embedded
    figure, paired with its exact normalized `[0, 1]` `box` on `page_number`.
-   **`<supplement_name>.parsed.txt`**: Clean extracted text and tables for
    `.docx`, `.doc`, `.xml`, and `.tex` supplements.
-   **`unpacked/`**: Automatically extracted contents of any `.zip`, `.tar`, or
    `.tar.gz` supplementary archives.

## 2. Programmatic Tabular Supplement Extraction (`file_parsers.py`)

Never dump large `.xlsx`, `.xls`, `.csv`, or `.tsv` files into prompt context.
First inspect the sheet names, headers, and sample rows in
`paper_manifest.json`, then write a concise PEP 723 script importing
`file_parsers` from `<SKILL_DIR>/scripts` and run it via `uv run`:

```python
# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "office-oxide",
#   "openpyxl",
#   "pandas",
#   "striprtf",
#   "xlrd>=2.0.2",
# ]
# ///
import sys

sys.path.insert(0, "<SKILL_DIR>/scripts")
import file_parsers

sheets = file_parsers.read_tabular_file("/path/to/Table_S1.xlsx")
for sheet in sheets:
  print(sheet.sheet_name, sheet.headers, sheet.total_rows)
  for row in sheet.rows:
    # Each row automatically includes deterministic provenance coordinates:
    #   row["_row_index"]   -> 1-based Excel/CSV row number (e.g., 14)
    #   row["_sheet_name"]  -> Sheet name (e.g., "Kinase_IC50")
    #   row["_cell_coords"] -> Dict mapping column header -> Excel cell (e.g., {"IC50_nM": "D14"})
    pass
```

```bash
uv run /path/to/extract_table.py
```

## 3. Recording Sidecar-Compatible Provenance

When constructing output JSON records for `curator`, populate each record's
`provenance` object using the coordinates produced by `paper-processing` (in
`paper_manifest.json`) so the Antigravity Workbench sidecar can highlight the
exact PDF region or spreadsheet cells:

-   **Publication ID:** Include `paper_id` at the top of every `provenance`
    object.
-   **For PDF Text / PDF Tables:** Set `file_path` to the `.pdf` path,
    `page_number` (1-indexed), `type: "text"`, and `target_text` to the exact
    verbatim substring (or `<TABLE>` `box` from `paper_manifest.json`).
-   **For PDF Figures:** Set `file_path` to the `.pdf` path, `page_number`
    (1-indexed), `type: "image"`, `image_file` to `<base>_img<M>.png`, and copy
    the normalized `[0, 1]` `box`
    (`{"x": ..., "y": ..., "width": ..., "height": ...}`) directly from
    `paper_manifest.json` or the `<IMAGE_M>` tag.
-   **For Tabular Supplements (`.xlsx`, `.csv`, `.tsv`):** Set `file_path` to
    the supplement path, `source_type: "supplement_table"`, and populate
    `table_locator` with `sheet_name` (`row["_sheet_name"]`), `row_index`
    (`row["_row_index"]`), and `cell_coordinates` (`row["_cell_coords"]`).
