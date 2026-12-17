# Gutter

Gutter checks cross-references in versioned DocBook manuals. The goal is to
show what a manual revision broke and where to fix it, even when the affected
paragraph was not edited.

Gutter audits local DocBook 5 links, including missing targets, duplicate
anchors, and links with ambiguous targets. It checks `linkend` on
`xref` and `link`, and plain same-file XLink fragments such as
`xlink:href="#setup"`. It never opens link targets. Compare a baseline and a current
manual to fail only for findings introduced by the revision. Gutter does
not yet resolve links across files or validate the whole DocBook grammar.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python gutter.py tests/fixtures/manual.xml
.venv/bin/python gutter.py --baseline tests/fixtures/manual.xml tests/fixtures/manual-revised.xml
.venv/bin/python gutter.py --locations --baseline tests/fixtures/manual.xml tests/fixtures/manual-revised.xml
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

Input is a UTF-8 DocBook book or article, up to 32 MiB, without a DOCTYPE.
Includes are not expanded.
