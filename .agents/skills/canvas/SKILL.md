---
name: canvas
description: >-
  Create and edit valid JSON Canvas (.canvas) files with nodes, edges, groups, and clean non-overlapping coordinates using pure Python-free JSON editing. Use when the owner says "buat canvas", "bikin peta konsep", "gambar diagram canvas", or "sunting file .canvas".
---

# canvas

## Purpose

Create and edit open-format JSON Canvas (`.canvas`, specification 1.0) visual maps containing `nodes`, `edges`, and `groups` with clean, non-overlapping layouts. Runs 100% via native Python-free JSON text editing.

## Procedure

1. **Initialize the base structure or read an existing `.canvas` file.** Top-level JSON Canvas requires two arrays:
   ```json
   {
     "nodes": [],
     "edges": []
   }
   ```
   Complete examples of concept maps, project boards, and flowcharts live in `references/EXAMPLES.md`.
2. **Author `nodes` with unique 16-character lowercase hex IDs** (e.g., `"6f0ad84f44ce9c17"`). Every node requires `id`, `type` (`text`, `file`, `link`, or `group`), `x`, `y`, `width`, `height`, plus type-specific fields:
   - `text`: requires `text` (Markdown body; use `\n` for line breaks, never literal `\\n`).
   - `file`: requires `file` (vault path), optional `subpath` (`#Heading`).
   - `link`: requires `url`.
   - `group`: optional `label`, `background`, `backgroundStyle` (`cover`, `ratio`, `repeat`). Place `group` objects earlier in `nodes` so they render behind child nodes (lower z-index).
3. **Lay out coordinates and dimensions cleanly.** `x` increases right, `y` increases down (top-left origin). Use multiples of 10 or 20 px, leave 50–100 px spacing between nodes to avoid overlap, and provide 20–50 px padding inside `group` bounds. Optional colors use presets `"1"`–`"6"` or hex (`"#FF0000"`).
4. **Connect nodes via `edges`.** Every edge requires a unique `id`, `fromNode`, and `toNode` referencing existing node IDs; optional `fromSide`/`toSide` (`top`, `right`, `bottom`, `left`), `fromEnd`/`toEnd` (`none`, `arrow`), `color`, and `label`.
5. **Write and validate the `.canvas` file.** Verify JSON syntax, ID uniqueness, edge references, and coordinates before reporting.

## Rules & Boundaries

- Perform all authoring natively without Python; Obsidian desktop is never required to create or verify `.canvas` files.
- Never write literal `\\n` inside `text` values; use `\n` for newlines.
- Never leave dangling `fromNode` or `toNode` references or duplicate IDs across `nodes` and `edges`.
- Ensure all child nodes belonging to a `group` sit fully inside that `group`'s bounding box without overlapping one another.

## Output & Verification

1. Confirm the `.canvas` file is valid JSON without trailing commas or broken quotes (read back the file; optionally run read-only `jq` or `python3 -m json.tool` if available).
2. Confirm every `id` is unique, every `fromNode`/`toNode` resolves to a valid node, every node type has its required fields, and zero coordinates overlap.
3. Report the `.canvas` path, node/group/edge counts, and a concise summary of the visual layout in the owner's active language.
