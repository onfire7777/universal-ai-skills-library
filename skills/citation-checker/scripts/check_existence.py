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

r"""Single-input citation existence verification and claims extraction pipeline.

Accepts a single input document—either a PDF (.pdf) or a Markdown file (.md /
.txt)—and:
  1. Extracts clean Markdown if input is a PDF (via pdf_to_markdown, preserving
     embedded PDF URI annotations as inline Markdown links).
  2. Parses claims, citations, and references into structured JSON via the
     Antigravity Language Server.
  3. Verifies references against Crossref and OpenAlex via candidate lookup and
     comparison.
  4. Validates both extraction.json and verification.json against their JSON
     schemas, and prints the ids of references that still need a web search.

Usage:
  # Run directly on a PDF:
  uv run check_existence.py --input_file ~/paper.pdf --output_dir ~/output

  # Run directly on Markdown:
  uv run check_existence.py --input_file ~/paper.md --output_dir ~/output
"""

# /// script
# requires-python = ">=3.10"
# dependencies = [
#     "anyascii",
#     "jsonschema",
#     "polite-http>=0.1.4",
#     "pypdfium2",
#     "python-dotenv",
#     "referencing",
# ]
# ///

import argparse
from collections.abc import Mapping, Sequence
import json
import logging
import os
import re
import sys
import time
from typing import Literal, TypedDict, cast

import chunked_extraction
import compare_refs
import env_utils
import lookup_refs
import pdf_to_markdown
import text_utils
import validate_output
import verify_refs_utils as vru


logger = logging.getLogger('check_existence')

_SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
_EXTRACTION_SCHEMA_PATH = os.path.join(
    _SCRIPTS_DIR, '..', 'references', 'extraction.schema.json'
)
_VERIFICATION_SCHEMA_PATH = os.path.join(
    _SCRIPTS_DIR, '..', 'references', 'verification.schema.json'
)

DEFAULT_PARSE_MODEL = text_utils.DEFAULT_MODEL
DEFAULT_COMPARE_MODEL = text_utils.DEFAULT_MODEL

_ALLOWED_GUESSED_TYPES = frozenset({
    'paper',
    'blog',
    'book',
    'dataset',
    'presentation',
    'software',
})
_YEAR_SUFFIX_PAT = re.compile(r'^((?:18|19|20)\d{2})[a-zA-Z]?$')
_FOUR_DIGIT_YEAR_PAT = re.compile(r'^\d{4}$')
_HTTP_URI_PAT = re.compile(r'^https?://\S+$', re.IGNORECASE)
_VOL_PAGE_TOKEN_PAT = re.compile(r'^(?:[a-z]?\d+[a-z]?|e\d+)$')

# ── Type Definitions ─────────────────────────────────────────────────────────

AuthorTriple = list[str]  # [firstname, surname, authortype]
AuthorDict = Mapping[str, object]
AuthorInput = AuthorTriple | AuthorDict | str


class Reference(TypedDict, total=False):
  id: str
  title: str
  authors: list[AuthorTriple] | list[object]
  year: str
  journal: str
  volume: str
  pages: str
  doi: str
  urls: list[str]
  publisher: str
  guessed_type: str
  url: str
  raw_reference_span: str
  is_scientific_paper: bool


class AttributedPoint(TypedDict):
  text: str
  directly_verifiable: bool
  unambiguously_attributed: bool
  snippet_index: int


class Citation(TypedDict):
  attributed_points: list[AttributedPoint]
  reference_ids: list[str]
  snippets: list[str]


class ExtractionResponse(TypedDict, total=False):
  references: list[Reference]
  citations: list[Citation]
  general_context: list[str]


MatchRating = Literal['yes', 'no', 'partial', 'n/a']


class TextMatchedField(TypedDict):
  match: MatchRating
  extracted: str | None
  found: str | None


class AuthorsMatchedField(TypedDict):
  match: MatchRating
  extracted: list[AuthorTriple | str] | None
  found: list[str] | None


class MatchedFields(TypedDict, total=False):
  title: TextMatchedField
  authors: AuthorsMatchedField
  year: TextMatchedField
  journal: TextMatchedField
  pages: TextMatchedField
  doi: TextMatchedField


VerificationStatus = Literal[
    'CORRECT', 'MINOR_INCONSISTENCY', 'MAJOR_INCONSISTENCY', 'SKIPPED'
]
MatchedSource = Literal['openalex', 'crossref', 'arxiv', 'web_search']


class VerificationResult(TypedDict, total=False):
  ref_id: str
  status: VerificationStatus
  matched_source: MatchedSource | None
  matched_fields: MatchedFields | None
  discrepancies: list[str]
  openalex_id: str | None
  crossref_doi: str | None
  arxiv_id: str | None
  source_urls: list[str]
  fulltext_source: str | None
  fulltext_url: str | None


class CheckExistenceSummary(TypedDict):
  status: Literal['OK', 'VALIDATION_FAILED']
  num_references: int
  parsed_json_path: str
  report_json_path: str
  parse_model: str
  # None when LLM mismatch re-evaluation is disabled or unavailable.
  compare_model: str | None
  total_time_seconds: float
  # Ids of references that CrossRef and OpenAlex could not settle. The agent
  # checks these with its own web search.
  needs_web_search: list[str]


_WEB_SEARCH_STATUSES = ('MAJOR_INCONSISTENCY', 'SKIPPED')


# ── Extraction Schema & Prompt ───────────────────────────────────────────────

REFERENCE_ITEM_PROPERTIES: dict[str, object] = {
    'id': {'type': 'string'},
    'title': {
        'type': 'string',
        'description': (
            'Explicit title of the cited work if present in the bibliography'
            ' entry; otherwise empty string "". NEVER put the journal name,'
            ' volume, or page numbers (e.g. "ApJS, 257, 13") in title.'
        ),
    },
    'authors': {
        'type': 'array',
        'items': {
            'type': 'array',
            'items': {'type': 'string'},
            'minItems': 3,
            'maxItems': 3,
        },
    },
    'year': {'type': 'string'},
    'journal': {'type': 'string'},
    'volume': {'type': 'string'},
    'pages': {'type': 'string'},
    'doi': {'type': 'string'},
    'urls': {'type': 'array', 'items': {'type': 'string'}},
    'publisher': {'type': 'string'},
    'guessed_type': {
        'type': 'string',
        'enum': [
            'paper',
            'blog',
            'book',
            'dataset',
            'presentation',
            'software',
        ],
    },
}

ATTRIBUTED_POINT_ITEM_SCHEMA: dict[str, object] = {
    'type': 'object',
    'properties': {
        'text': {'type': 'string'},
        'directly_verifiable': {'type': 'boolean'},
        'unambiguously_attributed': {'type': 'boolean'},
        'snippet_index': {'type': 'integer', 'minimum': 0},
    },
    'required': [
        'text',
        'directly_verifiable',
        'unambiguously_attributed',
        'snippet_index',
    ],
}

CLAIMS_AND_REFS_SCHEMA: dict[str, object] = {
    'type': 'object',
    'properties': {
        'references': {
            'type': 'array',
            'items': {
                'type': 'object',
                'properties': REFERENCE_ITEM_PROPERTIES,
                'required': ['id', 'authors', 'guessed_type'],
            },
        },
        'citations': {
            'type': 'array',
            'description': (
                'Citation entries, in the order their citation anchors appear'
                ' in the input text.'
            ),
            'items': {
                'type': 'object',
                'properties': {
                    'attributed_points': {
                        'type': 'array',
                        'items': ATTRIBUTED_POINT_ITEM_SCHEMA,
                        'minItems': 1,
                    },
                    'reference_ids': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'minItems': 1,
                        'description': (
                            'Ids of the cited references, in the order their'
                            ' citation anchors appear in the citation context.'
                        ),
                    },
                    'snippets': {
                        'type': 'array',
                        'items': {'type': 'string'},
                        'minItems': 1,
                    },
                },
                'required': [
                    'attributed_points',
                    'reference_ids',
                    'snippets',
                ],
            },
        },
        'general_context': {
            'type': 'array',
            'items': {'type': 'string'},
        },
    },
    'required': [
        'references',
        'citations',
        'general_context',
    ],
}

# The single extraction call (SYSTEM_PROMPT) and the chunk calls share these
# blocks, so a rule edit applies to both.
_PROMPT_ROLE = """\
You are a careful, accurate, and reliable scientific
information extraction agent.

You meticulously follow every detail, and adhere to every instruction.

"""

_SINGLE_CALL_TASK = """\
You will be given a text containing scientific references and citations.

Your task will be to comprehensively identify all references, and to identify in
the respective citation contexts the points which are attributed to each cited
work (more details below).

In some cases, the particular citation of interest will be given: please only
focus on that citation and ignore other citations.

Detailed Specifications:

References:

-   When the input has a References or Bibliography section, number references
    `ref-1`, `ref-2`, ... in the order they appear in that section, then add any
    inline or footnote references not listed there. Without such a section,
    number them in the order they first appear in the text. Do NOT reorder
    alphabetically or by any other scheme.
-   Emit one `references` entry per distinct work even if cited multiple times,
    but use a new citation entry for each time it is cited.
-   List the `citations` in the order their citation anchors appear in the
    input text.
-   For each reference, extract `id` (`ref-1`, `ref-2`, ...), `title`,
    `authors`, `year` (4-digit year string if available), `journal`, `volume`,
    `pages`, `doi` (strip any `https://doi.org/` prefix, keeping only the bare
    DOI string like `10.1234/...`), `urls`, `publisher` (for books), and
    `guessed_type` (`paper`, `blog`, `book`, `dataset`, `presentation`, or
    `software`).
"""

_REFERENCE_FIELD_RULES = """\
-   Extract `title` ONLY if an explicit work title is present in the
    bibliographic reference entry itself. Many astronomy and physics
    bibliography styles (e.g. MNRAS, AAS, ApJ, ApJS, AJ, PSJ, A&A, NatAs,
    J. Chem. Phys., Phys. Rev.) omit article titles and list only `Author, Year,
    Journal Abbrev., Volume, Page` (for example:
    `Aikawa Y., et al., 2021, ApJS, 257, 13`). When the reference entry has no
    title, leave `title` empty (`""`) or omit it. NEVER copy the journal
    abbreviation, volume, or page numbers (such as `"ApJS, 257, 13"` or
    `"MNRAS, 470, 187"`) into `title`, and NEVER infer, paraphrase, or
    synthesize a title from the in-text citation context or external knowledge.
-   Extract `doi` ONLY if an explicit DOI string (`10.xxxx/...`) or `doi.org`
    link (`https://doi.org/10.xxxx/...`) is present in the bibliographic
    reference entry or citation text (including inline Markdown links such as
    `[DOI](https://doi.org/10.xxxx/...)` or
    `[https://doi.org/10.xxxx/...](https://doi.org/10.xxxx/...)`). Strip any
    `https://doi.org/` or `doi:` prefix, keeping only the bare DOI string like
    `10.1234/...`. When no DOI is present in the reference text, leave `doi`
    empty (`""`) or omit it. NEVER guess, recall, or infer a DOI from external
    knowledge.
-   Extract `urls` from any explicit URLs or inline Markdown links
    (`[label](url)` such as `[DOI](...)`, `[ADS](...)`, `[arXiv](...)`,
    `[link](...)`, or `[url](url)`) present in the reference entry (such as
    `https://ui.adsabs.harvard.edu/abs/...`, `https://arxiv.org/abs/...`, or
    `https://doi.org/...`). Never fabricate URLs.
-   Author names are structured as a nested list of 3-element strings:
    [
      ["firstname", "surname", "authortype (person, organization, or et al.)"],
      ...
    ]
    Do not abbreviate author lists. Always extract the full list of authors as
    provided in the input text. Only if the author list in the input text is
    abbreviated should you use an abbreviated author list (using the `et al.`
    authortype). Preserve author first names or initials exactly as written in
    the reference entry (do NOT guess or expand initials into full first names
    from external knowledge). If no authors are listed in the reference entry,
    set `authors` to `[]`.

"""

_ATTRIBUTED_POINT_RULES = """\
Attributed Points:

-   All the pieces of information attributed to the cited paper that one can
    check in the cited paper.
-   Be **comprehensive**
    -   Extract all aspects that are attributed to the paper, even if minor,
        trivial, or some detail.
    -   Include really everything that is attributed to the cited paper, and use
        a dedicated attributed point for each aspect.
        -   e.g. include attributed points for experiment description / study
            description that details the setup of the cited paper, every result
            that is mentioned, etc.
    -   Omitting even one attributed point or aspect for any one citation will
        be considered a failure of the task at large.
    -   Err on the side of including an attributed point. Where unsure if it is
        attributed to the paper, set unambiguously_attributed=False.
-   Be **restrictive**:
    -   Do not include aspects that are not attributed to the cited paper. This
        includes interpretation, commentary, or other statements about the
        paper, which one cannot expect to find in that paper.
    -   e.g. "Method X is popular in the biochemistry community (see e.g. Smith
        et al. (2022))"; here the attributed points should be just
        ["biochemistry", "Method X is used."] (which can be verified in the
        cited paper. Information that cannot be checked in that paper is
        omitted).
-   Often it is ambiguous whether a particular point is in fact attributed to a
    paper - it is possible, but not fully clear the way the citation context is
    written.
    -   To this end, mark the attributed points that are unambiguously
        attributed to the cited paper by using `unambiguously_attributed=True`,
        and the others by setting `unambiguously_attributed=False`.
    -   Example: Given text: "Model X was improved by working with the Y dataset
        [1]."
        -   Here the unambiguously attributed points are ["dataset Y"]. The
            ambiguous attributed points are ["Model X was improved by working
            with the Y dataset."]
        -   It is unclear if the citation [1] is the paper introducing the Y
            dataset, or if it did the improving on model X with dataset Y. In
            either case (unambiguously) the cited paper is about dataset Y, but
            the other point only holds in one of the interpretations.
-   Each attributed point should be standalone and self-explaining, and,
    together with general_context, be fully sufficient for checking against the
    cited paper.
-   Each attributed point must retain all relevant detail and qualifying
    information.
    -   e.g. do not omit details on the experimental conditions or the setup in
        which something was reported or found.
    -   Do not omit even minor aspects.
    -   retain qualifying information, e.g. "the incidence of obesity in the
        United States is increasing", rather than "the incidence of obesity is
        increasing"
    -   retain qualifying information, e.g. "there are 1234 Covid-related
        mortalities in China as of date X", rather than "there are 1234
        Covid-related mortalities in China"
-   Never omit a dedicated attributed point for the name of the method / tool
    etc. if that is what is being talked about.
-   There are usually one or several attributed points per cited paper.
-   Break down complex attributed points into multiple smaller points.
    -   Example: "Smith et al. (2022) showed that method X works for Y and Z."
        has two attributed points: ["X works for Y", "X works for Z"].
    -   Example: "Smith et al. (2022) address X and Y and found that Z." has the
        attributed points: ["X is addressed.", "Y is addressed.", "Z."]
-   Be careful and precise.
-   Be scientific in your wording if you are not extracting verbatim.
    -   You *must* retain all necessary uncertainty.
    -   Do not generalise or suggest something holds more broadly than what the
        text / cited work suggests.
    -   For example, "are used" and "can be used" are very different.
        -   If some particular paper uses something, it "can be used", but that
            might not hold generally ("is used").
    -   If in doubt, qualify your language and err on the side of uncertainty:
        -   "can provide" rather than "does provide"
    -   Don't generalize across a broader set of cases, if something only
        applies to some instances.
        -   e.g. use "some elements in the X database have property Y" instead
            of "elements in the X database have property Y", if the text really
            just talks about some particular elements.
-   Never mention the name of the citation itself within the attributed point
    (the citation anchor)
    -   Bad extraction: "The work by Smith et al. relates to topic X.". Instead:
        just "method X"
    -   e.g.: Rather than "Smith et al. (2022) showed that X is a good solution
        for Y", the attributed point for this citation should be "X is a good
        solution for Y."
    -   You will be penalized if you include the name of the cited work in the
        attributed point.
    -   Exception: If the text says that the cited work quotes from yet another
        different work, include a point: "quotes Smith et al. (2022)".
-   An attributed point can be very simple, e.g. "There is a method called X",
    "There is a database called Y", "There is an algorithm called Z".
-   If there isn't much to go with, the attributed point can be a simple phrase
    -   e.g. "We used Adam [1] to do X" has as attributed point: "Adam".
    -   e.g. "We used the default settings for querying database X [2]." has as
        attributed point: "X is a database"
- Each attributed point is intended to be checked against any single cited
    work. Phrase each attributed point as if it does not know about other works
    co-cited in the same context.
    -   For example "Method X for Problem Y has been widely used [1,2,3,4]"
        should have one attributed point "Method X has been used for Problem Y".
        This removes the meta-level interpretation and is verifiable against
        each of the cited sources.
    -   Meta-level claims "There are efficient algorithms for problem X
        [1,2,3,4]" should be broken down to what can actually be checked in any
        one of the individual citations: "There is an efficient algorithm for
        problem X"
-   Citation clusters (multiple citations grouped together, like "[1, 2, 3]" or
    "(Smith et al. (2022), Adams et al. (2023))"):
    -   If the same content points are attributed to each cited paper in the
        citation cluster, group them together as one Citation.
    -   Where multiple papers are cited at once in a sentence (or citation
        cluster), but different aspects apply to each cited paper, break it down
        into multiple citations, each with its own attributed_point.
        -   For example, "Coronaviruses have caused two large-scale pandemics in
            the past two decades, SARS and Middle East respiratory syndrome
            (MERS) [1,2]" should be split into two separate citations ([1] and
            [2]), each with their own attributed point.
-   Avoid generic points ("X is important", "X is applied in applications", "X
    is useful")
    -   For example, "Method X is important." is too generic. Better: "Method X
        is important for Y in the context of Z" (with potential additional
        qualifying context where necessary).
-   Don't include points that are about what the *citing* paper (the given text)
    does or uses, rather than the *cited* paper.
    -   e.g. if the citing paper states "to solve problem X, we use the
        hyperparameters from Smith et al. (2022)", the attributed point to the
        Smith et al. paper really is only "there are hyperparameters". The
        attributed points should not include "hyperparameters are used to solve
        problem X", since this is from the citing paper.
-   The information attributed to a cited paper is often found behind the
    citation anchor text - also check there.
    -   e.g., "Problem X was addressed by Smith et al. (2022). They studied X in
        setting Y. They found Z."

Make sure all of the above desiderata are satisfied. Each of these desiderata is
critical.

directly_verifiable (both ambiguous and unambiguous)

-   Not every point attributed to a cited paper can actually be checked when
    reading that cited paper (and nothing else).
-   We distinguish points that qualify for verification (directly verifiable)
    from points that don't qualify for verification (non-directly verifiable
    attributed points).
-   directly verifiable points (True) are ones that are checkable against the
    cited work, *without* requiring additional sources or interpretation.
-   attributed points that are not directly verifiable (False) may be so because
    they are very generic, rely on other sources or context, contain an opinion
    about the work, interpret the work, etc.
    -   Examples of non-verifiable points are ("Smith et al wrote a seminal
        paper in 2022"), ("Method X is important [3]"), ("Smith et al. (2022) is
        by now outdated."), ("Smith et al 2022 had a different view than Adams
        et al. 2021").

When determining directly_verifiable (both ambiguous and unambiguous), use as
gold standard *what the citation context suggests the paper contains*, rather
than the presumed content of the cited paper.

snippets

-   The citation snippets contain pieces, each extracted verbatim from the given
    text, from which the attributed points have been extracted.
-   Use the snippet_index (0-indexed integer) to identify the position of the
    snippet in the citation's `snippets` list.

"""

# Asks for `ref-N` ids, which the chunk calls do not use.
_SINGLE_CALL_REFERENCE_IDS = """\
reference_ids

-   For each citation context, use reference_ids to extract the ids (`ref-1`,
    `ref-2`, ...) of the referenced references.
"""

_REFERENCE_ID_RULES = """\
-   Ensure that each citation only contains reference_ids for those references
    that are actually cited in the citation context.
-   List the reference_ids of a citation in the order their citation anchors
    appear in the citation context, not sorted by id. For example, for
    "(Lin et al., 2023; Baek et al., 2021)", list the id of Lin et al. first.

"""

_GENERAL_CONTEXT_RULES = """\
general_context

-   general_context should contain abbreviations / acronyms that need to be
    understood and are defined in the given text followed by generally relevant
    keywords.
-   Each sentence, acronym definition and keyword should be a separate item in
    the generated list.
-   Don't invent topics what the text is about, only use actual concepts from
    within the given text.
-   Be concise.
-   This can be empty.

When there is no citation or scientific reference in the given text, return a
response with empty lists.

Broader background: we want to use the extracted references and attributed
points to check the quality of the citations in a subsequent step, in which a
model will have access to the cited paper content, and will attempt to verify
the attributed points against that content. Keep that in mind when generating
the attributed points - they will be used as 'hypothesis' for a model performing
NLI, with the cited paper as 'premise' and the general context here used as
additional 'context'.

"""

_SINGLE_CALL_OUTPUT_FORMAT = """\
Output format: Output ONLY the JSON object adhering strictly to the response
schema. No markdown fences, no explanation, no preamble."""

SYSTEM_PROMPT = (
    _PROMPT_ROLE
    + _SINGLE_CALL_TASK
    + _REFERENCE_FIELD_RULES
    + _ATTRIBUTED_POINT_RULES
    + _SINGLE_CALL_REFERENCE_IDS
    + _REFERENCE_ID_RULES
    + _GENERAL_CONTEXT_RULES
    + _SINGLE_CALL_OUTPUT_FORMAT
)

# ── Chunked Extraction Prompts & Schemas ─────────────────────────────────────

_REFERENCE_FIELD_LIST = """\
-   For each reference, extract `id`, `title`, `authors`, `year` (4-digit year
    string if available), `journal`, `volume`, `pages`, `doi`, `urls`,
    `publisher` (for books), and `guessed_type` (`paper`, `blog`, `book`,
    `dataset`, `presentation`, or `software`).
"""

# One-line JSON saves the output tokens that indentation would cost.
_CHUNK_OUTPUT_FORMAT = """\
Output format: Output ONLY the JSON object adhering strictly to the response
schema. Write the JSON on one line, with no indentation and no line breaks
between tokens. No markdown fences, no explanation, no preamble."""

REFERENCES_CHUNK_PROMPT = _PROMPT_ROLE + """\
You will be given lines from the reference list of a scientific text. Each line
starts with a label such as `L675|`. The label names the line. It is not part
of the text.

Your task is to extract every reference entry that starts in the requested
range of labels.

-   Set `id` to the label of the line on which the entry starts, followed by
    the first two words of that line, for example `L675 Alan Akbik`. Do not
    number the references yourself.
-   Emit the entries in the order in which they appear.
-   The requested range is given below the lines. Lines outside the range are
    context: read them to complete an entry that starts inside the range, and
    never extract an entry that starts outside the range.
-   Some lines belong to no reference entry, for example headings, page
    markers, or running headers. Ignore those lines. Return an empty
    `references` list if no reference entry starts in the range.
""" + _REFERENCE_FIELD_LIST + _REFERENCE_FIELD_RULES + _CHUNK_OUTPUT_FORMAT

CITATIONS_CHUNK_PROMPT = (
    _PROMPT_ROLE
    + """\
You will be given one chunk of a scientific text, and the reference list of
that text.

Your task will be to find every citation in the chunk, and to identify in the
respective citation contexts the points which are attributed to each cited
work (more details below).

The input has these parts:

-   `<bibliography>`: the reference list. Each line starts with a label such as
    `L675|`. The label names the line. It is not part of the text. Use the
    reference list only to find the entry that a citation anchor points to.
-   `<context_before>` and `<context_after>`: the text right before and right
    after the chunk. Read them to understand sentences that cross a border of
    the chunk.
-   `<chunk>`: the text to work on. Extract every citation whose citation
    anchor is in the chunk, and no citation whose anchor is elsewhere.

Detailed Specifications:

"""
    + _ATTRIBUTED_POINT_RULES
    + """\
reference_ids

-   Do not use `ref-1`, `ref-2`, ... as ids. In `reference_ids`, name an entry
    of the reference list by the label of the line on which the entry starts,
    followed by the first two words of that line, for example
    `L675 Alan Akbik`.
"""
    + _REFERENCE_ID_RULES
    + """\
-   Do not copy entries of the reference list into `references`.
-   A cited work can lack an entry in the reference list, for example a URL in
    a footnote. Add such a work to `references` with the id `new-1`, `new-2`,
    ..., and use that id in `reference_ids`. Extract its fields as follows.
"""
    + _REFERENCE_FIELD_LIST
    + _REFERENCE_FIELD_RULES
    + _GENERAL_CONTEXT_RULES
    + _CHUNK_OUTPUT_FORMAT
)

_EXTRACTION_PROPERTIES = cast(
    Mapping[str, object], CLAIMS_AND_REFS_SCHEMA['properties']
)

REFERENCES_CHUNK_SCHEMA: dict[str, object] = {
    'type': 'object',
    'properties': {'references': _EXTRACTION_PROPERTIES['references']},
    'required': ['references'],
}

CITATIONS_CHUNK_SCHEMA: dict[str, object] = {
    'type': 'object',
    'properties': {
        'citations': _EXTRACTION_PROPERTIES['citations'],
        'references': _EXTRACTION_PROPERTIES['references'],
        'general_context': _EXTRACTION_PROPERTIES['general_context'],
    },
    'required': ['citations'],
}

_CHUNK_CALLS: dict[str, tuple[str, Mapping[str, object]]] = {
    'references': (REFERENCES_CHUNK_PROMPT, REFERENCES_CHUNK_SCHEMA),
    'citations': (CITATIONS_CHUNK_PROMPT, CITATIONS_CHUNK_SCHEMA),
}


# ── Reference Normalization & Gemini Parsing ─────────────────────────────────


def _clean_str(val: object) -> str:
  """Strip and return non-null string representation."""
  if val is None:
    return ''
  return str(val).strip()


def _normalize_author_triple(
    author_item: AuthorInput | object,
) -> AuthorTriple:
  """Converts an author dict, sequence, or string into [first, last, type]."""
  if isinstance(author_item, dict):
    firstname = _clean_str(
        author_item.get('firstname') or author_item.get('firstnames')
    )
    surname = _clean_str(author_item.get('name') or author_item.get('surname'))
    raw_type = _clean_str(author_item.get('authortype')) or 'person'
    author_type = (
        raw_type
        if raw_type in ('person', 'organization', 'et al.')
        else 'person'
    )
    return [firstname, surname, author_type]

  if isinstance(author_item, (list, tuple)):
    firstname = _clean_str(author_item[0]) if len(author_item) > 0 else ''
    surname = _clean_str(author_item[1]) if len(author_item) > 1 else ''
    raw_type = (
        _clean_str(author_item[2]) if len(author_item) > 2 else ''
    ) or 'person'
    if (not firstname and surname.lower().rstrip('.') == 'et al') or (
        not surname and firstname.lower().rstrip('.') == 'et al'
    ):
      author_type = 'et al.'
    else:
      author_type = (
          raw_type
          if raw_type in ('person', 'organization', 'et al.')
          else 'person'
      )
    return [firstname, surname, author_type]

  text = _clean_str(author_item)
  if not text:
    return ['', '', 'person']
  if text.lower().rstrip('.') == 'et al':
    return ['', 'et al.', 'et al.']
  parts = text.rsplit(' ', 1)
  if len(parts) == 2:
    return [parts[0].strip(), parts[1].strip(), 'person']
  return ['', parts[0].strip(), 'person']


def _normalize_year_str(raw_year: object) -> str:
  """Normalize a year string (e.g. '2018a' -> '2018'), or '' if invalid."""
  s = _clean_str(raw_year)
  if not s:
    return ''
  m = _YEAR_SUFFIX_PAT.match(s)
  if m:
    return m.group(1)
  if _FOUR_DIGIT_YEAR_PAT.match(s):
    return s
  return ''


def _normalize_urls_and_doi(
    raw_doi: object,
    raw_urls: object,
    legacy_url: object = None,
) -> tuple[str, list[str]]:
  """Clean `doi` and `urls`, promoting explicit DOIs from `urls` when needed."""
  candidate_urls: list[str] = []
  if isinstance(raw_urls, (list, tuple)):
    for item in raw_urls:
      s = _clean_str(item)
      if s:
        candidate_urls.append(s)
  elif isinstance(raw_urls, str) and _clean_str(raw_urls):
    candidate_urls.append(_clean_str(raw_urls))
  if legacy_url and _clean_str(legacy_url):
    candidate_urls.append(_clean_str(legacy_url))

  cleaned_doi = vru.clean_doi(_clean_str(raw_doi))
  if not vru.BARE_DOI_PAT.match(cleaned_doi):
    cleaned_doi = ''

  normalized_urls: list[str] = []
  seen_urls: set[str] = set()
  for u in candidate_urls:
    maybe_doi = vru.clean_doi(u)
    if vru.BARE_DOI_PAT.match(maybe_doi):
      if not cleaned_doi:
        cleaned_doi = maybe_doi
      uri = u if _HTTP_URI_PAT.match(u) else f'https://doi.org/{maybe_doi}'
    elif _HTTP_URI_PAT.match(u):
      uri = u
    else:
      continue
    if uri not in seen_urls:
      seen_urls.add(uri)
      normalized_urls.append(uri)

  return cleaned_doi, normalized_urls


def _is_venue_vol_pages_artifact(
    title: str, journal: str, volume: str, pages: str
) -> bool:
  """Returns True if `title` is merely a combination of journal/volume/pages."""
  t_norm = vru.normalize_text(title)
  if not t_norm:
    return False
  j_norm = vru.normalize_text(journal)
  v_norm = vru.normalize_text(volume)
  p_norm = vru.normalize_text(pages)

  if v_norm or p_norm:
    vol_page_tokens = set(' '.join(p for p in (v_norm, p_norm) if p).split())
    combined_tokens = set(j_norm.split()) | vol_page_tokens
    title_tokens = t_norm.split()
    if (
        title_tokens
        and all(tok in combined_tokens for tok in title_tokens)
        and any(tok in vol_page_tokens for tok in title_tokens)
    ):
      return True

  if j_norm and t_norm.startswith(j_norm):
    remainder = t_norm[len(j_norm) :].strip().split()
    if remainder and all(_VOL_PAGE_TOKEN_PAT.match(tok) for tok in remainder):
      return True

  return False


def normalize_for_citations_viewer(
    parsed: ExtractionResponse,
) -> ExtractionResponse:
  """Normalizes parsed claims and references into `extraction.schema.json`.

  - Formats author entries as 3-element lists: `[firstname, surname, type]`.
  - Ensures sequential `'ref-1'`, `'ref-2'`, ... IDs and remaps `reference_ids`.
  - Clears `title` to `""` when the LLM populated it with a
    `"<journal>, <volume>, <pages>"` citation artifact on title-less references.
  - Promotes explicit DOIs from `urls` when `doi` is empty, and ensures `urls`
    contains only valid URIs.
  - Normalizes year suffixes (`'2018a'` -> `'2018'`) and strips schema-invalid
    empty fields or unknown properties.

  Args:
    parsed: Raw extraction payload returned by the LLM.

  Returns:
    Normalized payload conforming to `extraction.schema.json`.
  """
  raw_refs = parsed.get('references') or []
  normalized_refs: list[Reference] = []
  id_remap: dict[str, str | None] = {}

  for idx, raw_ref in enumerate(raw_refs):
    if not isinstance(raw_ref, Mapping):
      continue
    ref = dict(raw_ref)
    orig_id = _clean_str(ref.get('id')) or f'ref-{idx + 1}'

    authors_raw = ref.get('authors') or []
    normalized_authors: list[AuthorTriple] = []
    if isinstance(authors_raw, Sequence) and not isinstance(authors_raw, str):
      for a in authors_raw:
        triple = _normalize_author_triple(a)
        if triple[0] or triple[1] or triple[2] == 'et al.':
          normalized_authors.append(triple)

    title = _clean_str(ref.get('title'))
    journal = _clean_str(ref.get('journal'))
    volume = _clean_str(ref.get('volume'))
    pages = _clean_str(ref.get('pages'))
    if _is_venue_vol_pages_artifact(title, journal, volume, pages):
      title = ''
    year = _normalize_year_str(ref.get('year'))
    doi, urls = _normalize_urls_and_doi(
        ref.get('doi'), ref.get('urls'), ref.get('url')
    )

    # `extraction.schema.json` requires `(title + authors)`, `doi`, or
    # `(non-empty authors + year)`. Skip completely empty hallucinated stubs.
    has_real_author = any(
        (t[0] or t[1])
        and t[2] != 'et al.'
        and t[1].lower().rstrip('.') != 'et al'
        for t in normalized_authors
    )
    has_identifiable_metadata = (
        bool(title) or bool(doi) or (has_real_author and bool(year))
    )
    if not has_identifiable_metadata:
      logger.warning(
          'Dropping unidentifiable reference stub %s lacking title, doi, and'
          ' author+year.',
          orig_id,
      )
      id_remap.setdefault(orig_id, None)
      continue

    new_id = f'ref-{len(normalized_refs) + 1}'
    if id_remap.get(orig_id) is None:
      id_remap[orig_id] = new_id

    guessed_type = _clean_str(ref.get('guessed_type'))
    if guessed_type not in _ALLOWED_GUESSED_TYPES:
      is_sci = ref.get('is_scientific_paper')
      if isinstance(is_sci, bool) and not is_sci:
        guessed_type = 'presentation'
      else:
        guessed_type = 'paper'

    clean_ref: Reference = {
        'id': new_id,
        'title': title,
        'authors': normalized_authors,
        'guessed_type': guessed_type,
    }
    if year:
      clean_ref['year'] = year
    if journal:
      clean_ref['journal'] = journal
    if volume:
      clean_ref['volume'] = volume
    if pages:
      clean_ref['pages'] = pages
    if publisher := _clean_str(ref.get('publisher')):
      clean_ref['publisher'] = publisher
    if doi:
      clean_ref['doi'] = doi
    if urls:
      clean_ref['urls'] = urls

    normalized_refs.append(clean_ref)

  valid_ref_ids = {str(r['id']) for r in normalized_refs}
  normalized_citations: list[Citation] = []
  for raw_cit in parsed.get('citations') or []:
    if not isinstance(raw_cit, Mapping):
      continue
    raw_snippets = raw_cit.get('snippets') or []
    snippets = [
        str(s) for s in raw_snippets if isinstance(s, str) and s.strip()
    ]
    if not snippets:
      continue

    mapped_ref_ids: list[str] = []
    for rid in raw_cit.get('reference_ids') or []:
      rid_str = _clean_str(rid)
      mapped = id_remap[rid_str] if rid_str in id_remap else rid_str
      if mapped and mapped in valid_ref_ids and mapped not in mapped_ref_ids:
        mapped_ref_ids.append(mapped)
    if not mapped_ref_ids:
      continue

    points: list[AttributedPoint] = []
    for pt in raw_cit.get('attributed_points') or []:
      if not isinstance(pt, Mapping):
        continue
      pt_text = _clean_str(pt.get('text'))
      if not pt_text:
        continue
      raw_idx = pt.get('snippet_index', 0)
      try:
        snippet_idx = max(0, min(int(raw_idx), len(snippets) - 1))
      except (TypeError, ValueError):
        snippet_idx = 0
      points.append({
          'text': pt_text,
          'directly_verifiable': bool(pt.get('directly_verifiable', True)),
          'unambiguously_attributed': bool(
              pt.get('unambiguously_attributed', True)
          ),
          'snippet_index': snippet_idx,
      })
    if not points:
      continue

    normalized_citations.append({
        'attributed_points': points,
        'reference_ids': mapped_ref_ids,
        'snippets': snippets,
    })

  raw_ctx = parsed.get('general_context') or []
  general_context = [_clean_str(item) for item in raw_ctx if _clean_str(item)]

  return {
      'references': normalized_refs,
      'citations': normalized_citations,
      'general_context': general_context,
  }


def call_gemini_extract(
    text_content: str,
    model: str = DEFAULT_PARSE_MODEL,
    max_retries: int = 3,
    delay: float = 2.0,
) -> ExtractionResponse:
  """Calls Gemini to parse claims, citations, and references into JSON.

  Args:
    text_content: Text content to extract claims and references from.
    model: Gemini model identifier.
    max_retries: Number of attempts. A cut-off reply is not retried.
    delay: Initial backoff delay between retries in seconds.

  Returns:
    The parsed extraction payload.
  """
  last_error: Exception | None = None

  for attempt in range(max_retries):
    try:
      parsed_json = text_utils.call_llm_json(
          prompt=text_utils.wrap_untrusted(text_content, 'input_text'),
          schema=CLAIMS_AND_REFS_SCHEMA,
          system_prompt=SYSTEM_PROMPT,
          model=model,
      )
      if not isinstance(parsed_json, dict):
        raise ValueError('Expected JSON object response')
      return parsed_json
    except text_utils.TruncatedResponseError as e:
      # The same input would be cut off again.
      raise RuntimeError(
          f'Failed to parse claims and references with Gemini: {e}'
      ) from e
    except env_utils.RETRYABLE_LLM_ERRORS as e:
      last_error = e
      backoff = delay * (attempt + 1)
      if attempt < max_retries - 1:
        logger.warning(
            'Gemini parsing attempt %d/%d failed (%s: %s). Retrying in'
            ' %.1fs...',
            attempt + 1,
            max_retries,
            type(e).__name__,
            e,
            backoff,
        )
        time.sleep(backoff)
      else:
        logger.error(
            'Gemini parsing failed after %d retries (%s: %s)',
            max_retries,
            type(e).__name__,
            e,
        )

  raise RuntimeError(
      f'Failed to parse claims and references with Gemini: {last_error}'
  ) from last_error


def extract_claims_and_refs(
    text_content: str, model: str = DEFAULT_PARSE_MODEL
) -> ExtractionResponse:
  """Parses claims, citations, and references, in parallel chunks if long.

  Short text, or text whose chunked result cannot be trusted, uses the single
  call of `call_gemini_extract`.

  Args:
    text_content: Text content to extract claims and references from.
    model: Gemini model identifier.

  Returns:
    The parsed extraction payload.
  """

  def call_json(kind: str, user_text: str) -> Mapping[str, object]:
    system_prompt, schema = _CHUNK_CALLS[kind]
    parsed = text_utils.call_llm_json(
        prompt=user_text,
        schema=schema,
        system_prompt=system_prompt,
        model=model,
    )
    if not isinstance(parsed, dict):
      raise ValueError('Expected JSON object response')
    return parsed

  parsed = chunked_extraction.extract(text_content, call_json)
  if parsed is not None:
    return cast(ExtractionResponse, parsed)
  return call_gemini_extract(text_content=text_content, model=model)


# ── Unified Pipeline Orchestrator ────────────────────────────────────────────


def extract_base_stem(file_path: str) -> str:
  """Extracts base document stem, stripping common citation extensions."""
  base = os.path.basename(file_path)
  for suffix in (
      '_refs.md',
      '.pdf',
      '.md',
      '.txt',
  ):
    if base.lower().endswith(suffix):
      return base[: -len(suffix)]
  return os.path.splitext(base)[0]


def resolve_single_input(input_file: str | None) -> str:
  """Resolves and validates the single input file path."""
  if not input_file:
    raise ValueError('Please specify an input file via --input_file.')
  path = os.path.expanduser(input_file)
  if not os.path.exists(path):
    raise FileNotFoundError(f'Input file not found: {path}')
  if os.path.isdir(path):
    raise ValueError(
        f'Expected a file, but got a directory: {path}. '
        'Please specify a single file.'
    )
  if os.path.isfile(path):
    return path
  raise ValueError(f'Input path is not a regular file: {path}')


def _check_and_resolve_model(flag: str, label: str, model: str) -> str:
  """Validates `model` and returns its Language Server catalog key."""
  try:
    resolved, _ = text_utils.resolve_model_details(model)
  except (text_utils.ModelNotFoundError, text_utils.ModelCatalogError) as e:
    raise ValueError(f'{flag} {model!r}: {e}') from e
  except (OSError, ValueError, RuntimeError) as e:
    logger.warning(
        'Could not resolve model %r via Language Server (%s: %s); keeping'
        ' configured name.',
        model,
        type(e).__name__,
        e,
    )
    return model
  logger.info('%s model: %s -> %s', label, model, resolved)
  return resolved


def check_existence(
    input_path: str,
    output_dir: str | None = None,
    parsed_refs_dir: str | None = None,
    reports_dir: str | None = None,
    crossref_api_key: str | None = None,
    openalex_api_key: str | None = None,
    parse_model: str | None = None,
    compare_model: str | None = None,
    use_llm: bool = True,
    workers: int = 2,
    overwrite: bool = True,
    uri_resolve_method: str = pdf_to_markdown.DEFAULT_URI_RESOLVE_METHOD,
) -> CheckExistenceSummary:
  """Runs the end-to-end existence verification pipeline on a single document.

  When `parsed_refs_dir` and `reports_dir` are omitted, writes flat viewer
  artifacts (`<output_dir>/extraction.json` and
  `<output_dir>/verification.json`). When `parsed_refs_dir` or `reports_dir`
  are explicitly specified, writes `<parsed_refs_dir>/<stem>_parsed.json` and
  `<reports_dir>/<stem>_report.json`.

  Args:
    input_path: Path to input PDF (.pdf) or Markdown (.md / .txt).
    output_dir: Base directory for output artifacts.
    parsed_refs_dir: Directory for parsed claims/references JSON files.
    reports_dir: Directory for JSON verification reports.
    crossref_api_key: Optional Crossref Plus API key.
    openalex_api_key: Optional OpenAlex API key.
    parse_model: Language Server model ID/name, model tier (`flash_lite`,
      `flash`, `pro`), or `inherit` for claims and reference parsing, or None to
      read `CITATION_CHECKER_PARSE_MODEL` / `CITATION_CHECKER_MODEL` /
      `DEFAULT_PARSE_MODEL`.
    compare_model: Language Server model ID/name, model tier (`flash_lite`,
      `flash`, `pro`), or `inherit` for LLM mismatch re-evaluation, or None to
      read `CITATION_CHECKER_COMPARE_MODEL` / `CITATION_CHECKER_MODEL` /
      `DEFAULT_COMPARE_MODEL`.
    use_llm: Whether to run LLM re-evaluation of mismatched attributes.
    workers: Parallel workers for candidate lookup.
    overwrite: Whether to overwrite existing intermediate files.
    uri_resolve_method: Method for resolving embedded PDF URI annotations.

  Returns:
    Dictionary containing output paths, reference counts, and status.

  Raises:
    RuntimeError: If PDF-to-Markdown conversion fails.
    ValueError: If the Antigravity Language Server is not available when
      parsing is required, or cannot run `parse_model` or `compare_model`.
  """
  t0 = time.time()
  env_utils.load_user_env()
  effective_parse_model = text_utils.resolve_configured_model(
      parse_model,
      text_utils.PARSE_MODEL_ENV_VAR,
      DEFAULT_PARSE_MODEL,
  )
  effective_compare_model = text_utils.resolve_configured_model(
      compare_model,
      text_utils.COMPARE_MODEL_ENV_VAR,
      DEFAULT_COMPARE_MODEL,
  )
  stem = extract_base_stem(input_path)

  # Configure output directories
  if not output_dir:
    output_dir = os.path.dirname(os.path.abspath(input_path)) or '.'
  os.makedirs(output_dir, exist_ok=True)
  lookup_refs.use_private_rate_limit_dir(output_dir)

  if parsed_refs_dir:
    os.makedirs(parsed_refs_dir, exist_ok=True)
    parsed_json_path = os.path.join(parsed_refs_dir, f'{stem}_parsed.json')
  else:
    parsed_json_path = os.path.join(output_dir, 'extraction.json')

  if reports_dir:
    os.makedirs(reports_dir, exist_ok=True)
    report_json_path = os.path.join(reports_dir, f'{stem}_report.json')
  else:
    report_json_path = os.path.join(output_dir, 'verification.json')

  # Configure API keys
  effective_openalex_key = openalex_api_key or os.environ.get(
      'OPENALEX_API_KEY'
  )
  effective_crossref_key = crossref_api_key or os.environ.get(
      'CROSSREF_API_KEY'
  )

  lookup_refs.configure_api_keys(
      openalex_key=effective_openalex_key,
      crossref_key=effective_crossref_key,
  )

  # Check the models first, so a bad one fails before the PDF and lookup work.
  resolved_parse_model = effective_parse_model
  resolved_compare_model: str | None = None
  will_parse = overwrite or not os.path.exists(parsed_json_path)
  if text_utils.llm_available():
    if will_parse:
      resolved_parse_model = _check_and_resolve_model(
          '--parse_model', 'Parse', effective_parse_model
      )
    if use_llm:
      resolved_compare_model = _check_and_resolve_model(
          '--compare_model', 'Compare', effective_compare_model
      )

  # ── Step 1: Obtain clean Markdown ──────────────────────────────────────────
  logger.info('>>> Step 1: Processing input document (%s)...', input_path)
  is_pdf = input_path.lower().endswith('.pdf')

  if is_pdf:
    md_text, msg = pdf_to_markdown.process_pdf_markdown(
        input_path, uri_resolve_method=uri_resolve_method
    )
    if md_text is None:
      raise RuntimeError(f'Failed to extract markdown from PDF: {msg}')
    logger.info('Extracted markdown from PDF (%s)', msg)
  else:
    with open(input_path, 'r', encoding='utf-8') as f:
      md_text = f.read()

  # ── Step 2: Parse claims and references with Gemini ────────────────────────
  logger.info('>>> Step 2: Parsing claims and references with Gemini...')
  if not will_parse:
    logger.info('Using existing parsed references: %s', parsed_json_path)
    with open(parsed_json_path, 'r', encoding='utf-8') as f:
      parsed_data = json.load(f)
  else:
    if not text_utils.llm_available():
      raise ValueError(
          'The Antigravity Language Server is required for parsing claims and'
          ' refs.'
      )
    t_parse = time.time()
    parsed_data = extract_claims_and_refs(md_text, model=effective_parse_model)
    parsed_data = normalize_for_citations_viewer(parsed_data)
    with open(parsed_json_path, 'w', encoding='utf-8') as f:
      json.dump(parsed_data, f, indent=2, ensure_ascii=False)
    logger.info(
        'Parsed %d references, %d citations in %.1fs -> %s',
        len(parsed_data.get('references', [])),
        len(parsed_data.get('citations', [])),
        time.time() - t_parse,
        parsed_json_path,
    )

  num_refs = len(parsed_data.get('references', []))
  report: list[VerificationResult] = []
  if num_refs == 0:
    logger.warning('No references found in input document.')
    with open(report_json_path, 'w', encoding='utf-8') as f:
      json.dump([], f, indent=2, ensure_ascii=False)
    logger.info('Saved empty verification report to %s', report_json_path)
  else:
    # ── Step 3: Candidate Lookup (Crossref + OpenAlex) ────────────────────────
    logger.info(
        '>>> Step 3: Looking up %d candidate references via Crossref +'
        ' OpenAlex...',
        num_refs,
    )
    prefetch_cache = lookup_refs.build_prefetch_cache(
        parsed_data.get('references', [])
    )
    lookup_report = lookup_refs.process_file(
        input_data=parsed_data,
        source_name=parsed_json_path,
        workers=workers,
        prefetch_cache=prefetch_cache,
    )

    # ── Step 4: Attribute Comparison & Verdict Classification ────────────────
    logger.info('>>> Step 4: Evaluating candidates and classifying verdicts...')
    report = compare_refs.process_file(
        lookup_data=lookup_report,
        source_name=parsed_json_path,
        output_json_path=report_json_path,
        model=effective_compare_model,
        use_llm=use_llm,
    )
    logger.info('Saved verification report to %s', report_json_path)

  # ── Step 5: Schema Validation ──────────────────────────────────────────────
  extraction_valid = True
  if os.path.exists(_EXTRACTION_SCHEMA_PATH):
    logger.info('>>> Step 5a: Validating extraction JSON schema...')
    extraction_valid = validate_output.validate(
        data_path=parsed_json_path, schema_path=_EXTRACTION_SCHEMA_PATH
    )
  else:
    logger.warning('Extraction schema not found at %s', _EXTRACTION_SCHEMA_PATH)

  verification_valid = False
  if os.path.exists(_VERIFICATION_SCHEMA_PATH):
    logger.info('>>> Step 5b: Validating verification report schema...')
    verification_valid = validate_output.validate(
        data_path=report_json_path, schema_path=_VERIFICATION_SCHEMA_PATH
    )
  else:
    logger.warning(
        'Verification schema not found at %s', _VERIFICATION_SCHEMA_PATH
    )

  schema_valid = extraction_valid and verification_valid
  total_time = time.time() - t0
  logger.info('Verification pipeline completed in %.1fs!', total_time)

  return {
      'status': 'OK' if schema_valid else 'VALIDATION_FAILED',
      'num_references': num_refs,
      'parsed_json_path': parsed_json_path,
      'report_json_path': report_json_path,
      'parse_model': resolved_parse_model,
      'compare_model': resolved_compare_model,
      'total_time_seconds': total_time,
      'needs_web_search': [
          str(entry.get('ref_id'))
          for entry in report
          if entry.get('status') in _WEB_SEARCH_STATUSES
      ],
  }


# ── CLI Interface ────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
  """Constructs the CLI argument parser for check_existence.py."""
  parser = argparse.ArgumentParser(
      description=(
          'Single-input citation existence verification and claims extraction.'
      ),
      allow_abbrev=False,
  )
  parser.add_argument(
      '--input_file',
      required=True,
      help='Path to input document (.pdf, .md, or .txt).',
  )
  parser.add_argument(
      '--output_dir',
      default=None,
      help=(
          'Directory for extraction.json and verification.json (default: same'
          ' directory as input).'
      ),
  )
  parser.add_argument(
      '--parsed_refs_dir',
      default=None,
      help=(
          'Optional override directory for <stem>_parsed.json (defaults to'
          ' <output_dir>/extraction.json when omitted).'
      ),
  )
  parser.add_argument(
      '--reports_dir',
      default=None,
      help=(
          'Optional override directory for <stem>_report.json (defaults to'
          ' <output_dir>/verification.json when omitted).'
      ),
  )
  parser.add_argument(
      '--parse_model',
      default=None,
      help=(
          'Language Server model ID/name, model tier (flash_lite, flash, pro),'
          ' or inherit for claims/refs extraction (env:'
          f' {text_utils.PARSE_MODEL_ENV_VAR} / {text_utils.MODEL_ENV_VAR};'
          f' default: {DEFAULT_PARSE_MODEL}).'
      ),
  )
  parser.add_argument(
      '--compare_model',
      default=None,
      help=(
          'Language Server model ID/name, model tier (flash_lite, flash, pro),'
          ' or inherit for LLM comparison (env:'
          f' {text_utils.COMPARE_MODEL_ENV_VAR} / {text_utils.MODEL_ENV_VAR};'
          f' default: {DEFAULT_COMPARE_MODEL}).'
      ),
  )
  parser.add_argument(
      '--no_llm',
      action='store_true',
      default=False,
      help='Disable LLM re-evaluation of mismatched attributes.',
  )
  parser.add_argument(
      '--workers',
      type=int,
      default=2,
      help='Parallel workers for candidate reference lookups (default: 2).',
  )
  parser.add_argument(
      '--no_overwrite',
      action='store_true',
      default=False,
      help='Skip regenerating existing extraction output file.',
  )
  parser.add_argument(
      '--uri_resolve_method',
      choices=pdf_to_markdown.URI_RESOLVE_METHODS,
      default=pdf_to_markdown.DEFAULT_URI_RESOLVE_METHOD,
      help=(
          'Method for resolving embedded PDF URI annotations '
          f'(default: {pdf_to_markdown.DEFAULT_URI_RESOLVE_METHOD}).'
      ),
  )
  return parser


def main(argv: Sequence[str] | None = None) -> None:
  """CLI entry point for check_existence.py."""
  env_utils.load_user_env()
  parser = build_parser()
  args = parser.parse_args(argv)

  try:
    input_path = resolve_single_input(args.input_file)
  except Exception as e:
    parser.error(str(e))
    return

  try:
    res = check_existence(
        input_path=input_path,
        output_dir=args.output_dir,
        parsed_refs_dir=args.parsed_refs_dir,
        reports_dir=args.reports_dir,
        parse_model=args.parse_model,
        compare_model=args.compare_model,
        use_llm=not args.no_llm,
        workers=args.workers,
        overwrite=not args.no_overwrite,
        uri_resolve_method=args.uri_resolve_method,
    )
  except ValueError as e:
    parser.error(str(e))
    return

  needs_search = res['needs_web_search']
  print(f"\nExtraction:       {res['parsed_json_path']}")
  print(f"Verification:     {res['report_json_path']}")
  print(f"Parse model:      {res['parse_model']}")
  print(f"Compare model:    {res['compare_model'] or 'disabled'}")
  print(
      f'Needs web search: {len(needs_search)}'
      + (f" ({', '.join(needs_search)})" if needs_search else '')
  )
  print(f"Status:           {res['status']}")

  if res['status'] != 'OK':
    sys.exit(1)


if __name__ == '__main__':
  logging.basicConfig(
      level=logging.INFO,
      format='%(asctime)s [%(levelname)s] %(message)s',
      datefmt='%H:%M:%S',
  )
  main()
