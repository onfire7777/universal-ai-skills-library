---
name: citation-check-viewer
description: >-
  Interactive scientific citations diagnostics and reference auditing viewer.
  Renders bibliography metadata verification, claim-level fact-checking results,
  and manuscript PDF evidence highlights from citation audit outputs.
  Use when the user asks to visualise citation audit results, display fact-checking findings,
  review bibliography discrepancies, or inspect citation evidence in the PDF manuscript.
  MANDATORY final step after every citation audit or check: read and follow this
  skill right after completing extraction and verification (and optional claim
  fact-checking) to call load_audit and format the final reply.
metadata:
  publisher: google
---

# Citations Viewer

Renders interactive citation audit results and reference verification in the
side pane.

## Prerequisites

-   Antigravity supplies the Node runtime for this viewer automatically; no
    system Node installation or API keys are required to open or operate the
    viewer.
-   All interaction with the viewer goes through the tools of the
    **`citations_viewer_mcp`** MCP server.

## Core Rules

1.  **MCP tools are the only interface**: Use `load_audit` and `get_state`.
    Never open or edit the viewer's own code, config, or saved state; the audit
    files in the artifact directory are yours to create and read.
2.  **Path conventions**: Pass bare file names for files in the artifact folder.
    Use `/` as the separator in any other path.
3.  **Scope files to this conversation**: The viewer reads files only from this
    conversation's artifact folder (`<artifact_dir>`) and workspace.
4.  **Check active state**: Call `get_state` before answering questions about
    what the viewer currently displays.

## Expected Files

Place audit files in this conversation's artifact folder (`<artifact_dir>`) or
workspace using the flat layout:

-   `extraction.json` (Required): Extracted references and attributed claims.
-   `verification.json` (Optional): Bibliography metadata audit results.
-   `fact_check.json` (Optional): Claim verdicts and verbatim evidence quotes.
-   `<stem>.pdf`, `<stem>.md`, or `<stem>.txt` (Optional): Copy of the audited
    manuscript in `<artifact_dir>` for context highlighting.
-   `<ref_id>.pdf` (Optional, default): Reference PDFs in `<artifact_dir>` for
    claim evidence highlighting.

--------------------------------------------------------------------------------

## Presenting a Citation Audit

When a citation audit finishes (`extraction.json` and `verification.json` exist
in `<artifact_dir>`), present it in three steps:

1.  **Map non-PDF reference files.** `<ref_id>.pdf` is the default and may be
    omitted from `referencesPaths`. Add `.md` or `.txt` reference files to
    `referencesPaths` only when no `<ref_id>.pdf` exists.
2.  **Call `load_audit`** as in [MCP Tool Catalog](#mcp-tool-catalog). Pass
    `verificationPath` and `factCheckPath` when those files exist.
3.  **Reply** with one short sentence and the viewer link, and nothing else:

    ```markdown
    Audit complete for <N> references.

    🔎 [Citations Viewer](sidecar://scientific-literature/citations_viewer/ui.html)
    ```

    -   `<N>` is the number of references in `extraction.json`.
    -   Do not mention `extraction.json`, `verification.json`, or
        `fact_check.json` in the reply; they are intermediate files.
    -   Do not repeat tables, summaries, or counts that the viewer already
        displays.

--------------------------------------------------------------------------------

## MCP Tool Catalog



| Tool         | Parameters                    | Description                 |
| ------------ | ----------------------------- | --------------------------- |
| `load_audit` | `extractionPath` (required);  | Loads the audit, replacing  |
|              | `verificationPath`;           | what the viewer showed      |
|              | `factCheckPath`;              | before, and reloads its     |
|              | `manuscriptPath` (`.md`,      | files. Paths left out are   |
|              | `.txt`, or `.pdf`);           | removed from the viewer.    |
|              | `referencesPaths` (map of     |                             |
|              | reference ID to `.pdf`,       |                             |
|              | `.md`, or `.txt` file;        |                             |
|              | defaults to `<ref_id>.pdf`);  |                             |
|              | `tab` (`BIBLIOGRAPHY` or      |                             |
|              | `CLAIMS`)                     |                             |
| `get_state`  | *(none)*                      | Returns the viewer state:   |
|              |                               | the audit paths, the        |
|              |                               | user's `activeTab`, and the |
|              |                               | user's `reviewed` marks.    |



Leave out `tab` unless the user asks for a specific tab; without it, the viewer
keeps the tab the user last selected.

`load_audit` updates the viewer's state; the user opens the side pane via the
sidecar link in your reply.

### Example

```json
{"extractionPath": "extraction.json", "verificationPath": "verification.json", "factCheckPath": "fact_check.json", "manuscriptPath": "<stem>.pdf"}
```

When a reference uses `.md` instead of `<ref_id>.pdf`, include
`"referencesPaths": {"ref-2": "ref-2.md"}`.

Outside of an audit, include this link in chat so the user can open the viewer
with one click:

```markdown
🔎 [Citations Viewer](sidecar://scientific-literature/citations_viewer/ui.html)
```

After a citation audit, use the reply format in
[Presenting a Citation Audit](#presenting-a-citation-audit) instead.

--------------------------------------------------------------------------------

## Verifying Viewer State

Call `get_state` and read `activeTab` from `state`:

```json
{
  "extractionPath": "extraction.json",
  "revision": 1790799273000,
  "activeTab": "CLAIMS"
}
```

`reviewed` holds the items the user marked as reviewed, each with the finding it
was marked against: `references` keyed by reference ID, and `attributedClaims`
keyed by `snippet: <manuscript snippet> | claim: <claim text>` (or
`claim: <claim text> | claim: <claim text>` when there is no snippet). A claim's
finding is each of its references' verdicts. A mark whose finding no longer
matches the audit doesn't count. Each reference's finding starts with the paper
it names (its quoted title, and `doi:<DOI>` when it has one), so a mark never
matches another manuscript's reference. `load_audit` keeps the marks when it
reloads the same manuscript and extraction file, and clears them when either
changes.

```json
{
  "reviewed": {
    "references": {"ref-3": {"finding": "\"Deep Residual Learning\" doi:10.1109/CVPR.2016.90 CORRECT"}},
    "attributedClaims": {"snippet: We propose the Transformer... | claim: Transformers process sequences in parallel.": {"finding": "ref-1 SUPPORTED"}}
  }
}
```

When the viewer cannot display the audit, you receive a
`CitationsViewer: <message>` notification. Fix the tool arguments or the named
file, then call `load_audit` again.

--------------------------------------------------------------------------------

## Handling Questions About Audit Findings

When the user asks about citation discrepancies or claim verdicts:

1.  If you received a `CitationsViewer:` notification, fix that issue first.
2.  Read `verification.json`, `fact_check.json`, and `extraction.json` from
    `<artifact_dir>` with the file-reading tool.
3.  Answer strictly from the data in those files.
4.  Name each reference status by its viewer label, not its raw enum: Major
    inconsistency, Minor inconsistency, Correct, or Skipped.
5.  Name each attributed claim by its viewer label: Supported when at least one
    cited reference supports it, else Inconclusive when at least one is
    inconclusive or unchecked, else No full text.
6.  Include `[Citations Viewer](sidecar://scientific-literature/citations_viewer/ui.html)` in your
    reply.

--------------------------------------------------------------------------------

## Handling Reference PDF Uploads

When the user uploads a missing reference PDF in the viewer, the upload lands at
`<artifact_dir>/<ref_id>.pdf` and sends a `Citation Audit Trigger` notification:

1.  Re-run claim verification (`<citation-checker skill_dir>` is the folder
    holding `citation-checker/SKILL.md`; omitting `--overwrite` reuses cached
    dataclasses and claim verdicts for unchanged PDFs and checks only the new
    `<ref_id>.pdf`):

    ```bash
    uv run "<citation-checker skill_dir>/scripts/check_claims_against_fulltext_pdf.py" --claims_and_refs_json "<artifact_dir>/extraction.json" --pdf_dir "<artifact_dir>" --glob "ref-*.pdf,ref-*.md" --output_dir "<artifact_dir>"
    ```

2.  If the uploaded PDF changes this reference's metadata verdict, update its
    `verification.json` entry and re-validate the file.

3.  Call `load_audit` again so the open viewer reloads the updated results, then
    let the user know and include
    `[Citations Viewer](sidecar://scientific-literature/citations_viewer/ui.html)`.
