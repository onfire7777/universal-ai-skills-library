---
name: excalidraw-mcp
description: Use the official Excalidraw MCP server to look up the drawing format or request a hosted interactive Excalidraw diagram view through provider tools.
---

# Excalidraw MCP

Use the router's existing provider interface. There is no per-client server configuration. The official endpoint is [mcp.excalidraw.com](https://mcp.excalidraw.com). Tool discovery and reference lookup require a connection. The public server can retain scene checkpoints when a view is created.

## Inspect the publisher tools

Call `provider_tools` with `{"provider":"excalidraw","no_browser":true}`. Inspect the returned input schema. Use `provider_call` with `{"provider":"excalidraw","tool":"read_me","arguments":{},"no_browser":true}` to obtain the current drawing format.

The equivalent CLI operations are

```sh
skill-router mcp tools excalidraw --no-browser
skill-router mcp call excalidraw read_me --no-browser
```

## Request a hosted view

Only send diagram data to the public service when the user has authorized a hosted view. Exclude sensitive content. Use the current schema and encode the element array once as the string value of `elements`. A minimal arguments file looks like this

```json
{"elements":"[{\"type\":\"rectangle\",\"id\":\"draft\",\"x\":40,\"y\":40,\"width\":180,\"height\":80,\"label\":{\"text\":\"Draft\"}}]"}
```

Call `provider_call` with provider `excalidraw`, tool `create_view` and the arguments object, or run `skill-router mcp call excalidraw create_view --input view.json --no-browser`.

The router returns the publisher result as JSON. It does not forward the interactive MCP App canvas. A checkpoint ID alone cannot establish that a canvas appeared. For an editable local scene and a visible file preview, load the companion skill with `skill-router skill excalidraw`. Export and checkpoint management are reserved for the publisher's app. Do not rely on session continuity across router calls.

## Source

This library workflow connects to the [official Excalidraw MCP server](https://github.com/excalidraw/excalidraw-mcp/tree/157aa23ceb1976008aadc89eb05e3444060f09d6).
