# TypeScript transport-session reference

This dependency-free source demonstrates the intentionally small public seam:

- connect from an endpoint descriptor;
- authenticate and negotiate exact Protocol 1.0;
- validate the descriptor directory, sibling `owner.lock`, descriptor, socket,
  descriptor PID, and welcome/rejection union;
- expose `serverEpoch` and `runResumed`;
- decode every base handshake, command, event, nested union, identifier, limit,
  range, presentation, explanation, and Apply invariant before use;
- send validated, contiguous command envelopes and close at client-sequence
  exhaustion;
- consume validated, contiguous, epoch-bound event envelopes;
- validate negotiated check diagnostics against the original sent revision;
- close on malformed frames or events and require close after fatal faults or
  server-sequence exhaustion; and
- close the session.

It does not implement `WritingHost`, editor observation, presentation,
coalescing, reconnect policy, or Apply mutation. Those belong to a higher-level
runtime or host adapter.

Node.js 22.18 or newer can execute these erasable TypeScript sources directly.
This repository does not publish or support an npm package for Protocol 1.0.
If TypeScript and the Node type declarations are already available, `tsc -p
reference/typescript/tsconfig.json` provides an optional static check; neither
is required to execute the reference CLI.

```sh
python3 runner/conformance.py socket --scenario golden-writing-session \
  --client node reference/typescript/cli.ts
```

The CLI is the language-neutral scenario-adapter contract's TypeScript example
and supports every socket-runnable state vector listed in
[`runner/README.md`](../../runner/README.md). Its only success output is
`{"status":"ok","scenario":"SCENARIO_ID"}` on standard output; diagnostics go
to standard error.

The decoder applies the global portable JSON profile to unknown members before
ignoring them. The source remains nonnormative; the schemas and specification
are authoritative.

The optional `com.runjuu.refine.check-diagnostics.v1` capability is recognized by
default, but is offered only when the caller includes it in `hello.capabilities`.
When activated, the session checks diagnostic shape, complete/partial status,
known kinds and reasons, canonical source/range ordering, deduplication, and
source-local UTF-16 scalar boundaries. Unactivated diagnostic fields are ignored
after portable JSON validation; presentations without the field remain valid.

For `openDocument`, `replaceDocument`, and snapshots in `completeApply`, the
session captures source order, UTF-16 lengths, and packed surrogate-split offsets
once when sending, after base snapshot and portable JSON validation. The metadata
helper expects those validated inputs. It retains no historical source text and
does no source-text scan while receiving presentations. The history keeps at most 64 revisions and
4 MiB of coordinate payload (UTF-16 identity bytes, lengths, and packed offsets).
Missing or evicted revision evidence closes the session, including for an
omitted-only diagnostic object. A newer snapshot cannot validate an older
revision. This history belongs to one connection: after reconnect, diagnostics
for revisions not resent on that connection fail closed. A runtime that retains
run state across connections must own the corresponding diagnostic evidence;
the reference does not implement that reconnect policy.

The optional `com.runjuu.refine.wavy-underline-highlight.v1` capability is also
recognized by default and offered only when the caller includes it in
`hello.capabilities`. When activated, the session accepts `wavyUnderline` as
`appearance.highlight.style` and still rejects every other unknown style. Without
activation it keeps the base style enum and rejects `wavyUnderline`.
