import copy
import importlib.util
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("conformance_wavy_highlight", ROOT / "runner/conformance.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class WavyUnderlineHighlightTests(unittest.TestCase):
    def setUp(self):
        self.store = runner.SchemaStore(ROOT)
        self.published = runner.published_capability_ids(ROOT, self.store)
        self.vector = runner.load_json(ROOT / "vectors/state/wavy-underline-highlight.json")

    def connection(self, identifier):
        connection = copy.deepcopy(next(item for item in self.vector["connections"] if item["id"] == identifier))
        for step in connection["steps"]:
            if "messageRef" in step:
                step["message"] = copy.deepcopy(self.vector["messages"][step.pop("messageRef")])
        return connection

    def verify_connections(self, *connections):
        vector = {"id": "wavy-highlight-test", "formatVersion": 1, "connections": list(connections)}
        runner.verify_state_vector(vector, self.store, self.published)

    def test_capability_is_published_without_changing_the_base_enum(self):
        self.assertIn(runner.WAVY_UNDERLINE_HIGHLIGHT_CAPABILITY, self.published)
        shared = runner.load_json(ROOT / "schema/shared.schema.json")
        style = shared["$defs"]["appearance"]["properties"]["highlight"]["properties"]["style"]
        self.assertEqual(["underline", "dashedUnderline", "highlight"], style["enum"])

    def test_appearance_vectors_honor_activation(self):
        self.assertGreaterEqual(runner.verify_wavy_underline_highlight_vectors(ROOT, self.store), 10)

    def test_session_scenario(self):
        runner.verify_state_vector(self.vector, self.store, self.published)

    def test_unactivated_wavy_underline_cannot_pass_as_valid(self):
        connection = self.connection("unactivated-rejects-wavy-underline")
        del connection["steps"][-2]["invalid"]
        with self.assertRaises(runner.SchemaError):
            self.verify_connections(connection)

    def test_activated_unknown_style_cannot_pass_as_valid(self):
        connection = self.connection("activated-unknown-style")
        del connection["steps"][-2]["invalid"]
        with self.assertRaises(runner.SchemaError):
            self.verify_connections(connection)

    def test_invalid_marker_cannot_hide_activated_wavy_underline(self):
        connection = self.connection("activated-unknown-style")
        connection["steps"][-2]["message"]["event"]["content"]["appearance"]["highlight"]["style"] = "wavyUnderline"
        with self.assertRaisesRegex(runner.ConformanceError, "schema fixture is not invalid"):
            self.verify_connections(connection)

    def test_base_view_does_not_mutate_the_received_message(self):
        message = self.connection("activated-wavy-underline")["steps"][-2]["message"]
        welcome = self.vector["messages"]["welcome"]
        view = runner.base_highlight_view(message, welcome, self.store)
        self.assertEqual("underline", view["event"]["content"]["appearance"]["highlight"]["style"])
        self.assertEqual("wavyUnderline", message["event"]["content"]["appearance"]["highlight"]["style"])

    def test_reference_socket_session(self):
        result = subprocess.run(["python3", "runner/conformance.py", "socket", "--scenario", "wavy-underline-highlight",
            "--client", "node", "reference/typescript/cli.ts"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_reference_exports_capability_by_default(self):
        result = subprocess.run(["node", "--input-type=module", "-e", """
          import { readFileSync } from 'node:fs';
          import { WAVY_UNDERLINE_HIGHLIGHT_CAPABILITY, highlightStyles } from './reference/typescript/wavy-underline-highlight.ts';
          const source = readFileSync('./reference/typescript/transport-session.ts', 'utf8');
          if (!/knownCapabilities[^=]*=[^\\n]*WAVY_UNDERLINE_HIGHLIGHT_CAPABILITY/.test(source)) throw new Error('not known by default');
          if (highlightStyles([]).includes('wavyUnderline')) throw new Error('base accepts wavyUnderline');
          if (!highlightStyles([WAVY_UNDERLINE_HIGHLIGHT_CAPABILITY]).includes('wavyUnderline')) throw new Error('activated rejects wavyUnderline');
        """], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr)


if __name__ == "__main__":
    unittest.main()
