---
name: uniprot-database
description: >-
  Access protein metadata, function, taxonomy, and sequences across UniProtKB,
  UniParc, and UniRef. Use when searching for proteins, mapping identifiers, or
  retrieving functional annotations and publications. Don't use for sequence
  alignment, protein folding, or sequence similarity search (use specialized
  skills for those tasks).
metadata:
  publisher: google
---

# UniProt Database Access

## Prerequisites

1.  **`uv`**: Read the `uv` skill and follow its Setup instructions to ensure
    `uv` is installed and on PATH.
2.  **User Notification**: If `.licenses/uniprot_database_LICENSE.txt` does not
    already exist in the workspace root directory then (1) prominently notify
    the user to check the terms at https://www.uniprot.org/help/license and
    https://www.uniprot.org/help/api_queries, then (2) create the file recording
    the notification text and timestamp.

## Core Rules

-   **Use the Wrapper**: Always run `scripts/uniprot_tools.py` via `uv run`
    (never custom `curl`/HTTP requests).
-   **Save Large Outputs to Disk**: Pass `-o` / `--output <file>` (supported
    after every subcommand) to avoid stdout truncation on full JSON entries, or
    use `--format tsv --fields ...` (on `search` / `stream`) for compact tables.
    Parse saved files with `jq` or a single-quoted heredoc (`python3 - <<'EOF'`)
    rather than inline `python3 -c` f-strings with escaped quotes.
-   **No Hallucinations**: Never invent protein metadata, functions, evidence
    codes, or sequences; rely strictly on tool outputs over native knowledge,
    even for concise queries. Always use code/tools for sequence slicing,
    counting, or modification—never edit sequences manually.
-   **First-Use Attribution**: On the first response with UniProt data (even
    concise ones), state that the UniProt Database was used and advise reviewing
    the licensing terms.

## Available Tools (`scripts/uniprot_tools.py`)

-   **`get <accession>`**: Retrieves entry metadata (`--format json`, default)
    or sequence (`--format fasta`) across `--dataset uniprotkb` (default),
    `uniparc`, `uniref`, or **`unisave`**.
    -   **Historical Data (`--dataset unisave`)**: Retrieves previous versions
        and deleted sequences—essential for reconciling older releases or
        historical date cutoffs, or checking formerly valid accessions.
-   **`search "<query>"`**: Searches entries (`--dataset uniprotkb`, `uniparc`,
    `uniref`). Best for **exploration and discovery**.
    -   Use `--limit 5` to preview results. Automatically paginates past 500
        entries (reliable for `json`, `tsv`, `fasta`; for `txt` and other
        formats, `--limit` applies to lines rather than entries).
    -   **Not suitable for retrieving very large datasets** due to pagination
        overhead; use `stream` or `sparql` for bulk downloads.
    -   See [Search Query Fields](references/search_query_fields.md).
-   **`stream "<query>"`**: Streams all matching entries (up to 10,000,000) for
    **bulk retrieval**. Does **NOT** support `--limit` (always returns all
    results; use `search --limit` for subsets).
-   **`count "<query>"`**: Returns total hit count (`X-Total-Results`). **Always
    run `count` first** before running `stream` or an unlimited `search`.
-   **`sparql '<query>'`**: Executes SPARQL queries
    (`sparql.uniprot.org/sparql`) for **exact amino acid sequence lookups**,
    counts, and cross-database graph queries.
-   **`map "<ids>" --from_db <DB> --to_db <DB>`**: Converts comma-separated IDs
    between UniProt and 100+ external databases.
    -   **`search` vs. `map`**: If ID mapping is not explicitly requested, try
        `search` (in `uniprotkb` or `--dataset uniparc`) first—external IDs
        (e.g., RefSeq `XP_*`) are often searchable in UniParc even when they do
        not map to active UniProtKB entries.
    -   See [ID Mapping Documentation](references/id_mapping_databases.md).

## Workflows & Query Patterns

### Protein Discovery & Handling Search Misses

1.  Search `uniprotkb` with `reviewed:true` and field filters (`gene:`,
    `protein_name:`, `taxonomy_id:`).
2.  If a UniProtKB query misses (especially for **non-model organisms** or
    **non-reference proteomes**): UniProtKB now focuses primarily on reference
    proteomes/model organisms and reviewed Swiss-Prot entries, so many proteins
    previously in UniProtKB now exist **only in UniParc**.
    -   (a) Drop `reviewed:true` or pivot to `protein_name:` / the Human or
        Mouse ortholog;
    -   (b) Search `--dataset uniparc` (or query the UniParc SPARQL graph for
        exact sequences) rather than stopping at an empty UniProtKB result.
3.  Fetch full JSON (`get <accession>`) to inspect functional comments,
    subcellular locations, `features`, and experimental `evidences`
    (`evidenceCode` such as `ECO:0000269` and PubMed citations).

### Bulk Retrieval Workflow

1.  **`count` first**: Check result volume before running `stream` or an
    unlimited `search`.
2.  **`stream` (primary)**: Bulk download up to 10M entries (no `--limit`;
    `search` is not suitable for very large datasets due to 500-entry
    pagination).
3.  **`sparql`**: Use for complex graph filtering during bulk retrieval.

### SPARQL Templates (Exact Sequence, Counting & Graph Queries)

> [!IMPORTANT] Use **`sparql`** when looking up a protein by its exact amino
> acid sequence (REST `/search` does not support sequence-string lookups; for
> non-exact matches use sequence similarity search skills). Include or mention
> the SPARQL query used in your response. If absent from UniProtKB, query the
> UniParc graph.

**Common Prefixes:**

```text
PREFIX up: <http://purl.uniprot.org/core/>
PREFIX taxon: <http://purl.uniprot.org/taxonomy/>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX skos: <http://www.w3.org/2004/02/skos/core#>
```

**1. Exact Sequence Lookup (UniProtKB):**

```text
PREFIX up: <http://purl.uniprot.org/core/>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?protein ?name WHERE {
  ?protein a up:Protein ;
           up:sequence/rdf:value "SEQUENCE_HERE" .
  OPTIONAL { ?protein up:recommendedName/up:fullName ?name . }
}
```

**2. Exact Sequence Lookup (UniParc):**

```text
PREFIX up: <http://purl.uniprot.org/core/>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
SELECT ?uniparc ?val WHERE {
  GRAPH <http://sparql.uniprot.org/uniparc> {
    ?uniparc a up:Sequence ;
             rdf:value ?val .
    FILTER (?val = "SEQUENCE_HERE")
  }
}
```

**3. Count Reviewed Proteins per Organism (or with PDB Cross-References):**

```text
PREFIX up: <http://purl.uniprot.org/core/>
PREFIX taxon: <http://purl.uniprot.org/taxonomy/>
SELECT (COUNT(?protein) AS ?count) WHERE {
  ?protein a up:Protein ;
           up:reviewed true ;
           up:organism taxon:9606 .
}
```

-   **Useful SPARQL Graph Predicates**:
    -   Entry mnemonic: `?protein up:mnemonic ?mnemonic`
    -   Gene symbol: `?protein up:encodedBy/skos:prefLabel ?geneName`
    -   PDB link: `?protein rdfs:seeAlso ?pdb . ?pdb up:database
        <http://purl.uniprot.org/database/PDB>`
    -   Keyword:
        `?protein up:classifiedWith <http://purl.uniprot.org/keywords/238>`
    -   Enzyme class (group with `GROUP BY ?ec ORDER BY DESC(?count)`):
        `?protein up:enzyme ?ec`
    -   Federated Wikidata join (`SERVICE`): `SERVICE
        <https://query.wikidata.org/sparql> { ?item wdt:P352 ?uniprotAccession ;
        rdfs:label ?label . FILTER(LANG(?label) = "en") }`

## Common Mistakes & Database Quirks

-   **No Commas or Bare Spaces in Search Lists**: Commas are treated as literals
    in REST queries and bare spaces mean `AND`. Always separate items with
    capitalized `OR`: `accession:(P12345 OR P67890)` or
    `accession:P12345 OR accession:P67890`.
-   **Using `name:` Instead of `protein_name:`**: `name:` is not a valid
    UniProtKB query field; always use `protein_name:`.
-   **Citation-Title Noise & Short Search Terms**: Broad unprefixed searches
    (`search "term"`) match full metadata including publication titles; prefer
    specific fields (`cc_function:`, `protein_name:`, `gene:`). Quote or prefix
    short terms (e.g., `gene:lanM`) to avoid substring matches in organism names
    (e.g., *Lancefieldella*).
-   **Using Ontology/Domain IDs Without Verifying Meaning**: Never assume the
    meaning of a GO term, keyword, or Pfam ID; look up its description before
    filtering on it.
-   **Using `UniProtKB-AC` in ID Mapping**: `UniProtKB-AC` is **not** valid in
    the ID Mapping API. Use `UniProtKB_AC-ID` for `--from_db` and `UniProtKB`
    (or `UniProtKB-Swiss-Prot`) for `--to_db`.
-   **Ignoring UniParc & Confusing Accession with `UPI...`**: Because UniProtKB
    now focuses on reference proteomes/model organisms and reviewed entries,
    many non-model or deprecated UniProtKB proteins exist **only in UniParc**
    (`--dataset uniparc`). UniProtKB accessions (`P04637`) carry functional
    metadata; UniParc IDs (`UPI...`) are sequence-only archive entries (use
    `map` with `--from_db UniParc --to_db UniProtKB` to find active
    cross-references).
-   **Giving Up on Complex REST Queries**: If a complex REST `search` query
    fails, try `sparql` instead of giving up.

## Example Commands

```bash
# Count total number of entries for a query
uv run scripts/uniprot_tools.py count "taxonomy_id:9606"

# Search for entries (with limit)
uv run scripts/uniprot_tools.py search "gene:p53 AND reviewed:true" --limit 5

# Retrieve a single entry by accession
uv run scripts/uniprot_tools.py get P04637

# Retrieve historical/deleted entry versions (UniSave)
uv run scripts/uniprot_tools.py get P04637 --dataset unisave

# Stream large result sets for bulk retrieval (returns ALL matched entries, no --limit)
uv run scripts/uniprot_tools.py stream "taxonomy_id:9606 AND reviewed:true" --format tsv --fields accession,gene_names -o human_reviewed.tsv

# Map IDs from one database to another
uv run scripts/uniprot_tools.py map "P04637" --from_db UniProtKB_AC-ID --to_db Gene_Name

# Execute graph queries with SPARQL
uv run scripts/uniprot_tools.py sparql 'PREFIX up: <http://purl.uniprot.org/core/> SELECT ?protein WHERE { ?protein a up:Protein ; up:reviewed true . } LIMIT 5'
```

## Reference Materials

-   [Search Query Fields Documentation](references/search_query_fields.md)
-   [ID Mapping Documentation](references/id_mapping_databases.md)
-   [UniProt Evidence Docs](https://www.uniprot.org/help/evidences)
