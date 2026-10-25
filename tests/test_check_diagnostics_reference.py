import importlib.util
import json
import os
import pathlib
import socket
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("conformance_diagnostics_reference", ROOT / "runner/conformance.py")
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


class CheckDiagnosticReferenceTests(unittest.TestCase):
    def run_node(self, script, input=None):
        result = subprocess.run(
            ["node", "--input-type=module", "-e", script], cwd=ROOT,
            text=True, capture_output=True, timeout=15, input=input,
        )
        self.assertEqual(0, result.returncode, result.stderr)

    def test_reference_matches_all_shared_vectors(self):
        cases = json.loads((ROOT / "vectors/check-diagnostics/presentations.json").read_text())["cases"]
        for case in cases:
            case["contentJSON"] = json.dumps(case["content"])
        self.run_node("""
          import assert from 'node:assert/strict';
          import { readFileSync } from 'node:fs';
          import { CheckDiagnosticRevisionHistory } from './reference/typescript/check-diagnostics.ts';
          import { strictJson } from './reference/typescript/transport-session.ts';
          const cases = JSON.parse(readFileSync(0, 'utf8'));
          assert.ok(cases.length >= 26);
          for (const test of cases) {
            const history = new CheckDiagnosticRevisionHistory();
            history.remember({ revision: 'revision', sources: test.sources });
            let accepted = false;
            try {
              const content = strictJson(test.contentJSON);
              accepted = !test.activated || history.accepts({ ...content, documentRevision: 'revision' });
            } catch {}
            assert.equal(accepted, test.valid, test.id);
          }
        """, input=json.dumps(cases))

    def test_original_revision_coordinates_and_canonical_order_survive_replacement(self):
        self.run_node("""
          import assert from 'node:assert/strict';
          import { CheckDiagnosticRevisionHistory } from './reference/typescript/check-diagnostics.ts';
          const history = new CheckDiagnosticRevisionHistory();
          const original = { revision: 'old', sources: [
            { sourceId: 'z', text: 'A😀.' }, { sourceId: 'a', text: 'Other' },
          ] };
          history.remember(original);
          const issue = (sourceId, location, length) => ({ sourceId, range: { location, length }, kind: 'grammar', reason: 'cancelled' });
          const content = (revision, issues) => ({ documentRevision: revision, status: 'complete', coverage: 'partial',
            checkDiagnostics: { issues, omittedIssueCount: 0 } });
          const valid = [issue('z', 1, 2), issue('a', 0, 1)];
          assert.equal(history.accepts(content('old', valid)), true);
          original.sources[0].text = 'Long replacement without emoji';
          original.sources.reverse();
          history.remember(original);
          history.remember({ ...original, revision: 'new' });
          assert.equal(history.accepts(content('old', valid)), true);
          assert.equal(history.accepts(content('old', [...valid].reverse())), false);
          assert.equal(history.accepts(content('new', [...valid].reverse())), true);
          for (const range of [[2, 1], [1, 1], [3, 2]]) {
            assert.equal(history.accepts(content('old', [issue('z', ...range)])), false);
            assert.equal(history.accepts(content('new', [issue('z', ...range)])), true);
          }
          const decorated = { ...valid[0], future: 'ignored', range: { ...valid[0].range, future: true } };
          assert.equal(history.accepts(content('old', [decorated])), true);
          assert.equal(history.accepts(content('old', [valid[0], decorated])), false);
          const omitted = { ...content('unknown', []), checkDiagnostics: { issues: [], omittedIssueCount: 1 } };
          assert.equal(history.accepts(omitted), false);
          assert.equal(history.accepts({ ...omitted, documentRevision: 'old' }), true);
          assert.equal(history.accepts({ documentRevision: 'unknown', status: 'complete', coverage: 'partial' }), true);
          Object.defineProperty(original.sources[1], 'text', { get() { throw new Error('read historical source text'); } });
          assert.equal(history.accepts(content('old', valid)), true);
        """)

    def test_missing_shape_and_bounded_history_fail_closed(self):
        self.run_node("""
          import assert from 'node:assert/strict';
          import { CheckDiagnosticRevisionHistory } from './reference/typescript/check-diagnostics.ts';
          const snapshot = revision => ({ revision, sources: [{ sourceId: 's', text: 'abc' }] });
          const content = revision => ({ documentRevision: revision, status: 'complete', coverage: 'partial',
            checkDiagnostics: { issues: [{ sourceId: 's', range: { location: 0, length: 1 }, kind: 'grammar', reason: 'cancelled' }], omittedIssueCount: 0 } });
          const history = new CheckDiagnosticRevisionHistory(2, 16);
          history.remember(snapshot('a'));
          history.remember(snapshot('b'));
          assert.equal(history.accepts(content('a')), true);
          history.remember(snapshot('c'));
          assert.equal(history.accepts(content('a')), false);
          assert.equal(history.accepts(content('b')), true);
          assert.equal(history.accepts(content('c')), true);
          const countLimited = new CheckDiagnosticRevisionHistory(1);
          countLimited.remember(snapshot('a'));
          countLimited.remember(snapshot('b'));
          assert.equal(countLimited.accepts(content('a')), false);
          assert.equal(countLimited.accepts(content('b')), true);
          for (const limited of [new CheckDiagnosticRevisionHistory(0), new CheckDiagnosticRevisionHistory(64, 7)]) {
            limited.remember(snapshot('a'));
            assert.equal(limited.accepts(content('a')), false);
          }
          history.remember({ revision: 'oversized', sources: [{ sourceId: 's', text: '😀'.repeat(10) }] });
          assert.equal(history.accepts(content('oversized')), false);
          assert.equal(history.accepts(content('b')), true);
          for (const checkDiagnostics of [null, [], {}, { issues: [] }, { omittedIssueCount: 1 },
              { issues: [null], omittedIssueCount: 0 }, { issues: [], omittedIssueCount: Number.MAX_SAFE_INTEGER + 1 }]) {
            assert.equal(history.accepts({ ...content('b'), checkDiagnostics }), false);
          }
          history.clear();
          assert.equal(history.accepts(content('b')), false);
        """)

    def test_negotiated_real_socket_scenario(self):
        result = subprocess.run([
            "python3", "runner/conformance.py", "socket", "--scenario", "check-diagnostics",
            "--client", "node", "reference/typescript/cli.ts",
        ], cwd=ROOT, capture_output=True, text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stderr)

    def run_transport(self, commands, diagnostics, *, activated=True, offered=True, rejected=False):
        capability = "com.runjuu.refine.check-diagnostics.v1"
        fixture = json.loads((ROOT / "vectors/state/golden-writing-session.json").read_text())["messages"]
        hello = fixture["hello"]
        hello["capabilities"] = [capability] if offered else []
        welcome = fixture["welcome"]
        welcome["capabilities"] = [capability] if activated else []
        welcome["serverEpoch"] = "epoch"
        event = fixture["presentation"]
        event["sequence"] = 1
        event["epoch"] = "epoch"
        event["event"]["content"]["documentRevision"] = "receipt"
        event["event"]["content"]["suggestions"] = []
        event["event"]["content"]["checkDiagnostics"] = diagnostics
        script = """
          import assert from 'node:assert/strict';
          import { connectTransportSession, ProtocolError } from './reference/typescript/transport-session.ts';
          const input = JSON.parse(process.argv[2]);
          if (input.handshakeRejected) {
            await assert.rejects(connectTransportSession(process.argv[1], input.hello), ProtocolError);
          } else {
            const session = await connectTransportSession(process.argv[1], input.hello);
            for (const command of input.commands) await session.send(command);
            const events = session.events()[Symbol.asyncIterator]();
            if (input.rejected) {
              await assert.rejects(events.next(), ProtocolError);
              await assert.rejects(session.send({}), /session is closed/);
            } else {
              const result = await events.next();
              assert.equal(result.done, false);
              assert.deepEqual(result.value, input.event);
            }
            await session.close();
          }
        """
        with tempfile.TemporaryDirectory(prefix="refine-diag-", dir="/tmp") as directory_name:
            directory = pathlib.Path(directory_name)
            os.chmod(directory, 0o700)
            (directory / "owner.lock").touch(mode=0o600)
            descriptor = directory / "endpoint.json"
            socket_path = directory / "refine.sock"
            listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            listener.bind(str(socket_path))
            os.chmod(socket_path, 0o600)
            listener.listen(1)
            listener.settimeout(5)
            descriptor.write_text(json.dumps({
                "version": 1, "protocolMajor": 1, "protocolMinor": 0, "pid": os.getpid(),
                "socketPath": str(socket_path), "serverEpoch": "epoch", "launchToken": "A" * 64,
            }))
            os.chmod(descriptor, 0o600)
            process = subprocess.Popen([
                "node", "--input-type=module", "-e", script, str(descriptor), json.dumps({
                    "hello": hello, "commands": commands, "event": event,
                    "rejected": rejected, "handshakeRejected": activated and not offered,
                }),
            ], cwd=ROOT, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            try:
                connection, _ = listener.accept()
                with connection:
                    connection.settimeout(5)
                    actual_hello = runner.receive_message(connection)
                    self.assertEqual(actual_hello["capabilities"], hello["capabilities"])
                    connection.sendall(runner.encode_frame(welcome))
                    if not (activated and not offered):
                        for command in commands:
                            self.assertEqual(runner.receive_message(connection), command)
                        payload = json.dumps(event, ensure_ascii=True).encode("utf-8")
                        connection.sendall(len(payload).to_bytes(4, "big") + payload)
                    self.assertEqual(connection.recv(1), b"")
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(process.returncode, 0, stderr + stdout)
            finally:
                listener.close()
                if process.poll() is None:
                    process.kill()
                    process.communicate()

    def test_complete_apply_snapshots_supply_authoritative_evidence(self):
        diagnostics = {"issues": [{"sourceId": "s", "range": {"location": 1, "length": 2},
                       "kind": "grammar", "reason": "unusableOutput"}], "omittedIssueCount": 0}
        for status in ["applied", "rejected", "unsupported", "unavailable", "indeterminate"]:
            with self.subTest(status=status):
                outcome = {"status": status, "snapshot": {"revision": "receipt", "sources": [
                    {"sourceId": "s", "text": "A😀.", "sourceSyntax": "plainText"},
                ]}}
                if status == "rejected":
                    outcome["reason"] = "textMismatch"
                elif status == "unsupported":
                    outcome["reason"] = "readOnly"
                command = {"type": "command", "id": "receipt", "sequence": 1, "command": {
                    "type": "completeApply", "transactionId": "transaction", "outcome": outcome,
                }}
                self.run_transport([command], diagnostics)
        self.run_transport([], diagnostics, rejected=True)
        self.run_transport([], {"issues": [], "omittedIssueCount": 1}, rejected=True)

    def test_negotiation_and_portable_unknown_fields(self):
        self.run_transport([], "unknown extension field", activated=False)
        self.run_transport([], "unknown extension field", activated=False, offered=False)
        self.run_transport([], "unknown extension field", activated=True, offered=False)
        for diagnostics in [None, {"future": -1}, {"future": 1.5}, {"future": "\ud800"}]:
            with self.subTest(diagnostics=repr(diagnostics)):
                self.run_transport([], diagnostics, activated=False, rejected=True)
