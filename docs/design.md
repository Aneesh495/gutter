# Design

```text
DocBook XML -> bounded local reader -> XSLT anchor index -> XSLT audit -> JSON
```

The Python entry point handles the read boundary, command line and exit
status; SaxonC runs the stylesheet. Anchor identity and diagnostics stay in
XSLT so they can be reused by future two-revision and corpus operations.

At this stage, identity is local to one XML document. Index DocBook elements
with `xml:id`; each DocBook `xref` or `link` with `linkend` must resolve to
exactly one indexed target. Non-DocBook elements do not establish anchors or
links. Same-document URI fragments in `xlink:href` and other DocBook reference
attributes are not in scope yet. Duplicate IDs are always findings even if
nothing refers to them. Sources are labeled by the nearest DocBook ancestor
or self with an ID. Anchor-level findings are sorted by ID; link-level
findings preserve document order.

Next: compare two audited snapshots using stable document IDs, distinguish
newly broken links from existing debt, and identify affected sections.
Corpus support should preserve path context without making XML link targets
perform I/O. Later publish reviewable JSON and HTML, test large manuals,
and verify clean-checkout install and demo on Linux and macOS.

The [DocBook guide](https://tdg.docbook.org/tdg/5.2/ch02) describes IDREF and
XLink separately. A schema-aware validator already detects dangling IDREFs;
Gutter is not intended to replace that check. The release workflow needs a
different answer: which findings are new, which unchanged sections depend
on the affected anchors, and what can be fixed before publication.
