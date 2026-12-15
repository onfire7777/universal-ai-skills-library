---
name: map-ncbi-taxonomy
description: Use when you need to map a free text species name to a clear scientific term (NCBI taxonomy id).
metadata:
  publisher: google
---

# Map NCBI Taxonomy

## Prerequisites

1.  **`uv`**: Read the `uv` skill and follow its Setup instructions to ensure
    `uv` is installed and on `PATH`.
2.  **User Notification**: If `.licenses/map_ncbi_taxonomy_LICENSE.txt` does not
    already exist in the workspace root directory then (1) prominently notify
    the user to check the terms and citation guidelines at
    https://www.ncbi.nlm.nih.gov/Taxonomy/taxonomyhome.html/index.cgi?chapter=howcite,
    https://www.ncbi.nlm.nih.gov/home/about/policies/, and
    https://www.nlm.nih.gov/web_policies.html (NCBI Taxonomy data is in the U.S.
    Government Public Domain / CC0 1.0 Universal and requests citation of Schoch
    et al., Database 2020, https://pmc.ncbi.nlm.nih.gov/articles/PMC7408187/),
    then (2) create the file recording the notification text and timestamp.

## Core Rules

-   **Use the Helper Scripts**: Always use `uv run scripts/fetch_ontology.py` to
    download the ontology rather than fetching `taxdmp.zip` directly via `curl`,
    `wget`, or raw `urllib`.
-   **Notification & Citation**: If this skill is used, ensure this is mentioned
    in the output and cite NCBI Taxonomy (Schoch et al., Database 2020).

## Usage

Run `uv run scripts/fetch_ontology.py` to download a complete list of terms in
CSV format.

Run `uv run scripts/filter_ontology.py` to reduce that list to a manageable
number of candidate terms.

An LLM should be involved in choosing the closest-matching term for any given
input, as the goal is to find a close *semantic* match. Do not simply use grep.
When mapping many terms, consider how to batch them into requests efficiently.
Ensure you use the full `term_name` in mapped outputs, including the numerical
id.
