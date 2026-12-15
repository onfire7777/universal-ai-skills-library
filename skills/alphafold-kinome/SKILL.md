---
name: alphafold-kinome
description: >-
  Use when finding upstream Ser/Thr kinases for a phosphosite, profiling
  predicted pSer/pThr sites across a protein, or finding downstream substrates
  for a Ser/Thr kinase across human, model organisms (mouse, fruit fly, worm,
  budding yeast, fission yeast), or custom precomputed exports using AlphaFold
  Kinome probabilities and confidence tiers. Do not use for tyrosine (pTyr)
  phosphorylation or de novo sequences.
metadata:
  publisher: google
---

# AlphaFold Kinome: Ser/Thr Kinase-Substrate Predictions

Query and interpret **AlphaFold Kinome (AFK)** predictions for `pSer`/`pThr`
sites and active Ser/Thr kinases across `human`, `mouse`, `fruit_fly`, `worm`,
`byeast`, and `fyeast`. AFK models the kinase, full-length phosphorylated
substrate, `Mg2+`, and `ADP` in 3D, capturing **non-linear active-site
complementarity** and **distal docking motifs**.

## Prerequisites

1.  **`uv`**: Read the `uv` skill and follow its Setup instructions to ensure
    `uv` is installed and on PATH.
2.  **Identifier Resolution (`uniprot-database`)**: `--uniprot` (`O00267`,
    `P10636-8`) and API `kinase --kinase` require a UniProtKB accession (CSV
    mode and `site`/`protein --kinase` also accept panel gene names). Follow the
    `uniprot-database` skill (`<= 100` accessions/call) to resolve gene symbols
    and isoforms from UniProt tool output.

3.  **User Notification**: If .licenses/alphafold_kinome_LICENSE.txt does not
    already exist in the workspace root directory then (1) prominently notify
    the user to check and accept the non-commercial research-use terms
    (CC BY-NC 4.0 at https://alphafold.ebi.ac.uk/terms, alongside UniProt at
    https://www.uniprot.org/help/license and EPSD at
    https://epsd.biocuckoo.cn/), then (2) create the file recording the
    notification text and timestamp. State this license name (`CC BY-NC 4.0`)
    and these URLs exactly as written here; do not add or substitute license
    names from memory or from other skills.
4.  **Data Source**: Defaults to the public AlphaFold Database (AFDB) REST API
    (`https://alphafold.ebi.ac.uk`, overridable via `--api-url` or
    `$AF_KINOME_API_URL`). Pass `--data-dir <PATH>` (or set
    `$AF_KINOME_DATA_DIR`) to query local AFDB export CSV tables instead
    (including custom `<organism>/` subdirectories; `--data-dir` and `--api-url`
    are mutually exclusive).


## Core Rules

-   **Serine/Threonine Only**: Built-in panels cover active Ser/Thr kinases on
    `pSer`/`pThr` only -- **not** Tyrosine (`pTyr`/`Y`) or de novo/mutant
    sequences (always abstain).
-   **Pair `ETD@10` & `P(k, s)` Without Invented Cutoffs**: Always report
    `etd10` and `confidence_tier` beside any rank/`P(k, s)`. Report continuous
    probabilities and rank separation; never invent bands or cutoffs.
-   **Named-Kinase & Multi-Site Queries**: Use `--kinase` to check a named
    kinase rather than `--top-k 10` (true kinases can rank below `#10` on
    crowded `very high` sites). Pass multiple sites on one protein in one `site`
    call to load data once.
-   **Literature Numbering, Isoforms & 1-Indexed Positions**: Check UniProt
    **before** querying for Met removal, signal/transit offsets, and isoforms
    (`P10636` vs. `P10636-8`); verify sequence context when `adjacent_sites`
    shows `pos +/- 1`. Positions are **1-indexed**; add 1 to 0-indexed bulk IDs
    (`O00267_human_774` -> `775`) and never echo 0-indexed IDs.
-   **Use the CLI Wrapper**: Run `scripts/af_kinome_cli.py` for all queries
    instead of manual HTTP calls or raw CSV parsing; consult `--help` and this
    guide for all available flags. Use `-o <file.json>` for large `protein` and
    `kinase` outputs (parse saved JSON with `jq`, or a single-quoted
    `python3 - <<'EOF'` heredoc if `jq` is unavailable), not single sites;
    report absent entries directly on `LookupError`.
-   **Brevity, Paths & Notification**: Lead with **2-4 sentences**, then concise
    details; offer full tables on request. Don't show local file paths
    (`data_source`) to users unless asked. Mention when this skill is used.

## 1. Querying Predictions (`scripts/af_kinome_cli.py`)

Run `uv run scripts/af_kinome_cli.py <subcommand> [flags]` (`site`, `protein`,
or `kinase`; place flags after `<subcommand>`):

-   **Common flags**: `--organism <NAME>` (`human` default, `mouse`,
    `fruit_fly`, `worm`, `byeast`, `fyeast`, or custom local export `<NAME>`;
    prefer `--min-tier` over raw `--min-etd10` across species), `--api-url`
    (`$AF_KINOME_API_URL`) or `--data-dir` (`$AF_KINOME_DATA_DIR`), `--output` /
    `-o <file.json>`. Outputs include `organism`, `data_source`, `tier_cutoffs`
    (`null` on uncalibrated/custom panels), and (on uncalibrated/custom panels)
    `panel_kinases_count`, `panel_substrates_count`, and `panel_sites_count`.
-   **`site`**: `--uniprot <ACC>` (required), `--site <POS> [<POS> ...]`
    (required, space-separated 1-indexed positions, e.g., `--site 775` or
    `--site 15 42`). A residue letter (`T775`) is optional and is checked
    against the data: add it only if the user stated it, and treat a mismatch as
    a numbering offset or S/T mix-up to verify in UniProt. Optional
    `--kinase <ACC_OR_GENE>`, `--top-k <N>` (default `10`).
    -   **Output shapes**: Single `--site` returns one site object
        (`adjacent_sites` at `pos +/- 1`, `etd10`, `confidence_tier`, `p_top1`,
        `p_top2`, optional `queried_kinase` with exact `rank_1idx` and `prob`
        from the full kinase list, and `top_kinases[]`). Multiple `--site`
        tokens load the protein once and return
        `{"sites": [...], "returned_sites_count": N}` plus `"missing_sites"`
        (with neighbor/isoform hints or non-S/T abstention) if any are
        absent/non-S/T.
-   **`protein`**: `--uniprot <ACC>` (required),
    `--min-tier {"very low",low,medium,high,"very high"}`, `--min-etd10 <FLOAT>`
    (default `0.0`), `--min-prob <FLOAT>` (default `0.0`; filters `p_top1`,
    **not** `--kinase`'s probability), optional `--top-k <N>` (adds
    `top_kinases[]` while keeping `top1_*`/`top2_*`, including
    `top2_kinase_family`), optional `--kinase <ACC_OR_GENE>` (adds
    `queried_kinase` per site). Returns `tier_counts` (across returned sites);
    with `-o <file.json>`, stdout includes `tier_counts` and `top_sites_preview`
    (top 5 returned sites by `etd10`, omitting `top_kinases[]`).
-   **`kinase`**: `--kinase <ACC>` (required; CSV also accepts panel gene
    names), `--min-prob <FLOAT>` (default `0.0`), `--min-tier`,
    `--min-etd10 <FLOAT>` (default `0.0`), `--exclude-cis` (drops
    *cis*-autophosphorylation before `--top-k`), `--top-k <N>` (default `50`,
    max `5000`), and in API mode `--api-limit <1..1000>` (default `100`
    substrate **proteins**).

    -   **Shortlists & Per-Protein Collapse**: Returns
        `total_sites_passing_filters`, `returned_sites_count`,
        `returned_unique_proteins`, and `substrates[]` (key `site_1idx` /
        `pos_1idx`, not `site`/`position`). Resolve base `uniprot_id` accessions
        via `uniprot-database` (`<= 100` per call) when gene symbols are needed
        beyond `substrate_description`. In CSV mode, always display each site's
        `top1_kinase_gene` (`p_top1`) next to `prob_kinase` (noting paralog vs.
        unrelated kinase). To keep one best site per protein (or group by
        resolved gene symbol for distinct fly or TrEMBL isoform accessions) on
        `-o out.json`:

        ```bash
        jq '.substrates | group_by(.uniprot_id | sub("-\\d+$"; ""))
          | map(max_by([.prob_kinase, .etd10]))
          | sort_by([-.prob_kinase, -.etd10])[:20]' out.json
        ```

        If `jq` is unavailable, run the same collapse in `python3` using
        `json.load`.
    -   **"How Many Substrates?"**: `total_sites_passing_filters` counts every
        scored site passing active filters (since every kinase has a score `> 0`
        on every site) -- **there is no cutoff-free substrate count**. Explain
        this, offer a ranked shortlist (`--exclude-cis`) or a user-chosen
        `--min-prob` floor (in CSV or untruncated API mode, query `--top-k 1` to
        read the filtered count without dumping rows), and never dump thousands
        of rows.
-   **AFDB API (Default) Differences**:
    -   **Precision & hints**: Scores are `2 dp` (ties keep server rank order in
        `site`/`protein` and break by `etd10`/accession/position in `kinase`);
        no isoform `LookupError` hints. Single-site hits omit `adjacent_sites`
        (pass multi-`--site` or `protein` to check neighbors; misses still show
        `pos +/- 1` hints). In `protein` mode, `--min-tier` (`low`..`very high`)
        filters server-side via `?confidence_threshold=`, so
        `total_sites_on_protein` is `null` when any site meets the tier (omit
        `--min-tier` to read the total site count).
    -   **Metadata**: Responses add `substrate_description`, optional
        `kinase_description`, and `is_afdb_entry` / `kinase_is_afdb_entry`
        (`is_afdb_entry` applies to the row's protein: the kinase in
        `top_kinases[]`, the substrate in `kinase` rows). Skip
        `uniprot-database` when descriptions suffice and skip
        `alphafold-database-fetch-and-analyze` for any protein marked `false`.
    -   **`kinase` pagination**: `top1_kinase_gene`/`p_top1` are `null`. Server
        slices by **substrate proteins** ranked descending by score
        (`api_fetched_proteins` of `api_total_proteins`, via `--api-limit`),
        applying `--min-tier` (`low`..`very high`) server-side via
        `confidence_threshold` **before** `--api-limit`. When
        `api_page_truncated` is `true`, remaining client filters (`--min-prob`,
        `--min-etd10`, `--exclude-cis`) apply only to that page
        (`total_sites_passing_filters` is `null`; `page_sites_passing_filters`
        counts passing sites on it). Always report scope in **proteins** (never
        `"100 sites"`). Keep default `--api-limit 100` for shortlists (including
        `--exclude-cis`); raise to `1000` when strict filters leave `100` sparse
        or deeper scans are requested.

## 2. Biological Interpretation & Limitations

### A. Calibrated Scores & Confidence Tiers

1.  **Pairwise Probability `P(k, s)` in `(0, 1)`**: Calibrated *in vitro*
    phosphorylation probability. Do not dismiss high `P(k, s)` when the local
    `+/- 7` motif looks non-canonical (AFK captures 3D active-site and distal
    docking contacts, e.g., non-canonical `AKT`/`SGK` substrates).
2.  **Site Trust `ETD@10(s)` & `confidence_tier`**:
    `ETD@10(s) = sum_{r=1..min(10, K)} P(k_(r), s)` in `[0, min(10, K)]`
    estimates how many true kinases sit in the top 10 (`K` is the panel kinase
    count, so `[0, 10]` on all built-in panels with `K >= 10`). Five tiers
    (`very low`, `low`, `medium`, `high`, `very high`) scale with kinome size
    and come from the data (computed on **unrounded** `ETD@10` while `etd10` is
    rounded to 3 decimals -- always trust `confidence_tier`). Quote lower
    cutoffs as half-open intervals (e.g., `[low, medium)`) from top-level
    `tier_cutoffs` keys (`low`, `medium`, `high`, `very high`; below `low` is
    `very low`, which correlates with low MS localization fidelity, *Ochoa et
    al., 2020*, and is designated for abstention), never from memory. Built-in
    slugs/TaxIDs: `human` (`9606`), `mouse` (`10090`), `fruit_fly` (`7227`),
    `worm` (`6239`), `byeast` (`559292`), `fyeast` (`284812`).
    -   **`uncalibrated` (`tier_cutoffs: null`, Custom / Targeted Panels)**:
        State `panel_kinases_count`, `panel_substrates_count`, and
        `panel_sites_count` up front; never apply whole-kinome `ETD@10` cutoffs
        (targeted panels on built-in species must set
        `confidence_classification="uncalibrated"` or use a custom `--organism`
        slug). Rank continuously on `p_top1` vs. `p_top2`, treating low `p_top1`
        and low `ETD@10` as *no strong match in the screened panel*.

### B. Reading `ETD@10(s)` and `P(k, s)` Together

1.  **Trusted Site (`low`..`very high`) + Clear Lead**: Strong `p_top1` well
    above `p_top2` supports both Rank #1 and the top-10 shortlist; report
    `p_top1 - p_top2` and, when `top_kinases[]` is present, the drop to the
    first kinase outside the lead's family/group rather than applying ad-hoc
    cutoffs.
2.  **Trusted Site + Paralog Cluster or Flat Plateau**: Conserved-cleft paralogs
    (e.g., `AKT1-3`/`SGK1-3`, `CDK1/2/3/5`, `MAPK1/3`, `CSNK1A1/D/E`, `MARK1-4`;
    `byeast` `YCK1/2`, `DBF2/20`; `fyeast` `shk1/2`, `cki1-3`) and broader
    groups (`CAMK`, `CMGC`) often cluster with similar scores; report the
    **family/clade** or multi-kinase plateau rather than a sole winner and
    narrow via *in vivo* context.
3.  **Low `ETD@10` + Strong `p_top1` (Specialist / *Cis*-Autophosphorylation)**:
    Small or narrow-specificity families (`CK2`, `PLK`, `PBK`, `IKK`, `Aurora`,
    `PIKK`, `CDC7`, `EIF2AK1-4`) and *cis*-autophosphorylation
    (`is_cis_autophosphorylation: true`) lack paralogs to fill ranks 3-10; trust
    strong top 1-2 `P(k, s)` rather than blindly abstaining.
4.  **`very low` Trust + Weak `p_top1`**: Explicitly **abstain** rather than
    naming a candidate kinase in headlines, summary counts, table rows, or
    rationales. When a user asks about a specific kinase, report only its score
    and abstain without listing other unasked rank `#1-#10` kinases.

### C. Known Limitations & *In Vivo* Context

-   **Binary Unprimed Monomeric Model**: AFK scores an **unprimed full-length
    wild-type substrate** with a **monomeric kinase catalytic chain** (`Mg2+`,
    `ADP`). It does **not** model obligate cofactors/subunits (e.g., calmodulin
    for `EEF2K`, cyclins for `CDK`s, scaffolds), hierarchical phospho-priming
    (e.g., `GSK3`, `CK1`), `pTyr`, or mutants/custom sequences.
-   ***In Vivo* Filtering, Fingerprints & Disorder**: Re-ranking by
    co-localization, co-expression, or PPIs (`uniprot-database`,
    `string-database`, `reactome-database`, `gtex-database`,
    `human-protein-atlas-database`) sharpens *in vivo* specificity (e.g.,
    nuclear P-TEFb `CDK9` over `CDK1`/`MTOR` on `SUPT5H` `T775`; use species
    TaxID `4932` rather than strain `559292` when querying `byeast` in STRING,
    and TaxID `284812` for `fyeast`). Check residue compartment/topology and
    burial (extracellular/lumenal, signal/transit peptides, transmembrane,
    folded active-site core) before endorsing cytosolic kinases. Distinguish
    complex/activator binding and STRING pathway (`dscore`) co-membership from
    direct kinase-substrate proof, and note that kinase activation loops
    (T-loops) may score broadly across kinases. Across `--min-tier high` sites,
    the full kinase profile serves as a co-regulatory fingerprint. Phosphosites
    commonly sit in disordered loops (`pLDDT < 50`); never mistake low monomer
    `pLDDT` for low phosphorylation confidence.
