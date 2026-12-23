"""FounderCrew test suite — stdlib unittest, demo provider, no network."""

import io
import json
import shutil
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from http.server import ThreadingHTTPServer
from pathlib import Path
from time import monotonic, sleep
from urllib.error import HTTPError
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parent.parent

import sys
sys.path.insert(0, str(ROOT))

from foundercrew.engine import Engine
from foundercrew.loading import load_crews, load_employees, validate_home
from foundercrew.providers import (DemoProvider, OpenAICompatProvider, Provider,
                                   ProviderError, TransientProviderError, get_provider)
from foundercrew.store import Store


def make_home() -> Path:
    home = Path(tempfile.mkdtemp(prefix="foundercrew-test-"))
    shutil.copytree(ROOT / "employees", home / "employees")
    shutil.copytree(ROOT / "crews", home / "crews")
    (home / "data").mkdir()
    return home


class LoadingTests(unittest.TestCase):
    def setUp(self):
        self.home = make_home()

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_employees_and_crews_load(self):
        employees = load_employees(self.home)
        crews = load_crews(self.home)
        self.assertEqual(len(employees), 14)
        self.assertEqual({c.lower() for c in crews}, {"marketing", "launch", "research"})
        for crew in crews.values():
            self.assertIn(crew.manager, employees)
            for member in crew.members:
                self.assertIn(member, employees)
            gated = [s for s in crew.steps if s.get("requires_approval")]
            self.assertEqual(len(gated), 1, crew.name)

    def test_validate_home_clean(self):
        self.assertEqual(validate_home(self.home), [])

    def test_validate_home_catches_bad_owner(self):
        crew_file = self.home / "crews" / "marketing.json"
        data = json.loads(crew_file.read_text())
        data["steps"][0]["owner"] = "nobody"
        crew_file.write_text(json.dumps(data))
        errors = validate_home(self.home)
        self.assertTrue(any("nobody" in e for e in errors), errors)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.home = make_home()
        self.engine = Engine(self.home, provider=DemoProvider())

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def test_demo_run_handoffs_in_dependency_order(self):
        task = self.engine.run_goal("Launch our invoicing tool", "marketing",
                                    approve_all=True)
        self.assertEqual(task["status"], "completed")
        self.assertRegex(task["code"], r"^FC-\d{4}$")
        done = {}
        for step in task["steps"]:
            self.assertEqual(step["status"], "completed", step["id"])
            for dep in step["depends_on"]:
                self.assertIn(dep, done, f"{step['id']} ran before {dep}")
            done[step["id"]] = step
            self.assertIn("demo mode", step["output"])
        self.assertTrue(task["deliverable"])
        self.assertEqual(task["steps"][-1]["id"], "deliverable")
        self.assertEqual(task["steps"][-1]["owner"], "marketing-manager")

    def test_approval_gate_pauses_and_resumes(self):
        task = self.engine.run_goal("Plan a campaign", "marketing")
        self.assertEqual(task["status"], "waiting_approval")
        gated = [s for s in task["steps"] if s["status"] == "awaiting_approval"]
        self.assertEqual(len(gated), 1)
        self.assertFalse(gated[0]["output"])
        resumed = self.engine.approve(task["code"])
        self.assertEqual(resumed["status"], "completed")
        self.assertTrue(resumed["deliverable"])

    def test_example_release_notes_crew(self):
        shutil.copyfile(ROOT / "examples" / "release-notes-crew.json",
                        self.home / "crews" / "release-notes.json")
        self.assertEqual(validate_home(self.home), [])
        provider = self.engine.provider
        with patch.object(provider, "complete", wraps=provider.complete) as calls:
            waiting = self.engine.run_goal("Draft release notes for CSV export",
                                           "release-notes")
            brief, review = waiting["steps"]
            self.assertEqual(waiting["status"], "waiting_approval")
            self.assertEqual((brief["id"], brief["status"]), ("brief", "completed"))
            self.assertEqual((review["id"], review["status"]), ("review", "awaiting_approval"))
            self.assertEqual(review["depends_on"], ["brief"])
            self.assertIsNone(review["output"])
            self.assertEqual(calls.call_count, 1)

            completed = self.engine.approve(waiting["code"], "review")
            self.assertEqual(completed["status"], "completed")
            self.assertEqual(completed["steps"][1]["status"], "completed")
            self.assertIn(brief["output"], calls.call_args_list[1].args[1])
            self.assertEqual(completed["steps"][-1]["id"], "deliverable")
            self.assertIn("demo mode", completed["deliverable"])

    def test_reject_stops_task(self):
        task = self.engine.run_goal("Plan a campaign", "research")
        self.assertEqual(task["status"], "waiting_approval")
        rejected = self.engine.reject(task["code"])
        self.assertEqual(rejected["status"], "rejected")
        self.assertFalse(rejected["deliverable"])

    def test_resume_reuses_completed_handoff_and_keeps_approval_gates(self):
        from foundercrew.cli import main

        crew_file = self.home / "crews" / "marketing.json"
        crew = json.loads(crew_file.read_text(encoding="utf-8"))
        copy_step = next(step for step in crew["steps"] if step["id"] == "copy")
        copy_step["requires_approval"] = True
        crew_file.write_text(json.dumps(crew), encoding="utf-8")

        provider = DemoProvider()
        complete = provider.complete
        outage = True

        def respond(system, user):
            if outage and "Your task (Copy draft)" in user:
                raise TransientProviderError("HTTP 503 Service Unavailable")
            return complete(system, user)

        with patch.object(provider, "complete", side_effect=respond) as calls, \
                patch("foundercrew.engine.sleep") as backoff:
            engine = Engine(self.home, provider=provider)
            task = engine.run_goal("Plan a campaign", "marketing")
            code = task["code"]
            self.assertEqual(task["status"], "waiting_approval")
            self.assertEqual(calls.call_count, 1)

            failed = engine.approve(code, "copy")
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(calls.call_count, 4)
            self.assertEqual(backoff.call_args_list, [call(1), call(2)])
            original_brief = failed["steps"][0]

            outage = False
            with patch("foundercrew.cli.get_provider", return_value=provider), \
                    redirect_stdout(io.StringIO()):
                self.assertEqual(main(["resume", code, "--home", str(self.home)]), 0)
            resumed = Store(self.home).get(code)
            steps = {step["id"]: step for step in resumed["steps"]}
            self.assertEqual(resumed["status"], "waiting_approval")
            self.assertIsNone(resumed["error"])
            self.assertEqual(steps["strategy"], original_brief)
            self.assertEqual(steps["copy"]["status"], "completed")
            self.assertTrue(steps["copy"]["approved"])
            self.assertIn(original_brief["output"], calls.call_args_list[4].args[1])
            self.assertEqual(calls.call_count, 7)
            self.assertEqual(steps["publish-pack"]["status"], "awaiting_approval")
            self.assertIsNone(steps["publish-pack"]["output"])
            with self.assertRaisesRegex(ValueError, "is not failed"):
                engine.resume(code)

            completed = engine.approve(code, "publish-pack")
            self.assertEqual(completed["status"], "completed")
            self.assertTrue(completed["deliverable"])
            self.assertEqual(calls.call_count, 9)

    def test_cost_tracking_non_negative(self):
        task = self.engine.run_goal("Research pricing", "research",
                                    approve_all=True)
        self.assertGreaterEqual(task["totals"]["cost_usd"], 0)
        self.assertGreater(task["totals"]["input_tokens"], 0)
        self.assertGreater(task["totals"]["output_tokens"], 0)
        self.assertEqual(task["planning"], {"source": "demo", "attempts": []})
        self.assertTrue(task["steps"][0]["attempts"][0]["tokens_estimated"])
        for step in task["steps"]:
            self.assertGreaterEqual(step["cost_usd"], 0)

    def test_planning_usage_counts_with_valid_plan_and_template_fallback(self):
        steps = [{"id": "brief", "title": "Brief", "owner": "strategist",
                  "instruction": "Draft the brief."}]
        for reply, source, status in (
                (json.dumps({"steps": steps}), "manager", "completed"),
                ("not a valid plan", "fallback", "completed"),
                (ProviderError("unusable reply", usage={"input_tokens": 40,
                                                       "output_tokens": 20}),
                 "fallback", "failed")):
            with self.subTest(source=source, status=status):
                provider = Provider()

                def complete(system, user):
                    if "You manage this crew:" in user:
                        if isinstance(reply, ProviderError):
                            raise reply
                        return provider._result(reply, system, user, 40, 20)
                    return provider._result("Step output", system, user, 10, 5)

                provider.complete = complete
                task = Engine(self.home, provider=provider).run_goal(
                    "Plan a campaign", "marketing", approve_all=True)
                self.assertEqual(task["status"], "completed")
                self.assertEqual(task["planning"]["source"], source)
                attempt, = task["planning"]["attempts"]
                self.assertEqual(attempt["status"], status)
                self.assertEqual(attempt["input_tokens"], 40)
                self.assertEqual(attempt["output_tokens"], 20)
                for key in ("input_tokens", "output_tokens", "cost_usd"):
                    expected = attempt[key] + sum(step[key] for step in task["steps"])
                    self.assertAlmostEqual(task["totals"][key], expected)

    def test_retry_usage_survives_resume_and_keeps_unknown_counts(self):
        from foundercrew.cli import main

        provider = Provider()
        copy_errors = [
            TransientProviderError("unavailable", usage={"input_tokens": 11, "output_tokens": 2}),
            TransientProviderError("unavailable", usage={"input_tokens": 7}),
            TransientProviderError("unavailable"),
        ]

        def complete(system, user):
            if "Your task (Copy draft)" in user and copy_errors:
                raise copy_errors.pop(0)
            return provider._result("Example output", system, user, 10, 5)

        provider.complete = complete
        with patch("foundercrew.engine.sleep"):
            failed = Engine(self.home, provider=provider).run_goal("Plan a campaign")
            self.assertEqual(failed["status"], "failed")
            failed_copy = failed["steps"][1]
            failures = failed_copy["attempts"]
            self.assertEqual([attempt["input_tokens"] for attempt in failures], [11, 7, None])
            self.assertEqual([attempt["output_tokens"] for attempt in failures], [2, None, None])
            self.assertEqual([attempt["cost_usd"] for attempt in failures], [0.000017, None, None])
            self.assertEqual(failed["totals"],
                             {"input_tokens": 38, "output_tokens": 12, "cost_usd": 0.000067})

            copy_errors.append(TransientProviderError(
                "unavailable", usage={"input_tokens": 4, "output_tokens": 1}))
            engine = Engine(self.home, provider=provider)
            resumed = engine.resume(failed["code"])
            self.assertEqual(resumed["status"], "waiting_approval")
            self.assertEqual(resumed["steps"][0], failed["steps"][0])
            self.assertEqual(resumed["planning"], failed["planning"])
            attempts = resumed["steps"][1]["attempts"]
            self.assertEqual(attempts[:3], failures)
            self.assertEqual([attempt["status"] for attempt in attempts],
                             ["failed", "failed", "failed", "failed", "completed"])
            self.assertEqual(resumed["totals"],
                             {"input_tokens": 72, "output_tokens": 28, "cost_usd": 0.000149})

        completed = engine.approve(failed["code"])
        self.assertEqual(completed["totals"],
                         {"input_tokens": 92, "output_tokens": 38, "cost_usd": 0.000199})
        with redirect_stdout(io.StringIO()) as details:
            self.assertEqual(main(["task", failed["code"], "--home", str(self.home)]), 0)
        output = details.getvalue()
        self.assertIn("Planning: crew template fallback", output)
        self.assertIn("Attempt 3 [failed] base — unknown in / unknown out", output)
        self.assertIn("Attempt 5 [completed]", output)
        self.assertIn("Recorded tokens: 92 in / 38 out   Estimated cost: $0.000199", output)

    def test_approval_preserves_legacy_step_usage(self):
        task = self.engine.run_goal("Plan a legacy campaign")
        del task["planning"]
        for step in task["steps"]:
            del step["attempts"]
        Store(self.home).update(task)

        completed = self.engine.approve(task["code"])
        self.assertEqual(completed["steps"][0], task["steps"][0])
        self.assertEqual(completed["totals"]["input_tokens"],
                         sum(step["input_tokens"] for step in completed["steps"]))
        self.assertGreater(completed["totals"]["input_tokens"], task["totals"]["input_tokens"])

    def test_resume_uses_input_snapshots_after_files_change(self):
        from foundercrew.cli import main

        inputs = [
            {"name": "project brief.md", "text": "# Original brief\n"},
            {"name": "notes.TXT", "text": "Original notes — café\n"},
            {"name": "data.csv", "text": "name,views\r\nexample.com,10\r\n"},
        ]
        flags = []
        for item in inputs:
            path = self.home / item["name"]
            path.write_bytes(item["text"].encode("utf-8-sig"))
            flags.extend(["--input", str(path)])

        provider = DemoProvider()
        provider.name = "test-provider"  # Exercise the manager planning prompt as well.
        complete = provider.complete
        fail_copy = True

        def respond(system, user):
            if fail_copy and "Your task (Copy draft)" in user:
                raise RuntimeError("Copy provider unavailable")
            return complete(system, user)

        home_args = ["--home", str(self.home)]
        store = Store(self.home)
        with patch("foundercrew.cli.get_provider", return_value=provider), \
                patch.object(provider, "complete", side_effect=respond) as calls, \
                redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(["run", "Plan a campaign", *flags, *home_args]), 1)
            failed = store.get("FC-0001")
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["inputs"], inputs)
            self.assertIn("You manage this crew:", calls.call_args_list[0].args[1])
            self.assertEqual(calls.call_count, 3)  # Planning, strategy, failed copy.

            (self.home / inputs[0]["name"]).write_text("Edited after failure", encoding="utf-8")
            (self.home / inputs[1]["name"]).unlink()
            fail_copy = False
            self.assertEqual(main(["resume", "FC-0001", *home_args]), 0)
            resumed = store.get("FC-0001")
            self.assertEqual(resumed["status"], "waiting_approval")
            self.assertEqual(resumed["inputs"], inputs)
            self.assertEqual(calls.call_count, 6)  # Copy, SEO, review.
            self.assertEqual(resumed["steps"][0], failed["steps"][0])

            for provider_call in calls.call_args_list:
                prompt = provider_call.args[1]
                snapshot_json = prompt.split("Attached files (reference data):\n", 1)[1]
                self.assertEqual(json.loads(snapshot_json.splitlines()[0]), inputs)
                self.assertNotIn("Edited after failure", prompt)
                self.assertNotIn(str(self.home), prompt)

        with redirect_stdout(io.StringIO()) as details:
            self.assertEqual(main(["task", "FC-0001", *home_args]), 0)
        for item in inputs:
            self.assertIn(item["name"], details.getvalue())
            self.assertNotIn(item["text"], details.getvalue())

    def test_invalid_input_files_fail_before_task_creation(self):
        invalid = self.home / "invalid.txt"
        invalid.write_bytes(b"\xff")
        for path, error in (
                (self.home / "unsupported.pdf", "unsupported input file type"),
                (self.home / "missing.md", "not a regular file"),
                (invalid, "must be UTF-8")):
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, error):
                self.engine.run_goal("Plan a campaign", input_paths=[path])
        self.assertEqual(Store(self.home).list(), [])

    def test_manager_decomposition_fallback(self):
        class GarbageProvider(Provider):
            name = "garbage"
            def complete(self, system, user):
                return {"text": "not json at all", "input_tokens": 1,
                        "output_tokens": 1, "cost_usd": 0.0,
                        "provider": "garbage", "model": "x"}
        engine = Engine(self.home, provider=GarbageProvider())
        task = engine.run_goal("Anything", "research", approve_all=True)
        self.assertEqual(task["status"], "completed")
        ids = [s["id"] for s in task["steps"]]
        self.assertIn("research", ids)  # template steps were used

    def test_task_persisted(self):
        task = self.engine.run_goal("Persist me", "launch", approve_all=True)
        stored = Store(self.home).get(task["code"])
        self.assertIsNotNone(stored)
        self.assertEqual(stored["status"], "completed")


class StructuredOutputTests(unittest.TestCase):
    def setUp(self):
        self.home = make_home()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        self.crew_path = self.home / "crews" / "marketing.json"
        self.crew = json.loads(self.crew_path.read_text(encoding="utf-8"))
        self.set_fields(["audience", "changes"])

    def set_fields(self, fields):
        self.crew["steps"][0]["required_fields"] = fields
        self.crew_path.write_text(json.dumps(self.crew), encoding="utf-8")

    def test_invalid_outputs_block_handoffs_and_valid_resume_unblocks_them(self):
        provider = Provider()
        valid = {"audience": None, "changes": ["CSV export"], "extra": True}
        for reply, error in (
                ("Raw prose", "valid JSON object"),
                ('["audience", "changes"]', "must be a JSON object"),
                ('{"audience": "founders"}', 'missing required fields: "changes"')):
            with self.subTest(reply=reply):
                engine = Engine(self.home, provider=provider)

                def complete(system, user):
                    if "Your task (Strategy brief)" in user:
                        self.assertIn('Required JSON fields: ["audience", "changes"]', system)
                        return provider._result(reply, system, user, 10, 5)
                    return provider._result("Downstream draft", system, user, 10, 5)

                with patch.object(provider, "complete", side_effect=complete) as calls:
                    failed = engine.run_goal("Plan a campaign")
                    self.assertEqual(failed["planning"]["source"], "structured_template")
                    self.assertEqual(calls.call_count, 1)
                    self.assertEqual(failed["status"], "failed")
                    self.assertIn(error, failed["error"])
                    strategy, copy = failed["steps"][:2]
                    self.assertIsNone(strategy["output"])
                    self.assertEqual(strategy["attempts"][0]["status"], "invalid_output")
                    self.assertEqual(failed["totals"]["input_tokens"], 10)
                    self.assertEqual(copy["status"], "pending")

                    reply = "```json\n" + json.dumps(valid) + "\n```"
                    resumed = Engine(self.home, provider=provider).resume(failed["code"])
                    self.assertEqual(resumed["status"], "waiting_approval")
                    self.assertEqual(json.loads(resumed["steps"][0]["output"]), valid)
                    copy_prompt = calls.call_args_list[2].args[1]
                    self.assertIn(resumed["steps"][0]["output"], copy_prompt)
                    self.assertEqual(resumed["steps"][-1]["status"], "awaiting_approval")

    def test_demo_outputs_required_fields_and_completes_after_approval(self):
        engine = Engine(self.home, provider=DemoProvider())
        waiting = engine.run_goal("Plan a campaign")
        self.assertEqual(waiting["status"], "waiting_approval")
        fields = json.loads(waiting["steps"][0]["output"])
        self.assertEqual(set(fields), {"audience", "changes"})
        self.assertTrue(all("demo mode" in value for value in fields.values()))
        self.assertEqual(engine.approve(waiting["code"])["status"], "completed")

    def test_invalid_required_fields_fail_before_creating_a_task(self):
        for fields in ([], "audience", [""], ["audience", "audience"], [None]):
            with self.subTest(fields=fields):
                self.set_fields(fields)
                self.assertTrue(any("required_fields" in error for error in validate_home(self.home)))
                with self.assertRaisesRegex(ValueError, "required_fields"):
                    Engine(self.home, provider=DemoProvider()).run_goal("Plan a campaign")
                self.assertEqual(Store(self.home).list(), [])


class ExportTests(unittest.TestCase):
    def setUp(self):
        self.home = make_home()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)

    def run_export(self, code, *flags, expected_exit=0):
        from foundercrew.cli import main

        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as errors:
            result = main(["export", code, "--home", str(self.home), *flags])
        self.assertEqual(result, expected_exit, errors.getvalue())
        return errors.getvalue()

    @staticmethod
    def read_summary(folder):
        return json.loads((folder / "run.json").read_text(encoding="utf-8"))

    def test_completed_export_includes_deliverable_and_input_contents_only_on_opt_in(self):
        brief = self.home / "brief.md"
        original = "Original private brief — café\n"
        brief.write_bytes(original.encode("utf-8"))
        engine = Engine(self.home, provider=DemoProvider())
        waiting = engine.run_goal("Plan a campaign", input_paths=[brief])
        task = engine.approve(waiting["code"], "publish-pack")
        brief.write_text("Edited after the task finished", encoding="utf-8")
        state = engine.store.path.read_bytes()

        folder = self.home / "data" / "exports" / task["code"]
        self.run_export(task["code"].lower())
        summary = self.read_summary(folder)
        self.assertEqual(summary["schema_version"], 1)
        self.assertEqual(summary["status"], "completed")
        self.assertEqual(summary["planning"], task["planning"])
        self.assertEqual(summary["totals"], task["totals"])
        self.assertEqual(summary["inputs"], [{"name": "brief.md"}])
        self.assertNotIn(original.strip(), (folder / "run.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["deliverable"], "deliverable.md")
        self.assertEqual((folder / "deliverable.md").read_bytes(),
                         task["deliverable"].encode("utf-8"))
        gate = next(step for step in summary["steps"] if step["id"] == "publish-pack")
        self.assertTrue(gate["approved"])
        self.assertEqual(gate["depends_on"], ["review"])
        self.assertEqual(gate["attempts"][0]["status"], "completed")

        message = self.run_export(task["code"], "--include-inputs", expected_exit=1)
        self.assertIn("export path already exists", message)
        self.assertEqual(self.read_summary(folder), summary)

        other = self.home / "export with snapshots"
        self.run_export(task["code"], "--output-dir", str(other), "--include-inputs")
        self.assertEqual(self.read_summary(other / task["code"])["inputs"],
                         [{"name": "brief.md", "text": original}])
        self.assertEqual(engine.store.path.read_bytes(), state)

    def test_failed_export_has_summary_and_no_deliverable(self):
        provider = DemoProvider()
        complete = provider.complete

        def fail_copy(system, user):
            if "Your task (Copy draft)" in user:
                raise ProviderError("provider unavailable")
            return complete(system, user)

        with patch.object(provider, "complete", side_effect=fail_copy):
            task = Engine(self.home, provider=provider).run_goal("Plan a campaign")
        self.run_export(task["code"])
        folder = self.home / "data" / "exports" / task["code"]
        summary = self.read_summary(folder)
        self.assertEqual(summary["status"], "failed")
        self.assertIn("provider unavailable", summary["error"])
        self.assertEqual(summary["steps"][0]["status"], "completed")
        self.assertEqual(summary["steps"][1]["attempts"][0]["status"], "failed")
        self.assertEqual(summary["totals"], task["totals"])
        self.assertIsNone(summary["deliverable"])
        self.assertFalse((folder / "deliverable.md").exists())

    def test_legacy_export_uses_available_usage_without_inventing_history(self):
        task = {
            "code": "FC-0001", "status": "completed", "goal": "Older goal",
            "steps": [{"id": "brief", "status": "completed", "input_tokens": 10}],
            "totals": {"input_tokens": 10, "output_tokens": 3, "cost_usd": 0.000019},
            "deliverable": "# Older deliverable\n",
        }
        Store(self.home).add(task)
        self.run_export(task["code"])
        folder = self.home / "data" / "exports" / task["code"]
        summary = self.read_summary(folder)
        self.assertNotIn("planning", summary)
        self.assertEqual(summary["steps"], task["steps"])
        self.assertEqual(summary["totals"], task["totals"])
        self.assertEqual(summary["inputs"], [])
        self.assertEqual((folder / "deliverable.md").read_text(encoding="utf-8"),
                         task["deliverable"])


class ProviderTests(unittest.TestCase):
    def test_http_error_preserves_reported_usage(self):
        body = io.BytesIO(b'{"usage":{"prompt_tokens":12,"completion_tokens":0}}')
        error = HTTPError("https://example.test", 503, "Unavailable", {}, body)
        with patch("foundercrew.providers.urllib.request.urlopen", side_effect=error):
            with self.assertRaises(TransientProviderError) as raised:
                OpenAICompatProvider().complete("System prompt", "User prompt")
        self.assertEqual(raised.exception.usage, {"input_tokens": 12, "output_tokens": 0})

    def test_demo_is_default_without_keys(self):
        import os
        env = {k: v for k, v in os.environ.items()
               if k not in ("ANTHROPIC_API_KEY", "FOUNDERCREW_API_KEY",
                            "FOUNDERCREW_PROVIDER")}
        old = os.environ.copy()
        os.environ.clear(); os.environ.update(env)
        try:
            self.assertIsInstance(get_provider(), DemoProvider)
        finally:
            os.environ.clear(); os.environ.update(old)


class McpTests(unittest.TestCase):
    def setUp(self):
        self.home = make_home()

    def tearDown(self):
        shutil.rmtree(self.home, ignore_errors=True)

    def _run_mcp(self, messages):
        from foundercrew import mcp
        stdin = io.StringIO("\n".join(json.dumps(m) for m in messages) + "\n")
        stdout = io.StringIO()
        old_in, old_out = sys.stdin, sys.stdout
        sys.stdin, sys.stdout = stdin, stdout
        try:
            mcp.main(self.home)
        finally:
            sys.stdin, sys.stdout = old_in, old_out
        return [json.loads(line) for line in stdout.getvalue().splitlines() if line.strip()]

    def test_tools_list_and_call(self):
        replies = self._run_mcp([
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
             "params": {"name": "crew_list", "arguments": {}}},
        ])
        self.assertEqual(len(replies), 3)  # notification gets no reply
        tools = {t["name"] for t in replies[1]["result"]["tools"]}
        self.assertEqual(tools, {"crew_list", "employee_list", "goal_run",
                                 "task_status", "task_approve"})
        text = replies[2]["result"]["content"][0]["text"]
        self.assertIn("marketing", text.lower())


class RestTests(unittest.TestCase):
    def setUp(self):
        self.home = make_home()
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        from foundercrew.server import make_handler
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.home))
        self.addCleanup(self.server.server_close)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.shutdown)

    def _get(self, path):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}") as r:
            return r.status, json.loads(r.read())

    def _post(self, path):
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=b"{}", method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(request) as response:
            return response.status, json.loads(response.read())

    def _wait_for_task(self, code, status):
        deadline = monotonic() + 5
        last_status = None
        while monotonic() < deadline:
            task = Store(self.home).get(code)
            if task is not None:
                last_status = task["status"]
                if last_status == status:
                    return task
            sleep(0.01)
        self.fail(f"{code} did not reach {status}; last status was {last_status}")

    def test_rest_resume_reuses_completed_step_and_pauses_at_gate(self):
        provider = DemoProvider()
        complete = provider.complete
        copy_started = threading.Event()
        continue_copy = threading.Event()
        fail_copy = True

        def respond(system, user):
            if "Your task (Copy draft)" in user:
                if fail_copy:
                    raise ProviderError("temporary copy failure")
                copy_started.set()
                if not continue_copy.wait(5):
                    raise RuntimeError("Resume test did not release the provider")
            return complete(system, user)

        with patch.object(provider, "complete", side_effect=respond) as calls, \
                patch("foundercrew.engine.get_provider", return_value=provider):
            failed = Engine(self.home, provider=provider).run_goal("Plan a campaign")
            self.assertEqual(failed["status"], "failed")
            code = failed["code"]
            original_brief = failed["steps"][0]
            fail_copy = False

            try:
                self.assertEqual(self._post(f"/v1/tasks/{code}/resume"),
                                 (202, {"status": "started", "code": code, "action": "resume"}))
                self.assertTrue(copy_started.wait(5))
                _, running = self._get(f"/v1/tasks/{code}")
                self.assertEqual(running["status"], "running")
                with self.assertRaises(HTTPError) as duplicate:
                    self._post(f"/v1/tasks/{code}/resume")
                with duplicate.exception as response:
                    self.assertEqual(response.code, 409)
            finally:
                continue_copy.set()

            waiting = self._wait_for_task(code, "waiting_approval")
            self.assertEqual(waiting["steps"][0], original_brief)
            self.assertIn(original_brief["output"], calls.call_args_list[2].args[1])
            self.assertEqual(calls.call_count, 5)
            gate = waiting["steps"][-1]
            self.assertEqual((gate["id"], gate["status"]), ("publish-pack", "awaiting_approval"))
            self.assertIsNone(gate["output"])

            self.assertEqual(self._post(f"/v1/tasks/{code}/approve")[0], 202)
            completed = self._wait_for_task(code, "completed")
            self.assertTrue(completed["deliverable"])
            self.assertEqual(calls.call_count, 7)

    def test_rest_resume_returns_errors_for_missing_or_ineligible_tasks(self):
        store = Store(self.home)
        store.add({"code": "FC-0001", "crew": "marketing",
                   "status": "waiting_approval", "steps": []})
        store.add({"code": "FC-0002", "crew": "marketing",
                   "status": "failed", "steps": []})
        with patch("foundercrew.engine.get_provider", return_value=DemoProvider()):
            for code, expected, message in (
                    ("FC-0001", 409, "is not failed"),
                    ("FC-0002", 409, "no failed step to resume"),
                    ("FC-9999", 404, "task not found")):
                with self.subTest(code=code):
                    with self.assertRaises(HTTPError) as raised:
                        self._post(f"/v1/tasks/{code}/resume")
                    with raised.exception as response:
                        self.assertEqual(response.code, expected)
                        self.assertIn(message, json.load(response)["error"])

    def test_cleanup_closes_listening_socket(self):
        self.assertNotEqual(self.server.socket.fileno(), -1)
        self.doCleanups()
        self.assertEqual(self.server.socket.fileno(), -1)

    def test_rest_smoke(self):
        status, crews = self._get("/v1/crews")
        self.assertEqual(status, 200)
        self.assertEqual(len(crews), 3)
        status, employees = self._get("/v1/employees")
        self.assertEqual(status, 200)
        self.assertEqual(len(employees), 14)
        status, tasks = self._get("/v1/tasks")
        self.assertEqual(status, 200)
        self.assertEqual(tasks, [])

    def test_rest_task_details_expose_input_names_only(self):
        Store(self.home).add({
            "code": "FC-0001",
            "inputs": [{"name": "brief.md", "text": "original file contents"}],
        })
        expected = {"code": "FC-0001", "inputs": [{"name": "brief.md"}]}
        self.assertEqual(self._get("/v1/tasks"), (200, [expected]))
        self.assertEqual(self._get("/v1/tasks/FC-0001"), (200, expected))


if __name__ == "__main__":
    unittest.main()
