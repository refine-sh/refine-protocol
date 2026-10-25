import copy
import importlib.util
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("conformance_diagnostics", ROOT / "runner/conformance.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class CheckDiagnosticTests(unittest.TestCase):
    def setUp(self):
        self.store = runner.SchemaStore(ROOT)
        self.published = runner.published_capability_ids(ROOT, self.store)
        self.vector = runner.load_json(ROOT / "vectors/state/check-diagnostics.json")

    def connection(self, identifier):
        connection = copy.deepcopy(next(item for item in self.vector["connections"] if item["id"] == identifier))
        for step in connection["steps"]:
            if "messageRef" in step:
                step["message"] = copy.deepcopy(self.vector["messages"][step.pop("messageRef")])
        return connection

    def verify_connections(self, *connections):
        vector = {"id": "diagnostic-test", "formatVersion": 1, "connections": list(connections)}
        runner.verify_state_vector(vector, self.store, self.published)

    def test_negotiation_shape_coordinates_order_and_compatibility_vectors(self):
        self.assertGreaterEqual(runner.verify_check_diagnostic_vectors(ROOT, self.store), 20)

    def test_session_scenario_checks_original_and_current_source_evidence(self):
        runner.verify_state_vector(self.vector, self.store, self.published)

    def test_malformed_activated_field_cannot_pass_as_a_valid_session_step(self):
        connection = self.connection("malformed-shape")
        del connection["steps"][-2]["invalid"]
        with self.assertRaises(runner.SchemaError):
            self.verify_connections(connection)

    def test_invalid_marker_cannot_hide_valid_diagnostics(self):
        connection = self.connection("malformed-shape")
        connection["steps"][-2]["message"] = copy.deepcopy(self.vector["messages"]["presentation"])
        with self.assertRaisesRegex(runner.ConformanceError, "diagnostic fixture is not invalid"):
            self.verify_connections(connection)

    def test_invalid_diagnostics_require_client_close(self):
        connection = self.connection("malformed-shape")
        connection["steps"].pop()
        with self.assertRaisesRegex(runner.ConformanceError, "must be followed by client close"):
            self.verify_connections(connection)

    def test_unactivated_malformed_extension_is_ignored(self):
        self.verify_connections(self.connection("unactivated-field-is-ignored"))

    def test_unknown_revision_is_rejected_even_without_returned_issues(self):
        connection = self.connection("unknown-revision")
        content = connection["steps"][-2]["message"]["event"]["content"]
        content["checkDiagnostics"] = {"issues": [], "omittedIssueCount": 2}
        del connection["steps"][-2]["invalid"]
        with self.assertRaisesRegex(runner.ConformanceError, "unknown presentation revision"):
            self.verify_connections(connection)

    def test_complete_apply_outcomes_supply_snapshot_evidence(self):
        for status, reason in (("applied", None), ("rejected", "staleRevision"),
                               ("unsupported", "readOnly"), ("unavailable", None), ("indeterminate", None)):
            with self.subTest(status=status):
                connection = self.connection("activated-original-and-current-revisions")
                steps = connection["steps"][:4]
                snapshot = copy.deepcopy(self.vector["messages"]["replaceDocument"]["command"]["snapshot"])
                outcome = {"status": status, "snapshot": snapshot}
                if reason is not None:
                    outcome["reason"] = reason
                steps.append({"direction": "client", "message": {
                    "type": "command", "sequence": 2, "id": "receipt",
                    "command": {"type": "completeApply", "transactionId": "transaction", "outcome": outcome},
                }})
                presentation = copy.deepcopy(self.vector["messages"]["replacementPresentation"])
                presentation["sequence"] = 2
                steps.append({"direction": "server", "message": presentation})
                self.verify_connections({"steps": steps})

    def test_reused_revision_does_not_replace_original_coordinate_evidence(self):
        connection = self.connection("historical-scalar-boundary")
        replacement = next(step["message"]["command"] for step in connection["steps"]
                           if step.get("message", {}).get("command", {}).get("type") == "replaceDocument")
        replacement["snapshot"]["revision"] = "diagnostic:1"
        self.verify_connections(connection)

    def reconnect_connections(self):
        first = self.connection("activated-original-and-current-revisions")
        first["steps"] = first["steps"][:4] + [{"direction": "client", "close": True}]
        second = {"steps": copy.deepcopy(first["steps"][:2])}
        second["steps"][1]["message"]["runResumed"] = True
        presentation = copy.deepcopy(self.vector["messages"]["presentation"])
        presentation["sequence"] = 1
        second["steps"].append({"direction": "server", "message": presentation})
        return first, second

    def test_resumed_same_run_and_epoch_retain_original_evidence(self):
        self.verify_connections(*self.reconnect_connections())

    def test_lost_run_changed_run_or_changed_epoch_clear_evidence(self):
        for reset in ("lost-run", "new-run", "new-epoch"):
            with self.subTest(reset=reset):
                first, second = self.reconnect_connections()
                if reset == "lost-run":
                    second["steps"][1]["message"]["runResumed"] = False
                elif reset == "new-run":
                    second["steps"][0]["message"]["runId"] = "another-run"
                else:
                    second["steps"][1]["message"]["serverEpoch"] = "another-epoch"
                    second["steps"][2]["message"]["epoch"] = "another-epoch"
                with self.assertRaisesRegex(runner.ConformanceError, "unknown presentation revision"):
                    self.verify_connections(first, second)

    def test_diagnostic_inventory_survives_digest_refresh_and_detects_deleted_case(self):
        with tempfile.TemporaryDirectory() as directory:
            artifact = pathlib.Path(directory) / "artifact"
            shutil.copytree(ROOT, artifact, ignore=shutil.ignore_patterns(".git", "__pycache__"))
            vector_path = artifact / "vectors/check-diagnostics/presentations.json"
            vector = json.loads(vector_path.read_text())
            removed = vector["cases"].pop()["id"]
            vector_path.write_text(json.dumps(vector, indent=2) + "\n")
            refreshed = subprocess.run(
                [sys.executable, str(artifact / "runner/update_manifest.py")],
                cwd=artifact, text=True, capture_output=True, check=False,
            )
            self.assertEqual(refreshed.returncode, 0, refreshed.stderr)
            with self.assertRaisesRegex(runner.ConformanceError, "checkDiagnosticCaseIds"):
                runner.verify_manifest(artifact)
            self.assertIn(removed, runner.load_json(artifact / "manifest.json")["checkDiagnosticCaseIds"])
