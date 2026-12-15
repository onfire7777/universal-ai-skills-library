# `open_run` and `update_run` Field Reference

This file lists the arguments of `open_run` and `update_run` in `dataset_viewer`
(prefixed with the plugin name in your available MCP servers/tools), the input
file formats, and the server's `live` summary.

## 1. `open_run` and `update_run` Arguments

Argument     | Type       | Default              | Description
:----------- | :--------- | :------------------- | :----------
`dataFile`   | `string`   | `dataFiles[0]`       | Primary dataset JSON file (`[...]` or `{status, answer: [...]}`).
`dataFiles`  | `string[]` | `-`                  | Extra dataset JSON files for the Data Table dropdown.
`inputsFile` | `string`   | `-`                  | Paper list: plain text, one ID per line, `#` comments.
`schemaFile` | `string`   | `-`                  | JSON Schema file for column titles, types, and enum values.
`status`     | `string`   | `ready` (`open_run`) | Run status: `idle`, `running`, `ready`, or `error`.
`message`    | `string`   | `-`                  | Optional status or error note (up to 500 characters) shown on the Data Table and Pipeline tabs.
`reload`     | `boolean`  | `false`              | `update_run` only. Makes the viewer re-read the files even when no path changed.

`open_run` needs at least one of `dataFile`, `dataFiles`, or `inputsFile`. It
replaces the previous run for the active conversation. `update_run` changes only
the fields you pass. File fields and `message` accept `null` to clear, while
`status` cannot be `null`. Changing `status` in `update_run` clears an earlier
`message` unless `message` is passed in the same call. `open_run`, any file path
change in `update_run`, and `reload: true` give the run a new `revision`
(`message` alone does not). A revision never repeats, even after `clear_run`.

Both tools reject any argument not in this table.

--------------------------------------------------------------------------------

## 2. Data File Shapes (`dataFile`)

### Shape A: `{status, answer}` Object (Current Curator Output)

```json
{
  "status": "completed",
  "answer": [
    {
      "Assay": "RT-qPCR",
      "Host": {"Species": "Gallus gallus"},
      "provenance": {
        "source_type": "pdf_text",
        "type": "text",
        "paper_id": "PMC8092828",
        "file_path": "data/downloads/PMC8092828/main.pdf",
        "page_number": 2,
        "target_text": "Five chickens tested positive by RT-qPCR.",
        "box": {"x": 0.12, "y": 0.34, "width": 0.76, "height": 0.03},
        "rects": [{"x": 0.12, "y": 0.34, "width": 0.76, "height": 0.03}]
      }
    }
  ]
}
```

When no source papers match, the pipeline writes:

```json
{
  "status": "INSUFFICIENT_SOURCE_DOCUMENTS",
  "answer": []
}
```

### Shape B: Bare JSON List

```json
[
  {
    "Assay": "RT-qPCR",
    "Host": {"Species": "Gallus gallus"}
  }
]
```

--------------------------------------------------------------------------------

## 3. Inputs File (`inputsFile`)

Plain text (`paper_ids.txt`), one paper ID per line (`#` comments and blank
lines ignored):

```text
# Influenza batch
PMC8092828
10091591
10.1038/s41586-020-2012-7
```

A JSON list is not parsed; each line counts as one ID. IDs that name the same
paper (`PMC123` and `pmc123`, or `10.1038/abc` and `10_1038_abc`) count once.
The server ignores a list larger than 10 MB.

--------------------------------------------------------------------------------

## 4. Live Summary (`live`)

The server builds `live` when the page or `get_progress` asks for it, and never
stores it in the viewer state. It scans the files at most once per second per
conversation and reuses the last summary in between. `get_progress` returns
`{live}`; `live` is `null` until `open_run` and after `clear_run`.

Field               | Description
:------------------ | :----------
`revision`          | `run.revision` the summary belongs to.
`startedAt`         | ISO time when the active run started (the user prompt before `open_run` or the first curation skill read).
`updatedAt`         | ISO time of the latest curation signal, or `startedAt` when none has been seen yet.
`status`            | `working`, `waiting`, `idle`, `background`, `stalled`, `done`, or `error`. `error` follows `run.status`; the stage the run reached then shows `error` too.
`currentStage`      | `search`, `retrieve`, `extract`, `validate`, or `null`.
`stages`            | Always four entries, in that order: `{name, status, done, total, unit}`. `unit` is `papers` or `null`. `status` is `pending`, `running`, `complete`, `skipped`, or `error`. A stage the server did not see is `complete`, with no count, once a later stage has started or the run is done; only Search can be `skipped`.
`papersTotal`       | Distinct paper IDs in the paper list, else subagents launched, else downloaded paper folders.
`dataMtime`         | Last change time of the dataset file (ms). A new value makes the viewer re-fetch files.
`subagents`         | `{launched, finished}` once the agent calls `invoke_subagent`, else `null`.
`lastAgentUpdateAt` | ISO time of the last `open_run` or `update_run`.

### Run Status

The header shows `run.status` when you set `ready` or `error`. Otherwise it
shows `running` while `live.status` is anything but `done`, and `ready` once it
is `done`. The viewer itself never changes the status.
