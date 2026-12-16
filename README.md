# Gutter

Gutter checks cross-references in versioned DocBook manuals. The goal is to
show what a manual revision broke and where to fix it, even when the affected
paragraph was not edited.

The first slice audits local DocBook 5 links in one XML document. It reports
missing targets, duplicate anchors, and links whose target is ambiguous. It
does not yet compare revisions, resolve links across files, or validate the
whole DocBook grammar.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python gutter.py tests/fixtures/manual.xml
.venv/bin/python -m unittest discover -s tests -v
```

Exit 0 means no findings, 1 means the report contains findings, and 2 means
the audit could not run. Findings are JSON on stdout; input errors go to stderr.
Input is a UTF-8 DocBook book or article, up to 32 MiB, without a DOCTYPE.
Includes are not expanded.
