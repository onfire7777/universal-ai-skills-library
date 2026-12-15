---
name: curated-dataset-viewer
description: >-
  Displays curated scientific datasets as an interactive table with source
  evidence quotes, pipeline progress, and source paper links. Supports
  filtering, sorting, and CSV or Excel (.xlsx) export. Use when showing curation
  results or tracking a running curation pipeline.
metadata:
  publisher: google
---

# Curated Dataset Viewer

Shows a curated dataset in the side pane, one record per row. The Data Table tab
lets the user sort, filter, search, inspect source quotes, and export CSV or
Excel (`.xlsx`). The Pipeline tab shows stage progress, and the Papers tab links
to the source papers and counts extracted records per paper.

All interaction is through the **`dataset_viewer`** MCP server (prefixed with
the plugin name in your available MCP servers/tools). Never write state files on
disk by hand; the MCP tools validate inputs, scope state to the active
conversation, and manage `revision` automatically.

> [!IMPORTANT] The viewer is best effort. Never read its code or change commands
> to affect it. If it looks stuck or offline, keep curating and say so in your
> final reply.

## 1. When to Use

Use the viewer to:

-   Show the output of a curation run (`curated_dataset.json`,
    `final_output.json`, or any JSON record list) so the user can sort, filter,
    search, and export it as CSV or Excel. Exports are saved in the conversation
    folder, and the Export popover shows the path. Users can download `.xlsx`
    files from **Documents** in the Overview panel.
-   Let the user check extracted values against their source `provenance` (or
    the older flat `verbatim_source_text` and `local_file_path` fields).
-   Show live progress while a curation run is in progress.

For one record or a few values, answer in chat instead.

--------------------------------------------------------------------------------

## 2. MCP Tool Catalog (`dataset_viewer`)

> [!IMPORTANT] **Call `open_run(status="running", …)` once, as soon as curation
> starts, and post the viewer link.** Pass the file you plan to write
> (`dataFile`) or the paper list (`inputsFile`); `open_run` needs at least one
> file. When you know the paper IDs, write them one per line to
> `./paper_ids.txt` in the workspace root and pass
> `inputsFile="./paper_ids.txt"`; the viewer looks for a bare `paper_ids.txt`
> only in the conversation folders. After that the viewer follows the run on its
> own: the server reads the conversation log and the files on disk and fills in
> the Pipeline tab (see [Section 4](#4-live-pipeline-tab)). Mid-run `update_run`
> calls are optional. When the dataset is final, call
> `update_run(status="ready", dataFile=…)`.

Tool           | Parameters                                                                                                                        | Description
:------------- | :-------------------------------------------------------------------------------------------------------------------------------- | :----------
`get_state`    | *(none)*                                                                                                                          | Returns the current conversation's viewer state (`run` and `view`).
`get_progress` | *(none)*                                                                                                                          | Returns `{live}`: the server's summary of the current run, or `null` when no run is open.
`open_run`     | At least one of `dataFile`, `dataFiles`, or `inputsFile`; optional `schemaFile`, `status` (default `'ready'`), and `message`      | Opens or replaces the active curation run for this conversation, clears old run fields, and gives the run a new `run.revision`.
`update_run`   | Any subset of `open_run` fields (file fields and `message` also accept `null` to clear), plus optional `reload: boolean`          | Patches the active run. Gives the run a new `run.revision` when a file path changes or when `reload=true`.
`set_view`     | At least one of `search`, `sorting`, `columnFilters`, `hiddenColumns`, `columnOrder`, `pageSize` (`50`, `100`, `250`, or `'all'`) | Updates `view` in the conversation's viewer state. The viewer checks column IDs against loaded columns.
`clear_run`    | *(none)*                                                                                                                          | Sets `run` and `view` to `null`; the pane shows its empty state. Call when the user asks to stop showing the run. Call `open_run` to show one again.

The tools reject any other argument.

### Examples

-   **Start a run:** `open_run(status="running",
    dataFile="./curated_dataset.json")`
-   **Start a run from a paper list:** `open_run(status="running",
    inputsFile="./paper_ids.txt", dataFile="./curated_dataset.json")`
-   **Finish a run (with multiple output tables):** `update_run(status="ready",
    dataFiles=["./curated_dataset.json", "./secondary_cohort.json"])`
-   **Show an existing dataset:** `open_run(dataFile="final_output.json")`
-   **Filter or sort the table:** `set_view(search="RT-qPCR", sorting=[{"id":
    "Assay", "desc": true}])`

Always include this link in your chat reply whenever you open or update the
viewer so the user can open the side pane with one click:

```markdown
[Curated Dataset Viewer](sidecar://scientific-literature/curated_dataset_viewer/ui.html)
```

--------------------------------------------------------------------------------

## 3. File Paths

Paths resolve **only** within the current conversation's workspace and brain
directory:

-   **Bare file name** (no `/`, such as `final_output.json`): a conversation
    artifact. The viewer checks `<appDataDir>/brain/<conversation-id>/scratch/`,
    then `.user_uploaded/`, then `<appDataDir>/brain/<conversation-id>/`. To
    point at a file in the workspace root, write `./final_output.json`.
-   **Relative path with a `/`** (such as `./curated_dataset.json` or
    `data/PMC8092828/paper.md`): resolved relative to the workspace root first,
    then `<appDataDir>/brain/<conversation-id>/`, its `.user_uploaded/`, and its
    `scratch/`.
-   `open_run` and `update_run` return a `not found yet` warning for each file
    the viewer cannot load by these rules, such as a bare name that exists only
    in the workspace root.
-   Do not use absolute paths, `~`, or `..` segments; the tools and server
    reject them.
-   **Multiple output JSON files (`dataFiles`)**: If a curation run writes more
    than one dataset JSON file, pass them in `dataFiles` (alongside `dataFile`
    for the primary table). The Data Table tab dropdown lists exactly `dataFile`
    and `dataFiles`, without duplicates. The viewer does not scan the folder for
    other files. `schemaFile` sets the columns of each dataset whose records use
    at least one top-level schema key; other datasets get columns from their
    records.

--------------------------------------------------------------------------------

## 4. Live Pipeline Tab

When asked, the server builds a `live` summary of the current run. While the
viewer shows a run, the page asks every 2 seconds, and every 30 seconds once the
chip has shown Done, Error, Waiting for you, Agent idle, or Stalled for a
minute. The server never stores the summary in the viewer state. It reads only
tool names and arguments from the conversation log (never your text or
thinking), plus files in the workspace and in `scratch/`: `paper_ids.txt`,
`data/downloads/<id>/`, `data/<id>/`, or `papers/<id>/`,
`curation_outputs/<id>.json`, and the dataset file. The Pipeline tab shows:

Stage    | Count
:------- | :----
Search   | none; done once the paper ID list exists or a search skill is read, else skipped
Retrieve | papers with a PDF, XML, Markdown, or HTML file / total
Extract  | `curation_outputs/<id>.json` files (done / total)
Validate | `% cell sources` across visible non-empty cells once records load

Retrieve and Extract show as done once a later stage starts or the run is done,
even when the server did not see them.

It also shows a status chip: **Working**, **Waiting for you** (an open question
waiting for the user), **Agent idle** (your turn ended with no open question,
though background commands may still run), **Subagents running** (subagents
still out), **Stalled** (no change for 10 min), **Error** (`status="error"` or a
dataset load failure), or **Done** (you set `status="ready"`, or the turn ended
with the dataset written and nothing running).

-   The server never opens the viewer by itself; call `open_run`. A later
    `open_run` resets the run start time and progress counters.
-   The stages and counts come only from the server. You cannot set them. Pass
    `message` on `open_run` or `update_run` when you want to surface a status or
    error note above the Data Table and Pipeline tabs.
-   `get_progress` returns the `live` block. See
    [references/run_fields.md](references/run_fields.md#4-live-summary-live).

--------------------------------------------------------------------------------

## 5. Record Evidence and Paper Linking

-   **Structured `provenance` (automatic)**: The viewer reads each record's
    `provenance` (an object or list of objects) and hides that field from the
    table columns. You do not need to pass any flags for it:

    -   **PDF text, tables, and figures**: Opens `file_path` on `page_number` in
        a continuous vertical scroll view and draws `rects` (or `box`) over the
        passage or table, or a dashed frame when `type` is `"image"`. If no
        boxes are present, searches page `page_number` (and `page_number + 1`)
        for `target_text` before searching the rest of the PDF.
    -   **Parsed text and XML/HTML companions**: When the `paper_manifest.json`
        that `paper-processing` writes lists an `extracted_text_file` for the
        PDF, a `PDF | Text` toggle lets the user switch to the parsed text with
        the quote highlighted inside that page's `--- PAGE N ---` block. XML and
        HTML source files up to 10M characters render with formatted tags
        (larger files fall back to extracted plain text), with decoded entities
        and quote highlights across inline tags. Word files (`.docx`, `.doc`,
        `.rtf`) open `<dir>/processed/<name>.parsed.txt` when present; for a
        file in `<paper>/tables/`, `supplementary/`, `supp/`, or
        `processed/unpacked/`, they open `<paper>/processed/<name>.parsed.txt`.
    -   **Spreadsheets (`table_locator`)**: Opens `.xlsx`, `.xls`, `.csv`, and
        `.tsv` files in the Table pane, selects `sheet_name`, scrolls to
        `row_index`, and highlights `cell_coordinates`.
    -   **Source popover**: The row's Source button opens one box per source.
        Each box shows the column name (**Whole row** for a record-level source)
        and tags (source type, `p. N`, table cells, and figure or table label),
        followed by `Value: …` (for column boxes), `Source text: “…”`, and any
        `comment`. The footer holds a **Show in `<file>`** button or link
        (opening the source pane, an Antigravity image tab, or a browser tab for
        images, or showing a plain path for unviewable files) and a button that
        copies the full path. When `provenance` is a list, each entry gets its
        own box.
    -   **Per-column sources (`provenance.fields`)**: Each key names a column, a
        parent object column (such as `Radius`), or a nested dot path (such as
        `Virus.Genotype`). An entry takes the record's `source_type` and `type`;
        when it names no other `file_path`, it also takes the record's file,
        `page_number`, and `table_locator` sheet and row. `{}` entries are
        ignored. Leaf cells with a viewable source show a `find_in_page` icon
        while collapsed object summaries keep `open_in_full`. Pointing at a leaf
        cell with a source shows its source box (the same card as in the source
        popover); a collapsed object summary shows the boxes of the fields
        inside it. A click on a leaf cell, or Enter or Space, opens the source
        pane with a context strip (`Column`, `Value:`, `Source text:`) at that
        page and box (or sheet cell) and marks the cell (or all non-empty
        sub-cells of the parent object). The popover lists the record-level
        source first (when it has its own quote or box), then one box per
        column, leaving out column boxes that repeat the record quote. When
        loaded records have non-figure sources, no `provenance.fields`, and no
        verified PDF boxes, spreadsheet `cell_coordinates`,
        `verbatim_source_text`, or text-file quotes, the Data Table shows an
        unverified first-pass banner with a **Verify sources** button that asks
        the agent to add per-cell sources.

-   **Older flat fields**: When a record has no usable `provenance`, the viewer
    falls back to `verbatim_source_text` and `local_file_path`. A usable
    `provenance` always wins. Other fields, such as `local_pdf_path`, `{value,
    evidence_quote}` objects, or an `Evidence` object, are shown as plain data.
    There is no flag to name other fields; put the quote and file in
    `provenance`.

-   **Paper counts and file badges**: The Papers tab counts how many records
    came from each paper and renders clickable file badges for each paper's
    downloaded files (opening PDFs in the PDF viewer, spreadsheets and
    `.csv`/`.tsv` files in the Table pane, Word files as their parsed text, and
    Markdown or `.txt` files as text). A Word file is listed only once
    `<paper>/processed/<name>.parsed.txt` exists. Files that `paper-processing`
    wrote under `processed/`, and fake PDFs it renamed to `.pdf.html`, are not
    listed. Files it unpacked from downloaded archives into
    `processed/unpacked/` are listed after the other files, behind **See N
    more** when the paper has other files; the archive itself is not listed. The
    tab reads `provenance.paper_id` first, then the folder or file name after
    `data/downloads/`, `data/`, or `papers/` in `file_path` (such as
    `data/downloads/PMC8092828/main.pdf`). Other record keys such as `pmcid` or
    `doi` are not read; set `provenance.paper_id` when the path does not hold
    the paper ID.

-   **Result wrapper (`{status, answer}`)**: `dataFile` can be either a JSON
    list `[...]` or an object `{"status": "...", "answer": [...]}`. When
    `answer` is empty and `status` is set (for example,
    `INSUFFICIENT_SOURCE_DOCUMENTS`), the header and table display that status
    instead of an error.

--------------------------------------------------------------------------------

## 6. Read State with `get_state`

Call `get_state()` to inspect the agent-configured `run` for this conversation
and the active table `view` (`{search, sorting, columnFilters, columnOrder,
hiddenColumns, expandedGroups, pageSize}`), updated as the user sorts or filters
in the UI or after `set_view` is called.

For the server's summary of the run (stages, counts, and chip status), call
`get_progress()`.

--------------------------------------------------------------------------------

## 7. Notices

When the viewer pane is open and can't show the run, you receive the
notification `CuratedDatasetViewer: <message>`. Fix the file it names, then call
`update_run(reload=true)` or pass the corrected path.

--------------------------------------------------------------------------------

## 8. Full Field Reference

For the full list of `open_run` and `update_run` fields and supported data file
shapes, read [references/run_fields.md](references/run_fields.md).
