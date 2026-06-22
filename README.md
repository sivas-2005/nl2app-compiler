# NL → App Compiler

A system that converts open-ended natural language ("Build a CRM with login,
contacts, dashboard, role-based access, premium payments, admin analytics")
into a strict, validated, executable application config — through a
multi-stage pipeline, not a single prompt.

## Why this is a compiler, not a wrapper

A single LLM call that returns "the whole app config" is unreliable: one
giant JSON blob means one hallucinated field anywhere invalidates the whole
output, and there's no way to fix just the broken part. This system instead
mirrors how real compilers work — lexing, parsing, semantic analysis,
codegen are separate passes, each with a narrow job and a typed contract
between them.

```
User prompt
    │
    ▼
┌─────────────────────┐
│ 1. Intent Extraction │  → Intent (app_type, entities, features, ambiguities)
└─────────────────────┘
    │
    ▼
┌─────────────────────┐
│ 2. System Design     │  → SystemDesign (entities+fields, roles, premium gating)
└─────────────────────┘
    │
    ▼
┌──────────────────────────────────────────────┐
│ 3. Schema Generation (4 concurrent LLM calls) │
│   UI Schema │ API Schema │ DB Schema │ Auth   │
└──────────────────────────────────────────────┘
    │
    ▼
┌─────────────────────┐
│ 4. Refinement        │  → cross-layer consistency (UI↔API↔DB↔Auth)
└─────────────────────┘
    │
    ▼
  AppConfig (validated) → Runtime (real SQLite + real FastAPI routes + HTML)
```

Each arrow is a strict Pydantic contract (`schemas/models.py`, all
`extra="forbid"`). If a stage's output doesn't match its contract, the
**validation + repair engine** (`validation/engine.py`) kicks in before
moving to the next stage — broken output never silently flows downstream.

## The core piece: validation + repair

Most systems handle LLM unreliability with "if it fails, retry the whole
thing." That's wasteful and just as likely to fail again the same way.
Instead:

1. Parse the LLM's JSON. If it's not even valid JSON → `InvalidJSONError`.
2. Validate against the Pydantic model. If it fails → take the **first**
   `ValidationError`, which names the exact broken field and why.
3. Build a minimal repair prompt: "here's what you sent, here's exactly
   what's wrong, fix only that" — and re-call the LLM with the broken JSON
   pasted back in, not the original full context.
4. Re-validate. Repeat up to `MAX_REPAIR_ATTEMPTS` (2) times.
5. Only if targeted repair is exhausted does the system fall back to one
   full regeneration of that stage — last resort, not the default path.

Cross-layer issues (UI references an API path that doesn't exist, a DB
foreign key points to a missing table, a role referenced nowhere in auth)
are NOT repaired via another LLM call — they're deterministic referential
checks, fixed in code (`validation/refine.py`). Cheaper, faster, and
100% reliable for this class of error.

## Execution awareness

The generated config isn't just JSON — `runtime/executor.py` proves it's
directly executable:
- **DB schema → real SQLite tables**, created with actual `CREATE TABLE`
  statements via the stdlib `sqlite3` module.
- **API schema → real FastAPI routes**, wired against that real database
  (GET list, GET one, DELETE actually query/mutate the DB).
- **UI schema → real HTML pages**, served and viewable in a browser.

This is intentionally minimal (no ORM, no auth middleware, GET/DELETE only)
— see "Known limitations" below — but it's real execution, not a
simulation described in prose.

## Failure handling for vague/conflicting/incomplete prompts

- **Vague** ("Build me an app"): Stage 1 extracts what it can and records
  what's unclear in `ambiguous_points`. The pipeline does NOT block —
  it proceeds with the most reasonable assumption and documents it in the
  final config's `assumptions_made` field, visible to the end user.
- **Conflicting** ("every user is admin but only admins see analytics"):
  Stage 2 (System Design) resolves the conflict by following the more
  specific/restrictive statement (role-gating wins over the blanket
  statement) and the resolution is implicit in the resulting role list —
  this is the system's documented assumption, not silent guessing.
- **Incomplete** ("Build a CRM with contacts and"): treated the same as
  vague — Stage 1 extracts what's parseable, flags the cutoff as
  ambiguous, Stage 2 fills the gap with sensible defaults.

This trades "ask the user a clarifying question" for "proceed with a
documented assumption," which fits a demo/API context better than a
blocking back-and-forth — but the architecture supports adding a
clarification round-trip (return early with `clarification_needed`
populated, let the caller decide) trivially, since `Intent.ambiguous_points`
is already surfaced through the API response.

## Determinism

Exact byte-for-byte determinism isn't realistic with current LLM APIs.
What this system guarantees instead:
- `temperature=0` on every call
- Schema-locked prompts (the JSON schema is injected into every system
  prompt, not just described in prose)
- `extra="forbid"` on every Pydantic model, so the **shape** of valid
  output is fixed even when specific values vary
- The repair loop converges shape mismatches back to the contract

Same input → same *structure* of output (same fields, same types, same
relationships) reliably; specific wording/values have reasonable variance.

## Cost vs quality tradeoff

See `eval/runner.py` output for live numbers. Design decisions made for
this tradeoff:
- **4 concurrent Stage-3 calls** instead of 1 big call: slightly more
  total tokens (each call repeats the design context), but lower
  hallucination rate per call and wall-clock latency is lower since
  they run in parallel rather than one long sequential generation.
- **Targeted repair over full regeneration**: a repair call only needs to
  send the broken JSON + error (small), not the full original prompt
  context — meaningfully cheaper than regenerating from scratch, and
  empirically converges in 1-2 rounds for the failure modes tested.
- **Rule-based refinement instead of an LLM call**: Stage 4 costs zero
  additional tokens. An LLM-based "fix the inconsistency" call would cost
  more and be less reliable than deterministic referential-integrity code.
- **`max_tokens` capped per stage** (1000-1500) based on the realistic
  output size of each stage — prevents runaway cost on simple requests.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env
# edit .env, add your ANTHROPIC_API_KEY
```

## Run the live server

```bash
uvicorn api.server:app --reload --port 8000
```

Open `http://localhost:8000` — paste a prompt, see the generated JSON,
attempt/repair/regeneration counts, and execution proof (tables created,
endpoints wired, pages rendered).

## Run the evaluation suite

```bash
python -m eval.runner
```

Runs all 20 dataset prompts (`eval/dataset.py`: 10 real-world + 10 edge
cases) through the full pipeline, prints a summary (success rate, avg
repairs, avg latency, cost, failure breakdown by category), and writes
full per-prompt results to `eval/results.json`.

## Project structure

```
nl2app/
├── schemas/models.py       # Strict Pydantic contracts for every stage
├── pipeline/
│   ├── llm_client.py        # Anthropic API wrapper, forces JSON output
│   ├── stage1_intent.py     # Intent extraction
│   ├── stage2_design.py     # System design
│   ├── stage3_schemas.py    # UI/API/DB/Auth generators (independent)
│   └── orchestrator.py      # Runs all 4 stages, collects metrics
├── validation/
│   ├── engine.py             # Validate + targeted repair + last-resort regen
│   └── refine.py             # Cross-layer consistency (rule-based)
├── runtime/executor.py       # Real SQLite + FastAPI + HTML materialization
├── eval/
│   ├── dataset.py             # 10 real + 10 edge-case prompts
│   └── runner.py              # Runs dataset, computes metrics
└── api/server.py             # Live HTTP interface
```

## Known limitations (honest list, not hidden)

- Runtime only auto-wires GET/DELETE; POST/PUT need per-entity request
  body validation, which is a natural Stage-3.5 extension (generate a
  Pydantic create-model alongside each DB table).
- Auth is structurally generated (roles, permission lists) but not
  enforced as real request-time middleware in this minimal runtime —
  the config is correct, the runtime demo doesn't gate requests by role
  yet.
- No persistence across server restarts for the in-memory `_generated_apps`
  registry — fine for a demo, would move to a real DB in production.
- Repair targets the first validation error per round; a JSON blob with
  many simultaneous errors takes multiple rounds to fully converge (capped
  at 2 repair rounds + 1 regeneration before failing that stage).
