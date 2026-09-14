import importlib.util
import json
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("conformance_shortcuts", ROOT / "runner/conformance.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class SuggestionShortcutTests(unittest.TestCase):
    def test_shared_vectors(self):
        runner.verify_shortcut_vectors(ROOT, runner.SchemaStore(ROOT))

    def test_reference_validator_matches_shared_vectors(self):
        result = subprocess.run(["node", "--input-type=module", "-e", """
          import { readFileSync } from 'node:fs';
          import { isSuggestionShortcut } from './reference/typescript/suggestion-shortcut.ts';
          const vectors = JSON.parse(readFileSync('./vectors/shortcuts/bindings.json', 'utf8'));
          for (const test of vectors.cases) {
            if (isSuggestionShortcut(test.value) !== test.valid) throw new Error(test.id);
          }
        """], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(0, result.returncode, result.stderr)

    def test_reference_negotiated_socket_session(self):
        result = subprocess.run(["python3", "runner/conformance.py", "socket", "--scenario", "suggestion-shortcuts",
            "--client", "node", "reference/typescript/cli.ts"], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
