import importlib.util
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("conformance_editor_focus", ROOT / "runner/conformance.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class EditorFocusTests(unittest.TestCase):
    def setUp(self):
        self.store = runner.SchemaStore(ROOT)
        self.enabled = {"capabilities": ["com.runjuu.refine.editor-focus.v1"]}

    def test_registry_and_vectors(self):
        self.assertIn(self.enabled["capabilities"][0], runner.published_capability_ids(ROOT, self.store))
        self.assertGreater(runner.verify_editor_focus_vectors(ROOT, self.store), 0)

    def test_focus_needs_negotiation(self):
        payload = {"type": "editorFocus", "phase": "release", "visitId": "a"}
        runner.validate_editor_focus({"command": payload}, self.enabled)
        with self.assertRaises(runner.ConformanceError):
            runner.validate_editor_focus({"command": payload}, {"capabilities": []})

    def test_grants_are_scoped_to_the_extension(self):
        for kind, member in (("command", "requestCheck"), ("command", "performAction"),
                             ("event", "presentationContentReplaced")):
            payload = {"type": member}
            runner.validate_editor_focus({kind: payload}, None)
            with self.assertRaises(runner.ConformanceError):
                runner.validate_editor_focus({kind: payload}, self.enabled)
            payload["grantId"] = "g"
            runner.validate_editor_focus({kind: payload}, self.enabled)
            with self.assertRaises(runner.ConformanceError):
                runner.validate_editor_focus({kind: payload}, None)

    def test_reservation_is_a_different_future_command(self):
        command = {"type": "editorFocus", "phase": "confirm", "visitId": "a", "revision": "r",
                   "challengeId": "challenge", "reservedCommandId": "manual"}
        with self.assertRaises(runner.ConformanceError):
            runner.validate_editor_focus({"id": "manual", "command": command}, self.enabled)
        runner.validate_editor_focus({"id": "confirm", "command": command}, self.enabled)


if __name__ == "__main__":
    unittest.main()
