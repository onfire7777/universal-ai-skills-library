# Hermes skills in the Universal AI Skills Router

The December 20, 2026 import contains 87 global Hermes bundles and 524 original files. Each directory also includes a publisher notice in `LICENSE.publisher`. The source was the local Hermes skills directory, excluding archives and Hub caches. Optional Market entries outside that installation are excluded. Every bundle is stored directly in the library under its router ID. Existing skill files, names and aliases were retained.

## Choosing a skill

- Search the library with `skill-router skills search hermes --limit 100`. Other entries that mention Hermes may also appear.
- Use the **Hermes lookup** column to choose the installed Hermes implementation. For example, `skill-router skill hermes-pdf` reads the Hermes instructions, while `skill-router skill pdf` reads the existing router instructions.
- Use `skill-router skills bundle hermes-apple-notes` to see the local directory and files. To locate a bundled helper, use `skill-router skills path hermes-maps scripts/maps_client.py`.
- 77 skills keep their original names as canonical IDs. Of these, 75 have a new Hermes alias and two already begin with `hermes-`. Ten skills have distinct Hermes IDs to avoid taking over existing names.

## Conflicts

Nine existing library entries have different instructions from their Hermes counterparts. The tenth, `computer-use`, was supplied by Claude through external discovery on the source Mac. The unprefixed Claude lookup still depends on that external source. All ten Hermes versions have their own directories. The original frontmatter is preserved, so the router directory name determines which version to load.

## Provenance

The [publisher index](publisher-bundles.json) records the source and file hashes for all 87 entries. The counts below exclude added notices. Original tree hashes cover the sorted relative paths under each directory. Each record contains the type (f or d), octal permissions, path and file SHA-256 (empty for directories), separated by NUL bytes and terminated with LF. The published bundle hashes include the notices. The ten distinct IDs use the same schema checks as other publisher imports, with the authored name and exact entry file hash pinned.

## Runtime considerations

The import preserves the original instructions, references, scripts, assets, licenses and file modes. Some skills refer to Hermes locations or require host tools. For example, `maps`, `fastmcp` and `grounded-citations` include helper files whose paths can be resolved through the bundle. Vendor sign-ins, OS permissions and Hermes-specific runtimes are separate from the catalog. The import checks cover file identity and discovery. They do not exercise any embedded actions.

## Distinct IDs for existing names

| Hermes name | Router ID | Hermes lookup | Files |
|---|---|---|---:|
| `computer-use` | `hermes-computer-use` | `hermes-computer-use` | 1 |
| `docx` | `hermes-docx` | `hermes-docx` | 12 |
| `grill-me` | `hermes-grill-me` | `hermes-grill-me` | 1 |
| `pdf` | `hermes-pdf` | `hermes-pdf` | 21 |
| `requesting-code-review` | `hermes-requesting-code-review` | `hermes-requesting-code-review` | 1 |
| `subagent-driven-development` | `hermes-subagent-driven-development` | `hermes-subagent-driven-development` | 3 |
| `systematic-debugging` | `hermes-systematic-debugging` | `hermes-systematic-debugging` | 2 |
| `test-driven-development` | `hermes-test-driven-development` | `hermes-test-driven-development` | 5 |
| `xlsx` | `hermes-xlsx` | `hermes-xlsx` | 11 |
| `yeet` | `hermes-yeet` | `hermes-yeet` | 5 |

## Original IDs

| Hermes name | Router ID | Hermes lookup | Files |
|---|---|---|---:|
| `100m-leads` | `100m-leads` | `hermes-100m-leads` | 7 |
| `100m-offers` | `100m-offers` | `hermes-100m-offers` | 5 |
| `12-principles-of-animation` | `12-principles-of-animation` | `hermes-12-principles-of-animation` | 1 |
| `21st-ai` | `21st-ai` | `hermes-21st-ai` | 1 |
| `21st-ui-build` | `21st-ui-build` | `hermes-21st-ui-build` | 2 |
| `adversarial-ux-test` | `adversarial-ux-test` | `hermes-adversarial-ux-test` | 1 |
| `agent-merge-conflict-arbiter` | `agent-merge-conflict-arbiter` | `hermes-agent-merge-conflict-arbiter` | 1 |
| `airtable` | `airtable` | `hermes-airtable` | 1 |
| `antigravity-cli` | `antigravity-cli` | `hermes-antigravity-cli` | 2 |
| `apple-notes` | `apple-notes` | `hermes-apple-notes` | 1 |
| `apple-reminders` | `apple-reminders` | `hermes-apple-reminders` | 1 |
| `architecture-diagram` | `architecture-diagram` | `hermes-architecture-diagram` | 2 |
| `arxiv` | `arxiv` | `hermes-arxiv` | 2 |
| `ascii-video` | `ascii-video` | `hermes-ascii-video` | 10 |
| `baoyu-infographic` | `baoyu-infographic` | `hermes-baoyu-infographic` | 47 |
| `blocked-page-recovery` | `blocked-page-recovery` | `hermes-blocked-page-recovery` | 2 |
| `box` | `box` | `hermes-box` | 11 |
| `claude-code` | `claude-code` | `hermes-claude-code` | 1 |
| `claude-design` | `claude-design` | `hermes-claude-design` | 1 |
| `codebase-inspection` | `codebase-inspection` | `hermes-codebase-inspection` | 4 |
| `codex` | `codex` | `hermes-codex` | 1 |
| `comfyui` | `comfyui` | `hermes-comfyui` | 33 |
| `competitor-news-monitor` | `competitor-news-monitor` | `hermes-competitor-news-monitor` | 1 |
| `concept-diagrams` | `concept-diagrams` | `hermes-concept-diagrams` | 20 |
| `creative-ideation` | `creative-ideation` | `hermes-creative-ideation` | 28 |
| `design-md` | `design-md` | `hermes-design-md` | 2 |
| `docker-management` | `docker-management` | `hermes-docker-management` | 1 |
| `document-to-action-items` | `document-to-action-items` | `hermes-document-to-action-items` | 1 |
| `dogfood` | `dogfood` | `hermes-dogfood` | 3 |
| `draw-your-font` | `draw-your-font` | `hermes-draw-your-font` | 2 |
| `dynamic-workflow` | `dynamic-workflow` | `hermes-dynamic-workflow` | 1 |
| `email-inbox-triage` | `email-inbox-triage` | `hermes-email-inbox-triage` | 1 |
| `fastmcp` | `fastmcp` | `hermes-fastmcp` | 6 |
| `findmy` | `findmy` | `hermes-findmy` | 1 |
| `gif-search` | `gif-search` | `hermes-gif-search` | 1 |
| `github` | `github` | `hermes-github` | 17 |
| `google-workspace` | `google-workspace` | `hermes-google-workspace` | 7 |
| `grok` | `grok` | `hermes-grok` | 1 |
| `grounded-citations` | `grounded-citations` | `hermes-grounded-citations` | 6 |
| `hermes-agent` | `hermes-agent` | `hermes-agent` | 24 |
| `hermes-agent-skill-authoring` | `hermes-agent-skill-authoring` | `hermes-agent-skill-authoring` | 1 |
| `himalaya` | `himalaya` | `hermes-himalaya` | 3 |
| `humanizer` | `humanizer` | `hermes-humanizer` | 2 |
| `imessage` | `imessage` | `hermes-imessage` | 1 |
| `inspecting-hermes-desktop-dom` | `inspecting-hermes-desktop-dom` | `hermes-inspecting-hermes-desktop-dom` | 1 |
| `investigate` | `investigate` | `hermes-investigate` | 2 |
| `live-dashboard` | `live-dashboard` | `hermes-live-dashboard` | 1 |
| `llm-wiki` | `llm-wiki` | `hermes-llm-wiki` | 1 |
| `manim-video` | `manim-video` | `hermes-manim-video` | 17 |
| `maps` | `maps` | `hermes-maps` | 2 |
| `mcp-oauth-remote-gateway` | `mcp-oauth-remote-gateway` | `hermes-mcp-oauth-remote-gateway` | 3 |
| `meeting-action-items` | `meeting-action-items` | `hermes-meeting-action-items` | 1 |
| `microsoft-office` | `microsoft-office` | `hermes-microsoft-office` | 34 |
| `node-inspect-debugger` | `node-inspect-debugger` | `hermes-node-inspect-debugger` | 1 |
| `notion` | `notion` | `hermes-notion` | 2 |
| `obsidian` | `obsidian` | `hermes-obsidian` | 1 |
| `opencode` | `opencode` | `hermes-opencode` | 1 |
| `p5js` | `p5js` | `hermes-p5js` | 17 |
| `popular-web-designs` | `popular-web-designs` | `hermes-popular-web-designs` | 55 |
| `powerpoint` | `powerpoint` | `hermes-powerpoint` | 8 |
| `pr-lens` | `pr-lens` | `hermes-pr-lens` | 5 |
| `pretext` | `pretext` | `hermes-pretext` | 4 |
| `product-price-monitor` | `product-price-monitor` | `hermes-product-price-monitor` | 1 |
| `publish-site` | `publish-site` | `hermes-publish-site` | 1 |
| `python-debugpy` | `python-debugpy` | `hermes-python-debugpy` | 1 |
| `scrapling` | `scrapling` | `hermes-scrapling` | 1 |
| `scrollcraft` | `scrollcraft` | `hermes-scrollcraft` | 22 |
| `sdlc-review` | `sdlc-review` | `hermes-sdlc-review` | 1 |
| `simplify-code` | `simplify-code` | `hermes-simplify-code` | 1 |
| `songsee` | `songsee` | `hermes-songsee` | 1 |
| `songwriting-and-ai-music` | `songwriting-and-ai-music` | `hermes-songwriting-and-ai-music` | 1 |
| `spike` | `spike` | `hermes-spike` | 1 |
| `teams-meeting-pipeline` | `teams-meeting-pipeline` | `hermes-teams-meeting-pipeline` | 1 |
| `weekly-review-planning` | `weekly-review-planning` | `hermes-weekly-review-planning` | 1 |
| `whisper` | `whisper` | `hermes-whisper` | 2 |
| `xurl` | `xurl` | `hermes-xurl` | 1 |
| `youtube-content` | `youtube-content` | `hermes-youtube-content` | 3 |
