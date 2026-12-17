#!/usr/bin/env python3
"""Run offline compatibility checks on pinned upstream DocBook revisions."""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET

DOC = "{http://docbook.org/ns/docbook}"
ID = "{http://www.w3.org/XML/1998/namespace}id"
XLINK = "{http://www.w3.org/1999/xlink}"
FILES = ("ch02.xml", "ch03.xml", "ref-params.xml", "changelog.xml")
REVISIONS = {
    "baseline": (
        "64fd620b8ccc76a70e8e875af1f992bc9248d58c",
        ("a39594c9ca6735d7a5745c7e5792fdaa19d93269",
         "7e2dc1d171f7f4d657b702cf0a17b6c74225d157",
         "21be821013895c5fa55167cd0ac34bb9cd280b1d",
         "26d19d8d5b9f3cb48056248845198106be151461"),
    ),
    "candidate": (
        "66b8835a12e0d96038b32bc00b84c0b1b51caf25",
        ("8172013990f8154395935580f9b4e3b6e32046da",
         "7e2dc1d171f7f4d657b702cf0a17b6c74225d157",
         "d90b4711c8cb10cf81593774a382f75428d28053",
         "2b74468dd1148b1a66d609a9ae87258741b68f75"),
    ),
}
# Source URLs are documented; only these publisher-supplied byte sequences
# reach the normalizer. Gutter itself continues to reject every DOCTYPE.
SPEC_ARTICLES = {
    "baseline": (
        "cd-01.xml", "8fc83ca0039309afdf7bc3e541b15ba657a265e41222d4848323e6d8a3f5f66d",
        975, 122,
    ),
    "candidate": (
        "cd-04.xml", "1c12ea53a6c6cd7d98b895d6e94a3c3997394908147618921c21d804be0da6ae",
        885, 118,
    ),
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def assemble(sources, revision):
    # Build one logical book so ordinary linkend can cross chapter boundaries.
    # The fixed allowlist and exact blob checks avoid resolving any xi:include.
    book = ET.Element(DOC + "book")
    for name, expected in zip(FILES, REVISIONS[revision][1]):
        content = (sources / revision / name).read_bytes()
        oid = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
        require(oid == expected, f"{revision}/{name}: expected pinned Git blob {expected}")
        book.append(ET.fromstring(content))
    return book


def normalize_spec_article(sources, revision):
    filename, expected, element_count, _ = SPEC_ARTICLES[revision]
    # These immutable documents have four internal text entities and no
    # external subsets or includes. Parse only after pinning all input bytes.
    with (sources / filename).open("rb") as source:
        content = source.read(64 * 1024 + 1)
    require(len(content) <= 64 * 1024 and hashlib.sha256(content).hexdigest() == expected,
            f"{filename}: expected pinned OASIS SHA-256 {expected}")
    article = ET.fromstring(content)
    require(article.tag == DOC + "article" and len(list(article.iter())) == element_count,
            f"{filename}: expected complete DocBook article")
    require(not any(node.tag.startswith("{http://www.w3.org/2001/XInclude}")
                    for node in article.iter()), f"{filename}: unexpected include")
    return article



def inventory(book):
    """Independent witness for this fixture's local link subset, not a general auditor."""
    anchors = Counter(n.attrib[ID] for n in book.iter()
                      if n.tag.startswith(DOC) and ID in n.attrib)
    links = Counter()
    for node in book.iter():
        if not node.tag.startswith(DOC):
            continue
        if node.tag in (DOC + "xref", DOC + "link") and "linkend" in node.attrib:
            links[node.attrib["linkend"]] += 1
        elif "linkend" not in node.attrib:
            href = node.get(XLINK + "href", "")
            if re.fullmatch(r"#[A-Za-z_][A-Za-z0-9._-]*", href):
                links[href[1:]] += 1
    require(all(count == 1 for count in anchors.values()), "expected unique pinned anchors")
    missing = Counter({target: count for target, count in links.items() if not anchors[target]})
    return anchors, links, missing


def snapshot(work, name, book):
    folder = work / name
    folder.mkdir()
    xml = folder / "reference.xml"
    ET.ElementTree(book).write(xml, encoding="utf-8", xml_declaration=True)
    manifest = folder / "manifest.json"
    manifest.write_text('{"documents":["reference.xml"]}\n', encoding="utf-8")
    return manifest, xml


def compare(cli, work, label, old, new, *, exit_code, expected, witness_lines=()):
    sarif = work / (label + ".sarif")
    run = subprocess.run(
        [cli, "--source-lines", "--corpus", "--baseline-corpus", str(old),
         "--sarif-out", str(sarif), str(new)],
        capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    require(run.returncode == exit_code, f"{label}: exit {run.returncode}: {run.stderr}")
    entries = json.loads(run.stdout)["documents"]
    require([d["path"] for d in entries] == ["reference.xml"], f"{label}: wrong corpus")
    report = entries[0]["report"]
    for state, want in expected.items():
        got = Counter((f["code"], f["target"]) for f in report[state])
        require(got == Counter({("missing-target", k): v for k, v in want.items()}),
                f"{label}: wrong {state} findings: {got}")

    results = json.loads(sarif.read_text(encoding="utf-8"))["runs"][0]["results"]
    states = {"introduced": "new", "persisting": "unchanged", "resolved": "absent"}
    require(Counter(r["baselineState"] for r in results)
            == Counter({states[k]: sum(v.values()) for k, v in expected.items()}),
            f"{label}: SARIF states differ from the witness")
    for group, state in (("introduced", "new"), ("resolved", "absent")):
        lines = [line for finding in report[group] for line in finding["lines"]]
        if not lines:
            continue
        require(sorted(lines) == list(witness_lines), f"{label}: wrong native line numbers")
        locations = []
        for result in results:
            if result["baselineState"] != state:
                continue
            require(result["ruleId"] == "missing-target", f"{label}: unexpected SARIF rule")
            if state == "absent":
                require("locations" not in result, f"{label}: stale current annotation")
                loc = result["properties"]["gutterBaselineSource"]
                require(loc["uri"] == "reference.xml", f"{label}: wrong prior path")
                locations.extend(loc["lines"])
            else:
                loc = result["locations"][0]["physicalLocation"]
                require(loc["artifactLocation"]["uri"] == "reference.xml",
                        f"{label}: wrong live path")
                locations.append(loc["region"]["startLine"])
        require(sorted(locations) == list(witness_lines), f"{label}: wrong SARIF line numbers")
    return {state: len(report[state]) for state in states}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, required=True)
    parser.add_argument("--gutter", required=True, help="Path to the installed Gutter CLI")
    parser.add_argument("--case", choices=("guide", "oasis"), default="guide",
                        help="Check the xslTNG chapter subset or the complete OASIS drafts")
    args = parser.parse_args()
    ET.register_namespace("", DOC[1:-1])
    ET.register_namespace("xlink", XLINK[1:-1])
    ET.register_namespace("xi", "http://www.w3.org/2001/XInclude")
    if args.case == "oasis":
        load = normalize_spec_article
        anchor, link_count, debt_count = "rfc3023", 3, 0
        pristine = "upstream-article"
    else:
        load = assemble
        anchor, link_count, debt_count = "titlepages", 2, 21
        pristine = "upstream-subset"
    baseline = load(args.sources, "baseline")
    candidate = load(args.sources, "candidate")
    old_anchors, old_links, debt = inventory(baseline)
    anchors, links, current_debt = inventory(candidate)
    require(debt == current_debt and sum(debt.values()) == debt_count,
            f"expected exactly {debt_count} unresolved references in both revisions")
    require(anchors[anchor] == 1 and links[anchor] == link_count,
            f"candidate must have one {anchor} anchor and {link_count} incoming links")
    if args.case == "oasis":
        require((len(old_anchors), len(anchors)) == tuple(entry[3] for entry in SPEC_ARTICLES.values())
                and sum(old_links.values()) == sum(links.values()) == 11,
                "OASIS anchor or reference inventory changed")
    change = Counter({anchor: link_count})

    with tempfile.TemporaryDirectory(prefix="gutter-upstream-") as temporary:
        work = Path(temporary)
        old, _ = snapshot(work, "baseline", baseline)
        good, _ = snapshot(work, "candidate", candidate)
        reports = {
            pristine: compare(
                args.gutter, work, pristine, old, good, exit_code=0,
                expected=dict(introduced={}, persisting=debt, resolved={}),
            ),
        }
        target, = (n for n in candidate.iter() if n.get(ID) == anchor)
        target.set(ID, f"gutter-test-{anchor}-renamed")
        broken, xml = snapshot(work, "mutated", candidate)
        lines = tuple(i for i, line in enumerate(xml.read_text(encoding="utf-8").splitlines(), 1)
                      if f'linkend="{anchor}"' in line)
        require(len(lines) == link_count, "each witness link must have its own XML line")
        reports["anchor-renamed"] = compare(
            args.gutter, work, "anchor-renamed", good, broken, exit_code=1,
            expected=dict(introduced=change, persisting=debt, resolved={}), witness_lines=lines,
        )
        reports["anchor-restored"] = compare(
            args.gutter, work, "anchor-restored", broken, good, exit_code=0,
            expected=dict(introduced={}, persisting=debt, resolved=change), witness_lines=lines,
        )
    print(json.dumps(reports, indent=2, sort_keys=True))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, subprocess.TimeoutExpired, ET.ParseError) as exc:
        raise SystemExit(f"upstream check: {exc}") from None
