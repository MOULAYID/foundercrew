<div align="center">

# FounderCrew

### One founder. A crew that manages itself.

**Give one goal to a manager. Named AI employees hand the work to each other,
pause for your approval where it matters, and deliver one finished result.**

[![Tests](https://github.com/MOULAYID/foundercrew/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/MOULAYID/foundercrew/actions/workflows/tests.yml?query=branch%3Amain)
[![Release v0.1.0](https://img.shields.io/badge/release-v0.1.0-blue.svg)](https://github.com/MOULAYID/foundercrew/releases/tag/v0.1.0)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)
[![Zero dependencies](https://img.shields.io/badge/dependencies-zero-brightgreen.svg)](#quickstart)
[![Local-first](https://img.shields.io/badge/local--first-your--machine%2C--your--key-purple.svg)](#privacy--local-first)

[Website](https://moulayid.github.io/foundercrew) ·
[GitHub](https://github.com/MOULAYID/foundercrew) ·
[Contributing](CONTRIBUTING.md)

</div>

---

Most "AI employee" apps give you a roster of agents and leave the managing
to you: you brief each one, copy outputs between them, check the work, and
assemble the result yourself.

FounderCrew flips that. You hire a **crew** — a ready-made business
department led by a **manager employee**. You state one goal. The manager
breaks it into a task graph, assigns each step to a named employee, those
employees **hand their outputs to each other**, risky steps **pause for
your approval**, and the manager reviews everything and delivers **one
final deliverable**.

- 🧑‍🤝‍🧑 **Named employees, not anonymous prompts** — every employee is a
  folder of editable files (`IDENTITY.md`, `SOUL.md`, `MEMORY.md`, `skills/`)
- 🔀 **Real handoffs** — a strategist's brief becomes the copywriter's and
  SEO specialist's input; their drafts become the reviewer's input
- 🧭 **A manager in the loop** — decomposes the goal, assigns work, reviews
  outputs, and assembles the deliverable
- ✋ **Approval gates** — steps that need a human decision pause until you
  approve or reject them
- 🔑 **Any model, your key** — OpenAI-compatible endpoints (OpenAI,
  Gemini-compatible, Ollama, LM Studio) or Anthropic
- 🎭 **Demo mode, no key required** — a built-in deterministic demo lets you
  run the whole flow before spending a cent (outputs are labelled demo)
- 🏠 **Local-first, zero dependencies** — Python 3.11+ standard library only.
  Clone and run. Your tasks, history, and keys stay on your machine
- 🖥️ **Four interfaces** — CLI, local dashboard, MCP server for
  Claude Code / Cursor / Codex, and a REST `/v1` API
- 📜 **MIT licensed** — use it commercially, fork it, build on it

## Quickstart

Use Python 3.11 or newer. On Ubuntu, use `python3` in the commands below
if your system has no `python` command. The demo needs no API key or
`pip install`.

```text
git clone https://github.com/MOULAYID/foundercrew.git
cd foundercrew
```

### 1. Set up the Launch crew

Use `../foundercrew-demo` as a separate workspace for the example. To try
this in an existing workspace, substitute its path in every command
that uses `--home`. Initializing a crew keeps existing files and task history.

```text
python -m foundercrew --home ../foundercrew-demo init --crew launch
```

### 2. Run a demo goal with a brief

Select demo mode so the example stays offline even if you have a model
provider configured.

**PowerShell**

```powershell
$env:FOUNDERCREW_PROVIDER = "demo"
```

**Bash**

```bash
export FOUNDERCREW_PROVIDER=demo
```

Run the launch goal using the included [demo brief](examples/launch-brief.md).
Then list the saved tasks.

```text
python -m foundercrew --home ../foundercrew-demo run --crew launch --input examples/launch-brief.md "Plan the launch of an invoicing tool for small studios"
python -m foundercrew --home ../foundercrew-demo tasks
```

### 3. Approve the waiting step

The crew pauses before preparing the publish-day posts. Use the task
code and step from the run's **Approve** hint. The example below uses
`FC-0001`. An existing workspace may give you a different code.

```text
python -m foundercrew --home ../foundercrew-demo approve FC-0001 --step publish-day-posts
```

### If a step fails, resume the saved task

Resolve the cause shown in the error, then resume with the failed task's
code. FounderCrew reuses completed steps and saved file inputs. If the run
pauses for approval, follow the new **Approve** hint and use the same
workspace. The offline demo normally completes without this recovery step.

```text
python -m foundercrew --home ../foundercrew-demo resume FC-0001
```

### 4. Read the final deliverable

When the run completes, the CLI prints a **DELIVERABLE** section. To read
it again, open the saved task using its actual code:

```text
python -m foundercrew --home ../foundercrew-demo task FC-0001
```

Task details include the attached filename, step outputs, and the final
deliverable. Demo outputs are labeled and show how the workflow fits
together. To see the same run in the dashboard, start the server and open
[http://localhost:8765](http://localhost:8765).

```text
python -m foundercrew --home ../foundercrew-demo serve
```

### Then bring your own model

For real work, use a fresh terminal or clear the demo override
(`Remove-Item Env:FOUNDERCREW_PROVIDER` in PowerShell,
`unset FOUNDERCREW_PROVIDER` in Bash). Then configure your model provider:

```bash
# OpenAI-compatible (OpenAI, Gemini-compatible, Ollama, LM Studio, …)
export FOUNDERCREW_API_KEY="sk-..."
export FOUNDERCREW_BASE_URL="https://api.openai.com/v1"   # or your local endpoint
export FOUNDERCREW_MODEL="your-model-name"

# …or Anthropic
export ANTHROPIC_API_KEY="sk-ant-..."
export FOUNDERCREW_MODEL="your-model-name"

# …or Gemini (tested live, Dec 2026 — full marketing goal, approval gate,
#    ~21k tokens in / ~12k out)
export FOUNDERCREW_API_KEY="your-gemini-key"
export FOUNDERCREW_BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai"
export FOUNDERCREW_MODEL="gemini-flash-latest"

python -m foundercrew --home ../foundercrew-demo run --crew launch \
  "Plan the launch of our invoicing tool for small studios"
```

No key set? FounderCrew falls back to demo mode and labels every output as
demo, so you never mistake a canned example for real model work.

## One goal, start to finish

```text
$ python -m foundercrew run --crew marketing \
    "Launch a landing page campaign for a budgeting app for freelancers"

  FC-0001 — crew 'marketing' on it
    @strategist hands off the strategy brief to @copywriter and @seo
    @copywriter and @seo hand off their drafts to @reviewer
    @reviewer hands off the review to @marketing-manager

  ⏸ FC-0001 is waiting for your approval before 'Final campaign pack ready to publish' (@marketing-manager).

$ python -m foundercrew approve FC-0001 --step publish-pack

  DELIVERABLE (FC-0001)
```

Every goal run gets a task code (`FC-0001`, `FC-0002`, …). Its steps record
their owners, statuses, inputs, outputs, and token and cost totals in the
workspace history.

> The run above is illustrative. In demo mode the same graph executes with
> deterministic, clearly-labelled demo outputs instead of model calls.

## The crews

Ready-made departments, each led by a manager employee:

| Crew | Manager leads | Role chain | Good for |
| --- | --- | --- | --- |
| **Marketing** | Marketing Manager | strategist → copywriter + seo → reviewer | Campaigns, landing pages, content |
| **Launch** | Launch Manager | researcher → positioning → launch-writer → ops | Product launches, announcements |
| **Research** | Research Manager | researcher → analyst → synthesizer | Market scans, competitor briefs, reports |

The `+` matters: in the Marketing crew the copywriter and SEO specialist
work **in parallel** from the same brief, then both hand off to the
reviewer. Crews are data, not code — add your own (see
[CONTRIBUTING.md](CONTRIBUTING.md)).

## How it works

### The manager

Each crew's manager employee receives your goal and decomposes it into a
task graph: which employees do what, in what order, with which inputs.
When the work comes back, the manager reviews it against the goal and
assembles the final deliverable. You manage one goal; the manager manages
the crew.

### Handoffs

An employee's output becomes the next employee's input — explicitly, as a
named artifact in the task history, not as copy-paste in a chat window.
Parallel branches (copywriter + SEO) fan out from one handoff and join
again at the reviewer. You can inspect every handoff after the fact.

### Approval gates

Steps flagged as risky or outward-facing pause the graph and wait for you:

```bash
python -m foundercrew tasks            # see what's waiting
python -m foundercrew approve FC-0001  # use the waiting task's code
python -m foundercrew reject FC-0001   # or reject it
```

Nothing gated runs until you say so. Approving is one command (or one
click in the dashboard, one tool call over MCP, one request over REST).

### Costs and history

Task details show the manager's planning call and each step attempt,
including retries and attempts made after resuming. Planning usage counts
even when FounderCrew falls back to the crew template. Demo mode skips the
planning call and has zero model cost.

Totals include recorded tokens and estimated USD cost. FounderCrew uses
provider-reported token counts when available and labels estimates for
successful calls. A failed attempt can contribute any usage the provider
reports. Missing counts appear as unknown and are excluded from totals.
Cost estimates use FounderCrew's rate table, which may differ from provider
billing. Older tasks keep their previously recorded usage.

The full history —
goals, task graphs, handoffs, approvals, deliverables — lives on disk in
your workspace, not in someone else's cloud.

## Employees are files

No database, no proprietary format. An employee is a folder you can read,
edit, diff, and version with git:

```text
employees/
  marketing-manager/
    IDENTITY.md     # name, role, crew, responsibilities
    SOUL.md         # voice, judgement, working style
    MEMORY.md       # what this employee remembers between goals
    skills/         # skill notes the employee draws on
      campaign-briefs.md
```

Want a blunter reviewer or a strategist who always thinks in funnels?
Edit the Markdown. Want a new hire? Copy a folder, change the files, add
the handle to a crew. That's the whole hiring process.

## Use it from your editor (MCP)

FounderCrew ships an MCP server, so Claude Code, Cursor, Codex, and other
MCP clients can hand goals to your crews and check on them:

```json
{
  "mcpServers": {
    "foundercrew": {
      "command": "python",
      "args": ["-m", "foundercrew", "mcp"],
      "cwd": "/path/to/foundercrew"
    }
  }
}
```

Then ask your coding assistant to run a goal with a crew, list tasks, or
approve a gated step — the same task graph, the same approval gates.

## CLI reference

| Command | What it does |
| --- | --- |
| `python -m foundercrew init` | Initialise the workspace: crews, employees, local data |
| `python -m foundercrew run --crew <crew> "<goal>"` | Give a goal to a crew's manager and run the graph |
| `python -m foundercrew tasks` | List tasks: codes, owners, status, cost |
| `python -m foundercrew export <FC-code>` | Save a JSON run summary and any Markdown deliverable |
| `python -m foundercrew resume <FC-code>` | Retry a failed step in a saved task |
| `python -m foundercrew approve <FC-code>` | Approve a gated task (`--reject` to send it back) |
| `python -m foundercrew serve` | Start the local dashboard |
| `python -m foundercrew mcp` | Start the MCP server (stdio) for editor clients |

Run any command with `--help` for its options.

Attach UTF-8 Markdown (`.md` or `.markdown`), text (`.txt`), and CSV files
with a separate `--input` for each file:

```bash
python -m foundercrew run --crew research --input brief.md --input notes.txt --input data.csv "Summarize the findings"
```

FounderCrew saves the contents with the task in `data/tasks.json`. The
manager and crew receive these snapshots in their prompts, including when
work resumes after the original files change or move. The CLI task detail
command and dashboard show the filenames. Attached contents are sent to
the configured model provider when using a real model.

FounderCrew retries temporary provider errors twice, after one and two seconds.
If a step still fails, fix the underlying problem and run `python -m foundercrew
resume <FC-code>` in the same workspace. Completed steps and their handoffs are
reused. The dashboard also offers **Resume** on runs with a failed step.
A step you already approved stays approved, and any later unapproved gate
still pauses the run.

### Export a run

```text
python -m foundercrew export FC-0001
```

The export writes `run.json` and, when available, `deliverable.md` under
`<home>/data/exports/FC-0001/`. The summary includes the step graph, approval
state, errors, provider attempts, recorded tokens, and estimated costs when
available. Paused and failed runs can be exported before a deliverable exists.

Use `--output-dir PATH` to choose another parent folder. Each export needs a
new task folder, so use a different parent when exporting the same run again.
Attachments are listed by filename. Add `--include-inputs` to include their
saved contents in the JSON. Review the export before sharing it, since goals,
errors, and model-generated deliverables can contain private text.

## REST API

`serve` also exposes a small REST API under `/v1`, for scripts and other
tools:

| Endpoint | Purpose |
| --- | --- |
| `POST /v1/goals` | Submit a goal to a crew |
| `GET /v1/tasks` | List tasks and their status |
| `GET /v1/tasks/<FC-code>` | One task: owner, handoffs, cost, output |
| `POST /v1/tasks/<FC-code>/approve` | Approve a gated task |
| `POST /v1/tasks/<FC-code>/resume` | Resume a run from its failed step |
| `POST /v1/tasks/<FC-code>/reject` | Reject a gated task |
| `GET /v1/crews` | List crews and their employees |

The API binds locally by default — it's your machine, your crew.

## Providers & environment

| Variable | Used for |
| --- | --- |
| `FOUNDERCREW_API_KEY` | Key for any OpenAI-compatible endpoint |
| `FOUNDERCREW_BASE_URL` | Endpoint URL (OpenAI, Gemini-compatible, Ollama, LM Studio, …) |
| `FOUNDERCREW_MODEL` | Model name for the OpenAI-compatible provider |
| `ANTHROPIC_API_KEY` | Anthropic API key |
| `FOUNDERCREW_PROVIDER` | Force `demo`, `openai`, or `anthropic` (default: auto-detect from keys) |
| `FOUNDERCREW_MODEL` | Anthropic model name |

No key configured → deterministic demo mode, outputs labelled demo.
Keys are read from your environment and never leave your machine except
to call the provider you configured.

## Privacy & local-first

- **Your machine is the server.** Tasks, history, employee memory, and
  deliverables are plain files in your workspace.
- **Your key, your provider.** Model calls go directly from your machine
  to the endpoint you chose — including a fully local model via Ollama or
  LM Studio, in which case nothing leaves the machine at all.
- **No account, no telemetry pitch.** Clone it, run it, read every line —
  it's Python standard library only, so there is no dependency tree to
  audit.

## Architecture

```text
            ┌─────────────┐   ┌──────────────┐   ┌─────────────┐
  you ────▶ │     CLI     │   │  Dashboard   │   │ MCP / REST  │
            └──────┬──────┘   └──────┬───────┘   └──────┬──────┘
                   └─────────────────┼──────────────────┘
                                     ▼
                          ┌────────────────────┐
                          │   Manager employee │  goal → task graph
                          └─────────┬──────────┘
                    handoffs        ▼        approval gates ✋ you
              strategist ──▶ copywriter ──┐
                        └──▶ seo ─────────┴──▶ reviewer ──▶ 📦 deliverable
                                     │
              ┌──────────────────────┼──────────────────────┐
              ▼                      ▼                      ▼
        employees/ (files)     data/ (history,      provider (your key):
        IDENTITY/SOUL/         tasks, costs)        OpenAI-compatible /
        MEMORY/skills                               Anthropic / demo
```

One Python package, standard library only. Interfaces are thin layers
over the same engine, so a goal started from the CLI can be approved from
the dashboard or over MCP.

## Roadmap

- [ ] More ready-made crews (sales outreach, support, finance ops, …)
- [ ] Scheduled / recurring goals ("every Monday, brief me on competitors")
- [ ] Approval gates in Slack and Telegram
- [ ] A crew marketplace: share and install community crews as folders
- [ ] Richer per-employee memory across goals

## FAQ

**Is this just multi-agent chat with extra steps?**
No. There's no free-form group chat: the manager builds an explicit task
graph, handoffs are named artifacts, gated steps wait for you, and you get
one reviewed deliverable with a cost breakdown.

**Do I need an API key to try it?**
No. Demo mode runs the full flow deterministically with no key, and every
demo output is labelled as demo. Add a key when you want real model work.

**Which models work?**
Anything behind an OpenAI-compatible endpoint (OpenAI, Gemini-compatible
endpoints, Ollama, LM Studio, and similar) or Anthropic. Local models
mean fully offline, fully private runs.

**How is this different from other AI-employee apps?**
In most employee apps, employees wait for you to brief, sequence, and
check each one. In FounderCrew, a manager employee decomposes your goal
and the crew hands work to each other; you only step in at approval
gates. It's also open source under MIT, local-first, and model-agnostic —
commercial use is fine.

**Can I use it commercially?**
Yes — MIT license. Build a business on it, sell services with it, fork it.

**Where does my data go?**
Nowhere by default. Everything is files on your disk; model calls go to
the provider you configured with your own key, or nowhere at all with a
local model or demo mode.

**How do I add my own crew or employee?**
Copy a folder, edit the Markdown, describe the crew — see
[CONTRIBUTING.md](CONTRIBUTING.md) for the formats and a checklist.

## Contributing

New crews and employees are the most valuable contribution — they're just files. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © 2026 Moulay (MOULAYID). One founder. A crew that manages itself.
