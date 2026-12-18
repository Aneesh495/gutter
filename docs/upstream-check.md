# Check against two upstream DocBook revisions

The regular fixture suite is synthetic. This optional offline check uses four
source files from two revisions of the
[DocBook xslTNG Reference](https://xsltng.docbook.org/guide/).
The source remains upstream; no manual text is vendored. The reference
[credits Norman Walsh and uses the GNU Free Documentation License](https://github.com/docbook/xslTNG/blob/66b8835a12e0d96038b32bc00b84c0b1b51caf25/src/guide/xml/guide.xml).
That license notice is separate from the stylesheets' MIT license.

Use an existing clone of [docbook/xslTNG](https://github.com/docbook/xslTNG)
that contains both commits, and an installed Gutter CLI. From Gutter's checkout:

```sh
upstream=/absolute/path/to/xslTNG
inputs="$(mktemp -d)"
old=64fd620b8ccc76a70e8e875af1f992bc9248d58c
new=66b8835a12e0d96038b32bc00b84c0b1b51caf25
mkdir "$inputs/baseline" "$inputs/candidate"
for file in ch02.xml ch03.xml ref-params.xml changelog.xml; do
  git -C "$upstream" show "$old:src/guide/xml/$file" > "$inputs/baseline/$file" || exit
  git -C "$upstream" show "$new:src/guide/xml/$file" > "$inputs/candidate/$file" || exit
done
python tools/verify_upstream_docbook.py --sources "$inputs" --gutter "$PWD/.venv/bin/gutter"
```

All eight Git blobs must match their pinned object IDs before use. The check
places those four fragments under one DocBook book root in their fixed order.
It does not expand XInclude, render the manual, or fetch anything. The
locations describe the resulting local XML, not the original Git line numbers.

A separate XML-tree inventory checks anchors and local links without calling
Gutter. The two unmodified projections contain the same 21 unresolved
navigation links and 22 explicit bibliography references whose targets are
outside the four selected fragments. These 43 findings persist across the
comparison. They are not claims about broken links in the published guide.

| Comparison | New | Persisting | Resolved | Exit |
| --- | ---: | ---: | ---: | ---: |
| Two upstream projections | 0 | 43 | 0 | 0 |
| Rename the `titlepages` anchor without editing its two links | 2 | 43 | 0 | 1 |
| Compare the mutated projection back to the unmodified candidate | 0 | 43 | 2 | 0 |

The last two comparisons are deliberate mutations, not upstream defects.
For both links, the runner checks native JSON and SARIF line numbers against
the actual XML tags. In the repair report, prior lines live in baseline metadata
and are not shown as current annotations.

## Complete OASIS committee drafts

The chapter subset above has incomplete link targets. A second case uses the
complete **DocBook Schema Version 5.0** committee drafts
[CD-01](https://docs.oasis-open.org/docbook/specs/docbook-5.0-spec-cd-01.html)
and [CD-04](https://docs.oasis-open.org/docbook/specs/docbook-5.0-spec-cd-04.html).
Neither selected article has an external subset or XIncludes. No upstream
source or derivative XML is bundled with Gutter.

Acquire the two XML sources from the [publisher's index](https://docs.oasis-open.org/docbook/specs/).
Name them cd-01.xml and cd-04.xml in the same scratch directory, then run
the test without network access:

~~~sh
python tools/verify_upstream_docbook.py --case oasis --sources "$inputs" --gutter "$PWD/.venv/bin/gutter"
~~~

The harness accepts only the exact, size-bounded SHA-256-pinned inputs. It
materializes their internal text entities with ElementTree and writes each
entire article to scratch XML without the internal DOCTYPE. Gutter itself does
not parse DTDs or fetch resources. Locations are measured against this normalized
XML, not the publisher's original text. This is not a general importer for
arbitrary documents with entities.

An independent inventory counts 122 and 118 unique anchors, respectively.
Both complete articles have 11 in-scope links and no missing destinations.
The test renames the bibliography anchor rfc3023 in a throwaway local copy
while leaving all three references untouched. Gutter reports all three as
introduced (exit 1), then as resolved when compared with the unmodified
candidate (exit 0). JSON and SARIF agree on their exact source lines.

This is a compatibility test on two named revisions, not a validation of the
specification's content or a purported error in the original documents.

## Typed references in the xslTNG test books

This optional case audits two complete books from the xslTNG renderer's test
suite, not production manuscripts. The sources remain upstream. It checks the
explicit `biblioref/@linkend` in
[`bibliography.007.xml`](https://github.com/docbook/xslTNG/blob/339da6a19c48bb7d4cefeb16496c539b02de7377/src/test/resources/xml/bibliography.007.xml)
and the `glossseealso/@otherterm` pointing to `apricot` in
[`glossary.001.xml`](https://github.com/docbook/xslTNG/blob/339da6a19c48bb7d4cefeb16496c539b02de7377/src/test/resources/xml/glossary.001.xml).

~~~sh
upstream=/absolute/path/to/xslTNG
inputs="$(mktemp -d)"
revision=339da6a19c48bb7d4cefeb16496c539b02de7377
for file in bibliography.007.xml glossary.001.xml; do
  git -C "$upstream" show "$revision:src/test/resources/xml/$file" > "$inputs/$file" || exit
done
python tools/verify_upstream_docbook.py --case typed --sources "$inputs" --gutter "$PWD/.venv/bin/gutter"
~~~

For each book the harness reads the pinned Git blob, checks the target's
element type and its unique incoming reference independently, then replaces
only the target ID. With the unedited book there are no findings. Each
renamed ID introduces exactly one typed finding (exit 1); restoring the ID
resolves it (exit 0). JSON and SARIF are checked against the original source
line (17 for the bibliography, 82 for the glossary). A repair must not
annotate the current file at an old location. The original books and their
processing instructions are kept byte for byte outside the one deliberate
mutation; the auditor does not resolve the indicated bibliography collection.
