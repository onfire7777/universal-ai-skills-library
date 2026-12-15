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

# /// script
# requires-python = ">=3.10"
# dependencies = [
#   "polite-http>=0.1.4",
#   "pyarrow",
# ]
# ///
"""Query CLI for AlphaFold Kinome pSer/pThr predictions."""

import argparse
import bisect
from collections.abc import Iterable, Sequence
import dataclasses
import json
import math
import os
import pathlib
import re
import sys
from typing import Any, NoReturn
import urllib.parse

from polite_http import http_client
import pyarrow as pa
import pyarrow.compute as _pa_compute
import pyarrow.csv as pv

pc: Any = _pa_compute

API_URL_ENV = 'AF_KINOME_API_URL'
DATA_DIR_ENV = 'AF_KINOME_DATA_DIR'
DEFAULT_API_URL = 'https://alphafold.ebi.ac.uk'
KINASE_METADATA_FILENAME = 'afk_predicted_kinase_metadata.csv'
SCORE_CSV_FILENAME = 'afk_phosphosite_kinase_prediction_score.csv'
MAX_KINASE_TOP_K = 5000
# Upstream AFDB GET /api/kinase-substrates/{acc} protein page limits.
API_SUBSTRATES_DEFAULT_LIMIT = 100
API_SUBSTRATES_MAX_LIMIT = 1000
# Top-N rows returned in `protein -o` stdout preview (~1 KB); out.json keeps
# all matching sites.
PROTEIN_OUTPUT_PREVIEW_LIMIT = 5

CONFIDENCE_TIERS: tuple[str, ...] = (
    'very low',
    'low',
    'medium',
    'high',
    'very high',
)
UNCALIBRATED_TIER = 'uncalibrated'
TIER_RANK: dict[str, int] = {tier: i for i, tier in enumerate(CONFIDENCE_TIERS)}

# Organism-calibrated ETD@10 tier cutoffs (low, medium, high, very high).
ORGANISM_ETD10_CUTOFFS: dict[str, tuple[float, float, float, float]] = {
    'human': (1.25, 1.75, 2.25, 2.75),
    'mouse': (0.95, 1.45, 1.95, 2.50),
    'fruit_fly': (0.55, 0.90, 1.25, 1.65),
    'worm': (0.55, 0.90, 1.30, 1.70),
    'byeast': (0.40, 0.65, 1.05, 1.50),
    'fyeast': (0.35, 0.60, 0.95, 1.35),
}
ORGANISMS: tuple[str, ...] = tuple(ORGANISM_ETD10_CUTOFFS)
TAXID_TO_ORGANISM: dict[int, str] = {
    9606: 'human',
    10090: 'mouse',
    7227: 'fruit_fly',
    6239: 'worm',
    559292: 'byeast',
    284812: 'fyeast',
}

_UNIPROT_PAT = r'(?:[OPQ]\d[A-Z0-9]{3}\d|[A-NR-Z]\d(?:[A-Z][A-Z0-9]{2}\d){1,2})'
_UNIPROT_RE = re.compile(rf'^{_UNIPROT_PAT}(?:-\d+)?$')
_SUBSTRATE_ACCESSION_RE = re.compile(
    rf'^(?:{_UNIPROT_PAT}(?:-\d+)?(?:_[A-Z0-9_]+)?|[NWXY]P_\d+(?:\.\d+)?'
    r'|ENS[A-Z]*P\d+(?:\.\d+)?|[A-Z]{3}\d{5,7}(?:\.\d+)?)$'
)
_SAFE_TOKEN_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]*$')
_SITE_RE = re.compile(
    r'^(?:p(?=(?:ser|thr|tyr|[sty])\d))?([a-z]{1,3})?(\d+)$',
    re.IGNORECASE,
)
_RESIDUE_MAP = {
    'S': 'S',
    'SER': 'S',
    'T': 'T',
    'THR': 'T',
    'Y': 'Y',
    'TYR': 'Y',
}
_KINASE_META_COLUMN_TYPES: dict[str, pa.DataType] = {
    'kinase_accession': pa.string(),
    'kinase_taxid': pa.string(),
    'kinase_name': pa.string(),
    'kinase_group': pa.string(),
    'kinase_family': pa.string(),
}
_SCORE_COLUMN_TYPES: dict[str, pa.DataType] = {
    'substrate_accession': pa.string(),
    'substrate_taxid': pa.string(),
    'unp_residue_number': pa.int64(),
    'unp_residue_name': pa.string(),
    'kinase_scores': pa.string(),
    'site_prediction_confidence': pa.float64(),
    'confidence_classification': pa.string(),
}
_HTTP_CLIENTS: dict[str, http_client.HttpClient] = {}


@dataclasses.dataclass(frozen=True)
class DataSource:
  """Configures either AFDB REST API or local CSV export data access."""

  organism: str = 'human'
  explicit_org: bool = False
  api_url: str | None = None
  data_dir: str | None = None
  client: http_client.HttpClient | None = None

  def __post_init__(self) -> None:
    if not self.explicit_org and self.organism.strip().lower() != 'human':
      object.__setattr__(self, 'explicit_org', True)

  def resolved_api_url(self) -> str | None:
    if self.api_url and self.data_dir:
      raise ValueError('Pass at most one of --api-url and --data-dir.')
    if self.api_url:
      return self.api_url
    if self.data_dir is not None or os.environ.get(DATA_DIR_ENV):
      return None
    return os.environ.get(API_URL_ENV) or DEFAULT_API_URL


@dataclasses.dataclass(frozen=True)
class _KinaseScore:
  acc: str
  gene: str
  family: str
  group: str
  prob: float
  is_afdb_entry: bool | None = None


@dataclasses.dataclass(frozen=True)
class _SiteRecord:
  accession: str
  pos_1idx: int
  residue: str
  etd10: float
  tier: str
  kinases: tuple[_KinaseScore, ...]

  @property
  def site_1idx(self) -> str:
    return f'{self.residue or "?"}{self.pos_1idx}'


@dataclasses.dataclass(frozen=True)
class _SubstrateSites:
  """Loaded substrate site records and panel metadata."""

  organism: str
  data_source: str
  uniprot_id: str
  records: list[_SiteRecord]
  related_records: list[_SiteRecord] = dataclasses.field(default_factory=list)
  kinase_query: str | None = None
  resolved_kinase_acc: str | None = None
  resolved_kinase_gene: str | None = None
  panel_sizes: dict[str, int] = dataclasses.field(default_factory=dict)
  has_uncalibrated: bool = False
  substrate_description: str | None = None
  partial_site_lookup: bool = False

  def panel_tiers(self) -> Iterable[str]:
    """Returns loaded tiers, flagging table-wide uncalibrated rows."""
    if self.has_uncalibrated:
      return (UNCALIBRATED_TIER,)
    return (r.tier for r in self.related_records or self.records)

  def header(self) -> dict[str, Any]:
    """Returns organism, data_source, panel sizes, and tier_cutoffs."""
    out: dict[str, Any] = {
        'organism': self.organism,
        'data_source': self.data_source,
        **self.panel_sizes,
        'tier_cutoffs': _tier_cutoffs(self.organism, self.panel_tiers()),
    }
    if self.substrate_description:
      out['substrate_description'] = self.substrate_description
    return out


def _tier_cutoffs(org: str, tiers: Iterable[str]) -> dict[str, float] | None:
  """Returns organism ETD@10 lower cutoffs, or None if uncalibrated."""
  c = ORGANISM_ETD10_CUTOFFS.get(org)
  if c is None or UNCALIBRATED_TIER in tiers:
    return None
  return dict(zip(CONFIDENCE_TIERS[1:], c, strict=True))


def _validate_organism(organism: str, *, require_builtin: bool = False) -> str:
  org = organism.strip()
  if org.lower() in ORGANISM_ETD10_CUTOFFS:
    org = org.lower()
  if not _SAFE_TOKEN_RE.match(org):
    raise ValueError(f'Invalid organism identifier {organism!r}.')
  if require_builtin and org not in ORGANISM_ETD10_CUTOFFS:
    raise ValueError(
        f'Unsupported organism {organism!r}. Choose from: {list(ORGANISMS)}.'
    )
  return org


def _validate_filters(
    *,
    min_prob: float = 0.0,
    min_etd10: float = 0.0,
    min_tier: str | None = None,
    top_k: int = 10,
) -> None:
  if top_k < 1:
    raise ValueError(f'top_k must be >= 1; got {top_k}.')
  if not math.isfinite(min_prob) or not 0.0 <= min_prob <= 1.0:
    raise ValueError(
        f'min_prob must be in [0.0, 1.0] (e.g. 0.45 for 45%); got {min_prob}.'
    )
  if not math.isfinite(min_etd10) or min_etd10 < 0.0:
    raise ValueError(f'min_etd10 must be >= 0.0; got {min_etd10}.')
  if min_tier is not None and min_tier not in TIER_RANK:
    raise ValueError(
        f'Invalid confidence tier {min_tier!r}. Choose from:'
        f' {list(CONFIDENCE_TIERS)}.'
    )


def _validate_etd10(etd10: float) -> None:
  if not math.isfinite(etd10):
    raise ValueError(f'etd10 must be finite; got {etd10}.')


def confidence_tier_from_etd10(etd10: float, organism: str = 'human') -> str:
  """Maps ETD@10(s) to the organism's 5 calibrated confidence tiers."""
  cutoffs = ORGANISM_ETD10_CUTOFFS[
      _validate_organism(organism, require_builtin=True)
  ]
  _validate_etd10(etd10)
  return CONFIDENCE_TIERS[bisect.bisect_right(cutoffs, etd10)]


def _normalize_tier(raw_tier: object, org: str) -> str:
  """Validates and normalizes an optional confidence_classification value."""
  if not isinstance(raw_tier, str | None):
    raise ValueError(
        f'Invalid confidence_classification {raw_tier!r} for {org!r}.'
    )
  norm = ' '.join(
      (raw_tier or '').lower().replace('_', ' ').replace('-', ' ').split()
  )
  if norm and norm != UNCALIBRATED_TIER and norm not in TIER_RANK:
    raise ValueError(
        f'Invalid confidence_classification {raw_tier!r} for {org!r};'
        f' expected one of {[*CONFIDENCE_TIERS, UNCALIBRATED_TIER]} or empty.'
    )
  return norm


def _resolve_tier(etd10: float, raw_tier: object, org: str) -> str:
  """Resolves confidence tier from classification label or ETD@10 cutoffs."""
  _validate_etd10(etd10)
  norm = _normalize_tier(raw_tier, org)
  if norm:
    return norm
  if org in ORGANISM_ETD10_CUTOFFS:
    return confidence_tier_from_etd10(etd10, org)
  return UNCALIBRATED_TIER


def _check_min_tier_calibrated(
    tiers: Iterable[str], min_tier: str | None
) -> None:
  if min_tier is not None and UNCALIBRATED_TIER in tiers:
    raise ValueError(
        f'--min-tier={min_tier!r} requires calibrated'
        ' confidence_classification values; filter with --min-prob or'
        ' --min-etd10 instead.'
    )


def normalize_base_uniprot(accession: str) -> str:
  """Strips isoform ('-8'), variant ('_VAR_'/'__VAR__'), and '.version' tags."""
  acc = accession.strip().upper()
  if _SUBSTRATE_ACCESSION_RE.match(acc):
    return re.split(r'(?:-\d+|_+VAR_|\.\d+$)', acc, maxsplit=1)[0]
  return acc


def validate_substrate_accession(accession: str | None) -> str:
  """Validates a substrate accession and rejects bare gene symbols."""
  acc = (accession or '').strip().upper()
  if not acc or acc.startswith('LOC') or not _SUBSTRATE_ACCESSION_RE.match(acc):
    raise ValueError(
        f'Invalid substrate accession {accession!r}. Pass a UniProtKB accession'
        ' (e.g. --uniprot O00267); resolve gene symbols first using the'
        ' uniprot-database skill.'
    )
  return acc


def parse_site_arg(site: str | int) -> tuple[str | None, int]:
  """Parses a 1-indexed site token ('T775', 'pThr775', 'S15', or '775')."""
  match = _SITE_RE.match(str(site).strip())
  if not match:
    raise ValueError(
        f'Invalid site format {site!r}. Expected 1-indexed S/T site such as'
        " 'T775', 'S15', or integer '775'."
    )
  raw_res, pos_1idx = match.group(1), int(match.group(2))
  if pos_1idx < 1:
    raise ValueError(
        f'Position must be 1-indexed (>= 1); got {pos_1idx}. Note that'
        ' 0-indexed bulk-table IDs subtract 1 (add 1 for --site).'
    )
  if not raw_res:
    return None, pos_1idx
  expected_res = _RESIDUE_MAP.get(raw_res.upper(), raw_res.upper())
  if expected_res == 'Y':
    raise ValueError(
        f'Site {site!r} is a Tyrosine (pTyr / Y) site. AlphaFold Kinome models'
        ' Serine/Threonine (pSer/pThr) phosphorylation only; abstain on pTyr.'
    )
  if expected_res not in ('S', 'T'):
    raise ValueError(
        f'Unsupported phospho-acceptor residue {raw_res!r} in {site!r}.'
        ' AlphaFold Kinome covers Serine (S) and Threonine (T) sites only.'
    )
  return expected_res, pos_1idx


def passes_site_filters(
    etd10: float,
    tier: str,
    min_etd10: float = 0.0,
    min_tier: str | None = None,
) -> bool:
  """Evaluates explicit ETD@10 and categorical confidence-tier filters."""
  _check_min_tier_calibrated((tier,), min_tier)
  if etd10 < min_etd10:
    return False
  return min_tier is None or TIER_RANK[tier] >= TIER_RANK[min_tier]


def _adjacent_sites(records: Sequence[_SiteRecord], pos: int) -> list[str]:
  """Lists cataloged S/T sites at pos - 1 and pos + 1 on the same protein."""
  adj = sorted(
      (r for r in records if r.pos_1idx in (pos - 1, pos + 1)),
      key=lambda r: r.pos_1idx,
  )
  return list(dict.fromkeys(r.site_1idx for r in adj))


def _format_site_kinase(
    rank_1idx: int, k: _KinaseScore, base_sub: str
) -> dict[str, Any]:
  """Formats one ranked kinase entry for a site."""
  out: dict[str, Any] = {
      'rank_1idx': rank_1idx,
      'kinase_uniprot': k.acc,
      'kinase_gene': k.gene,
      'kinase_family': k.family,
      'kinase_group': k.group,
      'prob': round(k.prob, 4),
      'is_cis_autophosphorylation': normalize_base_uniprot(k.acc) == base_sub,
  }
  if k.is_afdb_entry is not None:
    out['is_afdb_entry'] = k.is_afdb_entry
  return out


def _find_site_kinase(
    kinases: Sequence[_KinaseScore],
    resolved_acc: str | None,
    query: str,
    base_sub: str,
) -> dict[str, Any] | None:
  """Finds a named kinase's 1-indexed rank and probability on one site."""
  if resolved_acc is not None:
    target = resolved_acc.upper()
    for rank, k in enumerate(kinases, start=1):
      if k.acc.upper() == target:
        return _format_site_kinase(rank, k, base_sub)
    return None
  upper = query.upper()
  for rank, k in enumerate(kinases, start=1):
    if k.acc.upper() == upper:
      return _format_site_kinase(rank, k, base_sub)
  gene_hits = [
      (rank, k)
      for rank, k in enumerate(kinases, start=1)
      if k.gene.upper() == upper
  ]
  if len({k.acc.upper() for _, k in gene_hits}) > 1:
    raise ValueError(
        f'Ambiguous kinase gene name {query!r}; pass its UniProtKB accession.'
    )
  if gene_hits:
    rank, k = gene_hits[0]
    return _format_site_kinase(rank, k, base_sub)
  return None


def _raise_unscored_kinase(loaded: _SubstrateSites, target: str) -> NoReturn:
  """Raises LookupError when a queried kinase is absent from site scores."""
  label = (
      f'{loaded.resolved_kinase_acc!r} ({loaded.resolved_kinase_gene})'
      if loaded.resolved_kinase_acc
      else f'{loaded.kinase_query!r}'
  )
  raise LookupError(
      f'Kinase {label} is not scored on {target} ({loaded.organism}).'
  )


def _panel_size_fields(
    table: pa.Table, kin_meta: dict[str, tuple[str, str, str]], org: str
) -> tuple[dict[str, int], bool]:
  """Returns panel counts (for custom/uncalibrated CSVs) and uncalibrated flag."""
  has_uncal = any(
      _resolve_tier(0.0, c, org) == UNCALIBRATED_TIER
      for c in pc.unique(table['confidence_classification']).to_pylist()
  )
  if org in ORGANISM_ETD10_CUTOFFS and not has_uncal:
    return {}, False
  subs = pc.utf8_upper(pc.utf8_trim_whitespace(table['substrate_accession']))
  return (
      {
          'panel_kinases_count': len(kin_meta),
          'panel_substrates_count': sum(
              1 for s in pc.unique(subs).to_pylist() if s
          ),
          'panel_sites_count': table.num_rows,
      },
      has_uncal,
  )


def _format_kinase_hit(
    acc: str,
    res: str,
    pos: int,
    prob_k: float,
    etd10: float,
    tier: str,
    p_top1: float | None,
    top1_gene: str | None,
    k_acc: str,
    *,
    substrate_description: str | None = None,
    is_afdb_entry: bool | None = None,
) -> dict[str, Any]:
  """Formats one ranked substrate site hit for a kinase query."""
  out: dict[str, Any] = {
      'uniprot_id': acc,
      'site_1idx': f'{res or "?"}{pos}',
      'pos_1idx': pos,
      'prob_kinase': round(prob_k, 4),
      'etd10': round(etd10, 3),
      'confidence_tier': tier,
      'p_top1': round(p_top1, 4) if p_top1 is not None else None,
      'top1_kinase_gene': top1_gene,
      'is_cis_autophosphorylation': (
          normalize_base_uniprot(k_acc) == normalize_base_uniprot(acc)
      ),
  }
  if substrate_description:
    out['substrate_description'] = substrate_description
  if is_afdb_entry is not None:
    out['is_afdb_entry'] = is_afdb_entry
  return out


def _resolve_taxid_org(
    taxid_val: str | int | None,
    requested_org: str,
    source_label: str,
    allow_auto_detect: bool = False,
    *,
    allow_custom: bool = False,
) -> str:
  """Validates a TaxID against supported or custom local organisms."""
  org = _validate_organism(requested_org, require_builtin=not allow_custom)
  if taxid_val is None or str(taxid_val).strip() == '':
    return org
  try:
    taxid_int = int(str(taxid_val).strip())
    if taxid_int <= 0:
      raise ValueError
  except ValueError as exc:
    raise ValueError(f'Invalid taxid {taxid_val!r} in {source_label}.') from exc
  if org not in ORGANISM_ETD10_CUTOFFS:
    return org
  mapped = TAXID_TO_ORGANISM.get(taxid_int)
  if mapped is None:
    raise ValueError(
        f'Unsupported organism taxid {taxid_int} in {source_label}; supported'
        f' organisms: {list(ORGANISMS)} (pass --organism <name> for custom'
        ' local CSV exports).'
    )
  if mapped != org and not allow_auto_detect:
    raise ValueError(
        f'Organism mismatch in {source_label}: data contains {mapped!r} (taxid'
        f' {taxid_int}), expected {org!r}.'
    )
  return mapped


def _select_substrate_sites(
    records: list[_SiteRecord],
    uid: str,
    org: str,
    pos_hint: int | None = None,
    *,
    n_substrates: int | None = None,
    explicit_org: bool = False,
) -> list[_SiteRecord]:
  """Selects exact-accession sites and hints when sites exist on isoforms."""
  exact = [r for r in records if r.accession.upper() == uid]
  if exact:
    if pos_hint is not None and not any(r.pos_1idx == pos_hint for r in exact):
      iso = sorted(
          {r.accession for r in records if r.pos_1idx == pos_hint} - {uid}
      )
      if iso:
        raise LookupError(
            f'1-indexed position {pos_hint} not found on {uid} ({org}), but'
            f' exists on isoform(s) {iso} (pass --uniprot {iso[0]}).'
        )
    return exact
  related = sorted({r.accession for r in records if r.accession})
  if related:
    raise LookupError(
        f'Accession {uid!r} not found in {org!r} AlphaFold Kinome predictions;'
        f' available canonical/isoform accession(s): {related} (verify isoform'
        f' coordinates and pass --uniprot {related[0]}).'
    )
  scope = f' ({n_substrates} substrates)' if n_substrates is not None else ''
  org_hint = ''
  if not explicit_org and org == 'human':
    org_hint = (
        f', or pass --organism ({", ".join(ORGANISMS)}) if querying a non-human'
        ' protein'
    )
  raise LookupError(
      f'Accession {uid!r} not found in {org!r} AlphaFold Kinome predictions'
      f'{scope}. Verify the accession has cataloged S/T sites (resolve gene'
      f' symbols via uniprot-database){org_hint}.'
  )


def resolve_export_path(
    organism: str, filename: str, data_dir: str | None = None
) -> str:
  """Resolves an AFDB export CSV (or .csv.gz) path for an organism."""
  org = _validate_organism(organism)
  base_dir = data_dir if data_dir is not None else os.environ.get(DATA_DIR_ENV)
  roots = (
      [pathlib.Path(base_dir).expanduser()]
      if base_dir
      else [
          pathlib.Path.cwd() / 'data' / 'alphafold_kinome',
          pathlib.Path('~/.cache/alphafold_kinome').expanduser(),
      ]
  )

  for root in roots:
    stems = [root / org / filename, root / f'{org}_{filename}']
    if base_dir and not (root / org).is_dir():
      stems.append(root / filename)
    for stem in stems:
      for ext in ('', '.gz'):
        cand = pathlib.Path(f'{stem}{ext}')
        if cand.is_file():
          return str(cand)

  hint = (
      f'Pass --api-url (${API_URL_ENV}) or set'
      if org in ORGANISM_ETD10_CUTOFFS
      else f'(built-in organisms: {list(ORGANISMS)}). Set'
  )
  raise FileNotFoundError(
      f'Could not locate {filename!r} for organism {org!r}. {hint} --data-dir'
      f' (${DATA_DIR_ENV}) to the directory containing the AlphaFold Kinome'
      ' AFDB export CSV files.'
  )


def _load_kinase_metadata(
    org: str, data_dir: str | None
) -> dict[str, tuple[str, str, str]]:
  """Loads afk_predicted_kinase_metadata.csv -> {acc: (name, family, group)}."""
  path = resolve_export_path(org, KINASE_METADATA_FILENAME, data_dir)
  opts = pv.ConvertOptions(
      include_columns=tuple(_KINASE_META_COLUMN_TYPES),
      column_types=_KINASE_META_COLUMN_TYPES,
  )
  rows = pv.read_csv(path, convert_options=opts).to_pylist()
  for taxid in dict.fromkeys(r.get('kinase_taxid') for r in rows):
    _resolve_taxid_org(taxid, org, path, allow_custom=True)
  meta: dict[str, tuple[str, str, str]] = {}
  for row in rows:
    acc = (row.get('kinase_accession') or '').strip()
    if not acc:
      continue
    meta[acc] = (
        (row.get('kinase_name') or '').strip() or acc,
        (row.get('kinase_family') or '').strip() or 'Unknown',
        (row.get('kinase_group') or '').strip() or 'Unknown',
    )
  return meta


def _load_score_table(org: str, data_dir: str | None) -> tuple[str, pa.Table]:
  """Loads resolved export dir and afk_phosphosite_kinase_prediction_score.csv."""
  path = resolve_export_path(org, SCORE_CSV_FILENAME, data_dir)
  opts = pv.ConvertOptions(
      include_columns=tuple(_SCORE_COLUMN_TYPES),
      column_types=_SCORE_COLUMN_TYPES,
  )
  table = pv.read_csv(path, convert_options=opts)
  if table.num_rows > 0:
    etd_col = table['site_prediction_confidence']
    if etd_col.null_count > 0 or not pc.all(pc.is_finite(etd_col)).as_py():
      raise ValueError(
          f'Malformed AFDB CSV score row in {path}:'
          ' site_prediction_confidence must be finite.'
      )
    for taxid in pc.unique(table['substrate_taxid']).to_pylist():
      _resolve_taxid_org(taxid, org, path, allow_custom=True)
  return str(pathlib.Path(path).resolve().parent), table


def _opt_str(val: Any) -> str | None:
  """Returns stripped non-empty string or None."""
  return val.strip() or None if isinstance(val, str) else None


def _norm_taxid(val: Any) -> Any:
  """Returns val if non-empty, or None for None / whitespace-only strings."""
  if val is None or (isinstance(val, str) and not val.strip()):
    return None
  return val


def _make_http_client(
    api_url: str, client: http_client.HttpClient | None
) -> tuple[str, http_client.HttpClient]:
  """Validates an HTTP(S) AFDB API root URL and returns a rate-limited client."""
  root = api_url.strip().rstrip('/').removesuffix('/api')
  parsed = urllib.parse.urlparse(root)
  if (
      parsed.scheme not in ('https', 'http')
      or not parsed.netloc
      or parsed.username is not None
      or parsed.password is not None
      or parsed.params
      or ';' in parsed.netloc
      or ';' in parsed.path
      or parsed.query
      or parsed.fragment
  ):
    raise ValueError(
        'Invalid --api-url; expected an http(s) base URL without credentials,'
        ' params, query, or fragment (such as https://alphafold.ebi.ac.uk).'
    )
  base_url = f'{root}/'
  if client is not None:
    return base_url, client
  if base_url not in _HTTP_CLIENTS:
    _HTTP_CLIENTS[base_url] = http_client.HttpClient(base_url, qps=1.0)
  return base_url, _HTTP_CLIENTS[base_url]


def _resolve_export_kinase(
    kin_meta: dict[str, tuple[str, str, str]] | None, org: str, query: str
) -> tuple[str, tuple[str, str, str]]:
  """Validates a kinase token and resolves it against CSV metadata if given."""
  cleaned = query.strip()
  if not cleaned or not _SAFE_TOKEN_RE.match(cleaned):
    raise ValueError(f'Invalid kinase identifier {query!r}.')
  if kin_meta is None:
    return cleaned, (cleaned, 'Unknown', 'Unknown')
  upper = cleaned.upper()
  for acc, info in kin_meta.items():
    if acc.upper() == upper:
      return acc, info
  gene_matches = [
      (acc, info) for acc, info in kin_meta.items() if info[0].upper() == upper
  ]
  if len(gene_matches) > 1:
    accs = [acc for acc, _ in gene_matches]
    raise ValueError(
        f'Ambiguous kinase gene name {query!r} matches {accs}; pass a UniProtKB'
        ' accession.'
    )
  if gene_matches:
    return gene_matches[0]
  raise LookupError(
      f'Kinase {query!r} not found in {org!r} Ser/Thr kinase panel'
      f' ({len(kin_meta)} kinases).'
  )


def _load_substrate_sites(
    uid: str,
    src: DataSource,
    pos_hint: int | None = None,
    *,
    kinase: str | None = None,
    min_tier: str | None = None,
) -> _SubstrateSites:
  """Loads substrate sites from either the AFDB REST API or export CSVs."""
  api_url = src.resolved_api_url()
  org = _validate_organism(src.organism, require_builtin=bool(api_url))
  uid = (
      validate_substrate_accession(uid)
      if org in ORGANISM_ETD10_CUTOFFS
      else (uid or '').strip().upper()
  )
  if not _SAFE_TOKEN_RE.match(uid):
    raise ValueError(f'Invalid substrate accession {uid!r}.')
  k_query: str | None = None
  if kinase is not None:
    k_query, _ = _resolve_export_kinase(None, org, kinase)

  if api_url:
    base_url, http = _make_http_client(api_url, src.client)
    encoded = urllib.parse.quote(uid, safe='')
    path = f'api/kinase-annotations/{encoded}'
    if pos_hint is not None:
      urls = (f'{path}?residue={pos_hint}', path)
    elif min_tier is not None and min_tier != CONFIDENCE_TIERS[0]:
      tier_q = urllib.parse.quote(min_tier, safe='')
      urls = (f'{path}?confidence_threshold={tier_q}', path)
    else:
      urls = (path,)
    data: Any = None
    partial = False
    last_404: http_client.HttpError | None = None
    for url in urls:
      try:
        envelope = http.fetch_json(url)
      except http_client.HttpError as exc:
        if exc.status_code != 404:
          raise
        data = None
        last_404 = exc
        continue
      if not isinstance(envelope, dict):
        raise ValueError(
            f'Unexpected AFDB API payload type {type(envelope).__name__} for'
            f' {uid!r}.'
        )
      data = envelope.get('results')
      if not isinstance(data, list):
        raise ValueError(
            f'Malformed AFDB API kinase-annotations payload for {uid!r}.'
        )
      if data:
        partial = url != path
        break
    if data is None:
      raise LookupError(
          f'UniProt accession {uid!r} not found in AFDB API ({base_url}).'
      ) from last_404
    if not data:
      raise LookupError(
          f'No AlphaFold Kinome sites returned for {uid!r} from AFDB API.'
      )
    try:
      taxid = next(
          (
              norm_id
              for e in data
              if (norm_id := _norm_taxid(e.get('substrate_taxid'))) is not None
          ),
          None,
      )
      if taxid is None:
        for e in data:
          for k in e.get('kinases') or []:
            if (norm_id := _norm_taxid(k.get('kinase_taxid'))) is not None:
              taxid = norm_id
              break
          if taxid is not None:
            break
      sub_desc = next(
          (s for e in data if (s := _opt_str(e.get('substrate_description')))),
          None,
      )
    except (AttributeError, TypeError) as exc:
      raise ValueError(f'Malformed AFDB API site payload: {exc}') from exc
    org = _resolve_taxid_org(taxid, org, base_url, not src.explicit_org)
    try:
      records = []
      for entry in data:
        acc = str(entry.get('substrate_accession') or uid).strip()
        pos = int(entry['unp_residue_number'])
        etd10 = float(entry['site_prediction_confidence'])
        k_scores: list[_KinaseScore] = []
        for k in entry.get('kinases') or []:
          k_acc_str = _opt_str(k['kinase_accession'])
          if not k_acc_str:
            raise ValueError('kinase_accession must be a non-empty string.')
          score = float(k['score'])
          if not math.isfinite(score):
            raise ValueError('kinase score must be finite.')
          k_afdb = k.get('is_afdb_entry')
          k_scores.append(
              _KinaseScore(
                  k_acc_str,
                  _opt_str(k.get('kinase_name')) or k_acc_str,
                  _opt_str(k.get('kinase_family')) or 'Unknown',
                  _opt_str(k.get('kinase_group')) or 'Unknown',
                  score,
                  is_afdb_entry=k_afdb if isinstance(k_afdb, bool) else None,
              )
          )
        k_scores.sort(key=lambda ks: ks.prob, reverse=True)
        records.append(
            _SiteRecord(
                acc,
                pos,
                str(entry.get('unp_residue_name') or '').strip().upper(),
                etd10,
                _resolve_tier(
                    etd10, entry.get('confidence_classification'), org
                ),
                tuple(k_scores),
            )
        )
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
      raise ValueError(f'Malformed AFDB API site payload: {exc}') from exc
    return _SubstrateSites(
        organism=org,
        data_source=base_url.rstrip('/'),
        uniprot_id=uid,
        records=_select_substrate_sites(
            records, uid, org, pos_hint, explicit_org=src.explicit_org
        ),
        related_records=records,
        kinase_query=k_query,
        substrate_description=sub_desc,
        partial_site_lookup=partial,
    )

  kin_meta = _load_kinase_metadata(org, src.data_dir)
  k_acc: str | None = None
  k_gene: str | None = None
  if k_query is not None:
    k_acc, (k_gene, _, _) = _resolve_export_kinase(kin_meta, org, k_query)
  source_loc, table = _load_score_table(org, src.data_dir)
  panel_sizes, has_uncal = _panel_size_fields(table, kin_meta, org)
  base = normalize_base_uniprot(uid)
  col = pc.utf8_upper(pc.utf8_trim_whitespace(table['substrate_accession']))
  sub_tbl = table.filter(
      pc.or_(
          pc.or_(pc.equal(col, uid), pc.equal(col, base)),
          pc.or_(
              pc.starts_with(col, f'{base}-'),
              pc.starts_with(col, f'{base}.'),
          ),
      )
      if _SUBSTRATE_ACCESSION_RE.match(uid)
      else pc.equal(col, uid)
  )
  records = []
  try:
    for row in sub_tbl.to_pylist():
      acc = (row['substrate_accession'] or '').strip()
      pos = int(row['unp_residue_number'])
      etd10 = float(row['site_prediction_confidence'])
      scores = sorted(
          json.loads(row['kinase_scores']).items(),
          key=lambda kv: (-float(kv[1]), kv[0]),
      )
      kinases = tuple(
          _KinaseScore(
              ka,
              *kin_meta.get(ka, (ka, 'Unknown', 'Unknown')),
              float(p),
          )
          for ka, p in scores
      )
      records.append(
          _SiteRecord(
              acc,
              pos,
              (row['unp_residue_name'] or '').strip().upper(),
              etd10,
              _resolve_tier(etd10, row.get('confidence_classification'), org),
              kinases,
          )
      )
  except (KeyError, TypeError, ValueError) as exc:
    raise ValueError(f'Malformed AFDB CSV score row: {exc}') from exc
  n_subs = panel_sizes.get('panel_substrates_count')
  if not any(r.accession for r in records) and n_subs is None:
    n_subs = sum(1 for s in pc.unique(col).to_pylist() if s)
  return _SubstrateSites(
      organism=org,
      data_source=source_loc,
      uniprot_id=uid,
      records=_select_substrate_sites(
          records,
          uid,
          org,
          pos_hint,
          n_substrates=n_subs,
          explicit_org=src.explicit_org,
      ),
      related_records=records,
      kinase_query=k_query,
      resolved_kinase_acc=k_acc,
      resolved_kinase_gene=k_gene,
      panel_sizes=panel_sizes,
      has_uncalibrated=has_uncal,
  )


def _missing_site_message(loaded: _SubstrateSites, pos: int) -> str:
  """Builds an actionable isoform or neighbor message for a missing position."""
  iso = sorted(
      {r.accession for r in loaded.related_records if r.pos_1idx == pos}
      - {loaded.uniprot_id}
  )
  if iso:
    return (
        f'1-indexed position {pos} not found on {loaded.uniprot_id}'
        f' ({loaded.organism}), but exists on isoform(s) {iso} (pass --uniprot'
        f' {iso[0]}).'
    )
  neighbors = _adjacent_sites(loaded.records, pos)
  if neighbors:
    return (
        f'1-indexed position {pos} not found on {loaded.uniprot_id}'
        f' ({loaded.organism}); candidate neighboring site(s) {neighbors}'
        ' exist, but verify UniProt sequence numbering before substituting'
        ' (offsets may reflect initiator-Met removal, another isoform, or'
        ' 0-indexed bulk table IDs).'
    )
  avail = [
      r.site_1idx for r in sorted(loaded.records, key=lambda x: x.pos_1idx)[:15]
  ]
  return (
      f'1-indexed position {pos} not found on {loaded.uniprot_id}'
      f' ({loaded.organism}). Available 1-indexed S/T sites (first 15):'
      f' {avail}.'
  )


def _format_matched_site(
    loaded: _SubstrateSites,
    chosen: _SiteRecord,
    expected_res: str | None,
    *,
    top_k: int,
) -> tuple[dict[str, Any], bool]:
  """Validates residue/scores and formats one matched site dictionary."""
  pos = chosen.pos_1idx
  if expected_res and chosen.residue and expected_res != chosen.residue:
    raise ValueError(
        f'Residue mismatch at {chosen.accession} position {pos}: requested'
        f' {expected_res}{pos}, but data has {chosen.residue}{pos}. Check the'
        ' UniProt sequence and numbering; if the position is right, re-run'
        f' with --site {pos}.'
    )
  if not chosen.kinases:
    raise ValueError(
        f'Site {chosen.accession} {chosen.site_1idx} has no kinase scores.'
    )
  p_top1 = chosen.kinases[0].prob
  p_top2 = chosen.kinases[1].prob if len(chosen.kinases) >= 2 else None
  base_sub = normalize_base_uniprot(chosen.accession)
  site_dict: dict[str, Any] = {
      'uniprot_id': chosen.accession,
      'site_1idx': chosen.site_1idx,
      'pos_1idx': pos,
      **(
          {}
          if loaded.partial_site_lookup
          else {'adjacent_sites': _adjacent_sites(loaded.records, pos)}
      ),
      'etd10': round(chosen.etd10, 3),
      'confidence_tier': chosen.tier,
      'p_top1': round(p_top1, 4),
      'p_top2': round(p_top2, 4) if p_top2 is not None else None,
  }
  found_kinase = False
  if loaded.kinase_query is not None:
    qk = _find_site_kinase(
        chosen.kinases,
        loaded.resolved_kinase_acc,
        loaded.kinase_query,
        base_sub,
    )
    site_dict['queried_kinase'] = qk
    found_kinase = qk is not None
  site_dict['top_kinases'] = [
      _format_site_kinase(rank, k, base_sub)
      for rank, k in enumerate(chosen.kinases[:top_k], start=1)
  ]
  return site_dict, found_kinase


def query_site(
    uniprot_id: str,
    site: str | int,
    *,
    top_k: int = 10,
    kinase: str | None = None,
    src: DataSource = DataSource(),
) -> dict[str, Any]:
  """Returns calibrated ETD@10 trust metrics and top-k kinases for one site."""
  _validate_filters(top_k=top_k)
  expected_res, pos = parse_site_arg(site)
  loaded = _load_substrate_sites(uniprot_id, src, pos_hint=pos, kinase=kinase)
  matches = [r for r in loaded.records if r.pos_1idx == pos]
  if not matches:
    raise LookupError(_missing_site_message(loaded, pos))
  site_dict, found_kinase = _format_matched_site(
      loaded, matches[0], expected_res, top_k=top_k
  )
  if loaded.kinase_query is not None and not found_kinase:
    _raise_unscored_kinase(
        loaded, f'{site_dict["uniprot_id"]} {site_dict["site_1idx"]}'
    )
  return {**loaded.header(), **site_dict}


def query_sites(
    uniprot_id: str,
    sites: Sequence[str | int],
    *,
    top_k: int = 10,
    kinase: str | None = None,
    src: DataSource = DataSource(),
) -> dict[str, Any]:
  """Queries several 1-indexed sites on one protein in a single load."""
  _validate_filters(top_k=top_k)
  if not sites:
    raise ValueError('Pass at least one 1-indexed S/T site.')
  parsed: list[tuple[str, str | None, int]] = []
  missing_out: list[dict[str, Any]] = []
  seen_invalid_sites: set[tuple[str, int]] = set()
  first_err: ValueError | None = None
  for tok in (str(raw).strip() for raw in sites):
    try:
      parsed.append((tok, *parse_site_arg(tok)))
    except ValueError as exc:
      m = _SITE_RE.match(tok)
      pos_i = int(m.group(2)) if m else 0
      if not (m and m.group(1) and pos_i >= 1):
        raise
      first_err = first_err or exc
      key = (m.group(1).upper(), pos_i)
      if key not in seen_invalid_sites:
        seen_invalid_sites.add(key)
        missing_out.append({'site': tok, 'pos_1idx': pos_i, 'detail': str(exc)})
  if first_err and not parsed:
    raise first_err
  loaded = _load_substrate_sites(uniprot_id, src, kinase=kinase)
  by_pos = {r.pos_1idx: r for r in reversed(loaded.records)}
  sites_out: list[dict[str, Any]] = []
  seen_matched_pos: set[int] = set()
  seen_missing_pos: set[int] = set()
  any_kinase_scored = False
  for raw_tok, expected_res, pos in parsed:
    chosen = by_pos.get(pos)
    if chosen is None:
      if pos not in seen_missing_pos:
        seen_missing_pos.add(pos)
        missing_out.append({
            'site': raw_tok,
            'pos_1idx': pos,
            'adjacent_sites': _adjacent_sites(loaded.records, pos),
            'detail': _missing_site_message(loaded, pos),
        })
      continue
    site_dict, found_kinase = _format_matched_site(
        loaded, chosen, expected_res, top_k=top_k
    )
    if pos in seen_matched_pos:
      continue
    seen_matched_pos.add(pos)
    sites_out.append(site_dict)
    any_kinase_scored = any_kinase_scored or found_kinase

  if not sites_out:
    raise LookupError(
        '; '.join(dict.fromkeys(m['detail'] for m in missing_out))
    )
  if loaded.kinase_query is not None and not any_kinase_scored:
    matched_sites = ', '.join(
        f'{s["uniprot_id"]} {s["site_1idx"]}' for s in sites_out
    )
    _raise_unscored_kinase(loaded, matched_sites)
  out: dict[str, Any] = {
      **loaded.header(),
      'query_uniprot': loaded.uniprot_id,
      'returned_sites_count': len(sites_out),
      'sites': sites_out,
  }
  if missing_out:
    out['missing_sites'] = missing_out
  return out


def _count_tiers(
    sites: list[dict[str, Any]],
    *,
    record_tiers: set[str],
) -> dict[str, int]:
  """Counts returned sites per confidence tier in descending trust order."""
  if record_tiers == {UNCALIBRATED_TIER}:
    return {UNCALIBRATED_TIER: len(sites)}
  counts = {tier: 0 for tier in reversed(CONFIDENCE_TIERS)}
  if UNCALIBRATED_TIER in record_tiers:
    counts[UNCALIBRATED_TIER] = 0
  for s in sites:
    counts[s['confidence_tier']] += 1
  return counts


def query_protein(
    uniprot_id: str,
    *,
    min_etd10: float = 0.0,
    min_tier: str | None = None,
    min_prob: float = 0.0,
    top_k: int | None = None,
    kinase: str | None = None,
    src: DataSource = DataSource(),
) -> dict[str, Any]:
  """Profiles cataloged pSer/pThr sites across a substrate protein."""
  _validate_filters(
      min_prob=min_prob,
      min_etd10=min_etd10,
      min_tier=min_tier,
      top_k=10 if top_k is None else top_k,
  )
  loaded = _load_substrate_sites(
      uniprot_id, src, kinase=kinase, min_tier=min_tier
  )
  records_sorted = sorted(
      loaded.records, key=lambda r: (r.accession, r.pos_1idx)
  )
  _check_min_tier_calibrated(loaded.panel_tiers(), min_tier)
  qk_by_idx: list[dict[str, Any] | None] = []
  if loaded.kinase_query is not None:
    qk_by_idx = [
        _find_site_kinase(
            r.kinases,
            loaded.resolved_kinase_acc,
            loaded.kinase_query,
            normalize_base_uniprot(r.accession),
        )
        for r in records_sorted
    ]
    if records_sorted and not any(qk_by_idx):
      _raise_unscored_kinase(loaded, loaded.uniprot_id)

  sites = []
  for idx, site in enumerate(records_sorted):
    top1 = site.kinases[0] if site.kinases else None
    top2 = site.kinases[1] if len(site.kinases) >= 2 else None
    p1 = top1.prob if top1 else 0.0
    if p1 < min_prob or not passes_site_filters(
        site.etd10, site.tier, min_etd10, min_tier
    ):
      continue
    base_sub = normalize_base_uniprot(site.accession)
    entry: dict[str, Any] = {
        'uniprot_id': site.accession,
        'site_1idx': site.site_1idx,
        'pos_1idx': site.pos_1idx,
        'etd10': round(site.etd10, 3),
        'confidence_tier': site.tier,
        'p_top1': round(p1, 4),
        'p_top2': round(top2.prob, 4) if top2 else None,
        'top1_kinase_uniprot': top1.acc if top1 else None,
        'top1_kinase_gene': top1.gene if top1 else None,
        'top1_kinase_family': top1.family if top1 else None,
        'top2_kinase_uniprot': top2.acc if top2 else None,
        'top2_kinase_gene': top2.gene if top2 else None,
        'top2_kinase_family': top2.family if top2 else None,
        'is_cis_autophosphorylation': bool(
            top1 and normalize_base_uniprot(top1.acc) == base_sub
        ),
    }
    if loaded.kinase_query is not None:
      entry['queried_kinase'] = qk_by_idx[idx]
    if top_k is not None:
      entry['top_kinases'] = [
          _format_site_kinase(rank, k, base_sub)
          for rank, k in enumerate(site.kinases[:top_k], start=1)
      ]
    sites.append(entry)
  return {
      **loaded.header(),
      'query_uniprot': loaded.uniprot_id,
      'total_sites_on_protein': (
          None if loaded.partial_site_lookup else len(records_sorted)
      ),
      'returned_sites_count': len(sites),
      'tier_counts': _count_tiers(
          sites, record_tiers={r.tier for r in records_sorted}
      ),
      'sites': sites,
  }


def _parse_kinase_page(page: Any, k_acc: str) -> tuple[int, list[Any]]:
  """Validates a paginated AFDB API kinase-substrates response object."""
  if not isinstance(page, dict):
    raise ValueError(
        f'Unexpected AFDB API payload type {type(page).__name__} for {k_acc!r}.'
    )
  total = page.get('total')
  data = page.get('results')
  if (
      not isinstance(data, list)
      or isinstance(total, bool)
      or not isinstance(total, int)
      or total < len(data)
      or (total > 0 and not data)
  ):
    raise ValueError(
        f'Malformed AFDB API kinase-substrates payload for {k_acc!r}.'
    )
  return total, data


def query_kinase(
    kinase_query: str,
    *,
    min_prob: float = 0.0,
    min_etd10: float = 0.0,
    min_tier: str | None = None,
    exclude_cis: bool = False,
    top_k: int = 50,
    api_limit: int | None = None,
    src: DataSource = DataSource(),
) -> dict[str, Any]:
  """Finds top downstream pSer/pThr substrates for a Ser/Thr kinase."""
  _validate_filters(
      min_prob=min_prob, min_etd10=min_etd10, min_tier=min_tier, top_k=top_k
  )
  if top_k > MAX_KINASE_TOP_K:
    raise ValueError(
        f'kinase --top-k must be <= {MAX_KINASE_TOP_K} (got {top_k}). Narrow'
        ' results with --min-prob or --min-tier, or pass --top-k 1 to read'
        ' total_sites_passing_filters without dumping rows.'
    )
  api_url = src.resolved_api_url()
  if api_limit is not None:
    if not api_url:
      raise ValueError('--api-limit requires AFDB API mode (--api-url).')
    if (
        isinstance(api_limit, bool)
        or not isinstance(api_limit, int)
        or not 1 <= api_limit <= API_SUBSTRATES_MAX_LIMIT
    ):
      raise ValueError(
          f'--api-limit must be between 1 and {API_SUBSTRATES_MAX_LIMIT}'
          f' (got {api_limit!r}).'
      )
  org = _validate_organism(src.organism, require_builtin=bool(api_url))
  if api_url:
    k_acc = kinase_query.strip().upper()
    if not _UNIPROT_RE.match(k_acc):
      raise ValueError(
          'AFDB API kinase queries require a UniProtKB accession (got'
          f' {kinase_query!r}); resolve the kinase symbol (e.g. CDK9 -> P50750)'
          ' using the uniprot-database skill.'
      )
    limit = API_SUBSTRATES_DEFAULT_LIMIT if api_limit is None else api_limit
    base_url, http = _make_http_client(api_url, src.client)
    encoded = urllib.parse.quote(k_acc, safe='')
    try:
      meta = http.fetch_json(f'api/kinase-summary/{encoded}')
    except http_client.HttpError as exc:
      if exc.status_code == 404:
        raise LookupError(
            f'Kinase accession {k_acc!r} not found in AFDB API ({base_url}).'
        ) from exc
      raise
    if not isinstance(meta, dict):
      raise ValueError(
          'Unexpected AFDB API kinase-summary payload type'
          f' {type(meta).__name__} for {k_acc!r}.'
      )
    summary_taxid = _norm_taxid(meta.get('kinase_taxid'))
    if summary_taxid is not None:
      org = _resolve_taxid_org(
          summary_taxid, org, base_url, not src.explicit_org
      )
    tier_param = (
        f'&confidence_threshold={urllib.parse.quote(min_tier, safe="")}'
        if min_tier is not None and min_tier != CONFIDENCE_TIERS[0]
        else ''
    )
    try:
      page = http.fetch_json(
          f'api/kinase-substrates/{encoded}?limit={limit}{tier_param}'
      )
    except http_client.HttpError as exc:
      if exc.status_code != 404:
        raise
      if not tier_param:
        raise LookupError(
            f'Kinase accession {k_acc!r} not found in AFDB API ({base_url}).'
        ) from exc
      total, data = 0, []
    else:
      total, data = _parse_kinase_page(page, k_acc)
    taxid_blocks = data
    if total == 0:
      if not tier_param:
        raise LookupError(
            f'No AlphaFold Kinome substrates returned for kinase {k_acc!r} from'
            ' AFDB API.'
        )
      # Distinguish absent/empty kinase vs 0 hits matching confidence_threshold.
      try:
        probe = http.fetch_json(f'api/kinase-substrates/{encoded}?limit=1')
      except http_client.HttpError as probe_exc:
        if probe_exc.status_code == 404:
          raise LookupError(
              f'Kinase accession {k_acc!r} not found in AFDB API ({base_url}).'
          ) from probe_exc
        raise
      probe_total, taxid_blocks = _parse_kinase_page(probe, k_acc)
      if probe_total == 0:
        raise LookupError(
            f'No AlphaFold Kinome substrates returned for kinase {k_acc!r} from'
            ' AFDB API.'
        )
    if summary_taxid is None:
      try:
        first_taxid = next(
            (
                norm_id
                for b in taxid_blocks
                if (norm_id := _norm_taxid(b.get('substrate_taxid')))
                is not None
            ),
            None,
        )
      except AttributeError as exc:
        raise ValueError(f'Malformed AFDB API kinase payload: {exc}') from exc
      org = _resolve_taxid_org(first_taxid, org, base_url, not src.explicit_org)
    parsed_sites: list[tuple[str, str, int, float, float, str]] = []
    sub_meta: dict[str, dict[str, Any]] = {}
    for block in data:
      if not isinstance(block, dict):
        raise ValueError('Malformed AFDB API kinase payload: expected object.')
      block_org = _resolve_taxid_org(
          block.get('substrate_taxid'), org, base_url
      )
      try:
        acc = str(block.get('substrate_accession') or '').strip()
        row_meta = sub_meta.setdefault(acc, {})
        if (desc := _opt_str(block.get('substrate_description'))) is not None:
          row_meta['substrate_description'] = desc
        if isinstance((afdb := block.get('is_afdb_entry')), bool):
          row_meta['is_afdb_entry'] = afdb
        for s in block.get('sites') or []:
          prob_k = float(s['kinase_score'])
          if not math.isfinite(prob_k):
            raise ValueError('kinase_score must be finite.')
          etd10 = float(s['site_prediction_confidence'])
          tier = _resolve_tier(
              etd10, s.get('confidence_classification'), block_org
          )
          pos = int(s['residue_number'])
          res = str(s.get('residue') or '').strip().upper()
          parsed_sites.append((acc, res, pos, prob_k, etd10, tier))
      except (AttributeError, KeyError, TypeError, ValueError) as exc:
        raise ValueError(f'Malformed AFDB API kinase payload: {exc}') from exc
    base_k = normalize_base_uniprot(k_acc)
    passing = [
        (acc, res, pos, prob_k, etd10, tier)
        for acc, res, pos, prob_k, etd10, tier in parsed_sites
        if passes_site_filters(etd10, tier, min_etd10, min_tier)
        and prob_k >= min_prob
        and (not exclude_cis or normalize_base_uniprot(acc) != base_k)
    ]
    fetched = len(data)
    truncated = fetched < total
    passing.sort(key=lambda x: (-x[3], -x[4], x[0], x[2]))
    hits = [
        _format_kinase_hit(
            acc,
            res,
            pos,
            prob_k,
            etd10,
            tier,
            None,
            None,
            k_acc,
            **sub_meta.get(acc, {}),
        )
        for acc, res, pos, prob_k, etd10, tier in passing[:top_k]
    ]
    k_desc = _opt_str(meta.get('kinase_description'))
    k_afdb = meta.get('is_afdb_entry')
    return {
        'organism': org,
        'data_source': base_url.rstrip('/'),
        'tier_cutoffs': _tier_cutoffs(org, (t for *_, t in parsed_sites)),
        'kinase_uniprot': k_acc,
        'kinase_gene': _opt_str(meta.get('kinase_name')),
        'kinase_family': _opt_str(meta.get('kinase_family')) or 'Unknown',
        'kinase_group': _opt_str(meta.get('kinase_group')) or 'Unknown',
        **({'kinase_description': k_desc} if k_desc else {}),
        **(
            {'kinase_is_afdb_entry': k_afdb} if isinstance(k_afdb, bool) else {}
        ),
        'total_sites_passing_filters': None if truncated else len(passing),
        'api_total_proteins': total,
        'api_fetched_proteins': fetched,
        'api_page_truncated': truncated,
        **({'page_sites_passing_filters': len(passing)} if truncated else {}),
        'returned_sites_count': len(hits),
        'returned_unique_proteins': len(
            {h['uniprot_id'].upper() for h in hits if h['uniprot_id']}
        ),
        'substrates': hits,
    }

  kin_meta = _load_kinase_metadata(org, src.data_dir)
  k_acc, (k_gene, k_family, k_group) = _resolve_export_kinase(
      kin_meta, org, kinase_query
  )
  source_loc, table = _load_score_table(org, src.data_dir)
  panel_sizes, _ = _panel_size_fields(table, kin_meta, org)
  raw_tiers = pc.unique(table['confidence_classification']).to_pylist()
  norm_by_raw = {c: _normalize_tier(c, org) for c in raw_tiers}
  cutoffs = ORGANISM_ETD10_CUTOFFS.get(org)
  _check_min_tier_calibrated(
      (
          t or ('very low' if cutoffs is not None else UNCALIBRATED_TIER)
          for t in norm_by_raw.values()
      ),
      min_tier,
  )

  # Build one combined mask and sort lightweight columns via indices so the
  # ~1.5 GB kinase_scores column is never copied or sorted before top_k take().
  top_rows: list[dict[str, Any]] = []
  top_probs: list[float] = []
  total_passing = 0
  if table.num_rows > 0:
    etd_col = table['site_prediction_confidence']
    mask: Any = None
    min_etd_val = pc.min(etd_col).as_py()
    if (
        min_etd10 > 0.0
        or etd_col.null_count > 0
        or (min_etd_val is not None and min_etd_val < 0.0)
    ):
      mask = pc.fill_null(pc.greater_equal(etd_col, min_etd10), False)
    if min_tier is not None:
      allowed_raw = [
          c
          for c, t in norm_by_raw.items()
          if c is not None and t and TIER_RANK[t] >= TIER_RANK[min_tier]
      ]
      cls_col = table['confidence_classification']
      tier_mask = pc.fill_null(
          pc.is_in(cls_col, value_set=pa.array(allowed_raw, type=pa.string())),
          False,
      )
      blank_raw = [c for c, t in norm_by_raw.items() if c is not None and not t]
      if cutoffs is not None and (blank_raw or None in norm_by_raw):
        is_blank = pc.is_null(cls_col)
        if blank_raw:
          is_blank = pc.or_(
              is_blank,
              pc.fill_null(
                  pc.is_in(
                      cls_col, value_set=pa.array(blank_raw, type=pa.string())
                  ),
                  False,
              ),
          )
        tier_cutoff = (0.0, *cutoffs)[TIER_RANK[min_tier]]
        tier_mask = pc.or_(
            tier_mask,
            pc.and_(is_blank, pc.greater_equal(etd_col, tier_cutoff)),
        )
      mask = tier_mask if mask is None else pc.and_(mask, tier_mask)
    if exclude_cis:
      base_k = normalize_base_uniprot(k_acc)
      col = pc.utf8_upper(pc.utf8_trim_whitespace(table['substrate_accession']))
      cis_vals = [
          a
          for a in pc.unique(col).to_pylist()
          if a and normalize_base_uniprot(a) == base_k
      ]
      if cis_vals:
        not_cis = pc.invert(
            pc.is_in(col, value_set=pa.array(cis_vals, type=pa.string()))
        )
        mask = not_cis if mask is None else pc.and_(mask, not_cis)

    extracted = pc.extract_regex(
        table['kinase_scores'],
        pattern=rf'"{re.escape(k_acc)}"\s*:\s*(?P<prob>[0-9.eE+-]+)',
    )
    probs = pc.cast(pc.struct_field(extracted, 'prob'), pa.float64())
    del extracted
    min_p_val = pc.min(probs).as_py()
    if (
        min_prob > 0.0
        or probs.null_count > 0
        or (min_p_val is not None and min_p_val < 0.0)
    ):
      prob_mask = pc.fill_null(pc.greater_equal(probs, min_prob), False)
      mask = prob_mask if mask is None else pc.and_(mask, prob_mask)

    sort_keys = [
        ('prob_kinase', 'descending'),
        ('etd10', 'descending'),
        ('acc', 'ascending'),
        ('pos', 'ascending'),
    ]
    if mask is None:
      total_passing = table.num_rows
      sort_tbl = pa.table({
          'prob_kinase': probs,
          'etd10': etd_col,
          'acc': table['substrate_accession'],
          'pos': table['unp_residue_number'],
      })
      top_idx = pc.sort_indices(sort_tbl, sort_keys=sort_keys).slice(0, top_k)
      del sort_tbl
    else:
      pass_idx = pc.indices_nonzero(mask)
      total_passing = len(pass_idx)
      top_idx = pass_idx
      if total_passing > 0:
        sort_tbl = pa.table({
            'prob_kinase': probs.take(pass_idx),
            'etd10': etd_col.take(pass_idx),
            'acc': table['substrate_accession'].take(pass_idx),
            'pos': table['unp_residue_number'].take(pass_idx),
        })
        rel = pc.sort_indices(sort_tbl, sort_keys=sort_keys).slice(0, top_k)
        top_idx = pass_idx.take(rel)
        del sort_tbl
    if total_passing > 0:
      top_probs = probs.take(top_idx).to_pylist()
      top_rows = table.take(top_idx).to_pylist()
  del table

  substrates = []
  try:
    for row, prob_k in zip(top_rows, top_probs, strict=True):
      acc = (row['substrate_accession'] or '').strip()
      pos = int(row['unp_residue_number'])
      res = (row['unp_residue_name'] or '').strip().upper()
      etd10 = float(row['site_prediction_confidence'])
      tier = _resolve_tier(etd10, row.get('confidence_classification'), org)
      top1_acc, p_top1 = min(
          json.loads(row['kinase_scores']).items(),
          key=lambda kv: (-float(kv[1]), kv[0]),
      )
      top1_gene = kin_meta.get(top1_acc, (top1_acc, 'Unknown', 'Unknown'))[0]
      substrates.append(
          _format_kinase_hit(
              acc,
              res,
              pos,
              float(prob_k),
              etd10,
              tier,
              float(p_top1),
              top1_gene,
              k_acc,
          )
      )
  except (KeyError, TypeError, ValueError) as exc:
    raise ValueError(f'Malformed AFDB CSV score row: {exc}') from exc
  return {
      'organism': org,
      'data_source': source_loc,
      **panel_sizes,
      'tier_cutoffs': _tier_cutoffs(org, norm_by_raw.values()),
      'kinase_uniprot': k_acc,
      'kinase_gene': k_gene,
      'kinase_family': k_family,
      'kinase_group': k_group,
      'total_sites_passing_filters': total_passing,
      'returned_sites_count': len(substrates),
      'returned_unique_proteins': len(
          {s['uniprot_id'].upper() for s in substrates if s['uniprot_id']}
      ),
      'substrates': substrates,
  }


def _build_parser() -> argparse.ArgumentParser:
  parser = argparse.ArgumentParser(
      prog='af_kinome_cli.py',
      description='Query AlphaFold Kinome pSer/pThr predictions.',
  )
  common = argparse.ArgumentParser(add_help=False)
  common.add_argument(
      '--organism',
      default=None,
      help=(
          f'Target organism ({", ".join(ORGANISMS)}, or custom local export'
          ' subdir; default: human).'
      ),
  )
  src_group = common.add_mutually_exclusive_group()
  src_group.add_argument(
      '--api-url',
      help=(
          f'AFDB REST API base URL (${API_URL_ENV}; default:'
          f' {DEFAULT_API_URL}).'
      ),
  )
  src_group.add_argument(
      '--data-dir',
      help=(
          f'Local AFDB export CSV directory (${DATA_DIR_ENV}; disables the API'
          ' default).'
      ),
  )
  common.add_argument('-o', '--output', help='Write full JSON output to file.')

  filters = argparse.ArgumentParser(add_help=False)
  filters.add_argument(
      '--min-tier',
      choices=CONFIDENCE_TIERS,
      help='Minimum organism-calibrated confidence tier.',
  )
  filters.add_argument(
      '--min-etd10',
      type=float,
      default=0.0,
      help='Minimum site trust score ETD@10 (default: 0.0).',
  )

  sub = parser.add_subparsers(dest='subcommand', required=True)
  p_site = sub.add_parser(
      'site',
      parents=[common],
      help='Query one or several S/T sites on one protein.',
      description=(
          'Query 1-indexed S/T site(s) on one protein. One --site token returns'
          ' a single site object; multiple tokens return {"sites": [...],'
          ' "missing_sites": [...]}.'
      ),
  )
  p_site.add_argument(
      '--uniprot', required=True, help='Substrate UniProtKB accession.'
  )
  p_site.add_argument(
      '--site',
      required=True,
      nargs='+',
      action='extend',
      help='1-indexed S/T site(s), space-separated (e.g. T775 or S16 S38).',
  )
  p_site.add_argument(
      '--kinase',
      default=None,
      help='Named kinase accession or panel gene symbol to rank at each site.',
  )
  p_site.add_argument(
      '--top-k', type=int, default=10, help='Top-k kinases (default: 10).'
  )

  p_prot = sub.add_parser(
      'protein', parents=[common, filters], help='Profile protein S/T sites.'
  )
  p_prot.add_argument(
      '--uniprot', required=True, help='Substrate UniProtKB accession.'
  )
  p_prot.add_argument(
      '--min-prob',
      type=float,
      default=0.0,
      help='Minimum site p_top1 (filters p_top1, not --kinase; default: 0.0).',
  )
  p_prot.add_argument(
      '--top-k',
      type=int,
      default=None,
      help='Include top-k ranked kinases per site (optional).',
  )
  p_prot.add_argument(
      '--kinase',
      default=None,
      help='Named kinase accession or panel gene symbol to rank at each site.',
  )

  p_kin = sub.add_parser(
      'kinase', parents=[common, filters], help='Find kinase substrates.'
  )
  p_kin.add_argument(
      '--kinase',
      required=True,
      help='Kinase UniProtKB accession (or panel gene symbol in CSV mode).',
  )
  p_kin.add_argument(
      '--min-prob',
      type=float,
      default=0.0,
      help='Minimum pairwise probability P(k, s) (default: 0.0).',
  )
  p_kin.add_argument(
      '--exclude-cis',
      action='store_true',
      help='Exclude cis-autophosphorylation sites before --top-k.',
  )
  p_kin.add_argument(
      '--top-k',
      type=int,
      default=50,
      help=f'Max substrate sites, <= {MAX_KINASE_TOP_K} (default: 50).',
  )
  p_kin.add_argument(
      '--api-limit',
      type=int,
      default=None,
      help=(
          'AFDB API substrate proteins to fetch per call,'
          f' 1..{API_SUBSTRATES_MAX_LIMIT}'
          f' (default: {API_SUBSTRATES_DEFAULT_LIMIT}).'
      ),
  )
  return parser


def main(argv: Sequence[str] | None = None) -> int:
  """Runs the AlphaFold Kinome CLI and writes JSON output."""
  args = _build_parser().parse_args(argv)
  src = DataSource(
      organism='human' if args.organism is None else args.organism,
      explicit_org=args.organism is not None,
      api_url=args.api_url,
      data_dir=args.data_dir,
  )
  try:
    if args.subcommand == 'site':
      if len(args.site) == 1:
        payload = query_site(
            args.uniprot,
            args.site[0],
            top_k=args.top_k,
            kinase=args.kinase,
            src=src,
        )
      else:
        payload = query_sites(
            args.uniprot,
            args.site,
            top_k=args.top_k,
            kinase=args.kinase,
            src=src,
        )
    elif args.subcommand == 'protein':
      payload = query_protein(
          args.uniprot,
          min_etd10=args.min_etd10,
          min_tier=args.min_tier,
          min_prob=args.min_prob,
          top_k=args.top_k,
          kinase=args.kinase,
          src=src,
      )
    else:
      payload = query_kinase(
          args.kinase,
          min_prob=args.min_prob,
          min_etd10=args.min_etd10,
          min_tier=args.min_tier,
          exclude_cis=args.exclude_cis,
          top_k=args.top_k,
          api_limit=args.api_limit,
          src=src,
      )
    text = json.dumps(payload, indent=2) + '\n'
    if args.output:
      out_path = pathlib.Path(args.output).expanduser().resolve()
      out_path.parent.mkdir(parents=True, exist_ok=True)
      out_path.write_text(text, encoding='utf-8')
      summary: dict[str, Any] = {'status': 'success', 'output': str(out_path)}
      for k in (
          'organism',
          'data_source',
          'panel_kinases_count',
          'panel_substrates_count',
          'panel_sites_count',
          'tier_cutoffs',
          'substrate_description',
          'uniprot_id',
          'site_1idx',
          'query_uniprot',
          'total_sites_on_protein',
          'returned_sites_count',
          'tier_counts',
          'missing_sites',
          'kinase_uniprot',
          'kinase_gene',
          'kinase_family',
          'kinase_group',
          'kinase_description',
          'kinase_is_afdb_entry',
          'total_sites_passing_filters',
          'api_total_proteins',
          'api_fetched_proteins',
          'api_page_truncated',
          'page_sites_passing_filters',
          'returned_unique_proteins',
      ):
        if k in payload:
          summary[k] = payload[k]
      if args.subcommand == 'protein':
        ranked = sorted(
            payload['sites'],
            key=lambda s: (
                -s['etd10'],
                -s['p_top1'],
                s['uniprot_id'],
                s['pos_1idx'],
            ),
        )
        summary['top_sites_preview'] = [
            {k: v for k, v in s.items() if k != 'top_kinases'}
            for s in ranked[:PROTEIN_OUTPUT_PREVIEW_LIMIT]
        ]
      sys.stdout.write(json.dumps(summary) + '\n')
    else:
      sys.stdout.write(text)
    return 0
  except (
      ValueError,
      LookupError,
      OSError,
      pa.ArrowException,
      json.JSONDecodeError,
      http_client.HttpError,
  ) as exc:
    sys.stderr.write(f'Error ({type(exc).__name__}): {exc}\n')
    return 1


if __name__ == '__main__':
  sys.exit(main())
