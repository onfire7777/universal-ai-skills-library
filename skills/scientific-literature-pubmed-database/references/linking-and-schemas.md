# Cross-Database Linking & Summary Schemas Reference

## Common `(target_database, linkname)` Pairs (`pubmed -> X`)

-   `pubmed`, `pubmed_pubmed_citedin` — forward citations
-   `pubmed`, `pubmed_pubmed_refs` — backward references
-   `pubmed`, `pubmed_pubmed` — similar articles
-   `pmc`, `pubmed_pmc` — PMCID (PMC presence only; not guaranteed BioC OA)
-   `pccompound`, `pubmed_pccompound` (plus `pubmed_pccompound_mesh`) — PubChem
    CIDs
-   `pcassay`, `pubmed_pcassay` — PubChem BioAssays
-   `gene`, `pubmed_gene` — NCBI Gene IDs
-   `nuccore`, `pubmed_nuccore` — GenBank/nucleotide sequences
-   `protein`, `pubmed_protein` — RefSeq/GenPept proteins
-   `clinvar`, `pubmed_clinvar` — ClinVar variants
-   `snp`, `pubmed_snp` — dbSNP variants
-   `sra`, `pubmed_sra` — Sequence Read Archive datasets
-   `structure`, `pubmed_structure` — PDB 3D structures

## ELink Workflow & Edge Cases

-   **Discover -> Filter -> Merge**: Run `discover_available_links`, find every
    `linkname` pointing to your target `db` (e.g., manual + automated MeSH
    links), query each, and merge UIDs.
-   **Reverse & Date-Filtered Lookups**: Pass `--dbfrom <db>` for reverse links
    (e.g., `gene -> pubmed`). `--mindate`/`--maxdate` (`YYYY/MM/DD`) apply only
    to `pubmed -> pubmed`.
-   **Indexing Lag & High-Citation Papers**: ELink lags publication by 4–8 weeks
    (pivot to abstract/full-text extraction for recent papers). Papers
    with >10,000 citations may time out on `pubmed_pubmed_citedin`; narrow with
    `--mindate` or fall back to `search_pubmed`.

## `fetch_database_summary` Key Fields

-   **`nuccore` / `protein`**: `uid`, `title`, `accessionversion` (e.g.,
    `"NM_007294.4"`), `organism`, `slen`, `moltype`, `sourcedb`.
-   **`gene`**: `uid`, `name` (symbol), `description`, `summary`, `organism`
    (`scientificname`, `commonname`, `taxid`), `otheraliases`, `genomicinfo`
    (`chrloc`, `chrstart`, `chrstop`, `exoncount`).
-   **`pccompound`**: `uid`, `cid`, `synonymlist`, `sourcecategorylist`.
