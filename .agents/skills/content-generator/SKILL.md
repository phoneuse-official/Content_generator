---
name: content-generator
description: Operate this repository's CLI-first vertical slideshow factory end to end. Use when the user asks to generate TikTok slideshows, create rich-lifestyle or AI UGC content, import references, inspect or revise a generation job, review visual output, approve slides, export a post package, or manage the content corpus. Prefer this skill and the content-generator CLI over the optional browser UI.
---

# Content Generator

Operate the factory through `uv run content-generator`. Treat CLI JSON as the stable automation contract; do not automate the browser unless the user explicitly asks to test the web adapter.

## Run the workflow

1. Run `uv run content-generator doctor`. Resolve failed required checks before generating. Use `--provider mock` only for tests or pipeline demonstrations; never present mock imagery as publishable content.
2. Run `uv run content-generator profiles list` and select the closest approved profile. Use `dapital-flex` for anonymous, authentic-looking rich-lifestyle camera-roll posts. Do not add a persona or `soul.md` unless the user supplies account-level identity intake and approved references.
3. Import user-provided source or reference media with an explicit role and rights status. Never infer owned, licensed, or consented rights.
4. Run generation synchronously. Preserve the returned job ID. Add `--pretty` before the command only when a human-readable dump helps.
5. Inspect `jobs show JOB_ID`. Open every deck contact sheet and any questionable composite/background with the available image-viewing tool. Evaluate authenticity, narrative continuity, overlay readability, visual defects, prohibited fake proof, and hard QA issues.
6. Create append-only revisions for concrete problems. Reinspect the new current revision; a revision invalidates prior approvals.
7. Use `review approve` slide by slide, or `review approve-all` only after every current slide was actually inspected. Never approve through a hard QA issue.
8. Export only after approval. Return the ZIP path and a concise description of what it contains.

## Guardrails

- Keep factual claims grounded in imported factual-source assets. Generated visuals are illustrative, never proof.
- Prefer anonymous lifestyle scenes for the flex workflow: wristwatch details, travel, cars, boats, dining, clothing, and first-person camera-roll composition without a recurring face.
- Keep account identity separate from post generation. Persona packs are optional account inputs, not a default slideshow requirement.
- Do not silently switch providers, profiles, assets, or rights labels after an error.
- Treat `runtime/` as local working state and exported ZIPs as the publish handoff.

Read [references/cli.md](references/cli.md) for exact commands and argument contracts.
