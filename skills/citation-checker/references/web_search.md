# Web Search Fallback

Use the `search_web` and `read_url_content` tools for all web lookups and
downloads. Never use `curl` or `wget`.

## When to use

-   **Step 1**: `check_existence.py` ends with a line such as
    `Needs web search: 3 (ref-4, ref-10, ref-53)`. Run this procedure on those
    references only. They are the ones whose status in
    `<artifact_dir>/verification.json` is still `MAJOR_INCONSISTENCY` after
    CrossRef and OpenAlex, and the `SKIPPED` ones: blog posts, tweets, datasets,
    software and other non-paper sources. For these, the search checks that the
    source exists.

Do not call `read_url_content` on DOI links or URLs from the extracted reference
before searching; they rarely lead directly to open PDFs. The one exception is a
`SKIPPED` reference with a URL in its `urls` field: try that exact URL first,
and fall back to step 1 below if it fails or does not match.

## Procedure (per reference)

1.  **Search.** Call `search_web` with the quoted title, first-author surname,
    year, and `pdf`, for example
    `"Language Models are Unsupervised Multitask Learners" Radford 2019 pdf`. If
    nothing matches, retry without quotes or add the venue or `arxiv`. If the
    reference omits `title` (such as AAS journal citations), search with the
    first-author surname, year, journal, volume or page, and DOI or `pdf`. For a
    `SKIPPED` reference, omit `pdf` and include the site or source type, for
    example `"Understanding LSTM Networks" Olah 2015 blog`. Batch independent
    `search_web` calls in the same turn.
2.  **Pick candidates.** Prefer direct PDF links first, then repository or
    publisher pages (arXiv, ACL Anthology, PMC, OpenReview, institutional
    DSpace, or author pages). For a `SKIPPED` reference, prefer the page hosting
    the work itself. Pass
    `vertexaisearch.cloud.google.com/grounding-api-redirect/...` URLs directly
    to `read_url_content`; it follows redirects.
3.  **Fetch.** Call `read_url_content` on the best candidate.
    -   If the output reports a downloaded `.pdf` path, that file is the raw
        PDF.
    -   Otherwise the page is HTML and the output gives the path of a saved
        `content.md`. Look in it for a PDF link ("Download PDF", `/pdf/`,
        `.pdf`) and fetch that link. If the page itself holds the full text, as
        a blog post does, keep this markdown.
4.  **Check the match.** For a PDF, first convert it to markdown (`uv run
    "<skill_dir>/scripts/pdf_to_markdown.py" --input <path>.pdf --output
    <path>.md`); the `content.md` from `read_url_content` holds only the
    download path, not the paper text. Read only the first few lines of the
    markdown (`view_file` with `EndLine`). The title keywords and the first
    author's surname (for an organization, its name) must appear. If not, the
    page is likely one that cites the reference: discard it and try the next
    candidate.
5.  **Save (when full text is retrieved).** If you fetched a PDF, copy it to
    `<artifact_dir>/<ref_id>.pdf`. If you have HTML full text, copy its
    `content.md` to `<artifact_dir>/<ref_id>.md`.
6.  **Record.**
    -   In `<artifact_dir>/verification.json`, take title, authors, year, venue,
        pages and DOI from the fetched page or the PDF's first page, apply the
        Field Match Rules in `schemas.md`, and set
        `matched_source: "web_search"` and `source_urls` to the URLs you
        fetched. A found `SKIPPED` reference gets its status from the field
        matches too; the schema rejects `SKIPPED` once `matched_fields` is
        filled.
    -   If you saved full text in step 5, also set
        `fulltext_source: "web_search"` and `fulltext_url` to the URL that gave
        the full text.
    -   Validate the updated report: `uv run
        "<skill_dir>/scripts/validate_output.py"
        "<artifact_dir>/verification.json"
        "<skill_dir>/references/verification.schema.json"`.

## Rules

-   Copy metadata verbatim from the fetched source; never fill fields from
    memory or from a search snippet alone.
-   Record a URL only after `read_url_content` fetched it and it passed step 4.
-   Prefer direct URLs over
    `vertexaisearch.cloud.google.com/grounding-api-redirect/...` links whenever
    a direct URL works.
-   If no candidate passes step 4, keep the prior status (`MAJOR_INCONSISTENCY`
    or `SKIPPED`) and do not save a file. For a fabricated reference, finding
    nothing is the expected result.
