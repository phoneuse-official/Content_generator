# Content Generator

A command-line tool for generating, reviewing, and exporting 1080×1920 photo slideshows. Generate slides from a written brief and optional reference media, revise them without losing earlier versions, and export approved decks as ZIP files.

Codex, Claude Code, and humans all operate the same `content-generator` command. The repository skill teaches agents the workflow; the CLI is the stable automation contract; the Python pipeline owns the business rules. A loopback FastAPI server and browser interface remain available as optional adapters, but no generation task requires them.

This repository creates content artifacts. It does not manage social accounts, post to TikTok, schedule content, or ingest analytics.

## Quick start

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and clone the repository. The project uses Python 3.12; uv can install it if needed. Install `ffmpeg` and `ffprobe` only if you plan to import videos.

```bash
git clone https://github.com/phoneuse-official/Content_generator.git
cd Content_generator
uv sync
cp .env.example .env
export UV_ENV_FILE=.env

uv run content-generator --help
CONTENT_FACTORY_PROVIDER=mock uv run content-generator doctor
CONTENT_FACTORY_PROVIDER=mock uv run content-generator profiles list
CONTENT_FACTORY_PROVIDER=mock uv run content-generator generate \
  --profile dapital-flex \
  --brief "A first-person weekend on the coast" \
  --seed coastal-weekend-01
```

The walkthrough explicitly selects the mock provider because exported variables override `.env`. You don't need an account or API key. Mock images are for testing the workflow, not for publication. See [Configuration](#configuration) to use OpenAI instead.

Generation returns one JSON object containing the job, current revision, artifact paths, QA issues, and review state. Use the returned ID for every later operation:

```bash
CONTENT_FACTORY_PROVIDER=mock uv run content-generator jobs show JOB_ID
CONTENT_FACTORY_PROVIDER=mock uv run content-generator review approve-all JOB_ID \
  --note "Inspected every current composite and contact sheet."
CONTENT_FACTORY_PROVIDER=mock uv run content-generator export JOB_ID --output ./deliverables
```

`approve-all` is a convenience, not automatic judgment: the agent or human must inspect every slide first. Hard QA issues block approval and export.

## Agent skills

The canonical project skill is [.agents/skills/content-generator/SKILL.md](.agents/skills/content-generator/SKILL.md). Codex discovers it from `.agents/skills`. Claude Code discovers a small compatibility skill in `.claude/skills/content-generator` that delegates to the canonical instructions, so both tools execute one versioned workflow instead of maintaining duplicated prompts.

Invoke it explicitly when useful:

```text
Codex:      Use $content-generator to make two slideshow decks from this brief.
Claude:     /content-generator make two slideshow decks from this brief.
```

The skill tells an agent to diagnose the environment, select a profile, import references with explicit rights, generate, visually inspect artifacts, revise, approve, and export. The exact command catalog lives in the skill’s `references/cli.md`.

## Architecture

```mermaid
flowchart LR
    U[Human request] --> S[Codex or Claude project skill]
    S --> CLI[content-generator CLI]
    H[Human shell] --> CLI
    CLI --> R[Shared runtime wiring]
    API[Optional FastAPI and browser adapter] --> R
    R --> P[Pipeline]
    P --> C[Versioned corpus]
    P --> V[Provider adapter]
    P --> Q[Deterministic QA and renderer]
    P --> DB[(SQLite state)]
    P --> FS[Revision artifacts]
    FS --> X[Approved post ZIP]
```

The important boundary is `Pipeline`, not the transport. CLI and HTTP calls construct the same runtime graph and invoke the same methods. This keeps behavior identical while allowing the agent-facing interface to evolve independently of the browser.

### Control plane versus content plane

The CLI is the control plane: arguments, JSON results, durable IDs, review decisions, and explicit failures. Image files, contact sheets, revision manifests, and export ZIPs form the content plane. Agents use JSON to locate artifacts and image-viewing tools to judge them; huge image payloads never need to travel through stdout.

### Stable JSON behavior

Every successful non-server command writes one JSON value to stdout. Expected operational failures write a JSON error to stderr and exit nonzero. Global flags go before the command:

```bash
uv run content-generator --provider mock --runtime runtime/example --pretty doctor
```

There is no silent provider fallback. `openai` requires `OPENAI_API_KEY`; `mock` must be selected deliberately.

## End-to-end workflow

### 1. Inspect profiles and corpus

```bash
uv run content-generator profiles list
uv run content-generator packs list
uv run content-generator packs list --kind style
```

A profile binds one approved brand pack, style pack, and format pack, plus an optional persona pack.

- `dapital-flex` produces anonymous rich-camera-roll content: watches, boats, jet skis, cars, private aviation, hotels, clothes, dining, and coastal travel. It favors first-person framing and ordinary phone-camera defects over a synthetic influencer photoshoot.
- `dapital-wealth` uses a more polished wealth-cinema visual language.

### 2. Import optional source or reference media

```bash
uv run content-generator assets import ./reference.jpg \
  --role visual_reference --rights reference_only
```

Every asset has an explicit role:

- `factual_source`: may support factual copy.
- `visual_reference`: scene or subject context for one job.
- `style_reference`: reusable visual grammar.
- `persona_reference`: canonical recurring-account identity.

Rights are `owned`, `licensed`, `consented`, `reference_only`, or `unknown`. The factory never infers rights, and persona packs cannot be approved without owned, licensed, or consented references.

### 3. Generate synchronously

```bash
uv run content-generator generate \
  --profile dapital-flex \
  --brief-file ./brief.md \
  --asset ASSET_ID \
  --decks 3 \
  --seed test-family-02
```

The CLI waits for analysis, hook generation, deck planning, background generation, deterministic compositing, and QA. A successful job stops in `review`; a failed job returns its persisted error.

### 4. Inspect and revise

`jobs show` exposes contact-sheet, composite, and background paths. Inspect the actual images before approving.

```bash
uv run content-generator revise edit-text JOB_ID \
  --deck DECK_ID --slide SLIDE_ID --text "New overlay"

uv run content-generator revise regenerate-background JOB_ID \
  --deck DECK_ID --slide SLIDE_ID

uv run content-generator revise replace-background JOB_ID \
  --deck DECK_ID --slide SLIDE_ID --asset ASSET_ID

uv run content-generator revise reorder JOB_ID \
  --deck DECK_ID --slides SLIDE_3 SLIDE_1 SLIDE_2 SLIDE_4 SLIDE_5 SLIDE_6
```

Every edit creates an append-only revision and invalidates earlier approvals.

### 5. Review and export

```bash
uv run content-generator review approve JOB_ID \
  --deck DECK_ID --slide SLIDE_ID --note "Visual inspected."

uv run content-generator review reject JOB_ID \
  --deck DECK_ID --slide SLIDE_ID --note "Malformed watch face."

uv run content-generator export JOB_ID --output ./deliverables
```

Each deck exports as one post folder containing numbered PNGs, caption text, an optional pinned comment, and a preview. The ZIP also contains a public manifest with provider, pack hashes, and artifact hashes, while excluding private prompts, local paths, operator notes, persona identity data, and `soul.md`.

## Core domain concepts

### Corpus packs are versioned operating inputs

`corpus/` keeps behavior out of hardcoded brand branches:

```text
corpus/
  brands/       Voice and promotion constraints
  styles/       Visual grammar and approved references
  formats/      Slide count, narrative roles, and copy limits
  personas/     Optional account identity, soul.md, and references
  profiles/     Explicit pack bindings
```

Packs move from `draft` to `approved`. Jobs consume only approved packs. Adding a reference returns a pack to draft. At job start, every selected pack is copied and content-hashed, so later corpus edits cannot alter an existing result.

### Persona belongs to account intake

Identity consistency is optional and account-scoped. A persona can provide `identity.yaml`, `soul.md`, and consented canonical images when a recurring social account requires one. Anonymous flex content should not bind a persona. The publishing/account-management system should select an approved persona profile as an explicit input rather than teaching each slideshow to invent a stable influencer.

### Revisions and reviews are immutable history

Jobs move through:

```text
queued -> analyzing -> planning -> rendering -> qa -> review -> approved -> exported
```

SQLite is the source of truth for job state, revisions, and review events. An edit creates a child revision rather than mutating reviewed output. If a process stops mid-job, active states are marked failed on the next startup instead of being reported as complete.

### QA fails closed

Hard issues prevent approval and export. Deterministic checks cover slide count, empty/duplicate/oversized copy, unsupported numerical claims, guarantee language, synthetic charts presented as proof, image readability, size, and color mode. The real provider additionally reviews generated text, logos, watermarks, fake UI, anatomy, overlay safety, style, and persona drift only when a persona is selected.

Generated financial or lifestyle visuals are illustrative, never factual proof.

## Repository map

```text
.agents/skills/content-generator/  Canonical Codex/agent workflow
.claude/skills/content-generator   Claude Code compatibility entrypoint
src/content_factory/
  cli.py          Primary product interface and JSON contract
  runtime.py      Shared dependency graph for every adapter
  pipeline.py     Job orchestration, revision, review, and export rules
  models.py       Strict domain contracts and state enums
  corpus.py       Pack creation, approval, hashing, and snapshots
  imports.py      Controlled image/video ingestion
  providers.py    Mock and OpenAI provider adapters
  quality.py      Deterministic release gates
  renderer.py     9:16 normalization, overlays, and contact sheets
  storage.py      SQLite persistence
  api.py          Optional HTTP/browser adapter
  web/            Optional dependency-free operator interface
corpus/           Reusable generation inputs
tests/            CLI, API, pipeline, revision, persona, and safety tests
```

Providers do not own durable state. Renderers remain deterministic. Adapters stay thin.

## Optional server

The legacy local interface remains useful for manual browsing or HTTP integration:

```bash
uv sync --extra web
uv run content-generator serve
```

Open <http://127.0.0.1:3011>. The server refuses non-loopback hosts. The API mirrors the pipeline’s pack, asset, job, revision, review, and export operations, but it is not the recommended agent integration.

## Configuration

Copy [`.env.example`](.env.example) to `.env` to configure a local checkout. The CLI reads the process environment, not the file itself: set `UV_ENV_FILE=.env` as shown in the quick start or use `uv run --env-file .env content-generator ...` on individual commands. Do not commit credentials or generated media.

To use OpenAI, change `CONTENT_FACTORY_PROVIDER` to `openai` in `.env` and add your own `OPENAI_API_KEY`. This sends generation prompts and applicable reference images to OpenAI and may incur charges.

Supported environment variables:

- `CONTENT_FACTORY_PROVIDER`: `openai` or `mock` (default: `openai`)
- `CONTENT_FACTORY_ROOT`, `CONTENT_FACTORY_CORPUS`, `CONTENT_FACTORY_RUNTIME`
- `CONTENT_FACTORY_FONT`, `CONTENT_FACTORY_HOST`, `CONTENT_FACTORY_PORT`
- `CONTENT_FACTORY_TEXT_MODEL`, `CONTENT_FACTORY_VISION_MODEL`, `CONTENT_FACTORY_IMAGE_MODEL`
- `OPENAI_API_KEY` for the real provider

## Contributing

Open an issue to discuss a bug or feature, or submit a pull request describing the change and how you verified it. Add or update tests for behavior changes and use the mock provider for tests. Keep private reference media, credentials, and generated output out of contributions.

```bash
uv sync --extra dev
uv run pytest -q
uv run content-generator --help
```

The suite covers the CLI’s full generate/review/export lifecycle and structured failures, API availability, exact 1080×1920 RGB output, immutable revision history, approval invalidation, safe manifests, persona consent, claim safeguards, and explicit provider selection.

## Deliberate boundaries

This version excludes TikTok login/posting/scheduling, account assignment, analytics optimization, distributed queues, cloud storage, collaborative review, automatic licensing decisions, and identity training. These should integrate through explicit IDs and artifacts: account management supplies an approved optional persona, publishing consumes the exported ZIP, and analytics attaches performance to exported job/revision IDs.

## License

The project code is licensed under the [MIT License](LICENSE). The bundled Inter font is licensed separately under the [SIL Open Font License 1.1](assets/fonts/OFL.txt).
