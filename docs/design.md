# Design

```text
DocBook XML -> bounded local reader -> XSLT anchor index -> XSLT audit -> JSON
```

The Python entry point handles the read boundary, command line and exit
status; SaxonC runs the stylesheet. Anchor identity and diagnostics stay in
XSLT so they can be reused by future two-revision and corpus operations.

Anchor identity is local to one XML document. Index DocBook elements
with `xml:id`; each DocBook `xref` or `link` with `linkend` must resolve to
exactly one indexed target. Explicit single-ID DocBook attributes are
read with collapsed XML whitespace, as their IDREF datatype specifies.
SaxonC is not running schema validation here, so the stylesheet
normalizes lookup keys, including the reverse index-range key. A
space inside an ID does not make it a list of IDs. Whitespace-only edits
around a broken ID preserve its finding identity. Non-DocBook elements
do not establish anchors or links. Simple XLink references on DocBook elements may also point to a
bare fragment, such as `xlink:href="#setup"`. The fragment must be a
nonempty XML NCName with no whitespace. If both attributes appear,
existing `linkend` handling takes precedence; the XLink isn't counted
again. References with an explicit nonempty `xml:base` on the element
or its ancestors, extended XLink endpoints, percent-encoded fragments,
and XPointer expressions are not audited. Other-file URLs outside the
supported relative corpus syntax are also skipped. No URL or fragment is
passed to a resolver. Duplicate IDs are always findings even if
nothing refers to them. Sources are labeled by the nearest DocBook ancestor
or self with an ID. Anchor-level findings are sorted by ID; link-level
findings preserve document order.

For DocBook `xref`, `endterm` is a separate lookup in the current
document's key, even in corpus mode. The referenced element supplies
the cross-reference text, not its destination. Label findings follow
destination findings in document order and use their own codes. A
missing destination and a missing label can both be reported for the
same `xref`, even when their IDs are identical. Labels do not change
the `references` count or the identity of existing destination findings.

Callout labels are different from link labels: each token in
`callout/@arearefs` names a mark on a listing or graphic. Tokenization
uses XML whitespace. The same document key detects missing or ambiguous
tokens; a unique match must be an `area`, `areaset`, or `co`. A bad ID
is never passed to any resolver. A blank attribute has an empty target
in its finding, and a missing attribute is outside this rule. Callout
findings follow label findings in document and token order; repeated bad
tokens are compared as separate occurrences. Their paths remain those
of the referencing callout, not of the referenced marks.

Footnote reuse follows the same local-key boundary. A `footnoteref` with
`linkend` needs one anchor, and that element must be a DocBook `footnote`.
Ambiguity is checked before element type so duplicate IDs cannot resolve
by filtering for footnotes. These findings follow the callout findings in
document order and are independent of navigation link counts.

Explicit index range markers use the anchor key for end-to-start lookup
and a second local key for the reverse lookup. An end with an ambiguous
start or a start of the wrong kind is never paired. A reversed marker
gets its own diagnostic, not an additional missing-end diagnostic.
For a uniquely identified start, the first following marker closes the
range and every additional following marker gets its own location. A
start with no referring marker is blamed at the opening tag. This makes
deleting only the end observable without rendering the index.

Glossary “See” and “See also” entries are checked with an explicit
`otherterm`. Inline `firstterm` and `glossterm` require an explicit
`linkend` for this check. The same document key must have exactly one
match before checking that it is a `glossentry`. The nearest source ID
identifies the referencing entry; source lines identify the individual
pointer. Text-only entries do not imply a target, and another file
cannot satisfy the IDREF. These findings follow index range findings in
document order without changing the navigation count.

A `coref/@linkend` repeats a local code callout marker. It uses the
document's anchor key, requires exactly one `co`, and reports the
repeated mark rather than the callout description. Neither a separate
corpus manual nor a foreign namespace satisfies the type check. These
findings do not increment the navigation count.

A `synopfragmentref/@linkend` uses the local anchor key before checking the
matched element is a `synopfragment`. A corpus neighbor cannot supply the
target. Source paths and optional lines identify the reference in its
command synopsis or option group, not the definition. This check does
not render the synopsis or increment the navigation count.

A `biblioref/@linkend` is a typed local IDREF. The shared anchor key
must yield one match before the stylesheet checks for `biblioentry` or
`bibliomixed`. Missing and duplicate targets remain distinct diagnoses.
An explicit bibliography `endterm` reuses the local label check. These
typed references do not increase the navigation count or change handling
of XLink URLs.

Comparison audits each revision independently. A finding's signature is the
ordered tuple of code, target ID, and nearest source ID. Each match
consumes one occurrence; repeating the same bad link counts
as another finding rather than disappearing into a set. The comparison
preserves current report order for introduced and persisting findings,
and baseline report order for resolved findings. A duplicate anchor
regresses only when its count grows; a partial cleanup does not fail the
check. A duplicate-anchor finding is resolved only once the duplicate
is gone. Comparison also flags a formerly valid link in unchanged text
if its target disappears.

A finding without a source ID uses null. Identical unlabeled references
are compared as occurrences, not tracked as specific elements across
edits. Changing a source ID is also a change of finding identity; there
is no fuzzy relocation. Each XML revision independently passes the local
read boundary and is supplied as a document node, never fetched by the
stylesheet.

The optional format 2 uses [XPath `fn:path`](https://www.w3.org/TR/xpath-functions-31/#func-path).
The returned location describes one revision, with namespace-qualified
element names and one-based indexes among siblings with the same expanded
name. A location is a display and navigation field only: it does not enter
the comparison signature. All members of a duplicate group are located
in document order. Introduced and persisting diagnostics refer to the
current tree, while resolved diagnostics keep the baseline location.
No path is executed by the auditor. Format 1 remains the default.

Format 5 adds one source line per path. Python replays
the same validated in-memory text with Expat (not a second file read),
tracking expanded-name sibling indexes only along prefixes needed by
the reported locations. A path that fails to resolve prevents the
report instead of yielding a guessed line. Source lines do not enter
the comparison signature or change the older formats. Corpus formats 6
and 7 wrap these reports, resolving each path against its own source
buffer in the appropriate revision. An absent local source in a revision
never falls back to another path or a fresh file read.

Corpus manifests are an explicit input boundary, not a crawl. JSON defines
a bounded list of relative names; those names, not absolute filesystem paths
or the order of the manifest, label reports. The reader rejects noncanonical
names, files outside the manifest directory, aliases for the same regular
file, and inputs over the total byte budget before reporting results. The
stylesheet receives a map from canonical logical name to parsed document
node and the current source name. All lookups use that map. A relative
reference is normalized against the source's logical parent, not against
the process working directory, a node's base URI, or a resolved symlink.
An attempted step above the corpus root is permanently out of scope.
A syntactically eligible name missing from the map is diagnosed without
trying to open it. The XSLT key is evaluated within the selected target
document, so an anchor of the same name in another document can't make a
broken link pass. Format 3 contains per-file reports; only cross-file
diagnostics add a target path. Their optional locations still point at the
source link. Single-document JSON and comparison signatures do not change.

An optional `document-names` map is an explicit second lookup, not another
source of files. The CLI validates every value against the listed paths.
For an eligible DocBook `olink` or equivalent simple XLink role, XSLT
looks up the literal name in this map, then looks up the resulting path
and checks the selected document's anchor key.
Neither relative path normalization nor a catalog participates. Names are
not reported as corpus entries: canonical source paths remain document
identities. Diagnostic identity includes both the original name and the
mapped path when known, so rebinding an unchanged source link to a different
broken target reports one resolved and one introduced occurrence.

Corpus comparison (format 4) takes independent document and name maps. Each
revision uses its own manifest root, input budget, bindings and anchor index. The stylesheet walks
the sorted union of logical paths and runs the same occurrence comparison
per source file. Cross-file signatures also include the normalized target
path, so identical fragment IDs in two target files cannot cancel out.
Added files have no baseline findings and removed files have no current
findings. Removing a target file can still introduce a finding in an
unchanged source file. The comparison never reparses input or loads a
linked document.

The optional human-readable stderr summary projects the same structured
result used for the exit code. It lists locations by logical source file,
counts every finding, bounds the per-file detail to eight documents, and
does not render raw XML attribute values or XPath text. Stdout stays byte
identical, including when a caller asks for locations. Input failures
do not print any success or diagnostic summary.

SARIF adapts source-located audits and comparisons rather than running
a second engine. The stylesheet computes revision identity and
occurrence matching once. A comparison opts into native state metadata for
the adapter only; JSON contracts and the introduced-only exit status stay
unchanged. Current findings carry one primary location and, for duplicate
IDs, related declarations. A matched duplicate with a changed count is
`updated`, independent of whether the change fails the regression gate.
An `absent` result has baseline-only URI and line metadata, not a physical
location that could be mistaken for a current annotation. Source URIs encode
logical manifest paths, or working-directory-relative names for standalone
manuals. External standalone paths use basenames. Reports contain no
absolute host paths or inferred link destinations. The adapter does not
reopen any files. A caller-supplied corpus SARIF prefix is joined to the
logical path immediately before URI encoding, for annotations relative
to a repository rather than a manifest. It changes neither audit lookup
nor native result identity. In paired output, the CLI renders SARIF from the
annotated result, removes the adapter-only state from that result, and
then serializes native JSON. Both formats share the same loaded buffers,
matching pass and source-line projection. The direct sidecar is staged
next to its destination and linked into place without overwriting an
existing file. The shell example stages both outputs before keeping them
as CI artifacts.

The [DocBook guide](https://tdg.docbook.org/tdg/5.2/ch02) describes IDREF and
XLink separately. A schema-aware validator already detects dangling IDREFs;
Gutter is not intended to replace that check. The release workflow needs a
different answer: which findings are new, which unchanged sections depend
on the affected anchors, and what can be fixed before publication.

## Distribution boundary

`gutter.py` is a checkout launcher. The installed `gutter` entry point and
the launcher both call `gutter_audit.cli:main`. The XSLT is shipped once, next
to that module, so compilation never depends on the caller's directory.
Report generation and comparisons still execute in XSLT; packaging does
not introduce a second implementation.

With pip and setuptools 70 or later installed, the distribution check
builds a wheel from the source archive, installs it in a fresh environment
without an index, and compares the installed command's stdout, stderr and
status against the source launcher, including a broken label reference.
Parity checks and the revision-gate example use the fixtures and scripts
unpacked from the source archive. A missing or altered file fails the
check even if the checkout still contains a working copy. Prepare the
wheelhouse before running the offline check:

```sh
python -m pip download -r requirements.txt -d wheelhouse
python tools/verify_distribution.py --wheelhouse wheelhouse
```

## Runner checks

The initial release target is Linux x86-64 with CPython 3.12. The
`Verify Gutter` GitHub Actions workflow is configured for that target and
for hosted Apple silicon and Intel macOS compatibility checks. A runner
listed in the matrix is not a support claim. Report native compatibility
only after the corresponding job passes at the release revision. Release
verification does not require a maintainer's personal computer.

Each job downloads only wheels pinned by SHA-256 in `tools/ci-lock.txt`.
They then run the same local command, which installs from that directory,
runs the regression suite, and builds and smoke-tests the distribution
without a package index. No repository credentials or publishing steps
are involved.

To reproduce the entire job on any of those CI platforms (use a native CPython 3.12):

```sh
python -m pip download --only-binary=:all: --no-deps --require-hashes \
  -r tools/ci-lock.txt -d wheelhouse
bash tools/verify_ci.sh wheelhouse
```

If the default `python` is not CPython 3.12, use that same version for the
download step and run `PYTHON=python3.12 bash tools/verify_ci.sh wheelhouse`.
`PYTHON` is a single executable name or path, not a string of shell options.
The lock is specific to the runner architectures and Python 3.12.
For another Python/platform combination being evaluated, use the ordinary
checkout or install instructions rather than this lock.
