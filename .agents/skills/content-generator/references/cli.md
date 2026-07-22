# CLI reference

All successful non-server commands write one JSON value to stdout. Expected operational errors write JSON to stderr and exit nonzero. Global flags (`--provider`, `--runtime`, `--pretty`) go before the command.

## Discover and diagnose

```bash
uv run content-generator doctor
uv run content-generator profiles list
uv run content-generator packs list
uv run content-generator packs list --kind style
uv run content-generator assets list
uv run content-generator jobs list --limit 20
uv run content-generator jobs show JOB_ID
```

## Import media

```bash
uv run content-generator assets import ./photo.jpg \
  --role visual_reference \
  --rights owned
```

Roles: `factual_source`, `visual_reference`, `style_reference`, `persona_reference`.

Rights: `owned`, `licensed`, `consented`, `reference_only`, `unknown`.

Pass each returned asset ID to generation with repeated `--asset ASSET_ID` flags.

## Generate

```bash
uv run content-generator generate \
  --profile dapital-flex \
  --brief "A first-person weekend that quietly signals wealth." \
  --decks 2 \
  --seed amalfi-watch-01

uv run content-generator generate \
  --profile dapital-flex \
  --brief-file ./brief.md \
  --asset asset-123 \
  --asset asset-456
```

Generation is synchronous. The returned job should be in `review`; `failed` includes an error field.

## Revise

```bash
uv run content-generator revise edit-text JOB_ID \
  --deck DECK_ID --slide SLIDE_ID --text "Replacement overlay"

uv run content-generator revise regenerate-background JOB_ID \
  --deck DECK_ID --slide SLIDE_ID

uv run content-generator revise replace-background JOB_ID \
  --deck DECK_ID --slide SLIDE_ID --asset ASSET_ID

uv run content-generator revise reorder JOB_ID \
  --deck DECK_ID --slides SLIDE_3 SLIDE_1 SLIDE_2 SLIDE_4 SLIDE_5 SLIDE_6
```

## Review and export

```bash
uv run content-generator review approve JOB_ID \
  --deck DECK_ID --slide SLIDE_ID --note "Inspected composite and background."

uv run content-generator review reject JOB_ID \
  --deck DECK_ID --slide SLIDE_ID --note "Watch face is malformed."

uv run content-generator review approve-all JOB_ID \
  --note "Inspected every current slide and contact sheet."

uv run content-generator export JOB_ID --output ./deliverables
```

Export is blocked until every slide in the current revision is approved and no hard QA issue remains.

## Corpus management

```bash
uv run content-generator packs create \
  --kind style --id authentic-camera-roll --name "Authentic Camera Roll" \
  --prompt-file ./prompt.md --config-file ./config.yaml

uv run content-generator packs add-reference style authentic-camera-roll \
  --asset ASSET_ID

uv run content-generator packs generate-reference style authentic-camera-roll \
  --prompt "A candid first-person marina photo with imperfect phone exposure."

uv run content-generator packs approve style authentic-camera-roll
```

Persona creation additionally accepts `--identity-file` and `--soul-file`; approval requires canonical references with owned, licensed, or consented rights.

## Optional server

```bash
uv run content-generator serve
```

The server is a loopback-only adapter. It is not required for any factory operation.
