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
flows between them. Demo mode runs the crew's configured graph. A real
model can propose a graph based on that template. The engine executes
ready steps in order, and `depends_on` identifies the outputs handed to
each step.

### Crew JSON schema

| Field | Type | Required | Meaning |
| --- | --- | --- | --- |
| `name` | string | no | Crew slug, lowercase kebab-case (`marketing`). Defaults to the filename stem. |
| `description` | string | no | One line describing what the crew does |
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
| `requires_approval` | boolean | no | If `true`, approval is required before the step runs |
| `required_fields` | array of strings | no | Unique, non-blank top-level keys required in a JSON step output |

### Require JSON output for a handoff

Add a non-empty `required_fields` list to a step, for example
`"required_fields": ["audience", "changes"]`, and describe the meaning of
those fields in its instruction. The engine requires a JSON object with
those keys and hands the validated JSON to dependent steps. Additional
keys and any JSON value are allowed, including `null`.

A crew with configured JSON outputs uses its template graph with every
provider so the authored handoffs and approval gates are retained. Demo
mode supplies labeled example values for the required keys. A malformed
reply or a missing key fails the step before any dependent work runs.
Fix the cause and use `resume <FC-code>` to try the failed step again.

### Build a two-step release notes crew

The [release-notes crew](examples/release-notes-crew.json) reuses the
bundled strategist and marketing manager. The strategist writes a release
brief. The manager's `review` step depends on that brief and waits for
approval before drafting an announcement. The engine then adds a final
deliverable step.

From the checkout, initialize a separate workspace and copy in the crew.
Use `python3` if that's the name of your Python 3.11+ command.

```text
python -m foundercrew --home ../foundercrew-contrib init --crew marketing
python -c "from shutil import copyfile; copyfile('examples/release-notes-crew.json', '../foundercrew-contrib/crews/release-notes.json')"
python -m foundercrew --home ../foundercrew-contrib crew show release-notes
```

Set `FOUNDERCREW_PROVIDER` to `demo` using the
[quickstart's shell instructions](README.md#2-run-a-demo-goal-with-a-brief),
then run the crew. The CLI should show the brief completed and `review`
waiting for approval.

```text
python -m foundercrew --home ../foundercrew-contrib run --crew release-notes "Draft release notes for CSV export"
```

Use the task code and step printed in the **Approve** hint. The example
uses the first task code in a fresh workspace.

```text
python -m foundercrew --home ../foundercrew-contrib approve FC-0001 --step review
python -m foundercrew --home ../foundercrew-contrib task FC-0001
```

Check that `review` completed and the saved task includes a demo-labeled
deliverable. To test rejection, start another run and use the **Reject**
hint for its waiting step.

### Test the example

The [demo test](tests/test_foundercrew.py) loads the same JSON in a
temporary workspace and uses `DemoProvider` explicitly. It checks that
the brief finishes before the review, the review produces no output
until approved, and the manager receives the saved brief. Run it from
the checkout:

```text
python -m unittest discover -s tests -k example_release_notes_crew
```

Use the same pattern for a new crew. Keep its JSON and employee files in
the workspace while iterating. To ship a built-in crew, keep the checked-in
`crews/` and `employees/` files in sync with their counterparts under
`foundercrew/templates/`, which `init` uses for new workspaces. Preserve
existing crew names, employee handles, and step IDs where saved tasks rely
on them.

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

Before opening a PR, run the whole flow in demo mode in a test workspace.
Place your crew file under its `crews/` directory and run a realistic goal
with `python -m foundercrew run --crew <your-crew> "A realistic test goal"`
using that workspace's `--home`.

Check that:

1. The task graph matches your `steps`, and joins wait for all dependencies.
2. Gated steps pause. Use the printed `approve` and `reject` commands to
   check both outcomes in separate runs.
3. Demo outputs are labelled as demo everywhere they appear.
4. If you touched engine code, existing crews (marketing, launch,
   research) still run end-to-end in demo mode.

If your crew needs a real model to judge quality, say so in the PR and
note which provider/model you tested with — never commit API keys, `.env`
files, or your local `data/` history.

## Pull request checklist

- [ ] Employee folders follow the format above (`IDENTITY.md`, `SOUL.md`,
      `MEMORY.md`, optional `skills/`), handles are kebab-case
- [ ] Crew JSON validates. Every member has an employee folder, every step
      owner is a crew member, and every dependency refers to an existing
      step without introducing a cycle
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
