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
Gutter. The two unmodified projections contain the same 21 unresolved link
occurrences. Some targets are outside this subset or depend on the upstream
build. These are not claims about broken links in the published guide.

| Comparison | New | Persisting | Resolved | Exit |
| --- | ---: | ---: | ---: | ---: |
| Two upstream projections | 0 | 21 | 0 | 0 |
| Rename the `titlepages` anchor without editing its two links | 2 | 21 | 0 | 1 |
| Compare the mutated projection back to the unmodified candidate | 0 | 21 | 2 | 0 |

The last two comparisons are deliberate mutations, not upstream defects.
For both links, the runner checks native JSON and SARIF line numbers against
the actual XML tags. In the repair report, prior lines live in baseline metadata
and are not shown as current annotations.
