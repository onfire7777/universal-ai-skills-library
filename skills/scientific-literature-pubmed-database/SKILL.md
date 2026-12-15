---
name: pubmed-database
description: >-
  Search PubMed for scientific literature, including published clinical trials.
  Fetch abstracts and full text. Link published research to biological databases
  (gene, protein, nucleotide, PubChem) to discover associations between papers
  and specific compounds or genes. Verify medical spelling, match raw citations,
  and cache result sets for bulk processing. Interfaces NCBI E-utilities and PMC
  BioC APIs.
metadata:
  publisher: google
---

# PubMed API

## Prerequisites

1.  **`uv`**: Read the `uv` skill and follow its Setup instructions to ensure
    `uv` is installed and on PATH.
2.  **User Notification**: If `.licenses/pubmed_database_LICENSE.txt` does not
    already exist in the workspace root directory then (1) prominently notify
    the user to check the terms at https://pubmed.ncbi.nlm.nih.gov/disclaimer/
    and https://www.ncbi.nlm.nih.gov/home/about/policies/ and to always check
    the license of the papers retrieved by the skill for any restrictions, then
    (2) create the file recording the notification text and timestamp. Even if
    the task is concise, this attribution is required in the first response
    containing PubMed data.
3.  **Optional NCBI Credentials (`NCBI_API_KEY`, `USER_EMAIL`)**: `NCBI_API_KEY`
    raises the rate limit from 3 to 10 requests/second (free registration at
    https://www.ncbi.nlm.nih.gov/account/settings/); `USER_EMAIL` identifies the
    caller per NCBI Terms of Use. The skill works without them, but you **MUST**
    use the safe credentials protocol in the `credentials` skill to check for
    and request them if relevant. When guiding the user to add `NCBI_API_KEY`,
    encourage saving it via the plugin's **Accounts** tab → **ncbi** (if their
    client has no Accounts tab, provide the safe terminal command from the
    `credentials` skill to save it to `~/.env`; `USER_EMAIL` is not in the
    Accounts tab and is configured in `~/.env`).

CLI wrapper (`scripts/pubmed_api.py`) for NCBI PubMed E-utilities and PMC BioC
APIs.

## Core Rules

-   **Wrapper Only**: Always execute `scripts/pubmed_api.py` (enforces
    `polite_http` rate limiting). Setting the `NCBI_API_KEY` environment
    variable raises the rate limit from 3 to 10 requests/second. Never call
    NCBI/PMC via `curl`, `wget`, or custom HTTP scripts.
-   **JSON Processing & Context Hygiene**: Filter output files with `jq` or
    Python rather than dumping raw JSON; for >10 abstracts, extract only `pmid`,
    `title`, and `abstract`.
-   **Temporary Files**: To avoid polluting the working directory with JSON
    files, use a temporary directory inside the current directory. When running
    multiple agents or tasks in parallel, ensure each uses a unique subdirectory
    name (e.g., `tmp_$TASK_ID/`) to avoid file collisions. `pubmed_api.py` exits
    with an error if `output_file` already exists.
-   **Batching (N > 10)**: Pass comma-separated IDs or upload via
    `cache_results_history` (`--webenv`/`--query_key`) instead of looping
    one-by-one.
-   **Grounding & Search Bounds**: Report only retrieved PMIDs/IDs; never
    fabricate or guess neighboring PMIDs when results are empty or `title` and
    `abstract` are both `null` (dead record). Stop after 3–5 varied queries if
    no matching papers exist unless asked to be exhaustive.
-   **Citation**: Mention PubMed in the output and list the URLs of all papers
    used (`https://pubmed.ncbi.nlm.nih.gov/<pmid>/`).

## CLI Usage & Recipes

```bash
uv run scripts/pubmed_api.py <output_file> <function_name> <required_args> [--flag value ...]
```

-   List args (`pmids`, `id_list`, `citation_strings`) are comma-separated
    without spaces (`"35113657,31234568"`).
-   Pass `""` for the required positional ID arg when using `--webenv` and
    `--query_key`.
-   Status text prints to stdout; read JSON directly from `<output_file>`.

```bash
# Search -> batch abstracts -> slim
uv run scripts/pubmed_api.py ./s.json search_pubmed "BRCA1[tiab]" --max_results 5
PMIDS=$(jq -r 'join(",")' ./s.json)
uv run scripts/pubmed_api.py ./abs.json fetch_article_abstracts "$PMIDS"
jq '[.[] | {pmid, title, snippet: (.abstract // "")[:500]}]' ./abs.json

# Bulk (N > 10) via NCBI History Server
uv run scripts/pubmed_api.py ./sess.json cache_results_history "$PMIDS"
uv run scripts/pubmed_api.py ./full.json fetch_article_abstracts ""   --webenv "$(jq -r '.webenv' ./sess.json)" --query_key "$(jq -r '.query_key' ./sess.json)"
```

## Functions

-   `search_pubmed <query> [--max_results 10] [--sort_by relevance]` — returns
    PMIDs (`sort_by`: `relevance`, `pub_date`, `Author`, `JournalName`,
    `Title`). Use `YYYY/MM/DD:YYYY/MM/DD[dp]` for date ranges (verify today via
    `date +%Y/%m/%d`), `"[pt]"` for publication types
    (`"Systematic Review"[pt]`, `"Meta-Analysis"[pt]`, `"Clinical Trial"[pt]`),
    and `AND "pmc open access"[filter]` before PMC full-text fetches.
-   `global_database_discovery <query>` — returns `{db: count}` across all NCBI
    databases.
-   `fetch_article_abstracts <pmids> [--webenv ""] [--query_key ""]` — returns
    `[{pmid, title, authors, journal, pubdate, doi, abstract}]`.
-   `get_full_text_pmc <pmid>` — returns `{pmid, full_text}` from the **PMC Open
    Access Subset** (BioC JSON). Being in PMC does not guarantee OA full text;
    if it errors, fall back to `fetch_article_abstracts` (unless the user
    requires full text only).
-   `fetch_database_summary <database> <id_list>` — resolves UIDs from any NCBI
    database (`nuccore`, `protein`, `gene`, `pccompound`) to metadata.
-   `discover_available_links <source_id> [--dbfrom pubmed]` — lists available
    `[{linkname, db}]` ELink bridges.
-   `find_linked_biological_data <source_pmid> <target_database> <linkname>
    [--dbfrom pubmed] [--mindate ""] [--maxdate ""] [--webenv ""] [--query_key
    ""]` — returns linked target UIDs (`mindate`/`maxdate` in `YYYY/MM/DD` for
    `pubmed->pubmed` only). Follow **Discover -> Filter -> Merge** across all
    linknames for a target `db` (e.g., `pubmed_pccompound` +
    `pubmed_pccompound_mesh`); note 4–8 week indexing lag on recent papers.
-   `cache_results_history <pmids>` — returns `{webenv, query_key}` for bulk
    (>10 PMIDs) retrieval/linking.
-   `verify_medical_spelling <term>` — returns `{original, corrected}`.
-   `match_raw_citations <citation_strings>` — resolves 6-field trailing-pipe
    strings (`journal|year|volume|first_page|author_name|key|`) to matched PMIDs
    only (unmatched omitted; keys not returned).

## Detailed References (Optional)

-   [references/search-and-citations.md](references/search-and-citations.md) —
    advanced PubMed tags, ATM/proximity/relaxation rules, and `ecitmatch`
    formatting & fallbacks.
-   [references/linking-and-schemas.md](references/linking-and-schemas.md) —
    common `(target_database, linkname)` pairs, ELink edge cases, and
    `fetch_database_summary` output fields.
