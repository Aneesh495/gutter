"""Generate a deterministic three-snapshot DocBook field manual."""

import argparse
import json
from pathlib import Path


def document(title, *body):
    return (
        '<article xmlns="http://docbook.org/ns/docbook"\n'
        '         xmlns:xl="http://www.w3.org/1999/xlink" version="5.2">\n'
        f'<title>{title}</title>\n'
        + "".join(f"{line}\n" for line in body)
        + "</article>\n"
    )


def linked_chapter(name, previous):
    return document(
        name.replace("-", " ").title(),
        f'<para xml:id="{name}">Complete this part before a site handoff.</para>',
        f'<para><link xl:href="{previous}.xml#{previous}">Preceding step</link></para>',
        '<para><olink targetdoc="handoff" targetptr="handoff">Record the handoff</olink>.</para>',
    )


def station_appendix(number, link):
    # Repeat one identity within this source to exercise occurrence matching.
    checks = ('<para><xref linkend="legacy-gasket"/> for station servicing.</para>',) * 96
    return document(
        f"Station {number:02d} appendix",
        f'<para xml:id="station-{number:02d}">Record the service visit.</para>',
        f'<para><link xl:href="../service/setup.xml#{link}">Reset the clock</link>.</para>',
        '<para><olink targetdoc="handoff" targetptr="handoff">Record the handoff</olink>.</para>',
        *checks,
    )


def make_snapshot(root, revision, *, stress=False):
    root.mkdir(parents=True)
    target = "sync-clock" if revision == "baseline" else "clock-sync"
    link = "clock-sync" if revision == "repaired" else "sync-clock"
    pages = {
        "index.xml": document(
            "Field recorder manual",
            '<para xml:id="quickstart">Start with the '
            '<link xl:href="chapters/power.xml#power">power checklist</link>.</para>',
            f'<para>Then <link xl:href="service/setup.xml#{link}">synchronize the clock</link>.</para>',
            '<para>Keep a <link xl:href="service/handoff.xml#handoff">handoff note</link>.</para>',
        ),
        "service/setup.xml": document(
            "Timing setup",
            f'<para xml:id="{target}">Sync against the station clock.</para>',
            '<para><link xl:href="../index.xml#quickstart">Return to quickstart</link>.</para>',
        ),
        "service/handoff.xml": document(
            "Handoff record", '<para xml:id="handoff">Record the reader serial number.</para>',
        ),
        "service/diagnostics.xml": document(
            "Diagnostics",
            '<para><xref linkend="older-cable-chart"/></para>',
            '<para xml:id="self-test">Run the recorder self-test.</para>',
            *(('<para xml:id="signal-reference">Check the signal strength.</para>',)
              if revision != "baseline" else ()),
            '<para>See <xref linkend="signal-reference"/> for the threshold.</para>',
        ),
        "chapters/power.xml": document(
            "Power checklist", '<para xml:id="power">Connect the battery pack last.</para>',
        ),
    }
    previous = "power"
    for name in ("mounting", "probe", "sampling", "storage", "weatherproofing",
                 "startup", "logging", "retrieval", "packing"):
        pages[f"chapters/{name}.xml"] = linked_chapter(name, previous)
        previous = name
    if stress:
        for number in range(1, 19):
            pages[f"appendices/station-{number:02d}.xml"] = station_appendix(number, link)
    for name, content in pages.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    names = list(pages)
    if revision == "candidate":
        names.reverse()
    (root / "manifest.json").write_text(
        json.dumps({"documents": names, "document-names": {"handoff": "service/handoff.xml"}},
                   indent=2) + "\n",
        encoding="utf-8",
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="new directory for the three snapshots")
    parser.add_argument("--stress", action="store_true",
                        help="use 32 documents and many repeated pre-existing findings")
    args = parser.parse_args()
    args.output.mkdir()
    for revision in ("baseline", "candidate", "repaired"):
        make_snapshot(args.output / revision, revision, stress=args.stress)


if __name__ == "__main__":
    main()
