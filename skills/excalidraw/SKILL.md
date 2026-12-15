---
name: excalidraw
description: Create, edit and check an editable Excalidraw diagram, whiteboard or flowchart. Convert Mermaid to Excalidraw and export a PNG or SVG preview locally.
---

# Excalidraw

Use this workflow for a hand-drawn diagram or an editable Excalidraw scene. Start with local files. Ask which relationships to show if the requested drawing lacks enough information to distinguish its steps.

## Create or edit an editable diagram

1. Identify the direction, labels, connections and decision branches. Keep the text short. Give every node a stable, distinct ID. Choose the output folder and check for collisions before writing. The CLI can overwrite its output.
2. Work in the caller's project. Run `skill-router cli excalidraw -- --version`. An installed CLI takes precedence. On first use the router can acquire the pinned package. The local rendering commands require an installed Chromium-family browser or Firefox. Supply `--browser-path` if discovery fails. For local work after provisioning, set `EXCALIDRAW_NO_UPDATE_NOTIFIER=1` and `EXCALIDRAW_FONTS_URL=none` for the command to skip update and font downloads. Check font coverage for non-Latin labels.
3. For a graph spec, use the [review example](examples/review.json) as a starting point. To locate it from another directory, run `skill-router skills path excalidraw examples/review.json`. Use the returned file path as the input. For Mermaid, supply the original source. Run the applicable command.

```sh
skill-router cli excalidraw -- diagram review.json --out review.excalidraw
skill-router cli excalidraw -- mermaid flow.mmd --out flow.excalidraw
```

4. For an existing .excalidraw file, edit a copy. Preserve unrelated IDs, bound elements, groups, frame references, embedded files and app state. Update only the requested shapes and their connected labels and arrows.
5. For a hosted session, load the companion workflow with `skill-router skill excalidraw-mcp`. Workspace and sharing actions require the user's explicit direction. Keep private inputs local unless the user authorizes sending them.

## Export a PNG or SVG and verify the result

```sh
skill-router cli excalidraw -- check review.excalidraw --strict
skill-router cli excalidraw -- render review.excalidraw --out review.png --scale 1.5
skill-router cli excalidraw -- render review.excalidraw --out review.svg
```

Check arrows, labels, boundaries and legibility at the delivery size. Fix overlaps in the source and render again. With Python 3 available, resolve `skill-router skills path excalidraw scripts/validate_scene.py` and run `python3 <returned-path> review.excalidraw` for additional structural and readability checks. These include style heuristics. Report any remaining issues or unavailable checks.

Return the editable file and requested preview. Keep the original Mermaid or graph spec when it will help the user revise the diagram. If the host cannot run commands, provide the scene or spec and state which checks could not run.

## Sources

This library workflow uses the [official CLI](https://github.com/excalidraw/cli/tree/a17ec1f9d1ad16004acd320cf81422f7138a4a36) and [MCP server](https://github.com/excalidraw/excalidraw-mcp/tree/157aa23ceb1976008aadc89eb05e3444060f09d6). The standalone [scene validator](https://github.com/fabricioartur/codex-excalidraw-skill/blob/19ceedc47237c73728b272e0ebac7085e2286ca9/skill/scripts/validate_scene.py) is an unmodified component of Fabricio Puliafico Artur's community skill, included under its [MIT license](LICENSE.validator).
