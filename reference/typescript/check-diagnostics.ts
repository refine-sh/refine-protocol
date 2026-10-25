export const CHECK_DIAGNOSTICS_CAPABILITY = "com.runjuu.refine.check-diagnostics.v1";

interface DiagnosticSnapshot {
  readonly revision: string;
  readonly sources: readonly { readonly sourceId: string; readonly text: string }[];
}

interface SourceMetadata {
  readonly sourceId: string;
  readonly utf16Length: number;
  readonly invalidScalarOffsets: Uint32Array;
}

interface RevisionMetadata {
  readonly byteLength: number;
  readonly sources: readonly SourceMetadata[];
}

interface CheckDiagnosticIssue {
  readonly sourceId: string;
  readonly range: { readonly location: number; readonly length: number };
  readonly kind: "grammar" | "fluency";
  readonly reason: "unusableOutput" | "protectedTextRestoreFailed" | "excessiveChange" | "cancelled";
}

const REASONS = new Set(["unusableOutput", "protectedTextRestoreFailed", "excessiveChange", "cancelled"]);

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function isIssue(value: unknown): value is CheckDiagnosticIssue {
  if (!isRecord(value) || typeof value.sourceId !== "string" || !/^[!-~]{1,128}$/.test(value.sourceId)) return false;
  if (value.kind !== "grammar" && value.kind !== "fluency") return false;
  if (typeof value.reason !== "string" || !REASONS.has(value.reason)) return false;
  if (!isRecord(value.range)) return false;
  const { location, length } = value.range;
  return typeof location === "number" && Number.isSafeInteger(location) && location >= 0
    && typeof length === "number" && Number.isSafeInteger(length) && length > 0
    && Number.isSafeInteger(location + length);
}

function compareIssues(left: CheckDiagnosticIssue, right: CheckDiagnosticIssue): number {
  return left.range.location - right.range.location
    || left.range.length - right.range.length
    || (left.kind < right.kind ? -1 : left.kind > right.kind ? 1 : 0)
    || (left.reason < right.reason ? -1 : left.reason > right.reason ? 1 : 0);
}

function containsOffset(offsets: Uint32Array, target: number): boolean {
  let lower = 0;
  let upper = offsets.length;
  while (lower < upper) {
    const middle = lower + Math.floor((upper - lower) / 2);
    const offset = offsets[middle]!;
    if (offset === target) return true;
    if (offset < target) lower = middle + 1;
    else upper = middle;
  }
  return false;
}

function captureMetadata(snapshot: DiagnosticSnapshot, maxBytes: number): RevisionMetadata | undefined {
  let byteLength = snapshot.revision.length * 2;
  const sources: SourceMetadata[] = [];
  for (const source of snapshot.sources) {
    byteLength += source.sourceId.length * 2 + Uint32Array.BYTES_PER_ELEMENT;
    if (byteLength > maxBytes) return undefined;
    let splitCount = 0;
    for (let offset = 0; offset < source.text.length; offset += 1) {
      const unit = source.text.charCodeAt(offset);
      if (unit >= 0xdc00 && unit <= 0xdfff) splitCount += 1;
    }
    byteLength += splitCount * Uint32Array.BYTES_PER_ELEMENT;
    if (byteLength > maxBytes) return undefined;
    const invalidScalarOffsets = new Uint32Array(splitCount);
    if (splitCount > 0) {
      let index = 0;
      for (let offset = 0; offset < source.text.length; offset += 1) {
        const unit = source.text.charCodeAt(offset);
        if (unit >= 0xdc00 && unit <= 0xdfff) invalidScalarOffsets[index++] = offset;
      }
    }
    sources.push({ sourceId: source.sourceId, utf16Length: source.text.length, invalidScalarOffsets });
  }
  return { byteLength, sources };
}

/** Stores bounded coordinates from validated outbound snapshots, never historical writing. */
export class CheckDiagnosticRevisionHistory {
  private readonly revisions = new Map<string, RevisionMetadata>();
  private byteLength = 0;
  private readonly maxRevisions: number;
  private readonly maxBytes: number;

  constructor(maxRevisions = 64, maxBytes = 4 * 1024 * 1024) {
    if (!Number.isSafeInteger(maxRevisions) || maxRevisions < 0 || !Number.isSafeInteger(maxBytes) || maxBytes < 0) {
      throw new RangeError("Diagnostic history limits must be nonnegative safe integers");
    }
    this.maxRevisions = maxRevisions;
    this.maxBytes = maxBytes;
  }

  remember(snapshot: DiagnosticSnapshot): void {
    if (this.revisions.has(snapshot.revision) || this.maxRevisions === 0) return;
    const metadata = captureMetadata(snapshot, this.maxBytes);
    if (metadata === undefined) return;
    while (this.revisions.size >= this.maxRevisions || this.byteLength + metadata.byteLength > this.maxBytes) {
      const oldest = this.revisions.entries().next().value;
      if (oldest === undefined) return;
      this.revisions.delete(oldest[0]);
      this.byteLength -= oldest[1].byteLength;
    }
    this.revisions.set(snapshot.revision, metadata);
    this.byteLength += metadata.byteLength;
  }

  accepts(content: Record<string, unknown>): boolean {
    if (!Object.prototype.hasOwnProperty.call(content, "checkDiagnostics")) return true;
    if (content.status !== "complete" || content.coverage !== "partial") return false;
    const diagnostics = content.checkDiagnostics;
    if (!isRecord(diagnostics) || !Array.isArray(diagnostics.issues) || diagnostics.issues.length > 128) return false;
    const omitted = diagnostics.omittedIssueCount;
    if (typeof omitted !== "number" || !Number.isSafeInteger(omitted) || omitted < 0) return false;
    if (diagnostics.issues.length === 0 && omitted === 0) return false;
    const metadata = typeof content.documentRevision === "string" ? this.revisions.get(content.documentRevision) : undefined;
    if (metadata === undefined) return false;
    let previous: readonly [number, CheckDiagnosticIssue] | undefined;
    for (const issue of diagnostics.issues) {
      if (!isIssue(issue)) return false;
      const index = metadata.sources.findIndex((source) => source.sourceId === issue.sourceId);
      const source = metadata.sources[index];
      const end = issue.range.location + issue.range.length;
      if (source === undefined || end > source.utf16Length
          || containsOffset(source.invalidScalarOffsets, issue.range.location)
          || containsOffset(source.invalidScalarOffsets, end)) return false;
      if (previous && (index - previous[0] || compareIssues(issue, previous[1])) <= 0) return false;
      previous = [index, issue];
    }
    return true;
  }

  clear(): void {
    this.revisions.clear();
    this.byteLength = 0;
  }
}
