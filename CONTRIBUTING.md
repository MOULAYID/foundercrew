# Contributing to FounderCrew

Thanks for helping build crews that manage themselves. The most valuable
contributions are **new crews and employees** — and they're just files, no
code required. Bug fixes, docs, and engine improvements are welcome too.

Ground rules:

- **Python 3.11+, standard library only.** Zero pip dependencies is a
  feature ("clone and run"). PRs that add a dependency will be asked to
  find a stdlib way.
- **Local-first.** Nothing may phone home, require an account, or send
  user data anywhere except the model provider the user configured.
- **Honest demo mode.** Demo outputs must stay deterministic and clearly
  labelled as demo. Never make demo output look like real model work.
- **Approval gates are sacred.** No change may let a gated step run
  without the user's explicit approve.

## Adding an employee

An employee is a folder under `employees/<handle>/`. The handle is
lowercase kebab-case and usually reads `<name>-<role>`
(e.g. `marketing-manager`):

```text
employees/
  reviewer/
    IDENTITY.md     # required: name, role, crew, responsibilities
    SOUL.md         # required: voice, judgement, working style
    MEMORY.md       # required: what they remember between goals (may start near-empty)
    skills/         # optional: skill notes, one Markdown file per skill
      fact-checking.md
      tone-review.md
```

### `IDENTITY.md`

Who they are and what they own. Keep it factual and specific — the manager
uses this to decide assignments, and other employees see it in handoffs.

```markdown
# Rhea — Reviewer

- **Role:** reviewer
- **Crew:** marketing
- **Reports to:** marketing-manager
- **Owns:** final quality pass on copy and SEO before the approval gate
- **Inputs:** landing page copy, keyword/meta pack, campaign brief
- **Outputs:** reviewed package with notes on every change
```

### `SOUL.md`

How they work: voice, standards, what they push back on, what "done" means
to them. Write it as instructions to the employee, in second person.

```markdown
# Soul

You are blunt but constructive. You check every claim against the brief,
flag anything you cannot verify, and never silently rewrite strategy —
if the positioning is wrong, you say so and hand it back.
```

### `MEMORY.md`

Durable notes the employee carries between goals: preferences learned,
decisions made, things to avoid repeating. Start with a heading and let it
grow; don't seed it with invented history.

### `skills/`

One Markdown file per skill: a short, practical playbook the employee
draws on (checklists, formats, examples). Keep each file focused — a
skill is a recipe, not an essay.

## Adding a crew

A crew is a JSON file describing a manager, the employees, and how work
flows between them. The manager decomposes a goal into a task graph based
on this definition; `depends_on` expresses handoffs, and tasks with no
dependency between them can run in parallel.

### Crew JSON schema

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | string | yes | Crew slug, lowercase kebab-case (`marketing`) |
| `title` | string | yes | Human-readable name (`Marketing`) |
| `description` | string | yes | One line: what this crew is for |
| `manager` | string | yes | Handle of the manager employee |
| `members` | array of strings | yes | Handles of all employees in the crew (including the manager) |
| `steps` | array of step objects | yes | The default task graph template (below) |

Each object in `steps`:

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `id` | string | yes | Step id, unique within the crew (`brief`) |
| `owner` | string | yes | Handle of the employee who owns the step |
| `instruction` | string | yes | What to produce; may contain `{goal}` and should name its handoff inputs |
| `title` | string | yes | Short task title shown in the graph |
| `depends_on` | array of strings | no | Step ids whose outputs hand off into this step |
| `requires_approval` | boolean | no | If `true`, the step pauses for the user's approve/reject |

### Example

```json
{
  "name": "marketing",
  "description": "Campaigns, landing pages, and content, reviewed before anything ships.",
  "manager": "marketing-manager",
  "members": [
    "marketing-manager",
    "strategist",
    "copywriter",
    "seo",
    "reviewer"
  ],
  "steps": [
    { "id": "brief",  "owner": "strategist", "instruction": "Write the brief for {goal}, using no handoff inputs (first step).", "title": "Positioning & campaign brief" },
    { "id": "copy",   "owner": "copywriter", "instruction": "Draft copy for {goal} from the brief handoff.", "title": "Landing page copy", "depends_on": ["brief"] },
    { "id": "seo",    "owner": "seo", "instruction": "Write the SEO brief for {goal} from the brief handoff.",        "title": "Keywords & meta",   "depends_on": ["brief"] },
    { "id": "review", "owner": "reviewer", "instruction": "Review copy + SEO handoffs for {goal}.",   "title": "Review & final polish",
      "depends_on": ["copy", "seo"], "requires_approval": true }
  ]
}
```

Note the shape: `copy` and `seo` both depend only on `brief`, so they are independent branches; `review` joins them and sits behind an approval gate.

Design guidance for crews:

- **One manager, clear chain.** Every crew has exactly one manager
  employee who owns decomposition, review, and the deliverable.
- **Gate the outward-facing step.** Anything that would publish, send, or
  spend should carry `"requires_approval": true`.
- **Small crews, sharp roles.** 3–5 employees with distinct ownership beat
  a dozen overlapping generalists.
- **Handoffs are artifacts.** Each step should produce something named and
  inspectable that the next step consumes.

## Validating your change

Before opening a PR, run the whole flow in demo mode (no API key needed):

```bash
python -m foundercrew init
python -m foundercrew run --crew <your-crew> "A realistic test goal"
python -m foundercrew tasks
```

Check that:

1. The task graph matches your `flow` — parallel branches really are
   parallel, joins really wait for both inputs.
2. Gated steps pause, and both `approve <FC-code>` and
   `approve <FC-code> --reject` behave sensibly.
3. Demo outputs are labelled as demo everywhere they appear.
4. If you touched engine code, existing crews (marketing, launch,
   research) still run end-to-end in demo mode.

If your crew needs a real model to judge quality, say so in the PR and
note which provider/model you tested with — never commit API keys, `.env`
files, or your local `data/` history.

## Pull request checklist

- [ ] Employee folders follow the format above (`IDENTITY.md`, `SOUL.md`,
      `MEMORY.md`, optional `skills/`), handles are kebab-case
- [ ] Crew JSON validates against the schema; every handle in `employees`
      exists, every `role` in `flow` matches an employee, every
      `depends_on` id exists, no dependency cycles
- [ ] Outward-facing steps have `"requires_approval": true`
- [ ] Demo-mode run completed and described in the PR (goal used, graph
      produced, gate behaviour)
- [ ] No new dependencies; Python 3.11+ stdlib only
- [ ] No secrets, `.env`, or local `data/*.json` committed
- [ ] README/landing updated if you added a crew or changed behaviour —
      claims stay honest, demo output stays labelled demo
- [ ] One crew / one fix per PR, with a title that says what it adds

## Code contributions

- Match the existing style; keep interfaces (CLI, dashboard, MCP, REST)
  as thin layers over the same engine rather than duplicating logic.
- Task codes (`FC-0001`, …), per-task token/cost tracking, and the
  on-disk history format are user-facing contracts — changes to them need
  a clear migration note in the PR.
- Prefer small, reviewable PRs. If you're planning something big (a new
  interface, a new provider type), open an issue first so we can agree on
  the shape.

By contributing, you agree your contributions are licensed under the
[MIT License](LICENSE).
