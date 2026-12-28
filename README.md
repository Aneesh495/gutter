# Gutter

Gutter checks cross-references in versioned DocBook manuals. The goal is to
show what a manual revision broke and where to fix it, even when the affected
paragraph was not edited.

Gutter audits local DocBook 5 links, including missing targets, duplicate
anchors, and links with ambiguous targets. It checks `linkend` on
`xref` and `link`, and plain same-file XLink fragments such as
`xlink:href="#setup"`. Corpus mode also checks relative cross-file links
among explicitly listed files. A link never triggers a file read or network
request. Compare a baseline and a current manual to fail only for findings
introduced by the revision. Gutter does not validate the full DocBook grammar.

The initial release was verified on Linux x86-64 with CPython 3.12.
The expanded preview uses the pinned SaxonC runtime and the Linux x86-64,
macOS arm64 and macOS Intel verification matrix. For the repeatable offline check
and hosted test matrix, see [Runner checks](docs/design.md#runner-checks).

Install from a checkout:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install .
.venv/bin/gutter --summary tests/fixtures/manual.xml
```

The installed `gutter` command bundles its stylesheet and runs outside the
checkout. The commands below also work directly from source:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python gutter.py tests/fixtures/manual.xml
.venv/bin/python gutter.py --baseline tests/fixtures/manual.xml tests/fixtures/manual-revised.xml
.venv/bin/python gutter.py --locations --baseline tests/fixtures/manual.xml tests/fixtures/manual-revised.xml
.venv/bin/python gutter.py --source-lines --baseline tests/fixtures/manual.xml tests/fixtures/manual-revised.xml
.venv/bin/python gutter.py --locations --corpus tests/fixtures/corpus/manifest.json
.venv/bin/python gutter.py --source-lines --corpus \
  --baseline-corpus tests/fixtures/corpus-baseline/manifest.json tests/fixtures/corpus/manifest.json
.venv/bin/python -m unittest discover -s tests -v
```

In single-file mode, exit 1 means the report contains findings. In baseline
mode, exit 1 means at least one finding was introduced; existing findings
remain visible under `persisting` and fixed findings under `resolved`. Exit
0 means the selected check passed, and 2 means it could not run. Findings
are JSON on stdout; input errors go to stderr.

In the revised example, the `setup` section is flagged because its unchanged
reference still points to `sync-clock`, which was renamed.
Use `--locations` to opt into JSON format 2. Each finding has a
`locations` array of absolute XPath expressions rooted at the audited XML
document. A bad link has one path; duplicate anchors list every declaration
in document order. In comparisons, introduced and persisting paths point
into the current file; resolved paths point into the baseline. These paths
are not line numbers or cross-revision IDs. Default JSON remains format 1.

For a standalone manual or single-file baseline comparison, use
`--source-lines` to opt into format 5. Each finding includes `locations`
and a parallel `lines` array containing the 1-based line of each
element's opening `<`, even if the rest of its tag spans multiple lines.
Resolved findings still point to the baseline, and duplicate anchors
still list all declarations. This option does not change which findings
are reported or the exit code.

A DocBook [`xref`](https://tdg.docbook.org/tdg/5.2/xref.html) can use
`endterm` to borrow its visible text from a second anchor in the source
document. A missing or duplicated label anchor yields `missing-label` or
`ambiguous-label` independently of the destination check. The finding's
`target` is the label ID and its optional XPath points to the
`xref`. The destination count in `references` does not include labels.
The same check covers an empty internal [DocBook link](https://tdg.docbook.org/tdg/5.2/link.html)
with both `linkend` and `endterm`. Whitespace and comments alone do not
supply a label. Links with their own text or inline elements, and links
using `xlink:href`, are not checked for a borrowed label. The audit does
not render the borrowed text.

A [DocBook callout](https://tdg.docbook.org/tdg/5.2/callout.html) may
describe several marks in a code listing or image. Gutter checks each
whitespace-separated ID in `callout/@arearefs` against the source document
only. A valid mark must identify exactly one `co`, `area`, or `areaset`.
Invalid IDs, missing marks, duplicate IDs and anchors of the wrong kind
get separate findings. An explicitly blank list is also reported. Findings
name the offending ID and locate the callout; the navigation link count
in `references` does not include these marks.

A [DocBook footnote reference](https://tdg.docbook.org/tdg/5.2/footnoteref)
with `linkend` must identify exactly one `footnote` in the same file, even
in a corpus. Gutter distinguishes a missing ID, an ambiguous ID, and a
unique anchor of the wrong element type. Findings point to the reference
mark (for example, the table cell that reuses a footnote), not the note
itself. These marks do not contribute to the navigation count.

A [DocBook index range](https://tdg.docbook.org/tdg/5.2/indexterm.endofrange.html)
uses a start marker with an ID and an end marker whose `startref` points to
it. Gutter checks for a unique start in the same file, an end after that
start, and no extra ends. If a revision removes the only end, Gutter points
to the unchanged start. Otherwise it points to the offending end. These
markers do not increase the navigation count.

A DocBook [index zone](https://tdg.docbook.org/tdg/5.2/indexterm.singular)
names one or more ranges with `indexterm/@zone`. Each ID must resolve to
exactly one DocBook anchor in the same file. A blank list, invalid ID,
missing anchor and duplicate declaration have distinct findings. Repeating
a bad ID in one list reports it once at that index term. These checks do
not render the index or count its entries as navigation links.

DocBook [See](https://tdg.docbook.org/tdg/5.2/glosssee.html) and
[See also](https://tdg.docbook.org/tdg/5.2/glossseealso.html) use `otherterm`;
inline [firstterm](https://tdg.docbook.org/tdg/5.2/firstterm.html) and
[glossterm](https://tdg.docbook.org/tdg/5.2/glossterm.html) use `linkend`.
These explicit pointers must resolve to exactly one `glossentry` in the
same file. Renaming a glossary entry can break either form without changing
the visible text. Gutter reports the pointer's line, not the target's line.
It does not infer links from text or `baseform`, or count these typed
references as navigation links.

A [shared callout mark](https://tdg.docbook.org/tdg/5.2/coref) with
`linkend` must find exactly one `co` in its own file. A renamed marker
can break an unchanged repeated mark even when its callout description
still resolves. Gutter reports the repeated mark's line and distinguishes
missing, duplicate and wrong-kind targets.

An explicit [command synopsis reference](https://tdg.docbook.org/tdg/5.2/synopfragmentref.html)
with `linkend` must point to one `synopfragment` in the same file. A
renamed fragment can break an unchanged command option list; the
diagnostic locates the reference, not the definition. Missing, duplicate
and wrong-kind targets are distinct findings. The navigation count
does not include synopsis references.

An explicit local [bibliography reference](https://tdg.docbook.org/tdg/5.2/biblioref.html)
with `linkend` must point to one `biblioentry` or `bibliomixed`.
Its optional `endterm` is checked separately as a local label, not as a
second entry. Gutter does not interpret page ranges, citation text, or
external bibliography databases.

Input is a UTF-8 DocBook book or article, up to 32 MiB, without a DOCTYPE.
Includes are not expanded. For a reproducible audit on real material, see
[the pinned upstream DocBook check](docs/upstream-check.md).

### A compact summary for CI

Pass `--summary` to print one headline and up to eight affected documents
to stderr. The headline counts all findings; each listed document breaks
down the findings by code. A comparison lists only files with introduced
findings, while headline totals include persisting and resolved findings.
When source lines are available (including with SARIF), each listed file
also gives the earliest line among the findings it counts. Older debt
and baseline lines never affect this hint. Standalone audits count all
files with findings, even if the summary omits some names. An invalid input still emits
only the error. JSON output and exit codes are exactly the same with or
without the flag, so a build can capture JSON without hiding the summary:

```sh
.venv/bin/python gutter.py --summary --locations --corpus \
  --baseline-corpus tests/fixtures/corpus-baseline/manifest.json \
  tests/fixtures/corpus/manifest.json > gutter-report.json
```

### Audit an explicit set of files

Pass `--corpus` with a UTF-8 JSON manifest such as
`{"documents": ["intro.xml", "chapters/setup.xml"]}`. Entries must be unique
regular files under the manifest's directory, named with relative paths
and forward slashes, without empty, dot, or parent components. Listing the
same file through multiple filesystem paths, or listing a path outside the
manifest directory, is rejected.
The manifest is limited to 64 KiB and 32 files, with at most 32 MiB of XML
across those files.

The format-3 report contains a `documents` array sorted by relative path.
Each entry has a `path` and the usual single-document `report`; pass
`--locations` for exact element paths. Exit 1 means at least one file has
findings. Invalid input exits 2 without a partial report.

Add `--baseline-corpus OLD_MANIFEST` to compare two independently validated
corpora. Only newly introduced findings cause exit 1. Format 4 lists the
union of logical paths in sorted order, each marked `added`, `retained`, or
`removed`. Each path has its own comparison report: introduced and
persisting locations point into the current file; resolved locations point
into the baseline. A rename is a removal and an addition, not a fuzzy match.
A finding is matched only within the same source path, and cross-file
findings must also have the same target path and, for named links, the same document name.

Use `--source-lines` with these commands to opt into format 6 for a
corpus audit or format 7 for a corpus comparison. Each entry contains a
format-5 report. Its line numbers identify elements in that entry's
logical source file, not the linked-to file. For a removed source, the
resolved lines still identify the old file; new findings point to the
current source even if only the link target changed.

### SARIF for annotation consumers

To make an audit readable by annotation tools, select
[SARIF 2.1.0](https://docs.oasis-open.org/sarif/sarif/v2.1.0/sarif-v2.1.0.html):

```sh
.venv/bin/gutter --sarif --summary tests/fixtures/xref-label.xml > single.sarif
.venv/bin/gutter --corpus --sarif --summary tests/fixtures/corpus/manifest.json > corpus.sarif
```

For a standalone manual, run from the source root so the report can use
the filename relative to that directory. An input outside the working
directory is represented by its basename rather than an absolute path.
For a corpus, use the manifest's directory as the source root when configuring your
viewer. SARIF contains relative, percent-encoded source paths and 1-based
lines. A broken cross-file link points to the link, not its destination.
Duplicate anchors produce one result, with later declarations listed as
related locations. Rule IDs are the same diagnostic codes used by JSON.

If the annotation viewer resolves locations from the repository root but
the corpus lives below it, pass `--sarif-prefix` with the corpus directory
relative to that root. For example, a manifest in `docs/manual` that
lists `chapters/intro.xml` needs `--sarif-prefix docs/manual` to annotate
`docs/manual/chapters/intro.xml`. The prefix applies to both current
locations and resolved-baseline metadata, even if the snapshots are in
different physical checkouts. It changes only the SARIF source URIs:
Gutter does not read files through the prefix, and JSON paths and the exit
status stay the same. This option works with `--sarif` and `--sarif-out`.

To compare two snapshots in the same format:

```sh
.venv/bin/gutter --corpus --sarif --summary \
  --baseline-corpus tests/fixtures/corpus-baseline/manifest.json \
  tests/fixtures/corpus/manifest.json > gutter-diff.sarif
```

New and persisting results point to the current source. Resolved results
have `baselineState: "absent"` and store the old relative URI and line
numbers under `properties.gutterBaselineSource` without generating an
annotation against the current checkout. A matched duplicate ID with a
changed declaration count is `updated`; only an increase counts against
the exit gate. Moving a matched link to another line does not change
its baseline state.

A clean standalone audit emits no results and exits 0. Comparisons exit
1 only for native introduced findings, even when the log also contains
persisting or resolved results. Invalid input exits 2 without a partial
log. The optional summary stays on stderr. This flag supplies its own
locations, and does not upload the log. For single-file comparisons use
`--baseline OLD.xml CURRENT.xml` without `--corpus`. When both inputs
are snapshots of the same repository file but live in separate worktrees
or temporary directories, pass `--sarif-path docs/manual.xml` to name
that file in both current annotations and resolved-baseline metadata.
It changes only the reported URIs, not the files Gutter reads.

When a baseline comparison feeds an annotation view that should only show
findings that fail the gate, add `--sarif-introduced-only` to either
`--sarif` or `--sarif-out`. This keeps new findings and worsened duplicate
IDs (whose SARIF baseline state is `updated`), not existing or resolved
findings. The full JSON report, summary and exit status do not
change. Omit the flag for a complete SARIF history.

Use `--sarif-out PATH` instead of `--sarif` when you need both formats.
It keeps line-aware JSON on stdout and writes SARIF to a new file. Both
reports come from the same audit or comparison. The sidecar needs an
existing parent directory and is never overwritten. A sidecar write
error exits 2 before Gutter writes JSON to stdout.

```sh
.venv/bin/gutter --corpus --summary --sarif-out gutter-diff.sarif \
  --baseline-corpus tests/fixtures/corpus-baseline/manifest.json \
  tests/fixtures/corpus/manifest.json > gutter-diff.json
```

The corpus example reports one finding: the link in `intro.xml` still
points to `sync-clock` in `chapters/setup.xml`, but that anchor is now
named `clock-sync`. The installation link and the link back to the index
both pass. Comparing the example with its baseline shows that the broken
link was introduced by the anchor rename, even though `intro.xml` itself
is byte-identical in both revisions.

For example, a simple XLink `xlink:href="../shared/setup.xml#clock"`
from `chapters/start.xml` checks `shared/setup.xml` for exactly one
`clock` anchor. It must be in the manifest. An unlisted logical path
produces `unlisted-document`, even if a file with that name exists on disk;
missing or duplicate anchors in listed targets produce `missing-target`
or `ambiguous-target`. Each of these adds a `target-path` to the source
file's finding. With `--locations`, the XPath identifies the link in the
source, not the target.

The checked path uses slash-separated letters, digits, combining marks,
and `_ . ~ -`, up to 1,024 characters. Dot steps and parent steps may
navigate inside the manifest directory; references that would leave it
are skipped, even if later components go back in. Absolute paths, schemes,
queries, percent encoding, whitespace, extended XLink, explicit nonempty
`xml:base`, and non-NCName fragments are outside the check. Single-file
mode still ignores links to other files.


### Run a release gate and keep the evidence

The [revision-gate example](examples/revision-gate/) compares a 14-document
field manual. A renamed anchor breaks an unchanged quickstart; an older
broken link remains visible but does not block release. The example saves
the native line-aware JSON, SARIF and a short summary before it returns
the same 0/1 result as Gutter. An input error leaves only the summary.

```sh
work="$(mktemp -d)"
python3 examples/revision-gate/make_manual.py "$work/manual"
status=0
GUTTER="$PWD/.venv/bin/gutter" bash examples/revision-gate/run.sh \
  "$work/manual/baseline/manifest.json" "$work/manual/candidate/manifest.json" \
  "$work/artifacts" || status=$?
printf 'Gate exit: %s\n' "$status"
ls "$work/artifacts"
```

The candidate exits 1. Use the `repaired` manifest instead and a new
artifact directory to get exit 0, even though the old issue persists.
A CI job should save the artifact directory even on a nonzero exit.
Use read-only snapshots during the comparison. The example invokes Gutter
once for both formats, so they describe the same loaded documents. It
needs a fresh artifact directory and does not upload data.
If the corpus is under a checkout subdirectory, pass `--sarif-prefix=DIR`
before the manifests. This changes only the SARIF source paths, not the
native JSON paths or the comparison result.

To keep CI annotations limited to gate failures, add `--sarif-introduced-only`
before the input paths (after any mode or path option). The wrapper still
saves the full `changes.json` and `summary.txt` and returns the same status.
A repair with existing findings still saves valid SARIF, but its results are
empty when nothing new fails the gate.

For a standalone manual, pass `--single` followed by the old and new XML
files instead of manifests. The same report filenames and exit codes apply.
Run from the checkout root so SARIF can use a relative path to the current file.
When using detached snapshots of the same file, pass `--sarif-path=docs/manual.xml`
after `--single` to set the repository-relative annotation path explicitly.

```sh
GUTTER="$PWD/.venv/bin/gutter" bash examples/revision-gate/run.sh --single \
  tests/fixtures/manual.xml tests/fixtures/manual-revised.xml "$work/single-artifacts"
```

In CI, give the gate two committed snapshots rather than pointing both
manifests at your working tree. For example, with both commits fetched
and the manifest stored as `docs/manifest.json`:

```bash
# BASE_SHA and HEAD_SHA are the two full commit IDs selected by CI.
snapshots="$(mktemp -d)"
cleanup_snapshots() {
  git worktree remove -- "$snapshots/current" 2>/dev/null || :
  git worktree remove -- "$snapshots/baseline" 2>/dev/null || :
  rmdir -- "$snapshots"
}
trap cleanup_snapshots EXIT
git worktree add --detach "$snapshots/baseline" "$BASE_SHA" || exit 2
git worktree add --detach "$snapshots/current" "$HEAD_SHA" || exit 2
status=0
bash /path/to/gutter/examples/revision-gate/run.sh --sarif-prefix=docs \
  "$snapshots/baseline/docs/manifest.json" \
  "$snapshots/current/docs/manifest.json" \
  "$PWD/gutter-artifacts" || status=$?
exit "$status"
```

Install Gutter on the CI runner first. Keep the report directory outside
both worktrees so cleanup doesn't remove the evidence. Choose the actual
PR base and head you want to compare; in a shallow checkout, fetch both
before running the gate.

To exercise the same workflow at the 32-document manifest limit, pass
`--stress` to the generator and use a fresh output directory. This adds
18 station appendices with repeated, pre-existing findings. The broken
revision reports 19 introduced, 1,729 persisting, and one resolved; the
short summary lists eight affected documents, while JSON and SARIF keep
all occurrences. The repaired revision exits 0 without hiding the
pre-existing findings. Reversing the order in either manifest does not
change any report bytes. Time the full shell command if measuring the
gate: it includes reading, the stylesheet, rendering, and saving both
artifacts.

### Check named DocBook links

Opt in by mapping document names to paths that are already in `documents`:

```json
{
  "documents": ["intro.xml", "chapters/setup.xml"],
  "document-names": {"setup": "chapters/setup.xml"}
}
```

`<olink targetdoc="setup" targetptr="clock-sync">Clock setup</olink>` checks
for one `clock-sync` anchor in `chapters/setup.xml`. An unknown name reports
`unmapped-document-name`; a known name with a bad anchor uses
`missing-target` or `ambiguous-target`. These findings add the literal
`target-document` name and include `target-path` when it is mapped. Each
comparison revision uses its own bindings.

The [DocBook reference](https://tdg.docbook.org/tdg/5.2/olink.html)
leaves pointer interpretation to the application. Gutter supports only
an exact name and a bare XML ID. The equivalent
`<link xlink:role="http://docbook.org/xlink/role/olink" xlink:href="setup#clock-sync">Clock setup</link>`
uses the same lookup, not relative path resolution. A supported `linkend`
still takes precedence. Extended XLinks, explicit base overrides, and
custom `type` or `localinfo` conventions are outside the named check.
Without the mapping, ordinary XLink checks are unchanged. A mapping can
hold up to 128 unique,
case-sensitive names of 1–1,024 visible ASCII characters, excluding
`#`. Neither a URI-shaped name nor a filename is looked up on disk or
over the network. Several names can point to one listed path.

### Native document dependency graph

Run `gutter --corpus --graph manual.json` for a deterministic JSON inventory
of supported navigation references. Format 1 includes each referring element's
XPath, logical target path/name, anchor cardinality and resolution state.
Local and unresolved references remain inventory evidence; only uniquely
resolved cross-document links create dependency edges. External or unsupported
navigation constructs remain outside the existing audit scope.

For every manifest path, Gutter reports direct dependencies and dependents,
transitive dependencies, and a shortest witness from each impacted dependent
back to the selected document. The breadth-first traversal starts from the
selected document in the reverse graph, resolving ties by lexical neighbor
order. Mutually reachable document groups of two or more paths are reported
once; local links never manufacture a document cycle. This is structural
navigation impact, not a claim that every dependent has actually broken.
The graph is informational (exit 0 for valid input; 2 for an invalid input);
ordinary audit exit status and JSON formats are unchanged. Graph mode does
not combine with audit-only output switches.

XSLT owns shared reference resolution, inventory, adjacency and paths;
the Python CLI only loads validated documents and transports the JSON.

With `--baseline-corpus old/manifest.json`, graph mode returns a revision
comparison rather than a snapshot. It reports added, removed or type/count
changed anchor declarations; navigation occurrence-count and resolution
changes; gained/lost resolved dependencies; and a review plan for changed
documents with baseline and current transitive witnesses. An unchanged
link whose target disappears produces a removed resolved occurrence and an
added missing-target occurrence. Repeated references are counted, not reduced
to a boolean. Element relocation alone does not change reference identity.
Both sides retain their own locations and multiplicities. The review plan is
a structural dependency scope, not an assertion that all callers are broken
or that unrelated prose edits have been analyzed.

For reproducible offline evidence, append `--graph-receipt` to a graph
snapshot or comparison and redirect stdout to a receipt file. It binds the
validated UTF-8 input text (after optional BOM removal), canonical logical
manifest path/name assignments, exact XSLT bytes, and complete native report.
The same command with `--verify-graph-receipt receipt.json` recomputes and
compares exact canonical bytes, returning 0 only on equality. Replay accepts
only the caller's explicitly supplied manifests; it never follows paths from
the receipt or opens link destinations. Formatting or prose changes can
invalidate the receipt even when structural graph output is unchanged.
Canonical manifests can be reordered without invalidation. Receipts are
bounded at 128 MiB and are integrity checks, not signatures or proof of
authorship. The relocated console command is tested against a checkout
receipt and a deliberately modified receipt.

### Preview an anchor rename without editing anything

`gutter --corpus --graph --preview-anchor-rename chapters/setup.xml sync-clock clock manual.json`
simulates changing exactly one uniquely declared DocBook ID to a previously
unused bare NCName. XSLT constructs the revised document in memory using
a shallow-copy mode, leaving every link and all on-disk input unchanged.
The result contains the native navigation graph delta and full ordinary
audit comparison, including typed IDREFs such as footnote, callout, and
glossary references that do not create navigation edges. Existing findings
resolved by the new ID and new findings from the old ID are distinguished.
This is a preview, not an auto-fix and not a claim that unmodeled external
documents will remain valid. Invalid, duplicate or colliding IDs fail
without output or edits.

Use `--plan-anchor-rename DOC OLD NEW` instead of the bare preview to
inspect a conservative in-memory repair plan. The native planner only
rewrites supported references that resolve to the exact uniquely declared
original anchor; identical IDs in other documents, external links and
wrong-kind typed references do not qualify. It preserves list-token
whitespace, the relative/alias portion of supported XLinks, and emits exact
attribute XPath, before/after value and source document for each proposed
edit. The bare and planned full audits expose which findings were avoided
and which remain. No XML files are written, and no approval of the plan,
grammar validation or inference about external documents is implied.

For a selective inspection plan, repeat `--review-document DOC` in graph
mode for each changed manifest document. The native conservative reverse
traversal considers both resolved and attempted references to listed
documents: a broken reference may become valid because the document changes.
It reports one witness per changed document and dependent, preferring
wholly resolved paths when one exists (even if an attempted-only path is
shorter). Every edge reports resolution/unresolved counts and states.
External and unmapped names stay outside the graph. The scope is a set of
manuals to inspect, not proof that those manuals are broken or that manuals
outside the modeled navigation graph are unaffected.

The selected audit is executed natively for each planned manual against the
complete manifest, so restricting report scope never restricts link resolution.
These are current findings, not a revision-only gate.

For a what-if rename, conservative rename plan or selective review, append
`--analysis-receipt` to emit an exact reproducibility receipt. Replay by
specifying the same explicit operation/manifests and
`--verify-analysis-receipt receipt.json`. It binds the operation (review
paths canonicalized as a set), original input text, unchanged stylesheet
and full native result; changing the proposed ID or review set fails even
if the artifact is otherwise well formed. This has the same integrity-only
scope as the graph receipt; it never accepts input paths from a receipt.

### Immutable preview artifacts

The v0.2 preview is a GitHub prerelease, not a PyPI publication. Its source
archive and wheel are independently reproduced from two clean snapshots,
with a SHA-256 sidecar and a receipt binding the exact commit and tree.
The release gate installs the actual wheel offline and replays the reviewed
rename and selection receipts; the publisher independently reconstructs
and reads back the exact assets. Existing tags and partial releases are
never overwritten. Verify the provided checksums and select a compatible
pinned SaxonC wheel before installing offline.

### Dependency-first component plans

Run `gutter --corpus --graph --component-plan manifest.json` to group mutually
reachable documents into components and schedule prerequisite components in
earlier review waves. A component ID is its lexically first member. Each
inter-component edge lists actual resolved source/target document pairs and
their reference multiplicity; unresolved links are not claimed as edges.
Cycles are grouped, not removed, and the command does not modify manuals.

The component plan also reports a derived minimal reachability cover. An
omitted component edge includes a path using only retained component edges;
its underlying reference occurrences remain in the full `edges` inventory.
This is a review aid, not a recommendation to delete links.

Compare two revisions with `--component-plan --baseline-corpus old/manifest.json`
plus the current manifest. The report includes both plans and each changed
document's before/after component membership and dependency wave; unchanged
documents are omitted from the delta. Add `--analysis-receipt` to bind the
operation, source manifests and exact stylesheet, or `--verify-analysis-receipt FILE`
to recompute and check it without changing the manuals.

Each component also includes its original internal edge inventory and a
mutual-reachability certificate: a shortest directed path from the representative
to every other member and back, using only component members. A singleton
component has no pairwise path claims. This explains why the component must
be reviewed as a unit rather than hiding the cycle behind a group label.
