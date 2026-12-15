# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unified paper and supplement processor for the paper-processing skill.

Processes a paper directory (from paper-finder) or individual PDF/supplement
files into:
1. Page-delimited text files with inline layout-preserved tables and normalized
   [0, 1] bounding boxes compatible with the Antigravity PDF viewer sidecar.
2. 150 PPI full-page PNG renders and 300 PPI cropped raster figures.
3. Unpacked archive contents and structured tabular inventories (with 1-based
   row numbers and Excel cell coordinates) for .xlsx/.xls/.csv/.tsv/.docx files.
4. A unified `paper_manifest.json` indexing all segments and coordinates for
   deterministic provenance verification and sidecar navigation.
"""

# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "pdfplumber",
#   "pypdfium2",
#   "pandas",
#   "openpyxl",
#   "office-oxide",
#   "striprtf",
#   "xlrd>=2.0.2",
# ]
# ///

from __future__ import annotations

import argparse
import json
import os
import sys
import tarfile
from typing import Any
import zipfile

import file_parsers  # pyrefly: ignore[missing-import]
import pdfplumber
import pdfplumber.pdf
import pypdfium2 as pdfium

_IMG_RESOLUTION_PPI = 300
# Full-page renders exist only for agents to view. At 150 PPI, text and plot
# labels stay legible and PNG encoding is about 3.5x faster than at 300 PPI.
_PAGE_RESOLUTION_PPI = 150

# Real PDFs start with this magic string. The PDF spec allows it to appear
# anywhere in the first 1024 bytes, so search that window rather than only
# checking the first bytes.
_PDF_MAGIC = b"%PDF-"
_PDF_HEADER_SEARCH_BYTES = 1024
_HTML_MARKERS = (b"<!doctype html", b"<html", b"<head", b"<body")


def _detect_non_pdf(path: str) -> tuple[str, str] | None:
  """Checks the PDF header of `path`.

  Args:
    path: Path to a file with a `.pdf` extension.

  Returns:
    None if the file has a `%PDF-` header. Otherwise a `(kind, description)`
    tuple where `kind` is one of "empty", "html" or "unknown".
  """
  with open(path, "rb") as f:
    head = f.read(_PDF_HEADER_SEARCH_BYTES)
  if _PDF_MAGIC in head:
    return None
  if not head.strip():
    return "empty", "empty file"
  if any(marker in head.lower() for marker in _HTML_MARKERS):
    return "html", "HTML page, likely a paywall, login, CAPTCHA or error page"
  return "unknown", f"no %PDF- header; starts with {head[:16]!r}"


def _set_aside_invalid_pdf(path: str, kind: str) -> str:
  """Renames a fake `.pdf` so file-reading tools don't treat it as a PDF.

  Args:
    path: Path to the invalid `.pdf` file.
    kind: The `kind` returned by `_detect_non_pdf`.

  Returns:
    The new path of the file.
  """
  new_path = path + (".html" if kind == "html" else ".not_pdf")
  os.replace(path, new_path)
  return new_path


def _normalize_bbox(
    bbox: tuple[float, float, float, float],
    page_width: float,
    page_height: float,
) -> dict[str, float]:
  """Converts PDF (x0, top, x1, bottom) into normalized [0, 1] PdfBoundingBox."""
  x0, top, x1, bottom = bbox
  w = max(page_width, 1.0)
  h = max(page_height, 1.0)
  return {
      "x": round(max(0.0, min(1.0, x0 / w)), 4),
      "y": round(max(0.0, min(1.0, top / h)), 4),
      "width": round(max(0.0, min(1.0, (x1 - x0) / w)), 4),
      "height": round(max(0.0, min(1.0, (bottom - top) / h)), 4),
  }


def process_pdf_file(input_pdf: str, output_dir: str) -> dict[str, Any]:
  """Processes a single PDF into text, tables, PNGs, and sidecar boxes."""
  base_name = os.path.splitext(os.path.basename(input_pdf))[0]
  output_text_path = os.path.join(output_dir, f"{base_name}.txt")

  manifest_entry: dict[str, Any] = {
      "source_pdf": os.path.abspath(input_pdf),
      "extracted_text_file": os.path.abspath(output_text_path),
      "num_pages": 0,
      "pages": [],
      "figures": [],
      "tables": [],
  }

  problem = _detect_non_pdf(input_pdf)
  if problem is not None:
    kind, description = problem
    renamed = _set_aside_invalid_pdf(input_pdf, kind)
    manifest_entry["extracted_text_file"] = None
    manifest_entry["error"] = f"Not a valid PDF: {description}"
    manifest_entry["renamed_to"] = os.path.abspath(renamed)
    print(
        f"Skipping {input_pdf}: not a valid PDF ({description}). Renamed it to"
        f" {renamed}. Do not open it as a PDF; treat it as not downloaded and"
        " get the paper from another source."
    )
    return manifest_entry

  pdfium_doc = None
  try:
    with pdfplumber.open(input_pdf) as pdf:
      pdfium_doc = pdfium.PdfDocument(input_pdf)
      manifest_entry["num_pages"] = len(pdf.pages)
      all_text = []
      global_img_count = 0

      for i, page in enumerate(pdf.pages):
        page_num = i + 1
        page_w = float(page.width or 612.0)
        page_h = float(page.height or 792.0)
        pdfium_page = pdfium_doc[i]

        # 1. Render full page PNG
        page_img_name = f"{base_name}_page{page_num}.png"
        page_img_path = os.path.join(output_dir, page_img_name)
        img = page.to_image(resolution=_PAGE_RESOLUTION_PPI)
        img.save(page_img_path)

        # 2. Extract embedded raster figures + normalized bounding boxes
        page_elements: list[dict[str, Any]] = []
        for img_obj in page.images:
          if img_obj["width"] < 50 or img_obj["height"] < 50:
            continue

          global_img_count += 1
          img_id = f"IMAGE_{global_img_count}"
          img_name = f"{base_name}_img{global_img_count}.png"
          img_path = os.path.join(output_dir, img_name)

          raw_bbox = (
              float(img_obj["x0"]),
              float(img_obj["top"]),
              float(img_obj["x1"]),
              float(img_obj["bottom"]),
          )
          try:
            page.within_bbox(raw_bbox).to_image(
                resolution=_IMG_RESOLUTION_PPI
            ).save(img_path)
          except (ValueError, OSError):
            continue

          norm_box = _normalize_bbox(raw_bbox, page_w, page_h)
          fig_record = {
              "image_id": img_id,
              "page_number": page_num,
              "image_file": os.path.abspath(img_path),
              "page_file": os.path.abspath(page_img_path),
              "box": norm_box,
          }
          manifest_entry["figures"].append(fig_record)
          page_elements.append({
              "type": "image",
              "y": raw_bbox[1],
              "x": raw_bbox[0],
              "content": (
                  f'\n<{img_id} page="{page_num}" file="{img_name}" '
                  f'page_file="{page_img_name}" '
                  f"box='{json.dumps(norm_box)}'>\n"
              ),
          })

        # 3. Extract structured tables on this page with normalized boxes
        try:
          found_tables = page.find_tables()
        except Exception:
          found_tables = []

        for t_idx, tbl in enumerate(found_tables, start=1):
          tbl_id = f"PAGE_{page_num}_TABLE_{t_idx}"
          raw_tbbox = (
              float(tbl.bbox[0]),
              float(tbl.bbox[1]),
              float(tbl.bbox[2]),
              float(tbl.bbox[3]),
          )
          norm_tbox = _normalize_bbox(raw_tbbox, page_w, page_h)
          extracted_rows = tbl.extract() or []
          clean_rows = []
          for r_idx, r in enumerate(extracted_rows, start=1):
            cells = [
                str(c).replace("\n", " ").strip() if c is not None else ""
                for c in r
            ]
            if any(cells):
              clean_rows.append(f"[Row {r_idx}] " + " | ".join(cells))
          if clean_rows:
            table_block = (
                f'\n<TABLE id="{tbl_id}" page="{page_num}" '
                f"box='{json.dumps(norm_tbox)}'>\n"
                + "\n".join(clean_rows)
                + "\n</TABLE>\n"
            )
            manifest_entry["tables"].append({
                "table_id": tbl_id,
                "page_number": page_num,
                "box": norm_tbox,
                "num_rows": len(clean_rows),
            })
            page_elements.append({
                "type": "table",
                "y": raw_tbbox[1],
                "x": raw_tbbox[0],
                "content": table_block,
            })

        page_elements.sort(key=lambda e: (e["y"], e["x"]))

        # 4. Construct Page Text
        page_text = [f"\n--- PAGE {page_num} START ---\n"]
        text_page = pdfium_page.get_textpage()
        page_text_content = text_page.get_text_range()
        page_text.append(page_text_content)

        for el in page_elements:
          page_text.append(el["content"])

        page_text.append(f"\n--- PAGE {page_num} END ---\n")
        all_text.append("\n".join(page_text))
        all_text.append("\n\f\n")

        manifest_entry["pages"].append({
            "page_number": page_num,
            "width_pt": page_w,
            "height_pt": page_h,
            "page_file": os.path.abspath(page_img_path),
        })
        # pdfplumber keeps each page's parsed objects until the PDF is closed;
        # without this, peak memory grows with the page count.
        page.close()

      with open(output_text_path, "w", encoding="utf-8") as f:
        f.write("\n".join(all_text))

      print(
          f"Processed PDF {os.path.basename(input_pdf)}: "
          f"{len(pdf.pages)} pages, {global_img_count} figures, "
          f"{len(manifest_entry['tables'])} tables -> {output_text_path}"
      )
  except Exception as e:
    manifest_entry["extracted_text_file"] = None
    manifest_entry["error"] = f"Error processing PDF: {e}"
    print(f"Error processing PDF {input_pdf}: {e}")
  finally:
    if pdfium_doc is not None:
      pdfium_doc.close()

  return manifest_entry


def _unpack_archives(source_dir: str, unpack_root: str) -> list[str]:
  """Unpacks .zip or .tar/.tgz archives in source_dir and returns file paths."""
  unpacked_files: list[str] = []
  for root, _, files in os.walk(source_dir):
    if os.path.abspath(root).startswith(os.path.abspath(unpack_root)):
      continue
    for fname in files:
      fpath = os.path.join(root, fname)
      lower = fname.lower()
      if lower.endswith(".zip"):
        dest = os.path.join(unpack_root, os.path.splitext(fname)[0])
        os.makedirs(dest, exist_ok=True)
        try:
          with zipfile.ZipFile(fpath, "r") as z:
            z.extractall(dest)
          for u_root, _, u_files in os.walk(dest):
            for uf in u_files:
              unpacked_files.append(os.path.join(u_root, uf))
        except zipfile.BadZipFile as e:
          print(f"Warning: Bad zip archive {fpath}: {e}")
      elif lower.endswith((".tar.gz", ".tgz", ".tar")):
        dest = os.path.join(unpack_root, os.path.splitext(fname)[0])
        os.makedirs(dest, exist_ok=True)
        try:
          with tarfile.open(fpath, "r:*") as tar:
            tar.extractall(path=dest, filter="data")
          for u_root, _, u_files in os.walk(dest):
            for uf in u_files:
              unpacked_files.append(os.path.join(u_root, uf))
        except tarfile.TarError as e:
          print(f"Warning: Bad tar archive {fpath}: {e}")
  return unpacked_files


def process_supplement_file(
    fpath: str, output_dir: str
) -> dict[str, Any] | None:
  """Processes a single supplement file and returns its manifest entry."""
  fname = os.path.basename(fpath)
  ext = fname.lower().rsplit(".", 1)[-1] if "." in fname else ""

  if file_parsers.is_tabular_file(fname):
    sheets = file_parsers.read_tabular_file(fpath, filename=fname)
    sheet_summaries = []
    for s in sheets:
      sheet_summaries.append({
          "sheet_name": s.sheet_name,
          "header_row_index": s.raw_header_row_index,
          "headers": s.headers,
          "total_rows": s.total_rows,
          "table_notes": s.table_notes,
          "sample_rows": s.sample_rows[:3],
      })
    return {
        "file_path": os.path.abspath(fpath),
        "file_type": "tabular_supplement",
        "extension": ext,
        "num_sheets": len(sheets),
        "sheets": sheet_summaries,
    }

  elif ext in ("docx", "doc", "xml", "tex"):
    try:
      with open(fpath, "rb") as f:
        raw_bytes = f.read()
      extracted = file_parsers.extract_text(fname, raw_bytes)
      out_txt = os.path.join(output_dir, f"{fname}.parsed.txt")
      with open(out_txt, "w", encoding="utf-8") as out_f:
        out_f.write(extracted)
      return {
          "file_path": os.path.abspath(fpath),
          "file_type": "text_supplement",
          "extension": ext,
          "parsed_text_file": os.path.abspath(out_txt),
          "char_length": len(extracted),
      }
    except Exception as e:
      print(f"Error processing text supplement {fpath}: {e}")
      return None

  return None


def process_directory_or_file(
    input_path: str, output_dir: str
) -> dict[str, Any]:
  """Main entry point to process a paper directory or single file."""
  os.makedirs(output_dir, exist_ok=True)
  abs_input = os.path.abspath(input_path)
  is_file = os.path.isfile(abs_input)
  manifest: dict[str, Any] = {
      "input_path": abs_input,
      "output_dir": os.path.abspath(output_dir),
      "pdfs": [],
      "supplements": [],
      "standalone_figures": [],
  }

  if is_file:
    if input_path.lower().endswith(".pdf"):
      manifest["pdfs"].append(process_pdf_file(input_path, output_dir))
    else:
      sup_entry = process_supplement_file(input_path, output_dir)
      if sup_entry:
        manifest["supplements"].append(sup_entry)
  else:
    # Unpack any archives (.zip, .tar.gz) first
    unpack_root = os.path.join(output_dir, "unpacked")
    _unpack_archives(input_path, unpack_root)

    # Scan all files in input_path (and unpacked archives)
    candidate_files: list[str] = []
    for root, _, files in os.walk(input_path):
      # Avoid re-scanning output_dir PNGs/txts except unpacked/
      abs_root = os.path.abspath(root)
      abs_out = os.path.abspath(output_dir)
      if abs_root.startswith(abs_out) and not abs_root.startswith(
          os.path.abspath(unpack_root)
      ):
        continue
      for fname in sorted(files):
        if fname in ("logs.json", "paper_manifest.json"):
          continue
        candidate_files.append(os.path.join(root, fname))

    for fpath in candidate_files:
      lower = fpath.lower()
      if lower.endswith(".pdf"):
        manifest["pdfs"].append(process_pdf_file(fpath, output_dir))
      elif lower.endswith((".png", ".jpg", ".jpeg", ".tif", ".tiff", ".gif")):
        manifest["standalone_figures"].append({
            "image_file": os.path.abspath(fpath),
            "filename": os.path.basename(fpath),
        })
      else:
        sup_entry = process_supplement_file(fpath, output_dir)
        if sup_entry:
          manifest["supplements"].append(sup_entry)

  manifest_path = os.path.join(output_dir, "paper_manifest.json")
  with open(manifest_path, "w", encoding="utf-8") as f:
    json.dump(manifest, f, indent=2)
  print(f"Wrote paper manifest to: {manifest_path}")
  return manifest


def main(argv: list[str] | None = None) -> None:
  parser = argparse.ArgumentParser(
      description=(
          "Decompose a downloaded paper folder or PDF/supplement file into"
          " agent-friendly text, tables, figures, and sidecar provenance"
          " coordinates."
      )
  )
  input_group = parser.add_mutually_exclusive_group(required=True)
  input_group.add_argument(
      "--paper_dir",
      "--paper-dir",
      dest="paper_dir",
      help=(
          "Path to a downloaded paper directory (containing main.pdf and"
          " supplements)."
      ),
  )
  input_group.add_argument(
      "--input_pdf",
      "--input-pdf",
      "--input_file",
      "--input-file",
      dest="input_file",
      help="Path to a single PDF or supplement file to process.",
  )
  parser.add_argument(
      "--output_dir",
      "--output-dir",
      dest="output_dir",
      default=None,
      help="Directory to save processed outputs and paper_manifest.json.",
  )
  args = parser.parse_args(argv)

  target = args.paper_dir or args.input_file
  if not os.path.exists(target):
    raise FileNotFoundError(f"Input path not found: {target}")

  out_dir = args.output_dir
  if not out_dir:
    if os.path.isdir(target):
      out_dir = os.path.join(target, "processed")
    else:
      out_dir = os.path.join(os.path.dirname(target), "processed")

  manifest = process_directory_or_file(target, out_dir)
  if args.input_file and (
      any(entry.get("error") for entry in manifest["pdfs"])
      or (not manifest["pdfs"] and not manifest["supplements"])
  ):
    sys.exit(1)


if __name__ == "__main__":
  main()
