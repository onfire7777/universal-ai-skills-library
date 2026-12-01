---
name: check-auth
description: Tell the user what to sign into for the Universal AI Skills Router. Check authentication for skills, CLIs, and MCP servers, including existing sessions, API keys, OAuth consent and publisher host access.
---

# Check router sign-ins

For “what do I need to sign into?”, run `skill-router skills check-auth` or call the router MCP tool `check_auth`. Group the answer by account and say which operations need it. Use `--host` to include MCP connections registered with Codex. Use `--details` for the full skill list or `--json` for individual records. Report publisher requirements that are still unknown.

For “what do I still need to sign into on this machine?”, run `skill-router skills check-auth --check` or call `check_auth` with `check: true`. The router checks each shared provider once. Lead with confirmed sign-in and consent requests, then list unconfirmed services. Add `--host` when the user wants their existing Codex connections included.

For a specific task, select `--kind skill|cli|mcp --name NAME --check`. In MCP use the same kind and name with `check: true`. Skill checks include related provider results. The report can run before sign-in.

- A verified CLI session applies to that CLI. An API-key session and a ChatGPT subscription can grant different Codex capabilities.
- Successful MCP tool discovery proves the tool list is accessible. A protected operation may need additional consent, a different workspace, or a particular account role.
- Treat an unavailable executable, missing instance URL, permission denial, publisher-host restriction and inconclusive network check as distinct outcomes.
- For the user's selected operation, reuse the existing session. Start the publisher's sign-in only after an authentication challenge. For private Codex packages use `skill-router skills sign-in codex`. For a managed service use `provider_tools` or `provider_call`. Accept secrets only through the publisher or the OS credential store.

For example, inspect `--kind cli --name wrangler --check` for the Cloudflare CLI and `--kind mcp --name cloudflare --check` for the Cloudflare MCP connection.
