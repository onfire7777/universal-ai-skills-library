# Output Schemas

All JSON outputs from the `citation-checker` skill live in `<artifact_dir>` and
must validate against their JSON schemas in `<skill_dir>/references/`.

To validate an output file, run:

```bash
uv run "<skill_dir>/scripts/validate_output.py" "<artifact_dir>/<data>.json" "<skill_dir>/references/<schema>.schema.json"
```

--------------------------------------------------------------------------------

## ExtractionResponse

Output of Step 1 (Claim & Reference Extraction). Saved at
`<artifact_dir>/extraction.json`. Schema:
`<skill_dir>/references/extraction.schema.json`

### Example

```json
{
  "references": [
    {
      "id": "ref-1",
      "title": "Highly accurate protein structure prediction with AlphaFold",
      "authors": [["John", "Jumper", "person"], ["Richard", "Evans", "person"]],
      "year": "2021",
      "journal": "Nature",
      "volume": "596",
      "pages": "583-589",
      "doi": "10.1038/s41586-021-03819-2",
      "urls": [],
      "publisher": "Springer Nature",
      "guessed_type": "paper"
    }
  ],
  "citations": [
    {
      "attributed_points": [
        {
          "text": "AlphaFold predicts protein structures with atomic accuracy",
          "directly_verifiable": true,
          "unambiguously_attributed": true,
          "snippet_index": 0
        },
        {
          "text": "The method uses multi-sequence alignments",
          "directly_verifiable": true,
          "unambiguously_attributed": true,
          "snippet_index": 0
        }
      ],
      "reference_ids": ["ref-1"],
      "snippets": ["As shown by Jumper et al. (2021), AlphaFold predicts..."]
    }
  ],
  "general_context": ["The field of protein folding has seen rapid advances."]
}
```

### Field Definitions

| Field                           | Type        | Description               |
| ------------------------------- | ----------- | ------------------------- |
| `references[].id`               | string      | Unique identifier         |
:                                 :             : (`ref-1`, `ref-2`, ...)   :
| `references[].title`            | string      | Paper title (optional;    |
:                                 :             : omitted or `""` when      :
:                                 :             : absent from bibliography) :
| `references[].authors`          | string[3][] | List of `[firstname,      |
:                                 :             : surname, authortype]`     :
:                                 :             : tuples (`person`,         :
:                                 :             : `organization`, or `et    :
:                                 :             : al.`). Each reference     :
:                                 :             : must provide `(title +    :
:                                 :             : authors)`, `doi`, or      :
:                                 :             : `(authors + year)`        :
| `references[].year`             | string      | 4-digit publication year  |
| `references[].journal`          | string      | Journal or venue name     |
| `references[].volume`           | string      | Volume identifier if      |
:                                 :             : available                 :
| `references[].pages`            | string      | Page range or article     |
:                                 :             : number if available       :
| `references[].doi`              | string      | Bare DOI (`10.xxxx/...`)  |
:                                 :             : if available              :
| `references[].urls`             | string[]    | Explicit URLs found in    |
:                                 :             : the citation              :
| `references[].publisher`        | string      | Publisher name (for       |
:                                 :             : books)                    :
| `references[].guessed_type`     | enum        | `paper`, `blog`, `book`,  |
:                                 :             : `dataset`,                :
:                                 :             : `presentation`, or        :
:                                 :             : `software`                :
| `citations`                     | object[]    | Citation entries, in the  |
:                                 :             : order their anchors       :
:                                 :             : appear in the manuscript  :
| `citations[].attributed_points` | object[]    | `{text,                   |
:                                 :             : directly_verifiable,      :
:                                 :             : unambiguously_attributed, :
:                                 :             : snippet_index}` claims    :
| `citations[].reference_ids`     | string[]    | Cited reference IDs in    |
:                                 :             : citation-context order    :
| `citations[].snippets`          | string[]    | Verbatim citing context   |
:                                 :             : from the manuscript       :
| `general_context`               | string[]    | Background statements and |
:                                 :             : acronym definitions not   :
:                                 :             : attributed to a reference :

--------------------------------------------------------------------------------

## VerificationResult

Output of Step 1 & Step 2 (Metadata Verification & Full-Text Provenance). Saved
at `<artifact_dir>/verification.json`. One entry per reference. Schema:
`<skill_dir>/references/verification.schema.json`

### Example

```json
[
  {
    "ref_id": "ref-1",
    "status": "CORRECT",
    "matched_source": "openalex",
    "matched_fields": {
      "title": {"match": "yes", "extracted": "Highly accurate protein...", "found": "Highly accurate protein..."},
      "year": {"match": "yes", "extracted": "2021", "found": "2021"},
      "authors": {"match": "yes", "extracted": ["Jumper"], "found": ["John Jumper", "Richard Evans"]},
      "journal": {"match": "yes", "extracted": "Nature", "found": "Nature"},
      "pages": {"match": "yes", "extracted": "583-589", "found": "583-589"},
      "doi": {"match": "yes", "extracted": "10.1038/s41586-021-03819-2", "found": "10.1038/s41586-021-03819-2"}
    },
    "discrepancies": [],
    "openalex_id": "W3177828909",
    "crossref_doi": "10.1038/s41586-021-03819-2",
    "arxiv_id": null
  },
  {
    "ref_id": "ref-2",
    "status": "CORRECT",
    "matched_source": "web_search",
    "matched_fields": {
      "title": {
        "match": "yes",
        "extracted": "Language Models are Unsupervised Multitask Learners",
        "found": "Language Models are Unsupervised Multitask Learners"
      },
      "year": {"match": "yes", "extracted": "2019", "found": "2019"},
      "authors": {
        "match": "yes",
        "extracted": ["Radford"],
        "found": ["Alec Radford", "Jeffrey Wu", "Rewon Child", "David Luan", "Dario Amodei", "Ilya Sutskever"]
      },
      "journal": {"match": "n/a", "extracted": null, "found": null},
      "pages": {"match": "n/a", "extracted": null, "found": null},
      "doi": {"match": "n/a", "extracted": null, "found": null}
    },
    "discrepancies": [],
    "openalex_id": null,
    "crossref_doi": null,
    "arxiv_id": null,
    "source_urls": [
      "https://cdn.openai.com/better-language-models/language_models_are_unsupervised_multitask_learners.pdf"
    ],
    "fulltext_source": "web_search",
    "fulltext_url": "https://cdn.openai.com/better-language-models/language_models_are_unsupervised_multitask_learners.pdf"
  },
  {
    "ref_id": "ref-3",
    "status": "MAJOR_INCONSISTENCY",
    "matched_source": null,
    "matched_fields": null,
    "discrepancies": ["No record found in CrossRef, OpenAlex or web search"],
    "openalex_id": null,
    "crossref_doi": null,
    "arxiv_id": null
  }
]
```

### Status Values

Set `status` from the field matches (see
[Field Match Rules](#field-match-rules)). The schema rejects a status that does
not follow from them.

| Status                | Meaning                                              |
| --------------------- | ---------------------------------------------------- |
| `CORRECT`             | Every field is `yes` or `n/a` (for titleless catalog |
:                       : matches where `title` is `n/a`, both `authors` and   :
:                       : `year` must be `yes`)                                :
| `MINOR_INCONSISTENCY` | A record was found and neither `title` nor `authors` |
:                       : is `no` (and for titleless references where `title`  :
:                       : is `n/a`, both `authors` and `year` are `yes` or     :
:                       : `partial`), but some field is `partial` or `no`      :
| `MAJOR_INCONSISTENCY` | No source returned a candidate, `title` or `authors` |
:                       : is `no`, or for titleless references (`title` is     :
:                       : `n/a`), `authors` or `year` is `no` or `n/a` (flag   :
:                       : for review; may be fabricated)                       :
| `SKIPPED`             | Non-paper reference (`blog`, `dataset`, `software`,  |
:                       : `presentation`) that web search did not find         :

**Matched Source Values:** `openalex`, `crossref`, `arxiv`, `web_search`, or
`null`.

### Field Match Rules

Set `match` on each field in `matched_fields`. Use `n/a` when the citation or
the found record lacks the field.

-   **Title**: *yes*: the same, ignoring case and punctuation. *partial*: 80% or
    more word overlap (missing subtitle, extra words, small wording changes).
    *no*: under 80% word overlap, or key words differ.
-   **Authors**: *yes*: the same people; initials in place of first names, or a
    list cut short with "et al.", still count. *partial*: the cited first author
    is in the found record, but names are misspelled, missing, extra, or
    reordered. *no*: the cited first author is not in the found record, or most
    cited authors are not.
-   **Year**: *yes*: the same year. *partial*: off by one (for example, online
    and print dates differ). *no*: off by more than one.
-   **Journal**: *yes*: the same venue, including standard abbreviations ("Nat.
    Commun." for "Nature Communications", "NeurIPS" for "Advances in Neural
    Information Processing Systems"). *partial*: another venue for the same
    work, such as a preprint and its published version. *no*: a different venue.
-   **Pages**: *yes*: the same range, ignoring dash style and "pp.". *partial*:
    the same first page with a different or missing last page, or an article
    number in place of a range. *no*: different pages.
-   **DOI**: *yes*: the same after normalizing case and `https://doi.org/`.
    *partial*: the DOI of another version of the same work (such as an arXiv DOI
    for a journal paper). *no*: the DOI of a different work.

List each `partial` or `no` field in `discrepancies` in plain words, for example
`"Year differs: cited 2020, found 2021"`.

If a source returns a candidate that fails the title or authors test, still fill
`matched_fields` with it so the viewer shows the closest match, and set `status`
to `MAJOR_INCONSISTENCY`. Set `matched_fields: null` only when no source returns
anything.

### Optional Web & Full-Text Fields

| Field             | Type           | Description                            |
| ----------------- | -------------- | -------------------------------------- |
| `source_urls`     | string[]       | `http://` or `https://` web URLs used  |
:                   :                : when `matched_source` is `"web_search"` :
| `fulltext_source` | string \| null | Source of the downloaded full text:    |
:                   :                : `"openalex"`, `"arxiv"`, `"pmc"`,      :
:                   :                : `"publisher"`, `"web_search"`, or      :
:                   :                : `null`                                 :
| `fulltext_url`    | string \| null | `http://` or `https://` URL from which |
:                   :                : the full text was downloaded           :

--------------------------------------------------------------------------------

## FactCheckResult

Output of Step 3 (Claim Fact-Checking). Saved at
`<artifact_dir>/fact_check.json`. One entry per claim. Schema:
`<skill_dir>/references/fact_check.schema.json`

### Example

```json
[
  {
    "ref_id": "ref-1",
    "claim": "AlphaFold predicts protein structures with atomic accuracy",
    "verdict": "SUPPORTED",
    "evidence": [
      "We provide the first computational method that can regularly predict protein structures with atomic accuracy even in cases in which no similar structure is known."
    ],
    "evidence_full": "We provide the first computational method that can regularly predict protein structures with atomic accuracy even in cases in which no similar structure is known.",
    "evidence_tags": [[1, 1, 3]],
    "rationale": "The abstract explicitly states atomic accuracy prediction, which matches the claim."
  }
]
```

### Verdict Values

| Verdict        | Meaning                      | `evidence` field            |
| -------------- | ---------------------------- | --------------------------- |
| `SUPPORTED`    | Evidence text from the       | Required — list of verbatim |
:                : reference backs the claim    : quotes from the paper       :
| `INCONCLUSIVE` | Reference contradicts, only  | Optional — verbatim quotes  |
:                : partly supports, or cannot   : of relevant passages, or    :
:                : confirm the claim            : `[]`                        :
| `NO_FULLTEXT`  | No reference PDF or markdown | Empty list (`[]`)           |
:                : full text was available to   :                             :
:                : check                        :                             :

### Field Definitions

| Field           | Type            | Description                            |
| --------------- | --------------- | -------------------------------------- |
| `ref_id`        | string          | Reference ID from `extraction.json`    |
:                 :                 : (`ref-1`, `ref-2`, ...)                :
| `claim`         | string          | Verbatim attributed claim text checked |
| `verdict`       | string          | `SUPPORTED`, `INCONCLUSIVE`, or        |
:                 :                 : `NO_FULLTEXT`                          :
| `evidence`      | list of strings | Verbatim snippets from the reference   |
:                 :                 : paper                                  :
| `evidence_full` | string          | Concatenated resolved evidence text    |
:                 :                 : (empty string when none)               :
| `evidence_tags` | array of arrays | Dataclass coordinates: `[section,      |
:                 :                 : paragraph]` or `[section, paragraph,   :
:                 :                 : sentence]`                             :
| `rationale`     | string          | Short explanation for the verdict      |
