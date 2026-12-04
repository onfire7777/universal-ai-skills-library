# Universal AI Skills Codex Plugin Rule

Use `skill-router` as the router-first skill loader:

```bash
skill-router preflight --hook-event UserPromptSubmit --json "<latest user prompt>"
skill-router skill <name>
skill-router skill search <query> --limit 10
skill-router route --explain "<user prompt>"
skill-router doctor
```

Run preflight only for real user prompts. Do not route from lifecycle hooks, assistant output, tool output, status checks, or background jobs.

When Codex supplies a planning receipt, run its `skill-router skills workflow await --receipt <path>` command before delegation or task work. Use the returned plan for stage loads. Call `workflow_plan` when a receipt fails, when multi-part work has no receipt, or when its requirements, checks or runtime need refinement. Keep the user’s original task in the prompt. For each requirement, identify the specific object, action, platform, output format and verification details that matter. Express these as source facets, give each acceptance criterion a check ID and evidence kind, and link the observed result to that ID during review. For uncovered requirements or mismatched context, use `workflow_search` to inspect alternatives and pin the relevant file, lines and digest in a revised plan. Use `workflow_load` for each stage, read its full skills and supporting files, and carry forward decisions. Record each applied element with its load receipt, any path-only files consulted, and the observed evidence. For large or truncated loads, request the file manifest, then load one contribution at a time. Save the full CLI response to a task-local file and read it in ranges if needed. Give a reason for each gap. Replan when requirements change and use `workflow_review` before claiming coverage.

For tool-dependent stages, pass the exact operations visible in the current session in `runtime`, including each operation’s kind, name, provider, input schema and operation-specific account status when known. Keep user prohibitions attached to the action and give input artifacts a revision or digest in `requirements[].inputs` when reusing earlier work. Inspect each contribution’s `toolReadiness` before execution. Read the required assets returned by the stage manifest. An earlier full load can be cited in `previousLoads` to avoid transmitting verified source bytes twice.

For a single requirement, load a clearly relevant hook candidate (the workflow_candidate field in fallback JSON) with `skill-router skill <name>`.

Keep preflight internal and quiet. Do not use host-native skill tools for router-selected universal skills. Do not preload or duplicate the full canonical skill corpus.
