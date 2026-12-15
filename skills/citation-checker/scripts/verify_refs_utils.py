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

r"""Author and text comparison utilities for citation verification.

Helpers for fuzzy title matching, Unicode transliteration, and author matching.

Core functions:
  - decide_authors_match: Determine if two author lists match.
  - titles_match: Fuzzy title matching via Levenshtein distance.
  - authors_match: High-level author comparison with diagnostics.
  - normalize_text: Strip diacritics, punctuation, and lowercase.
"""

import collections
from collections.abc import Sequence
import re
from typing import Any

from anyascii import anyascii
import text_utils

_ONLY_LETTERS_AND_NUMBERS_PATTERN = re.compile(r'[^A-Za-z0-9 ]+')

_UMLAUT_EXPAND_TABLE = str.maketrans({
    'ä': 'ae',
    'ö': 'oe',
    'ü': 'ue',
    'Ä': 'AE',
    'Ö': 'OE',
    'Ü': 'UE',
})


def _transliterate_to_ascii(text: str) -> str:
  if not text:
    return ''
  return anyascii(text)


def _expand_umlauts(text: str) -> str:
  if not text:
    return ''
  return text.translate(_UMLAUT_EXPAND_TABLE)


normalize_hyphens = text_utils.normalize_hyphens
call_llm = text_utils.call_llm
call_llm_json = text_utils.call_llm_json
extract_json_from_response = text_utils.extract_json_from_response
validate_json_schema = text_utils.validate_json_schema


# ============================================================================
# Text normalization
# ============================================================================
def normalize_text(text: str | None) -> str:
  """Strip diacritics, punctuation, and lowercase.

  Args:
    text: Input string to normalize.

  Returns:
    Normalized lowercase string with diacritics and punctuation removed.
  """
  if not text:
    return ''
  # Normalize Unicode dashes before transliteration so that exotic hyphens
  # (en-dash, em-dash, minus sign, etc.) become ASCII '-' deterministically.
  text = normalize_hyphens(text)
  ascii_text = _transliterate_to_ascii(text)
  stripped = re.sub(r'[^\w\s]', '', ascii_text)
  return stripped.lower().strip()


def _strip(x: Any) -> str:
  """Return stripped string, converting None to empty string."""
  return '' if x is None else str(x).strip()


def both_present(a: Any, b: Any) -> bool:
  """Check that both strings are non-empty after stripping."""
  x, y = _strip(a), _strip(b)
  return bool(x) and bool(y)


def _reduce_to_ascii(s: str) -> str:
  """Reduce a string to lowercase ASCII letters and numbers.

  Transliterates non-ASCII characters to ASCII with `anyascii`, then removes
  punctuation and lowercases.

  Args:
    s: Input string.

  Returns:
    Lowercased ASCII-only string.
  """
  ascii_str = _transliterate_to_ascii(s)
  return _ONLY_LETTERS_AND_NUMBERS_PATTERN.sub('', ascii_str.casefold()).strip()


def check_equality_str_only_letters_and_numbers(x: str, y: str) -> bool:
  """Check equality after stripping accents, punctuation, and casing.

  Tries two normalization strategies:
    1. Standard: strip diacritics (ü→u, ä→a, ö→o).
    2. German expansion: expand umlauts (ü→ue, ä→ae, ö→oe).
  This handles both 'Müller' == 'Muller' and 'Müller' == 'Mueller'.

  Args:
    x: First string to compare.
    y: Second string to compare.

  Returns:
    True if both strings are present and equal after normalization.
  """
  if both_present(x, y):
    x_reduced = _reduce_to_ascii(x)
    y_reduced = _reduce_to_ascii(y)

    if x_reduced == y_reduced:
      return True

    # Fallback: try German umlaut expansion on both sides.
    x_expanded = _reduce_to_ascii(_expand_umlauts(x))
    y_expanded = _reduce_to_ascii(_expand_umlauts(y))
    return x_expanded == y_expanded
  return False


# ============================================================================
# Title matching
# ============================================================================
def edit_distance(s1: str, s2: str) -> int:
  """Compute Levenshtein edit distance between two strings.

  Args:
    s1: First string.
    s2: Second string.

  Returns:
    Integer edit distance.
  """
  if len(s1) < len(s2):
    return edit_distance(s2, s1)
  if len(s2) == 0:
    return len(s1)
  prev_row = range(len(s2) + 1)
  for i, c1 in enumerate(s1):
    curr_row = [i + 1]
    for j, c2 in enumerate(s2):
      insertions = prev_row[j + 1] + 1
      deletions = curr_row[j] + 1
      substitutions = prev_row[j] + (c1 != c2)
      curr_row.append(min(insertions, deletions, substitutions))
    prev_row = curr_row
  return prev_row[-1]


def titles_match(
    extracted_title: str, found_title: str
) -> tuple[bool, int, int]:
  """Fuzzy title match: ignore case, punctuation, diacritics.

  Uses Levenshtein distance with a 15% threshold of the max length.

  Args:
    extracted_title: The title extracted from the reference.
    found_title: The title found in the search results.

  Returns:
    A tuple of (match, distance, threshold).
  """
  norm_ext = normalize_text(extracted_title)
  norm_found = normalize_text(found_title)
  if not norm_ext or not norm_found:
    return False, 0, 0
  # Handle ellipsis (abbreviated titles from search results).
  if norm_found.endswith('\u2026'):
    norm_found = norm_found[:-1].strip()
    norm_ext = norm_ext[: len(norm_found)]
  dist = edit_distance(norm_ext, norm_found)
  threshold = max(len(norm_ext), len(norm_found)) * 15 // 100
  return dist <= threshold, dist, threshold


# ============================================================================
# Void / empty checking
# ============================================================================
def is_entire_dict_void(
    input_dict: dict[str, Any], fields: list[str] | None = None
) -> bool:
  """Check if all values in a dict are void.

  Args:
    input_dict: Dictionary to check.
    fields: Optional list of fields to check. If None, checks all.

  Returns:
    True if all checked values are void.
  """
  if fields is None:
    return all(is_void(u) for u in input_dict.values())
  else:
    return all(is_void(input_dict[f]) for f in fields)


def is_void(u: Any) -> bool:
  """Check if a value is void (None, empty, or 'n/a').

  Args:
    u: A Python str, list, or dict.

  Returns:
    True if the input is void.
  """
  none_strings = ['none', 'n/a', 'n/a.']
  if u is None:
    return True
  elif isinstance(u, str):
    if u.lower().strip() in none_strings:
      return True
    return not bool(u.strip())
  elif isinstance(u, list):
    if bool(u):
      if len(u) == 1:
        if isinstance(u[0], dict):
          return is_entire_dict_void(u[0])
    return not bool(u)
  elif isinstance(u, dict):
    return is_entire_dict_void(u)
  return True


# ============================================================================
# Token F1 score (for organization name comparison)
# ============================================================================
def _f1_score(target: str | None, prediction: str | None) -> float:
  """Compute token-level F1 score between target and prediction.

  Args:
    target: Ground-truth string.
    prediction: Predicted string.

  Returns:
    Float F1 score between 0 and 1.
  """
  if target is None:
    target = ''
  if prediction is None:
    prediction = ''
  if not target.strip() and not prediction.strip():
    return 1.0
  prediction_tokens = prediction.split()
  target_tokens = target.split()
  common = collections.Counter(prediction_tokens) & collections.Counter(
      target_tokens
  )
  num_same = sum(common.values())
  if num_same == 0:
    return 0.0
  precision = 1.0 * num_same / len(prediction_tokens)
  recall = 1.0 * num_same / len(target_tokens)
  f1 = (2 * precision * recall) / (precision + recall + 0.000000001)
  return f1


# ============================================================================
# Name suffix stripping
# ============================================================================
# Generational suffixes, honorifics, and academic titles that should be
# ignored when comparing author names.  These commonly differ between
# the extracted text and database records (e.g. "Bommarito II" vs "Bommarito").
_NAME_SUFFIXES = frozenset({
    'jr',
    'sr',
    'ii',
    'iii',
    'iv',
    'v',
    'phd',
    'md',
    'esq',
})


def _strip_name_suffix(name: str) -> str:
  """Remove trailing generational/academic suffixes from a name.

  Examples:
    'Bommarito II'  -> 'Bommarito'
    'King Jr'       -> 'King'
    'Smith III'     -> 'Smith'
    'van der Berg'  -> 'van der Berg'  (unchanged)

  Args:
    name: Full surname string possibly containing a suffix.

  Returns:
    Name with trailing suffix removed, if any.
  """
  if not name:
    return name
  parts = name.split()
  # Strip suffixes from the end (handle "Smith III" and "Smith, Jr")
  while len(parts) > 1 and parts[-1].rstrip('.,').lower() in _NAME_SUFFIXES:
    parts.pop()
  return ' '.join(parts)


# ============================================================================
# Name normalization
# ============================================================================
def _normalize_name_part(name: str) -> str:
  """Normalize a name part for robust comparison.

  Strips hyphens, periods, diacritics, and lowercases.  This makes
  'Xue-Mei' equivalent to 'Xuemei' and 'Yu–Gang' equivalent to 'Yugang'.

  Args:
    name: A name string (firstname or surname).

  Returns:
    Normalized lowercase string with hyphens, periods, diacritics removed.
  """
  if not name:
    return ''
  # Normalize Unicode dashes to ASCII hyphen before transliteration.
  name = normalize_hyphens(name)
  # Transliterate to ASCII (handles Ł→L, Đ→D, Ø→O, accents, etc.).
  ascii_name = _transliterate_to_ascii(name)
  # Remove hyphens, periods, spaces.
  stripped = re.sub(r'[-.\s]+', '', ascii_name)
  return stripped.lower()


# ============================================================================
# First name matching
# ============================================================================
def get_firstname_chunks(firstnames: str) -> list[str]:
  """Split firstnames into chunks for comparison.

  Examples:
    'Joanne K Rowling' -> ['Joanne', 'K']
    'J.K.' -> ['J', 'K']
    'Hans-Peter' -> ['Hans', 'Peter']

  Args:
    firstnames: A string containing one or more first names.

  Returns:
    A list of name chunks with dots removed.
  """
  # Normalize Unicode dashes so that e.g. 'Hans–Peter' (en-dash) splits
  # the same way as 'Hans-Peter' (ASCII hyphen).
  firstnames = normalize_hyphens(firstnames)
  pattern = r'[\s-]+'
  firstname_chunks = re.split(pattern, firstnames)
  if (
      len(firstname_chunks) == 1
      and firstnames.isupper()
      and (len(firstnames.replace('.', '')) <= 3)
  ):
    firstname_chunks = list(firstnames)
  firstname_chunks = [x.strip().replace('.', '') for x in firstname_chunks]
  firstname_chunks = [x for x in firstname_chunks if x]
  return firstname_chunks


def determine_firstname_chunk_match(chunk_a: str, chunk_b: str) -> bool:
  """Determine if two aligned first name chunks are compatible.

  Handles initial-to-name matching (e.g., 'J' matches 'Joanne'),
  hyphen-normalized matching (e.g., 'Xue-Mei' matches 'Xuemei'),
  and prefix/nickname matching (e.g., 'Alexander' matches 'Alex').

  Args:
    chunk_a: First name chunk.
    chunk_b: Second name chunk.

  Returns:
    True if the chunks are compatible.
  """
  chunk_a = chunk_a.lower()
  chunk_b = chunk_b.lower()
  if len(chunk_a) == 1:
    return chunk_b[0] == chunk_a
  if len(chunk_b) == 1:
    return chunk_a[0] == chunk_b
  # Try exact match first, then normalized match.
  if check_equality_str_only_letters_and_numbers(chunk_a, chunk_b):
    return True
  na = _normalize_name_part(chunk_a)
  nb = _normalize_name_part(chunk_b)
  if na == nb:
    return True
  # Prefix/nickname matching: 'Alex' matches 'Alexander' if the
  # shorter name (>= 3 chars) is a prefix of the longer one.
  if len(na) >= 3 and len(nb) >= 3:
    if na.startswith(nb) or nb.startswith(na):
      return True
  return False


def determine_firstname_match(firstnames_a: str, firstnames_b: str) -> bool:
  """Determine if two first name strings match.

  First checks for simple equality, then does chunk-by-chunk comparison
  to handle initials vs full names (e.g., 'J. K.' matches 'Joanne K').
  If positional matching fails, also tries order-independent matching to
  handle reordered firstnames (e.g., 'Edward J' matches 'J. Edward').

  Args:
    firstnames_a: First author's first names.
    firstnames_b: Second author's first names.

  Returns:
    True if the first names match.
  """
  simple_match = check_equality_str_only_letters_and_numbers(
      firstnames_a, firstnames_b
  )
  if simple_match:
    return True
  firstname_chunks_a = get_firstname_chunks(firstnames_a)
  firstname_chunks_b = get_firstname_chunks(firstnames_b)

  # Positional comparison (original logic).
  chunk_matches_list = []
  for name_a, name_b in zip(
      firstname_chunks_a, firstname_chunks_b, strict=False
  ):
    chunk_matches = determine_firstname_chunk_match(name_a, name_b)
    chunk_matches_list.append(chunk_matches)
  if chunk_matches_list and all(chunk_matches_list):
    return True

  # Order-independent fallback: each chunk in A must match some chunk in B.
  # Handles 'Edward J' vs 'J. Edward' where the order differs.
  if len(firstname_chunks_a) == len(firstname_chunks_b):
    used = set()
    all_matched = True
    for ca in firstname_chunks_a:
      found = False
      for j, cb in enumerate(firstname_chunks_b):
        if j not in used and determine_firstname_chunk_match(ca, cb):
          used.add(j)
          found = True
          break
      if not found:
        all_matched = False
        break
    if all_matched:
      return True

  return False


# ============================================================================
# Person author matching
# ============================================================================
def _surname_matches(name_a: str, name_b: str) -> bool:
  """Check if two surnames match, including hyphen-normalized comparison."""
  if check_equality_str_only_letters_and_numbers(name_a, name_b):
    return True
  return _normalize_name_part(name_a) == _normalize_name_part(name_b)


def _is_person_author_correct(
    author_a: dict[str, Any], author_b: dict[str, Any]
) -> bool:
  """Determine if author_a and author_b match, assuming they are persons.

  Checks surname equality and firstname compatibility. Missing first names
  are not considered a mismatch.  Also handles firstname ↔ surname swaps
  (e.g. 'Gao Junyao' vs 'Junyao Gao' or 'Ji Xie' vs 'Xie Ji').

  Args:
    author_a: First author dict with 'name' and 'firstnames' keys.
    author_b: Second author dict with 'name' and 'firstnames' keys.

  Returns:
    True if both surname and first name are compatible.
  """
  surname_a = _strip_name_suffix((author_a.get('name') or '').strip())
  surname_b = _strip_name_suffix((author_b.get('name') or '').strip())
  firstname_a = _strip_name_suffix((author_a.get('firstnames') or '').strip())
  firstname_b = _strip_name_suffix((author_b.get('firstnames') or '').strip())

  # --- Normal check: surname matches surname, firstname matches firstname ---
  surname_correct = _surname_matches(surname_a, surname_b)
  if surname_correct:
    if not firstname_a or not firstname_b:
      return True
    if determine_firstname_match(firstname_a, firstname_b):
      return True

  # --- Swapped check: a's firstname matches b's surname and vice versa ---
  # Handles cases like 'Gao Junyao' (surname=Gao, first=Junyao) vs
  # 'Junyao Gao' (surname=Gao, first=Junyao) when parsed differently.
  if firstname_a and surname_b and firstname_b and surname_a:
    if _surname_matches(firstname_a, surname_b):
      if _surname_matches(surname_a, firstname_b):
        return True
      if determine_firstname_match(surname_a, firstname_b):
        return True
    if _surname_matches(surname_a, firstname_b):
      if determine_firstname_match(firstname_a, surname_b):
        return True

  # --- Display name equality fallback ---
  # In case surname parts are extracted as parts of the first name, or vice
  # versa, check if the display names are equal (e.g., 'Andreas' 'van Bommel'
  # can be matched with 'Andreas van' 'Bommel')
  if check_equality_str_only_letters_and_numbers(
      f'{firstname_a} {surname_a}',
      f'{firstname_b} {surname_b}',
  ):
    return True

  return False


# Public alias for external callers.
is_person_author_correct = _is_person_author_correct


# ============================================================================
# Organization author matching
# ============================================================================
def _do_organization_authors_match(
    author_list_a: list[dict[str, Any]],
    author_list_b: list[dict[str, Any]],
    similarity_threshold: float = 0.9,
) -> bool:
  """Determine if two author lists match when one contains an organization.

  Args:
    author_list_a: First author list.
    author_list_b: Second author list.
    similarity_threshold: F1 threshold for organization name similarity.

  Returns:
    True if the authors match.
  """
  has_organisation_a = any(
      a['authortype'] == 'organization' for a in author_list_a
  )
  has_organisation_b = any(
      a['authortype'] == 'organization' for a in author_list_b
  )
  assert has_organisation_a or has_organisation_b

  author_list_a_no_org = [
      a for a in author_list_a if a['authortype'] != 'organization'
  ]
  author_list_b_no_org = [
      a for a in author_list_b if a['authortype'] != 'organization'
  ]

  if has_organisation_a and not has_organisation_b:
    if len(author_list_a) == 1:
      return True
    return decide_authors_match(author_list_a_no_org, author_list_b)[0]

  if not has_organisation_a and has_organisation_b:
    if len(author_list_b) == 1:
      return True
    return decide_authors_match(author_list_a, author_list_b_no_org)[0]

  if has_organisation_a and has_organisation_b:
    idx = [a['authortype'] == 'organization' for a in author_list_a].index(True)
    org_name_a = author_list_a[idx]['name']

    idx = [a['authortype'] == 'organization' for a in author_list_b].index(True)
    org_name_b = author_list_b[idx]['name']

    org_similarity = _f1_score(org_name_a, org_name_b)
    remaining_match = decide_authors_match(
        author_list_a_no_org, author_list_b_no_org
    )
    return remaining_match and (org_similarity >= similarity_threshold)

  return True


# ============================================================================
# Main author matching entry point
# ============================================================================
def decide_authors_match(
    predicted_authors: list[dict[str, Any]],
    retrieved_authors: list[dict[str, Any]],
    fraction_threshold_authors_correct: float = 0.9,
) -> tuple[bool, float]:
  """Decide if predicted authors match retrieved authors.

  Handles:
    - Empty author lists.
    - Organization-type authors.
    - Et al. abbreviations treated as wildcards matching any number of
      additional authors in the retrieved list.
    - Full author list comparison with a fraction threshold.
    - Different list lengths: for complete (non-et-al.) lists, compares
      the shorter list against the corresponding positions in the longer
      list.  Unmatched positions in the longer list are counted as
      mismatches (extra or missing authors).

  Args:
    predicted_authors: List of author dicts from the predicted reference. Each
      must have 'name', 'firstnames', and 'authortype' keys.
    retrieved_authors: List of author dicts from the retrieved reference.
    fraction_threshold_authors_correct: Fraction of authors that must match for
      the lists to be considered matching.

  Returns:
    A tuple of (match, mismatch_fraction).  mismatch_fraction is the fraction
    of compared authors that did NOT match (0.0 = perfect, 1.0 = no matches).
  """
  empty_predicted = is_void(predicted_authors)
  empty_retrieved = is_void(retrieved_authors)
  if empty_predicted and empty_retrieved:
    return True, 0.0
  elif empty_predicted and not empty_retrieved:
    return False, 1.0
  elif not empty_predicted and empty_retrieved:
    return False, 1.0

  has_org_predicted = any(
      a['authortype'] == 'organization' for a in predicted_authors
  )
  has_org_retrieved = any(
      a['authortype'] == 'organization' for a in retrieved_authors
  )

  if has_org_predicted or has_org_retrieved:
    match = _do_organization_authors_match(predicted_authors, retrieved_authors)
    return match, 0.0 if match else 1.0

  is_etal_last = predicted_authors[-1]['authortype'] == 'et al.'
  if len(predicted_authors) > 1:
    is_etal_middle = any(
        a['authortype'] == 'et al.' for a in predicted_authors[:-1]
    )
  else:
    is_etal_middle = False

  is_etal_list = is_etal_last or is_etal_middle

  # Case: complete (non-abbreviated) author list.
  if not is_etal_list:
    # Compare positionally; count the longer list to penalise
    # extra / missing authors.
    max_len = max(len(predicted_authors), len(retrieved_authors))

    is_correct = []
    for author_a, author_b in zip(
        predicted_authors, retrieved_authors, strict=False
    ):
      is_correct.append(_is_person_author_correct(author_a, author_b))

    # Authors present in one list but not the other → mismatches.
    n_extra = max_len - len(is_correct)
    total = len(is_correct) + n_extra
    n_correct = sum(is_correct)
    mismatch_fraction = 1.0 - (n_correct / total) if total > 0 else 0.0
    match = n_correct >= (fraction_threshold_authors_correct * total)
    return match, mismatch_fraction

  # Case: abbreviated author list (contains 'et al.').
  # Et al. acts as a wildcard — the retrieved list may have any number
  # of additional authors.  We only compare the named authors.
  is_correct = []
  if is_etal_last:
    # Compare authors before the trailing 'et al.' against the
    # corresponding positions in the retrieved list.
    for author_a, author_b in zip(
        predicted_authors[:-1], retrieved_authors, strict=False
    ):
      is_correct.append(_is_person_author_correct(author_a, author_b))
  elif is_etal_middle:
    # Compare head: authors before 'et al.'
    for author_a, author_b in zip(
        predicted_authors, retrieved_authors, strict=False
    ):
      if author_a['authortype'] == 'et al.':
        break
      is_correct.append(_is_person_author_correct(author_a, author_b))
    # Compare tail: authors after 'et al.' (aligned from the end).
    tail_correct = []
    for author_a, author_b in zip(
        reversed(predicted_authors),
        reversed(retrieved_authors),
        strict=False,
    ):
      if author_a['authortype'] == 'et al.':
        break
      tail_correct.append(_is_person_author_correct(author_a, author_b))
    is_correct.extend(reversed(tail_correct))

  if not is_correct:
    return True, 0.0  # Only 'et al.' entries, no person authors to check.

  n_correct = sum(is_correct)
  total = len(is_correct)
  mismatch_fraction = 1.0 - (n_correct / total) if total > 0 else 0.0
  match = n_correct >= (fraction_threshold_authors_correct * total)
  return match, mismatch_fraction


# ============================================================================
# Author format conversion helpers
# ============================================================================
def _get_author_surname(
    a: dict[str, Any] | list[Any] | tuple[Any, ...] | str,
) -> str:
  """Extract author's surname, falling back to firstname if empty.

  Args:
    a: An author dict, [firstname, surname, authortype] tuple/list, or string.

  Returns:
    The surname string.
  """
  if isinstance(a, (list, tuple)):
    if len(a) > 1 and str(a[1]).strip():
      return str(a[1]).strip()
    return str(a[0]).strip() if len(a) > 0 else ''
  if not isinstance(a, dict):
    parts = str(a).strip().split()
    return parts[-1] if parts else ''
  surname = str(a.get('name') or a.get('surname') or '').strip()
  if not surname:
    firstname = a.get('firstname')
    if firstname:
      return str(firstname).strip()
  return surname


def _get_author_firstname(
    a: dict[str, Any] | list[Any] | tuple[Any, ...] | str,
) -> str:
  """Extract author's first name(s).

  Args:
    a: An author dict, [firstname, surname, authortype] tuple/list, or string.

  Returns:
    The firstname string.
  """
  if isinstance(a, (list, tuple)):
    return str(a[0]).strip() if len(a) > 0 else ''
  if not isinstance(a, dict):
    parts = str(a).strip().split()
    return ' '.join(parts[:-1]) if len(parts) > 1 else ''
  return str(a.get('firstname') or a.get('firstnames') or '').strip()


# Public aliases for external callers.
get_author_surname = _get_author_surname
get_author_firstname = _get_author_firstname


def to_match_format_extracted(
    a: dict[str, Any] | list[Any] | tuple[Any, ...] | str,
) -> dict[str, str]:
  """Convert an extracted author entry to the standard match format.

  The standard match format has keys: 'name' (surname), 'firstnames',
  and 'authortype'.

  Args:
    a: An author dict, [firstname, surname, authortype] tuple/list, or string.

  Returns:
    A dict with 'name', 'firstnames', and 'authortype' keys.
  """
  if isinstance(a, (list, tuple)):
    firstname = str(a[0]).strip() if len(a) > 0 else ''
    surname = str(a[1]).strip() if len(a) > 1 else ''
    authortype = str(a[2]).strip() if len(a) > 2 else 'person'
    if not surname and firstname:
      surname = firstname
      firstname = ''
    if not authortype or authortype not in ('person', 'organization', 'et al.'):
      if 'et al' in surname.lower() or 'et al' in firstname.lower():
        authortype = 'et al.'
      else:
        authortype = 'person'
    return {
        'name': surname,
        'firstnames': firstname,
        'authortype': authortype,
    }
  if not isinstance(a, dict):
    parts = str(a).strip().split()
    surname = parts[-1] if parts else ''
    firstname = ' '.join(parts[:-1]) if len(parts) > 1 else ''
    return {
        'name': surname,
        'firstnames': firstname,
        'authortype': 'person',
    }
  surname = str(a.get('name') or a.get('surname') or '')
  firstname = str(a.get('firstname') or a.get('firstnames') or '')

  if not surname and firstname:
    surname = firstname
    firstname = ''

  authortype = a.get('authortype')
  if not authortype:
    if 'et al' in surname.lower() or 'et al' in firstname.lower():
      authortype = 'et al.'
    else:
      authortype = 'person'
  return {
      'name': surname.strip(),
      'firstnames': firstname.strip(),
      'authortype': authortype,
  }


def to_match_format_found(a: dict[str, Any]) -> dict[str, str]:
  """Convert a found/retrieved author entry to the standard match format.

  Args:
    a: An author dict from Crossref/OpenAlex with 'surname' and 'firstname'
      keys.

  Returns:
    A dict with 'name', 'firstnames', and 'authortype' keys.
  """
  return {
      'name': a.get('surname', '').strip(),
      'firstnames': a.get('firstname', '').strip(),
      'authortype': 'person',
  }


def authors_match(
    extracted_authors: Sequence[dict[str, Any] | str],
    found_authors: Sequence[dict[str, Any]],
) -> tuple[bool, float, set[str], set[str]]:
  """Match authors using the decide_authors_match logic.

  Converts extracted and found author formats to the standard format,
  then delegates to decide_authors_match.

  Args:
    extracted_authors: Authors from the extracted reference.
    found_authors: Authors from the matched work.

  Returns:
    A tuple of (match, mismatch_fraction, missing_surnames, extra_surnames).
    mismatch_fraction is the fraction of compared authors that did not match
    (0.0 = perfect, 1.0 = no matches).
  """
  pred_formatted = [to_match_format_extracted(a) for a in extracted_authors]
  ret_formatted = [to_match_format_found(a) for a in found_authors]

  match, mismatch_fraction = decide_authors_match(pred_formatted, ret_formatted)

  ext_surnames = {
      a['name'].lower() for a in pred_formatted if a['authortype'] == 'person'
  }
  found_surnames = {a['name'].lower() for a in ret_formatted}
  missing = ext_surnames - found_surnames
  extra = found_surnames - ext_surnames

  return match, mismatch_fraction, missing, extra


# ============================================================================
# Other reference field helpers
# ============================================================================
def parse_year(year_str: str | int | None) -> int | None:
  """Parse year from string, handling postfixed letters like '2022a'.

  Args:
    year_str: Year string or int.

  Returns:
    Integer year or None.
  """
  if year_str is None:
    return None
  if isinstance(year_str, int):
    return year_str
  year_str = str(year_str).strip()
  m = re.search(r'^(\d{4})', year_str)
  if m:
    return int(m.group(1))
  return None


BARE_DOI_PAT = re.compile(r'^10\.\d{4,9}/\S+$')


def clean_doi(doi: str | None) -> str:
  """Strip URL and prefix schemes from DOI strings while preserving case.

  Args:
    doi: Raw DOI or DOI URL string.

  Returns:
    Cleaned bare DOI string (or stripped input if no scheme prefix), with
    trailing '/', '.', ',', and ';' removed.
  """
  if not doi:
    return ''
  d = normalize_hyphens(str(doi).strip())
  d = re.sub(r'^doi:\s*', '', d, flags=re.I)
  d = re.sub(r'^https?://(?:dx\.)?doi\.org/', '', d, flags=re.I)
  return d.strip().rstrip('/.,;')


def normalize_doi(doi: str | None) -> str:
  """Normalize DOI: strip schemes and trailing punctuation, then lowercase.

  Args:
    doi: DOI string.

  Returns:
    Normalized lowercase DOI string.
  """
  return clean_doi(doi).lower()


_ARXIV_NEW_PAT = re.compile(r'^(?:arXiv:\s*)?(\d{4}\.\d{4,5})(?:v\d+)?$', re.I)
_ARXIV_OLD_PAT = re.compile(
    r'^(?:arXiv:\s*)?([a-z][a-z0-9-]+)(?:\.([a-z]{2}))?/(\d{7})(?:v\d+)?$',
    re.I,
)
_ARXIV_URL_PAT = re.compile(
    r'^(?:https?://)?(?:www\.|export\.)?arxiv\.org/'
    r'(?:pdf/|abs/|html/|src/)?([^?#]+)',
    re.I,
)
_ARXIV_DOI_PAT = re.compile(r'^10\.48550/arxiv\.(.+?)(?:v\d+)?$', re.I)
NEW_ARXIV_BARE_PAT = re.compile(r'^\d{4}\.\d{4,5}$')


def _canonicalize_bare_arxiv_id(raw: str) -> str | None:
  """Canonicalizes a bare new- or old-style arXiv ID, or returns None."""
  s = raw.strip().rstrip('/.,;')
  m_new = _ARXIV_NEW_PAT.match(s)
  if m_new:
    return m_new.group(1)
  m_old = _ARXIV_OLD_PAT.match(s)
  if m_old:
    archive = m_old.group(1).lower()
    subject = m_old.group(2)
    number = m_old.group(3)
    if subject:
      return f'{archive}.{subject.upper()}/{number}'
    return f'{archive}/{number}'
  return None


def extract_arxiv_id(value: str | None) -> str | None:
  """Extract a canonical bare arXiv ID from a URL, DOI, or ID string.

  Returns a bare arXiv ID without `arXiv:` prefix or version suffix, using
  lowercase archive and uppercase 2-letter subject class for old-style IDs
  (e.g. `'2301.12345'`, `'hep-th/9901001'`, `'math.AG/0601001'`), matching
  `paper-finder`'s `TargetPaper.arxiv` format.

  Args:
    value: Raw URL, DOI, or arXiv identifier string.

  Returns:
    Canonical bare arXiv ID, or None if `value` is not a valid arXiv reference.
  """
  if not value:
    return None
  s = normalize_hyphens(str(value).strip())
  m_doi = _ARXIV_DOI_PAT.match(normalize_doi(s))
  if m_doi:
    return _canonicalize_bare_arxiv_id(m_doi.group(1))
  m_url = _ARXIV_URL_PAT.match(s)
  if m_url:
    path = m_url.group(1).rstrip('/.,;')
    if path.lower().endswith('.pdf'):
      path = path[:-4]
    return _canonicalize_bare_arxiv_id(path)
  return _canonicalize_bare_arxiv_id(s)


def normalize_pages(pages: str) -> str:
  """Normalize page ranges: replace en-dash with hyphen.

  Args:
    pages: Page range string.

  Returns:
    Normalized page range string.
  """
  if not pages:
    return ''
  return normalize_hyphens(str(pages)).strip()


def journal_matches(extracted: str, found: str) -> bool:
  """Fuzzy journal match: substring or abbreviation matching.

  Args:
    extracted: Extracted journal name.
    found: Found journal name.

  Returns:
    True if either is a substring of the other, or if either is empty.
  """
  if not extracted or not found:
    return True
  norm_ext = normalize_text(extracted)
  norm_found = normalize_text(found)
  return norm_ext in norm_found or norm_found in norm_ext


# ============================================================================
# Reference classification helpers
# ============================================================================
def is_paper_reference(ref: dict[str, Any]) -> bool:
  """Determine if reference is a paper.

  Args:
    ref: Reference dict.

  Returns:
    True if the reference appears to be an academic paper.
  """
  if 'guessed_type' in ref:
    return ref.get('guessed_type') == 'paper'

  if not ref.get('title'):
    return False
  authors = ref.get('authors', [])
  if not authors:
    return False
  has_surname = any(_get_author_surname(a) for a in authors)
  if not has_surname:
    return False
  if not ref.get('year'):
    return False
  return True


def get_first_author_name(ref: dict[str, Any]) -> str:
  """Extract first author's full name for search queries.

  Args:
    ref: Reference dict.

  Returns:
    Full name string of the first author.
  """
  authors = ref.get('authors', [])
  if not authors:
    return ''
  a = authors[0]
  is_et_al = (
      (isinstance(a, dict) and a.get('authortype') == 'et al.')
      or (isinstance(a, (list, tuple)) and len(a) > 2 and a[2] == 'et al.')
      or (
          isinstance(a, (list, tuple))
          and len(a) > 1
          and str(a[1]).strip().lower() == 'et al.'
      )
  )
  if is_et_al:
    if len(authors) > 1:
      a = authors[1]
    else:
      return ''

  firstname = _get_author_firstname(a)
  surname = _get_author_surname(a)
  if firstname == surname:
    return firstname.strip()
  return f'{firstname} {surname}'.strip()


def get_first_author_surname(ref: dict[str, Any]) -> str:
  """Extract first author's surname.

  Args:
    ref: Reference dict.

  Returns:
    Surname string of the first author.
  """
  authors = ref.get('authors', [])
  if not authors:
    return ''
  a = authors[0]
  is_et_al = (
      (isinstance(a, dict) and a.get('authortype') == 'et al.')
      or (isinstance(a, (list, tuple)) and len(a) > 2 and a[2] == 'et al.')
      or (
          isinstance(a, (list, tuple))
          and len(a) > 1
          and str(a[1]).strip().lower() == 'et al.'
      )
  )
  if is_et_al:
    if len(authors) > 1:
      a = authors[1]
    else:
      return ''
  return _get_author_surname(a)
