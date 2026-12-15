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

"""Utilities for extracting tables, text, and cell coordinates from supplements."""

from __future__ import annotations

import csv
import dataclasses
import io
import os
import re
from typing import Any, Generator
import xml.etree.ElementTree as ET
import zipfile

import office_oxide  # pyrefly: ignore[missing-import]
import pandas as pd
from striprtf import striprtf


@dataclasses.dataclass
class TabularSheet:
  """Structured tabular data for a single sheet or CSV/TSV table."""

  sheet_name: str
  headers: list[str]
  sample_rows: list[dict[str, Any]]
  total_rows: int
  rows: list[dict[str, Any]]
  raw_header_row_index: int = 1  # 1-based row index of header
  table_notes: str = ''

  def to_dict_list(self) -> list[dict[str, Any]]:
    return self.rows


def is_tabular_file(filename: str) -> bool:
  """Checks whether a filename corresponds to a structured tabular format."""
  ext = filename.lower().rsplit('.', 1)[-1] if '.' in filename else ''
  return ext in ['csv', 'tsv', 'tab', 'xlsx', 'xls', 'xlsm', 'xltx']


def _col_index_to_letter(col_idx: int) -> str:
  """Converts a 0-based column index to an Excel column letter."""
  result = []
  idx = col_idx + 1
  while idx > 0:
    idx, rem = divmod(idx - 1, 26)
    result.append(chr(ord('A') + rem))
  return ''.join(reversed(result))


def _col_name_to_index(col_name: str) -> int:
  index = 0
  for char in col_name.upper():
    index = index * 26 + (ord(char) - ord('A')) + 1
  return index - 1


def _sort_target_key(x: str) -> int | str:
  m = re.search(r'\d+', x)
  return int(m.group()) if m else x


def _decode(*, content: bytes) -> str:
  """Decodes bytes as UTF-8 (optional BOM), then Windows-1252, then Latin-1."""
  for encoding in ('utf-8-sig', 'cp1252'):
    try:
      return content.decode(encoding)
    except UnicodeDecodeError:
      continue
  return content.decode('latin-1')


def _raw_rows_to_tabular_sheet(
    sheet_name: str,
    raw_rows: list[tuple[int, list[str]]],
    max_sample_rows: int = 5,
) -> TabularSheet:
  """Converts a grid of raw string cells into a TabularSheet with provenance."""
  if not raw_rows:
    return TabularSheet(
        sheet_name=sheet_name,
        headers=[],
        sample_rows=[],
        total_rows=0,
        rows=[],
        raw_header_row_index=1,
        table_notes='',
    )

  non_empty_positions = [
      pos
      for pos, (_, row) in enumerate(raw_rows)
      if any(str(c).strip() for c in row)
  ]
  if not non_empty_positions:
    return TabularSheet(
        sheet_name=sheet_name,
        headers=[],
        sample_rows=[],
        total_rows=0,
        rows=[],
        raw_header_row_index=1,
        table_notes='',
    )

  # Detect header row from the first 10 non-empty rows.
  first_few = non_empty_positions[:10]
  best_pos = first_few[0]
  max_populated_cells = -1

  for pos in first_few:
    _, row = raw_rows[pos]
    populated = sum(1 for c in row if str(c).strip())
    if populated > max_populated_cells:
      max_populated_cells = populated
      best_pos = pos

  header_1based_row, header_row = raw_rows[best_pos]

  # Table notes: any text rows before the header row
  notes = []
  for pos in range(best_pos):
    _, r_cells = raw_rows[pos]
    row_text = ' '.join(str(c).strip() for c in r_cells if str(c).strip())
    if row_text:
      notes.append(row_text)
  table_notes = '\n'.join(notes)

  # Clean and deduplicate headers
  raw_headers = [str(c).strip() for c in header_row]
  while raw_headers and not raw_headers[-1]:
    raw_headers.pop()

  seen_headers: dict[str, int] = {}
  headers = []
  for i, h in enumerate(raw_headers):
    h_clean = h if h else f'col_{i+1}'
    if h_clean in seen_headers:
      seen_headers[h_clean] += 1
      headers.append(f'{h_clean}_{seen_headers[h_clean]}')
    else:
      seen_headers[h_clean] = 0
      headers.append(h_clean)

  # Extract rows with deterministic 1-based row_index and cell coordinates
  rows = []
  for pos in range(best_pos + 1, len(raw_rows)):
    orig_row_num, row = raw_rows[pos]
    if not any(str(c).strip() for c in row):
      continue
    row_dict: dict[str, Any] = {
        '_row_index': orig_row_num,
        '_sheet_name': sheet_name,
        '_cell_coords': {},
    }
    has_value = False
    for col_idx, header_name in enumerate(headers):
      val = str(row[col_idx]).strip() if col_idx < len(row) else ''
      row_dict[header_name] = val
      col_letter = _col_index_to_letter(col_idx)
      row_dict['_cell_coords'][header_name] = f'{col_letter}{orig_row_num}'
      if val:
        has_value = True
    if has_value:
      rows.append(row_dict)

  sample_rows = rows[:max_sample_rows]
  return TabularSheet(
      sheet_name=sheet_name,
      headers=headers,
      sample_rows=sample_rows,
      total_rows=len(rows),
      rows=rows,
      raw_header_row_index=header_1based_row,
      table_notes=table_notes,
  )


def parse_xlsx_to_tables(
    content: bytes, max_sample_rows: int = 5
) -> list[TabularSheet]:
  """Extracts structured tables from an XLSX file with 1-based row numbers."""
  tables = []
  try:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
      shared_strings = []
      if 'xl/sharedStrings.xml' in z.namelist():
        root = ET.fromstring(z.read('xl/sharedStrings.xml'))
        namespace = {
            'main': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        }
        for si in root.findall('.//main:si', namespace):
          t_nodes = si.findall('.//main:t', namespace)
          shared_strings.append(
              ''.join([node.text for node in t_nodes if node.text])
          )

      sheet_names = {}
      if 'xl/workbook.xml' in z.namelist():
        root = ET.fromstring(z.read('xl/workbook.xml'))
        namespace = {
            'main': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        }
        for sheet in root.findall('.//main:sheet', namespace):
          name = sheet.get('name')
          r_id = sheet.get(
              '{http://schemas.openxmlformats.org/officeDocument/2006/relatio'
              'nships}id'
          )
          sheet_names[r_id] = name

      target_to_name = {}
      if 'xl/_rels/workbook.xml.rels' in z.namelist():
        root = ET.fromstring(z.read('xl/_rels/workbook.xml.rels'))
        namespace = {
            'rels': (
                'http://schemas.openxmlformats.org/package/2006/relationships'
            )
        }
        for rel in root.findall('.//rels:Relationship', namespace):
          r_id = rel.get('Id')
          target = rel.get('Target')
          if target and target.startswith('worksheets/'):
            target = 'xl/' + target
          if r_id in sheet_names:
            target_to_name[target] = sheet_names[r_id]

      worksheets = [
          n
          for n in z.namelist()
          if n.startswith('xl/worksheets/sheet') and n.endswith('.xml')
      ]
      if not target_to_name:
        target_to_name = {w: f'Sheet {i+1}' for i, w in enumerate(worksheets)}

      for target in sorted(worksheets, key=_sort_target_key):
        sheet_name = target_to_name.get(target, target.split('/')[-1])
        xml_content = z.read(target)
        root = ET.fromstring(xml_content)
        namespace = {
            'main': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
        }

        raw_rows: list[tuple[int, list[str]]] = []
        fallback_row_num = 0
        for row in root.findall('.//main:row', namespace):
          fallback_row_num += 1
          r_attr = row.get('r')
          excel_row_num = (
              int(r_attr) if (r_attr and r_attr.isdigit()) else fallback_row_num
          )
          row_data = {}
          max_col_idx = -1
          for cell in row.findall('./main:c', namespace):
            cell_ref = cell.get('r')
            cell_type = cell.get('t')

            value_element = cell.find('./main:v', namespace)
            inline_string_element = cell.find('./main:is//main:t', namespace)

            val = ''
            if value_element is not None and value_element.text is not None:
              if cell_type == 's' and value_element.text.isdigit():
                idx = int(value_element.text)
                if idx < len(shared_strings):
                  val = shared_strings[idx]
              else:
                val = value_element.text
            elif (
                inline_string_element is not None
                and inline_string_element.text is not None
            ):
              val = inline_string_element.text

            val = val.replace('\n', ' ').strip()

            if cell_ref:
              match = re.search(r'[A-Za-z]+', cell_ref)
              col_letters = match.group() if match else 'A'
              col_idx = _col_name_to_index(col_letters)
            else:
              col_idx = max_col_idx + 1

            # In OOXML worksheet XML, numeric cells omit `t` (`None`) or set
            # `t="n"` (vs. `"s"`/`"str"`/`"inlineStr"` for strings); format with
            # 15-digit precision to strip IEEE-754 float noise without altering
            # string cells.
            if cell_type in (None, 'n') and '.' in val:
              try:
                val = f'{float(val):.15g}'
              except ValueError:
                pass

            row_data[col_idx] = val
            max_col_idx = max(max_col_idx, col_idx)

          if not row_data:
            continue

          row_list = [row_data.get(i, '') for i in range(max_col_idx + 1)]
          raw_rows.append((excel_row_num, row_list))

        tab_sheet = _raw_rows_to_tabular_sheet(
            sheet_name=sheet_name,
            raw_rows=raw_rows,
            max_sample_rows=max_sample_rows,
        )
        tables.append(tab_sheet)

  except (zipfile.BadZipFile, ET.ParseError) as e:
    print(f'Error parsing XLSX to tables: {e}')

  return tables


def parse_csv_to_table(
    content: bytes, filename: str = 'table.csv', max_sample_rows: int = 5
) -> TabularSheet:
  """Extracts a TabularSheet from CSV/TSV bytes with 1-based line numbers."""
  text = _decode(content=content)

  first_few_lines = '\n'.join(text.splitlines()[:10])
  delimiter = ','
  comma_count = first_few_lines.count(delimiter)
  if '\t' in first_few_lines and first_few_lines.count('\t') >= comma_count:
    delimiter = '\t'
  elif ';' in first_few_lines and first_few_lines.count(';') > comma_count:
    delimiter = ';'

  raw_rows: list[tuple[int, list[str]]] = []
  try:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    for idx, row in enumerate(reader, start=1):
      if any(cell.strip() for cell in row):
        raw_rows.append((idx, list(row)))
  except Exception as e:
    print(f'Error reading CSV {filename}: {e}')

  return _raw_rows_to_tabular_sheet(
      sheet_name=os.path.basename(filename),
      raw_rows=raw_rows,
      max_sample_rows=max_sample_rows,
  )


def read_tabular_file(
    fpath_or_bytes: str | bytes,
    filename: str = '',
    max_sample_rows: int = 5,
) -> list[TabularSheet]:
  """Universal reader for tabular files (.xlsx, .csv, .tsv, .xls, .zip)."""
  if isinstance(fpath_or_bytes, str):
    if not filename:
      filename = os.path.basename(fpath_or_bytes)
    try:
      with open(fpath_or_bytes, 'rb') as f:
        content = f.read()
    except Exception as e:
      print(f'Error reading file {fpath_or_bytes}: {e}')
      return []
  else:
    content = fpath_or_bytes

  ext = filename.lower().rsplit('.', 1)[-1] if '.' in filename else 'csv'

  if ext in ['csv', 'tsv', 'tab', 'txt']:
    return [
        parse_csv_to_table(
            content, filename=filename, max_sample_rows=max_sample_rows
        )
    ]
  elif ext in ['xlsx', 'xlsm', 'xltx']:
    return parse_xlsx_to_tables(content, max_sample_rows=max_sample_rows)
  elif ext == 'zip':
    sheets = []
    try:
      with zipfile.ZipFile(io.BytesIO(content)) as z:
        for zname in z.namelist():
          if not zname.endswith('/') and is_tabular_file(zname):
            sub_content = z.read(zname)
            sub_sheets = read_tabular_file(
                sub_content, filename=zname, max_sample_rows=max_sample_rows
            )
            for s in sub_sheets:
              s.sheet_name = f'{zname}::{s.sheet_name}'
            sheets.extend(sub_sheets)
    except Exception as e:
      print(f'Error reading ZIP for tables: {e}')
    return sheets
  elif ext == 'xls' and pd is not None:
    sheets = []
    try:
      excel_file = pd.ExcelFile(io.BytesIO(content))
      for sname in excel_file.sheet_names:
        df = excel_file.parse(sname, header=None)
        if isinstance(df, pd.DataFrame):
          raw_rows = [
              (r_idx + 1, [str(v) if pd.notna(v) else '' for v in row_vals])
              for r_idx, row_vals in enumerate(df.values.tolist())
          ]
          sheets.append(
              _raw_rows_to_tabular_sheet(
                  str(sname), raw_rows, max_sample_rows=max_sample_rows
              )
          )
      return sheets
    except Exception as e:
      print(f'Failed to parse legacy .xls file: {e}')
    return sheets

  return []


def iter_table_rows(
    fpath_or_bytes: str | bytes,
    sheet_name: str | None = None,
    filename: str = '',
) -> Generator[dict[str, Any], None, None]:
  """Yields all rows in a tabular file with _row_index and _cell_coords."""
  tables = read_tabular_file(fpath_or_bytes, filename=filename)
  for table in tables:
    if sheet_name is None or table.sheet_name == sheet_name:
      for row in table.rows:
        yield row


def parse_docx(content: bytes) -> str:
  """Extracts text and tables from a DOCX file in memory."""
  try:
    with zipfile.ZipFile(io.BytesIO(content)) as z:
      if 'word/document.xml' in z.namelist():
        xml_content = z.read('word/document.xml')
        root = ET.fromstring(xml_content)
        namespace = {
            'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main'
        }
        parts = []
        body = root.find('w:body', namespace)
        target_root = body if body is not None else root
        for elem in target_root:
          tag = elem.tag.split('}')[-1]
          if tag == 'p':
            texts = [
                n.text for n in elem.findall('.//w:t', namespace) if n.text
            ]
            if texts:
              parts.append(''.join(texts))
          elif tag == 'tbl':
            parts.append('--- TABLE START ---')
            for r_idx, tr in enumerate(elem.findall('.//w:tr', namespace), 1):
              cells = []
              for tc in tr.findall('.//w:tc', namespace):
                c_text = ''.join(
                    n.text for n in tc.findall('.//w:t', namespace) if n.text
                ).strip()
                if c_text:
                  cells.append(c_text)
              if cells:
                parts.append(f'[Row {r_idx}] ' + ' | '.join(cells))
            parts.append('--- TABLE END ---')
        return '\n'.join(parts)
  except (zipfile.BadZipFile, ET.ParseError) as e:
    print(f'Error parsing DOCX: {e}')
  return ''


def parse_doc(content: bytes) -> str:
  """Extracts text from a legacy .doc file."""
  if content.lstrip().startswith(rb'{\rtf'):
    return striprtf.rtf_to_text(content.decode('latin-1'), errors='ignore')
  return office_oxide.Document.from_bytes(content, 'doc').to_markdown()


def parse_xlsx(content: bytes) -> str:
  """Extracts text from an XLSX file with sheet delimiters and row numbers."""
  tables = parse_xlsx_to_tables(content)
  text_data = []
  for t in tables:
    text_data.append(f'=== Sheet: {t.sheet_name} ===')
    if t.table_notes:
      text_data.append(f'Notes: {t.table_notes}')
    if t.headers:
      cached_header = '[Row #] | ' + ' | '.join(t.headers)
      text_data.append(cached_header)
      for idx, row in enumerate(t.rows):
        if idx > 0 and idx % 50 == 0:
          text_data.append('--- [REPEATING HEADER] ---')
          text_data.append(cached_header)
        r_num = row.get('_row_index', idx + 1)
        text_data.append(
            f'[Row {r_num}] | '
            + ' | '.join(str(row.get(h, '')) for h in t.headers)
        )
    text_data.append('')
  return '\n'.join(text_data)


def extract_text(filename: str, content: bytes) -> str:
  """Extracts plain text from the given file content based on its extension."""
  ext = filename.lower().rsplit('.', 1)[-1] if '.' in filename else ''
  if ext in ['txt', 'fasta', 'csv', 'tsv', 'xml', 'tex']:
    return _decode(content=content)
  elif ext == 'docx':
    return parse_docx(content)
  elif ext == 'doc':
    return parse_doc(content)
  elif ext in ['xlsx', 'xlsm', 'xltx']:
    return parse_xlsx(content)
  return f'Unsupported file extension: .{ext}'
