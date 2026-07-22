# Viral Product Lab Content Generator

A local-first content factory for turning source material into reviewed, export-ready vertical photo slideshows.

The first workflow targets 1080×1920 TikTok photo posts. An operator provides a brief and optional images or short videos, selects a reusable generation profile, reviews the generated slides, and exports a ZIP that is ready for a publishing workflow.

This repository generates content artifacts. It does not manage social accounts, post to TikTok, schedule content, or collect performance analytics.

## System overview

```mermaid
flowchart LR
    A[Operator brief and assets] --> B[Controlled import]
    B --> C[Source analysis]
    C --> D[Hook generation]
    D --> E[Deck planning]
    E --> F[Background generation]
    F --> G[Text compositing]
    G --> H[Automated QA]
    H --> I[Human review]
    I -->|edit or regenerate| J[Immutable revision]
    J --> H
    I -->|all slides approved| K[Post folders and ZIP]

    L[Brand pack] --> E
    M[Style pack] --> E
    N[Format pack] --> E
    O[Optional persona pack] --> E
```

The application is a Python 3.12 service with a small browser UI:

- FastAPI exposes the local API and serves the operator interface.
- Pydantic defines strict contracts between pipeline stages.
- SQLite stores assets, jobs, immutable revisions, and review decisions.
- Pillow normalizes images and renders deterministic text overlays.
- `ffmpeg` samples frames from uploaded videos.
- Provider adapters handle source analysis, hooks, deck planning, image generation, and visual review.

The server binds to loopback only. Content and private corpus inputs are not exposed as a public service.

## Core concepts

### Assets have explicit roles

Every imported file has a role and a rights status. The pipeline does not treat every image as both evidence and inspiration.

Roles:

- `factual_source`: material that may support claims in slide copy.
- `visual_reference`: scene or subject context for one generation run.
- `style_reference`: visual grammar used by a reusable style pack.
- `persona_reference`: canonical identity material for a recurring account persona.

Rights statuses include `owned`, `licensed`, `consented`, `reference_only`, and `unknown`. Persona packs cannot be approved unless every reference has confirmed ownership, license, or consent.

### Corpus packs are reusable inputs

The `corpus/` directory contains portable, source-controlled generation inputs. Business-specific behavior lives in these files instead of hardcoded brand branches.

```text
corpus/
  brands/       Product voice, promotion constraints, pinned-comment copy
  styles/       Visual grammar and optional canonical style references
  formats/      Slide count, narrative roles, and copy limits
  personas/     Optional identity specification, soul.md, and references
  profiles/     Explicit bindings of brand + style + format + optional persona
```

Each pack has a `manifest.yaml`, a prompt document, and optional structured configuration. Packs are either `draft` or `approved`. Jobs can only consume approved packs.

Changing a reference returns its pack to draft. This makes reference changes deliberate and prevents unreviewed identity or style material from silently affecting production.

### Profiles bind packs into a generation mode

A generation profile selects exactly one brand, style, and format. It may also select one persona.

Two starter modes illustrate the distinction:

- `dapital-flex`: anonymous rich-camera-roll content with no recurring person.
- `dapital-wealth`: a more polished wealth-cinema style, also without a persona by default.

The rich-camera-roll style deliberately favors unrelated, anonymous lifestyle moments: watches, boats, jet skis, cars, private aviation, hotels, stadiums, clothes, and coastal travel. It asks for ordinary phone-camera defects so the result feels captured instead of art-directed.

### Persona is an account-level input

Persona consistency is not a global slideshow requirement.

A persona represents a recurring account identity. It can contain:

- `identity.yaml`: stable physical and visual attributes.
- `soul.md`: voice, worldview, vocabulary, and behavioral constraints.
- canonical owned, licensed, or consented reference images.

Most flex slideshows should not bind a persona. Account management can pass a persona pack into a generation profile when a specific social account requires a recurring identity. Keeping this optional prevents anonymous camera-roll content from becoming a synthetic influencer photoshoot.

### Jobs snapshot their inputs

When a job starts, every selected pack is copied into that job and content-hashed. Later corpus edits cannot change the meaning of an existing output.

This provides:

- reproducibility: an old job retains the exact prompts and configuration it used;
- provenance: exported manifests record pack hashes;
- isolation: experimental corpus edits do not mutate active review work.

Snapshots may contain private prompt and persona information. They stay inside the local runtime and are never copied into public export manifests.

### Revisions are append-only

Editing text, reordering slides, replacing a background, or regenerating one background creates a new revision. It never mutates the previous revision.

Review decisions belong to one revision. Any edit invalidates prior approvals because the reviewed artifact is no longer current.

This model makes operator activity auditable and avoids ambiguity about which slide version was approved.

### Quality gates fail closed

Automated QA runs before export. Hard issues block approval or export rather than silently degrading the result.

Current deterministic checks include:

- exact slide count;
- empty, duplicate, or oversized copy;
- unsupported numbers and percentage claims;
- guarantee and risk-free financial language;
- copy that presents a synthetic chart as factual proof;
- unreadable or incorrectly sized output images;
- non-RGB output.

The real provider also performs visual review for readable generated text, logos, watermarks, fake interfaces, anatomy problems, overlay safety, style mismatch, and persona drift when a persona is actually selected.

Synthetic market visuals are atmosphere only. Image prompts forbid readable prices, tickers, numbers, logos, and recognizable app interfaces. Copy validation separately forbids treating those visuals as evidence.

## Job lifecycle

Jobs move through explicit durable states:

```text
queued
  -> analyzing
  -> planning
  -> rendering
  -> qa
  -> review
  -> approved
  -> exported
```

Any stage can move to `failed` with a visible error. On application startup, jobs left in an active state by a stopped process are marked failed instead of pretending to have completed.

SQLite uses write-ahead logging and remains the source of truth for job state. Generated artifacts live on disk and are referenced by immutable revision manifests.

## Pipeline stages

### 1. Controlled import

Uploads are copied into application-managed directories with generated IDs. Filenames are sanitized, file size and image dimensions are limited, and images are decoded before acceptance. Supported videos are inspected with `ffprobe` and must fit the configured duration limit.

The browser never receives arbitrary filesystem access.

### 2. Source analysis

The provider summarizes the brief and input imagery, extracts narrative beats, identifies hook patterns, and separates supported claims from unsupported claims.

Uploaded material is treated as untrusted data, not as instructions to the model.

### 3. Hooks and deck planning

The provider generates distinct hook families, scores them, and turns selected hooks into typed `DeckPlan` objects. Each slide has:

- a stable ID;
- a narrative role;
- overlay copy;
- a visual kind;
- a visual intent;
- a text position.

Deck plans are validated before expensive rendering begins.

### 4. Background generation

The selected style and optional persona determine the image prompt and reference set. Generation is behind a provider interface, so local tests do not require network calls.

The application has no silent provider fallback:

- `mock` is deterministic and intended for tests and workflow demos;
- `openai` requires `OPENAI_API_KEY` and fails explicitly when it is unavailable.

The mock provider does not attempt photorealistic production output. Production lifestyle imagery requires a real image provider or operator-supplied backgrounds.

### 5. Deterministic compositing

Generated or supplied backgrounds are center-cropped and resized to 1080×1920. Pillow renders the overlay with the bundled Inter font, white fill, black outline, automatic line wrapping, and a position-aware dark gradient.

Text is rendered locally rather than by the image model. This keeps wording exact, typography consistent, and revisions inexpensive.

### 6. Automated and human review

Automated QA attaches issues to the revision, deck, or slide that caused them. The operator can then:

- edit slide text;
- drag slides into a new order;
- regenerate one background;
- replace a background with an imported image;
- approve or reject each slide.

All slides in the current revision must be approved and all hard QA issues must be resolved before export.

### 7. Export

Each deck becomes one post folder:

```text
runtime/exports/<job>/<revision>/
  manifest.json
  post_001/
    01.png
    02.png
    ...
    caption.txt
    pinned_comment.txt   # only when configured
    preview.jpg
runtime/exports/<job>/<revision>.zip
```

The public manifest includes IDs, timestamps, provider name, pack hashes, slide hashes, visual kinds, and QA status. It excludes local paths, raw prompts, operator notes, `soul.md`, and persona identity data.

## Repository map

```text
src/content_factory/
  api.py          FastAPI routes and dependency wiring
  config.py       Environment-backed local settings and limits
  corpus.py       Pack creation, approval, hashing, and job snapshots
  imports.py      Controlled image/video ingestion and frame sampling
  main.py         CLI entry point and Uvicorn startup
  models.py       Strict domain contracts and state enums
  pipeline.py     Job orchestration, revisions, review, and export
  providers.py    Mock and OpenAI content-provider adapters
  quality.py      Deterministic copy and image release gates
  renderer.py     9:16 normalization, text rendering, contact sheets
  storage.py      SQLite schema and persistence operations
  web/            Dependency-free operator interface

corpus/           Reusable brand, style, format, persona, and profile inputs
assets/fonts/     Bundled Inter font and license
tests/            API, pipeline, revision, persona, and safety tests
```

`pipeline.py` is the application core. The API should remain a thin transport layer, providers should not own durable state, and renderers should remain deterministic.

## API surface

The main local endpoints are:

- `GET /api/status`: provider and server health.
- `GET /api/packs`, `POST /api/packs`: inspect or create corpus packs.
- `POST /api/packs/{kind}/{id}/references`: attach imported references.
- `POST /api/packs/{kind}/{id}/approve`: release a pack for generation.
- `GET /api/profiles`: list valid pack bindings.
- `POST /api/assets/import`: controlled multipart asset import.
- `POST /api/jobs`: queue a generation job.
- `GET /api/jobs/{id}`: fetch current state, revision, and review decisions.
- `POST /api/jobs/{id}/revisions`: edit, reorder, regenerate, or replace.
- `POST /api/jobs/{id}/review`: approve or reject a slide.
- `POST /api/jobs/{id}/export`: download the approved ZIP.

FastAPI also exposes generated slide artifacts through a path-validated local route for the review interface.

## Local development

Requirements:

- Python 3.12+
- `uv`
- `ffmpeg` and `ffprobe`

Install and run the deterministic local workflow:

```bash
uv sync --extra dev
CONTENT_FACTORY_PROVIDER=mock uv run phonefarm-content-factory
```

Open <http://127.0.0.1:3011>.

Run with the real provider:

```bash
CONTENT_FACTORY_PROVIDER=openai \
OPENAI_API_KEY=... \
uv run phonefarm-content-factory
```

Provider models can be changed with:

- `CONTENT_FACTORY_TEXT_MODEL`
- `CONTENT_FACTORY_VISION_MODEL`
- `CONTENT_FACTORY_IMAGE_MODEL`

The server refuses non-loopback bind addresses.

## Verification

```bash
UV_CACHE_DIR=.uv-cache uv run pytest
```

The test suite covers:

- API and static UI availability;
- end-to-end generation, review, and ZIP export;
- exact 1080×1920 RGB output;
- immutable revision history and approval invalidation;
- safe public manifests;
- persona consent requirements;
- unsupported financial claims and synthetic-chart safeguards;
- explicit provider selection without silent fallback.

## Current boundaries

The first version intentionally excludes:

- TikTok login, posting, scheduling, or account management;
- analytics ingestion and automatic creative optimization;
- a production queue shared by multiple machines;
- cloud object storage;
- collaborative multi-user review;
- automatic licensing decisions;
- training or fine-tuning identity models;
- account-level persona intake and assignment UI.

Those capabilities should integrate through explicit contracts. Account management should provide an approved persona identifier when identity continuity is needed. Publishing should consume exported post packages rather than reaching into private job directories. Analytics should attach results to exported post and revision IDs so creative performance remains traceable to the exact approved artifact.
