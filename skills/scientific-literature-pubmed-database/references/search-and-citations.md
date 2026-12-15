# Advanced Search & Citation Matching Reference

## PubMed Field Qualifiers (case-insensitive)

-   `[tiab]` / `[ti]`: Title & Abstract / Title only.
-   `[mesh]` / `[majr]` / `[sh]`: MeSH term, Major Topic, or Subheading
    (`"Parkinson disease/genetics"[sh]`).
-   `[pt]`: Publication Type (`"Systematic Review"[pt]`, `"Meta-Analysis"[pt]`,
    `"Clinical Trial"[pt]`, `"Randomized Controlled Trial"[pt]`; exclude via
    `NOT "comment"[pt] NOT "editorial"[pt]`).
-   `[dp]` (`[pdat]`) / `[crdt]` / `[edat]`: Publication, Create, or Entry Date
    (`YYYY/MM/DD:YYYY/MM/DD[dp]`; avoid `dptr`).
-   `[sb]` / `[filter]`: Subsets (`systematic[sb]`, `"free full text"[sb]`,
    `"pmc open access"[filter]`).
-   `[au]` / `[auid]` / `[ad]` / `[ta]` / `[doi]` / `[nm]` / `[la]`: Author,
    ORCID, Affiliation, Journal abbreviation (`Nature[ta]`), DOI, Supplementary
    Concept (drugs/chemicals), Language (`eng[la]`).

## Syntax & Relaxation Rules

-   **Proximity**: `"term1 term2"[tiab:~N]` (`[ti]`, `[tiab]`, `[ad]`).
-   **Boolean Order**: Evaluated left-to-right — parenthesize `(A OR B) AND C`.
-   **ATM & Quoting**: Unquoted words enable Automatic Term Mapping (MeSH);
    quotes force exact contiguous phrases and truncation (`patholog*`) disables
    ATM.
-   **Relaxation Order (pivot after <=3 failed queries)**: (1) Drop `[ti]` /
    `[tiab]` / `[pt]` restrictors, (2) add `OR` synonyms, (3) combine MeSH +
    `[tiab]`, (4) drop weakest constraint and filter locally. For raw accessions
    or CIDs, append
    `AND (accession[tiab] OR "GenBank"[tiab] OR "supplementary"[tiab])`.

## `match_raw_citations` (`ecitmatch`) Formatting & Fallbacks

-   Format: `journal|year|volume|first_page|author_name|key|` (trailing `|`
    required; empty segments valid; comma-separate multiple citations).
-   `journal`: Case-insensitive NLM abbreviation without periods
    (`n engl j med`, `proc natl acad sci`, `j biol chem`).
-   `author_name`: First author only, lowercase `lastname initial`
    (`takahashi k`, `van der berg p`).
-   High-value subsets: `journal + author + year` or
    `journal + volume + first_page`. Drop uncertain fields on retry.
-   Fallbacks: If DOI is known, use
    `search_pubmed "<doi>[doi]" --max_results 1`; otherwise search author +
    journal + year or `"partial title"[ti]`.
