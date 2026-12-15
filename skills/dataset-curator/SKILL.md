---
name: dataset-curator
description: >
  Extracts structured data points, measurements, and annotations from scientific
  literature into strict JSON schemas, with scalable delegation patterns for
  multi-paper collections. Use when the user asks to curate, extract, or compile
  structured datasets from scientific papers.
metadata:
  publisher: google
---

# Scientific Data Curation

A robust, high-fidelity process for extracting structured JSON datasets from
scientific publications, from single papers to large-scale literature corpora.

> [!IMPORTANT] **Every output record carries a `provenance` object.** Include it
> in every record of every output file, whatever the task's schema, key-name
> rules, or example output say, and keep it through verification, merging, and
> the final write (Section 1, Principle 2). For small runs (`<= 10` documents
> and `<= 100` total pages), populate `provenance.fields` and run
> `verify_provenance.py` automatically (Section 2, Step 5). For larger runs
> (`> 10` documents or `> 100` total pages), include only lightweight paper/file
> provenance on the first pass, show an unverified-output disclaimer, and ask
> the user before running verification.

## 1. Core Principles

1.  **Strict Zero-Mock Policy:** NEVER invent, synthesize, or hallucinate data
    points, measurements, publications, or computational results under any
    circumstances. If data is missing in the source materials, populate the
    field with `null` or `""` (as required by the schema) or omit it, and
    document the absence. If an external API or tool fails, output an empty
    container (`[]` or `{}`) with a logged warning.

2.  **Evidence Grounding & Built-In Provenance Tracking:** Every extracted value
    must be grounded directly in downloaded paper files or their supplements,
    and linked to its source file so users can inspect the evidence in the
    Antigravity for Science sidecar viewer (`curated-dataset-viewer`).

    -   **NO EXTRACTION WITHOUT LOCAL FILES:** Every record in the output
        dataset must be linked to a specific file on disk.
    -   **Parametric Knowledge Prohibition:** Generating outputs based on model
        memory or parametric knowledge without opening a physical file on disk
        is a critical system failure.
    -   **Mandatory `provenance` Object:** EVERY output JSON record MUST include
        a `provenance` object compatible with the Curated Dataset Viewer
        sidecar, however the task, schema, or example output is worded.
        Instructions such as "use the EXACT key names", "match this format
        exactly", "only these fields", or "no extra fields" govern the schema's
        own fields; they never remove `provenance`. Never drop, strip, or rename
        `provenance` to make the output match a schema or an example, or because
        you expect a validator, evaluation script, or downstream parser to
        accept only the listed keys. Any key check you write yourself must allow
        `provenance`.

        -   **Larger Runs (`> 10` Documents or `> 100` Total Pages) —
            Lightweight First Pass:** Include only paper/file defaults
            (`paper_id`, `file_path` of the primary source file, plus available
            `source_type` and `page_number` or `table_locator`) on the first
            pass. Skip `provenance.fields` and `verify_provenance.py` unless the
            user opts in or requests verification upfront.
        -   **Small Runs (`<= 10` Documents and `<= 100` Total Pages) or Opt-In
            — Full Per-Field Verification:** Populate `row_anchor` and
            per-column `provenance.fields` entries and run
            `scripts/verify_provenance.py` (Section 2, Step 5):

        ```json
        "provenance": {
          "id": "prov-1",
          "paper_id": "10.1051/0004-6361/202556146",
          "file_path": "/abs/path/to/main.pdf",
          "source_type": "pdf_table",
          "type": "text",
          "page_number": 13,
          "row_anchor": "55 Cnc e",
          "fields": {
            "pl_name": {
              "target_text": "55 Cnc e",
              "box": {"x": 0.068, "y": 0.085, "width": 0.048, "height": 0.015}
            },
            "pl_orbper": {
              "row_anchor": "Pe (d)",
              "target_text": "0.736546 ± 1e-06",
              "normalized": 0.736546,
              "box": {"x": 0.225, "y": 0.101, "width": 0.112, "height": 0.017}
            },
            "pl_bmassj": {
              "page_number": 14,
              "row_anchor": "mesini (M⊕)",
              "target_text": "9.35 ± 0.44",
              "normalized": 0.0294,
              "box": {"x": 0.395, "y": 0.184, "width": 0.087, "height": 0.015}
            },
            "st_teff": {
              "source_type": "pdf_text",
              "page_number": 2,
              "target_text": "effective temperature Teff = 5172 ± 18 K",
              "normalized": 5172,
              "box": {"x": 0.112, "y": 0.440, "width": 0.310, "height": 0.014}
            }
          }
        }
        ```

        *(Note: Populate shared defaults (`paper_id`, `file_path`,
        `source_type`, `page_number`, `row_anchor`) at the top level of
        `provenance`, and map each extracted column name in `provenance.fields`
        to its cell-level provenance entry. Each field entry inherits the
        top-level defaults and specifies `target_text` (the verbatim value/quote
        in the source) and an optional `normalized` value (when converted or
        mapped to the target schema)—plus `page_number`, `file_path`,
        `source_type`, or `row_anchor` whenever that cell comes from a different
        page, file, or table row. A relative `file_path` is resolved against the
        paper directory (`--paper-directory`) first, then against the current
        working directory. A field that cites a different `file_path` inherits
        none of the record's page, table, anchor, or source-type hints and must
        state its own. Running `scripts/verify_provenance.py` will
        deterministically verify each field entry, use `row_anchor` behind the
        scenes to disambiguate which table row/column the cell belongs to, and
        compute a single tight `[0, 1]` bounding box `box` covering strictly
        that cell's value!)*

3.  **Dual Verbatim + Normalized Extraction (Strict Schema Matching, Plus
    `provenance`):** Always separate **verbatim source evidence** (stored inside
    `provenance`) from **prompt-normalized schema values** (stored in top-level
    `<field>` keys, which are what downstream consumers and benchmarks score
    on):

    -   **Top-Level `<field>` = Prompt-Normalized Values:** Every top-level
        field MUST conform to the user prompt's target schema: exact field
        names, data types, canonical identifiers, controlled-vocabulary `enum`
        strings, and converted target units.
    -   **`provenance.fields` = Verbatim `target_text` + Optional `normalized`
        Value:** Keep the exact verbatim quote in `provenance.target_text`, and
        inside `provenance.fields.<field>`, specify the field's verbatim
        string/units from the paper in `target_text` alongside an optional
        `normalized` value (matching the top-level `<field>` value when unit
        conversion, controlled-vocabulary mapping, or identifier
        canonicalization was applied). This ensures provenance verification and
        spreadsheet row matching work seamlessly even when every top-level field
        is normalized.
    -   If the user prompt specifies a detailed schema: adhere to it strictly,
        and add the `provenance` object to each record. If the schema wraps the
        records (e.g. `{"answer": [...]}`), put `provenance` inside each record,
        not at the top level.
    -   If the user prompt does NOT specify a schema, or it's poorly defined:
        infer a reasonable schema for the domain and task (always including the
        `provenance` object), then output it for user review and confirmation
        before proceeding.

4.  **Exhaustive Completeness (High Recall):** Extract ALL qualifying records
    matching the task scope. Never stop after extracting only the first few
    records, first table, or first Excel sheet. Never silently drop valid
    records.

    -   When prompted for "all" or "every" finding, do not debate feasibility.
        Run systematic multi-query sweeps across key sub-domains and cohorts
        rather than stopping at an arbitrary sample.

## 2. Core Curation Workflow

1.  **Query Formulation & Search (if papers are not pre-specified):**

    -   **Prefer OpenAlex first when `OPENALEX_API_KEY` is set:** Start with
        `literature-search-openalex` when `OPENALEX_API_KEY` is available
        (broad cross-disciplinary coverage, DOIs, citation counts, and OpenAlex
        IDs that also feed directly into `paper-finder`'s OpenAlex full-text
        fetching), and supplement with domain-specific databases (e.g., PubMed,
        Europe PMC, arXiv) as needed.
    -   Filter by relevant metadata and study criteria (e.g., study design,
        experimental system, measurement technique, publication date...).

2.  **Schema Formulation (if not pre-defined):**

    -   If not provided by the user, define a strict JSON / Pydantic schema
        reflecting the target domain, containing:
        -   **Target measurements & quantities:** Observed metric or property
            name, numeric value, standard units, uncertainty (error, variance,
            confidence interval), qualifier (e.g., exact, `<`, `>`)...
        -   **System & experimental context:** Subject or material under study
            (e.g., compound, material, organism, gene/protein, cell line),
            experimental conditions (e.g., temperature, concentration, pH,
            timepoint, treatment), methodology/technique...
        -   **Provenance & sidecar grounding (`provenance`):** Shared paper/file
            defaults (`paper_id`, `file_path`, `source_type`, `page_number`,
            `row_anchor`) and optional per-column `fields` entries (each with
            its own `target_text`, `page_number`, optional `row_anchor` or
            `table_locator`, and single `[0, 1]` `box`).

3.  **Paper Retrieval (`paper-finder`) & Decomposition (`paper-processing`):**

    -   **Working Directory & Output Root:** When an active workspace is open,
        use the workspace root as the base for `data/downloads/` and
        `curation_outputs/`. If no active workspace is open, use the
        conversation scratch directory
        `<appDataDir>/brain/<conversation-id>/scratch/` as the working directory
        for `data/downloads/` and `curation_outputs/`.
    -   **Step 3a — Retrieve Papers & Supplements via `paper-finder`:** Read
        and follow the `paper-finder` skill (`SKILL.md`) to download the
        full-text article (`"fulltext_pdf"`, `"fulltext_any"`) and all available
        supplementary materials (`"supplements"`) into
        `data/downloads/<paper_id>/`. Then read the `logs.json` inside the
        paper's folder to check its files. Don't use `data/downloads/logs.json`
        for this: every download run rewrites it, so when papers download in
        parallel it may describe another paper.
    -   **Step 3b — Decompose PDFs, XMLs & Supplements via `paper-processing`:**
        Read and follow the `paper-processing` skill (`SKILL.md`) to decompose
        each downloaded paper directory (`data/downloads/<paper_id>`) into
        `data/downloads/<paper_id>/processed` (producing `paper_manifest.json`
        along with extracted text, tables, and cropped figures). Read these
        processed outputs; never open raw `.pdf` files with a file-reading tool.
        When a subagent is fetching and decomposing its own assigned paper(s),
        prefer chaining `get_papers.py` and `process_paper.py` synchronously in
        the foreground rather than launching background polling tasks (which are
        intended for standalone interactive downloads).
    -   **Zero-Result Rule:** If no papers can be retrieved or all full texts
        are inaccessible, output: `{"status": "INSUFFICIENT_SOURCE_DOCUMENTS",
        "answer": []}` Outputting an empty array with an honest status code is
        ALWAYS strictly preferred over ungrounded output.

4.  **Extraction & Aggregation:**

    > [!IMPORTANT] **Parallelize for Collections (> 3 Papers):** If curating
    > more than 3 papers, delegate extraction across subagents rather than
    > extracting all papers serially in the main context. Refer to **Section 3:
    > Scaling Strategies Across Collection Sizes**.

    -   **Inspect `paper_manifest.json` first:** Check all available PDF tables,
        figures, and supplementary sheets (`.xlsx`, `.csv`, `.tsv`, `.docx`).
        Always check both main text/figures and supplementary tables.
    -   **Tabular Supplements (`.xlsx`, `.xls`, `.csv`, `.tsv`):**
        -   Process tabular data programmatically using `uv run` (`file_parsers`
            from `scripts/file_parsers.py` or `pandas`).
        -   **NEVER** dump massive tables into prompt context or iterate
            row-by-row via LLM tool calls.
        -   Inspect and process **ALL** relevant sheets—do not stop after the
            first sheet.
        -   Set `provenance` to `paper_id`, `file_path`,
            `source_type: "supplement_table"`, and
            `table_locator: {"sheet_name": ..., "row_index": ...}`. When running
            Step 5 verification (`<= 10` docs and `<= 100` pages, or on opt-in),
            populate `record["provenance"]["fields"][column_name]` with
            `{"target_text": <verbatim_cell_value>}` (plus
            `"normalized": <normalized_value>` when normalized) for any column
            whose header or value is normalized (for example, `Treatment` →
            `PrName` or `"Urea application"` → `"Inorganic Fertilizer"`).
            Populate `record["provenance"]["fields"][column_name]` as well for
            any column sourced from another file (such as paper-wide metadata in
            `main.pdf`), setting its `file_path`, `page_number`, and
            `target_text` so `verify_provenance.py` grounds it against that
            file. Only verbatim, un-normalized columns whose header or cell
            value already matches the sheet can omit `fields` and rely on
            `verify_provenance.py` to synthesize per-column `fields` entries
            automatically.
    -   **Narrative Text, PDF Tables, & Figures (`.pdf`, `.txt`, `.png`):**
        -   Set `provenance` to `paper_id`, `file_path`, `source_type`, and
            `page_number`. When running Step 5 verification (`<= 10` docs and
            `<= 100` pages, or on opt-in), also populate
            `record["provenance"]["fields"][column_name]` for each extracted
            non-null column with `target_text`, `row_anchor`, and `page_number`.
        -   **Boolean (`true`/`false`) Columns:** When a boolean field is
            `true`, always ground it in `provenance.fields`. When it is `false`,
            attach `provenance.fields[column_name]` only if the source
            explicitly states the negation or absence (for example, a `"No"`
            table row or explicit exclusion statement); if `false` simply
            reflects that the feature or control was omitted or unmentioned,
            omit `provenance.fields[column_name]` rather than citing an
            unrelated passage.
        -   For PDF figures (`main_img<M>.png` or `main_page<N>.png`), inspect
            the PNG directly with `view_file` (never use OCR), and copy
            `page_number`, `image_file`, and `box` from `paper_manifest.json`
            into `record["provenance"]` (`type: "image"`).
    -   **Large-Run First Pass (`> 10` Documents or `> 100` Pages):** When
        skipping Step 5 on the first pass, write the records with lightweight
        `provenance` directly to the output JSON file, open it in
        `curated-dataset-viewer` if available
        (`[Curated Dataset Viewer](sidecar://scientific-literature/curated_dataset_viewer/ui.html)`),
        state a **disclaimer** in your final response that this is **unverified
        LLM output**, and **ask the user** whether they want to run an
        additional **provenance verification** step that takes more time and
        tokens (omit the question only if the user prompt explicitly says
        *"There will be no further questions"* or *"Stop immediately after
        providing the JSON block"*).

5.  **Deterministic Provenance Verification & Sidecar Enrichment (Automatic for
    `<= 10` Docs & `<= 100` Pages; Opt-In for Larger Runs):**

Run this step automatically when curating `<= 10` documents and `<= 100` total
pages, or when the user opts in / requests verification upfront on a larger run.
Write the records with detailed `provenance.fields` (or `table_locator`) to
`<paper_id>.raw.json`, run `verify_provenance.py`, and write the verified
records to the final output path (then open in `curated-dataset-viewer` if
available):

```bash
uv run <CURATOR_SKILL_DIR>/scripts/verify_provenance.py \
  --input-json curation_outputs/<paper_id>.raw.json \
  --output-json curation_outputs/<paper_id>.json \
  --paper-directory data/downloads/<paper_id>
```

Pass the final output path to `--output-json` (the path the user asked for, when
they named one) so that the verified records and
`<output>.verification_report.json` are written side by side. Never verify into
a scratch file and then copy or rewrite the records at the final path: that
leaves no report next to the output and can drop the enriched `provenance`.

*   **What `verify_provenance.py` enforces:**
    *   Verifies that every `file_path` exists on disk and that every field's
        verbatim `target_text` quote or `table_locator` (`sheet_name`,
        `row_index`) exists inside that file, while leaving normalized top-level
        schema fields and `provenance.fields.<field>.normalized` intact.
    *   Automatically computes the exact normalized `[0, 1]` single `box`
        coordinate on `page_number` for each extracted field in
        `provenance.fields` (using `row_anchor` behind the scenes to lock onto
        the right table row/column), or narrows `table_locator.cell_coordinates`
        to each column's cell (matching by column name, cell value, header
        similarity, or `Ref>Alt` alleles) while stripping redundant parent keys
        so clicking any cell in the Curated Dataset Viewer jumps to that cell's
        page/sheet and highlights its single box or cell.
    *   **Strips any record that fails provenance verification** and writes a
        summary (`verified_records`, `rejected_records`,
        `ungrounded_field_counts`, and per-record `failures` with the rejection
        reason) to `<paper_id>.json.verification_report.json`.
*   **Repair & Failure Reporting:** Read
    `<paper_id>.json.verification_report.json` after each run. When
    `rejected_records` is above zero or `ungrounded_field_counts` is non-empty,
    fix repairable extraction mistakes in `<paper_id>.raw.json` (such as
    truncated `target_text`, wrong `page_number` or `row_anchor`, or cross-file
    columns missing `provenance.fields` entries) and re-run
    `verify_provenance.py`. Stop after 2 repair rounds per paper (3 verifier
    runs in total): keep the verified records already written to
    `<paper_id>.json`, continue with the remaining papers, and never fabricate
    quotes to force a record through verification. If any records remain
    rejected, report the count and failure reasons to the user in your response
    (and pass a concise summary via `update_run(..., message=...)` when
    `curated-dataset-viewer` is open).
*   **Malformed Hints (`Invalid provenance:`):** Explicit malformed values on
    locator or citation keys (`file_path`, `page_number`, `table_locator`,
    `source_type`, `type`, `row_anchor`, `target_text`, or figure metadata)
    reject the record with `Invalid provenance: <key path>: <reason>`. Omit keys
    whose value is unknown or use `null`; pass positive integers (`>= 1`) for
    `page_number` and `table_locator.row_index`, `source_type` in `{"pdf_text",
    "pdf_table", "pdf_figure", "supplement_table", "supplement_text",
    "xml_text"}`, and `type` in `{"text", "image"}`.
*   **Schema, Bounds & Unit Checks:** Confirm top-level structure, physical/
    biological bounds, unit normalization, and exclusion of empty records.

--------------------------------------------------------------------------------

## 3. Scaling Strategies Across Collection Sizes

Choose the appropriate execution model based on the number of papers to curate:

Collection Size | Execution Strategy         | Mechanism
:-------------- | :------------------------- | :--------
**1–3 Papers**  | Direct In-Context Curation | Curate directly within the primary agent turn.
**> 3 Papers**  | Subagent Delegation        | Delegate 1:1 or in small mini-batches to subagents.

--------------------------------------------------------------------------------

### Multi-Paper Collections (> 3 Papers): Subagent Delegation

For collections of more than 3 papers, delegate extraction to subagents:

-   **Paper Retrieval Strategy:** The parent orchestrator may either bulk
    download papers upfront with a single `get_papers.py` call (passing the full
    list of paper identifiers) or let each subagent download and decompose its
    assigned paper(s). However, the parent orchestrator must NOT read or extract
    paper contents into the main context.

-   **No Pre-Search or Exploration Paralysis:** Do not execute broad filesystem
    searches (`find /`, `grep -r`) across the system, `/tmp`, or the workspace
    searching for pre-cached papers or answers. In multi-paper tasks,
    immediately create output directories, write shared domain guidelines to
    disk, and dispatch subagents without delay.

-   **Save Shared Guidelines to Disk:** Before launching subagents, write the
    curation instructions, schema, and domain rules to a shared file in the
    workspace (e.g., `curation_instructions.txt`). Point subagents to this file
    so they have the complete specification without bloating prompts. Subagents
    don't see this skill, so the file MUST also include the `provenance` object
    spec and rules from Section 1 and the rule from Step 3a to read the
    `logs.json` inside each paper's folder rather than the shared
    `data/downloads/logs.json` (plus the `verify_provenance.py` command from
    Section 2, Step 5 when running verification).

-   **Subagent Delegation & Batching (1:1 or Small Mini-Batches):** Choose
    between 1:1 delegation (one paper per subagent) or small mini-batches (e.g.,
    2–5 papers per subagent, processed sequentially one paper at a time) based
    on collection size and paper complexity.

    -   **Avoid Large Batches:** Do not assign large groups of papers (e.g., > 5
        papers) to a single subagent, as context growth across many papers leads
        to shallow extraction, missed tables/supplements, and recall drop.
    -   Whether assigned 1 paper or a small mini-batch, each subagent must
        perform full end-to-end curation for each assigned paper individually:
        retrieving the full text (PDF/XML) and all supplementary files (if not
        already downloaded), decomposing with `process_paper.py`, inspecting
        data tables, extracting records matching the schema, and writing and
        verifying that paper's `curation_outputs/<paper_id>.json` before moving
        to the next paper.
    -   **No Abstract-Only Extraction:** Scientific measurements (e.g., kinetic
        parameters, assay measurements, binding affinities) are very often in
        full-text result tables or supplementary materials. Subagents MUST
        retrieve full-text PDFs/XML and parse tables. Subagents must NEVER
        extract solely from abstracts, and must NEVER mark a paper as having 0
        records based only on reading the abstract without downloading and
        checking the full-text tables and supplements.
    -   Keep concurrent active subagents bounded (e.g., **5–15 subagents** at a
        time) to prevent rate limits, HTTP 502 Bad Gateway errors, and container
        memory exhaustion (OOM). Launch subsequent waves as earlier ones
        complete.
    -   **Bounded Retries:** If a paper fails due to network or extraction
        issues, allow up to **3 retries per paper**. If a paper still cannot be
        retrieved or parsed after 3 attempts, write an empty array `[]` to its
        output file and proceed. Do not enter infinite retry loops or hold up
        the entire batch.
    -   If >80% of subagents in a batch finish, cut off stragglers after 20
        minutes and proceed.

-   **Isolated File-Based Output (Mandatory):**

    -   Create an output directory (e.g., `curation_outputs/`).
    -   For `<= 10` documents and `<= 100` total pages (or on user opt-in), each
        subagent writes `<paper_id>.raw.json` and runs `verify_provenance.py` to
        produce `curation_outputs/<paper_id>.json` (Section 2, Step 5). For
        larger runs (`> 10` documents or `> 100` pages), each subagent writes
        records with lightweight `provenance` directly to `<paper_id>.json` on
        the first pass (or `[]` if no valid records exist).
    -   **Never return raw JSON records in chat messages.** Subagents must reply
        with only a one-line confirmation (e.g.,
        `"Curated 4 records for 12345 to curation_outputs/12345.json"`).
    -   **Never read subagent transcripts or logs.** Do not inspect
        `transcript.jsonl` or `.system_generated/logs/`. Track progress solely
        via output files on disk (`ls curation_outputs/`) or incoming completion
        messages.

-   **Deterministic Aggregation:** Once subagents complete, run a concise Python
    script to glob the `curation_outputs/<paper_id>.json` files (skip
    `*.raw.json` and `*.verification_report.json`), validate the schema fields,
    and merge them into the final dataset without loading them into the
    orchestrator's chat context. Copy each record unchanged, including its
    `provenance` object; never rebuild records from a list of schema keys, which
    drops `provenance`. In the same script, aggregate
    `curation_outputs/*.verification_report.json` so any rejected records and
    failure reasons across papers are summarized for the user (and passed via
    `update_run(..., message=...)` when `curated-dataset-viewer` is open). Write
    the merged dataset to the final output path as soon as the first batch
    finishes, re-run the merge as later batches complete, and open it in
    `curated-dataset-viewer` if available (for unverified runs with `> 10`
    documents or `> 100` pages, include the unverified-output disclaimer and
    opt-in prompt from Section 2, Step 4).
