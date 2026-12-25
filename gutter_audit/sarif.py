"""Adapt a source-located document or corpus report to SARIF without re-auditing it."""
import json
from urllib.parse import quote

SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
LABELS = {
    "ambiguous-bibliography-target": "More than one declaration matches the bibliography reference",
    "ambiguous-callout-area": "More than one declaration matches the callout area",
    "ambiguous-callout-marker": "More than one declaration matches the shared callout marker",
    "ambiguous-footnote": "More than one declaration matches the footnote reference",
    "ambiguous-glossary-target": "More than one declaration matches the glossary reference",
    "ambiguous-index-range-start": "More than one declaration matches the index range start",
    "ambiguous-index-zone": "More than one anchor matches the index zone",
    "ambiguous-label": "More than one declaration matches the cross-reference label",
    "ambiguous-synopsis-fragment": "More than one declaration matches the command synopsis reference",
    "ambiguous-target": "More than one anchor matches the link target",
    "duplicate-anchor": "Anchor ID is declared more than once",
    "empty-callout-areas": "Callout has no area references",
    "empty-index-zones": "Index term has an empty zone list",
    "extra-index-range-end": "Index range has an additional end marker",
    "invalid-callout-area-id": "Callout area reference is not an XML ID",
    "invalid-index-zone-id": "Index zone reference is not an XML ID",
    "missing-bibliography-target": "Referenced bibliography entry was not found",
    "missing-callout-area": "Callout area was not found",
    "missing-callout-marker": "Referenced shared callout marker was not found",
    "missing-footnote": "Referenced footnote was not found",
    "missing-glossary-target": "Referenced glossary entry was not found",
    "missing-index-range-end": "Index range start has no end marker",
    "missing-index-range-start": "Index range end has no matching start",
    "missing-index-zone": "Referenced index zone was not found",
    "missing-label": "Cross-reference label was not found",
    "missing-synopsis-fragment": "Referenced command synopsis fragment was not found",
    "missing-target": "Link target was not found",
    "reversed-index-range": "Index range end precedes its start",
    "unlisted-document": "Link target document is not in the manifest",
    "unmapped-document-name": "Named document has no manifest binding",
    "wrong-bibliography-target-kind": "Referenced anchor is not a bibliography entry",
    "wrong-callout-area-kind": "Referenced anchor is not a callout area element",
    "wrong-callout-marker-kind": "Referenced anchor is not a DocBook callout marker",
    "wrong-footnote-kind": "Referenced anchor is not a footnote",
    "wrong-glossary-target-kind": "Referenced anchor is not a glossary entry",
    "wrong-index-range-start-kind": "Referenced anchor is not an index range start",
    "wrong-synopsis-fragment-kind": "Referenced anchor is not a command synopsis fragment",
}
RULES = tuple(sorted(LABELS))
RULE_INDEX = {code: index for index, code in enumerate(RULES)}


def location(uri, line):
    return {"physicalLocation": {
        "artifactLocation": {"uri": uri},
        "region": {"startLine": line},
    }}


def message(finding):
    details = []
    for label, key in (("Target", "target"), ("Document name", "target-document"),
                       ("Target path", "target-path")):
        if key in finding:
            details.append(f"{label}: {json.dumps(finding[key], ensure_ascii=False)}.")
    if "count" in finding:
        details.append(f"Declarations: {finding['count']}.")
    return {"text": " ".join([LABELS[finding["code"]] + ".", *details])}


def result_for(uri, finding, *, state=None):
    rule = finding["code"]
    lines = finding.get("lines")
    if (not isinstance(lines, list) or not lines
            or any(type(line) is not int or line <= 0 for line in lines)):
        raise ValueError("SARIF source lines must be a nonempty array of positive integers")
    if rule not in RULE_INDEX:
        raise ValueError(f"SARIF has no rule descriptor for {rule!r}")
    result = {
        "ruleId": rule,
        "ruleIndex": RULE_INDEX[rule],
        "level": "error",
        "message": message(finding),
    }
    if state is not None:
        result["baselineState"] = state
    if state == "absent":
        # A live SARIF annotation would resolve against the current checkout,
        # where this path might be different or not exist. Keep old evidence
        # in metadata deliberately separate from physical locations.
        result["properties"] = {"gutterBaselineSource": {
            "uri": uri, "lines": finding["lines"],
        }}
        return result
    first, *related = finding["lines"]
    result["locations"] = [location(uri, first)]
    if related:
        result["relatedLocations"] = [
            {**location(uri, line), "id": index,
             "message": {"text": "Another declaration of the same anchor."}}
            for index, line in enumerate(related, 1)
        ]
    return result


def document_results(detail, current_path, baseline_path=None, *, introduced_only=False):
    uri = quote(current_path, safe="/")
    if detail.get("kind") != "comparison":
        yield from (result_for(uri, finding) for finding in detail["findings"])
        return
    for finding in detail["introduced"]:
        yield result_for(uri, finding, state=finding["baseline-state"])
    if introduced_only:
        return
    for finding in detail["persisting"]:
        yield result_for(uri, finding, state=finding["baseline-state"])
    baseline_uri = quote(baseline_path if baseline_path is not None else current_path, safe="/")
    for finding in detail["resolved"]:
        yield result_for(baseline_uri, finding, state="absent")


def render_sarif(report, *, source=None, baseline_source=None, corpus_prefix=None,
                 introduced_only=False):
    """Use portable source URIs and preserve baseline states for exported findings."""
    identity = report.get("format"), report.get("kind")
    if identity in ((6, "corpus"), (7, "corpus-comparison")):
        # Paths have already been validated by the corpus reader.
        prefix = corpus_prefix + "/" if corpus_prefix is not None else ""
        results = [
            result
            for entry in report["documents"]
            for result in document_results(entry["report"], prefix + entry["path"],
                                           introduced_only=introduced_only)
        ]
    elif identity[0] == 5 and source is not None:
        results = list(document_results(report, source, baseline_source,
                                        introduced_only=introduced_only))
    else:
        raise ValueError("SARIF requires a source-located audit or comparison")
    driver = {"name": "Gutter", "rules": [
        {"id": code, "shortDescription": {"text": LABELS[code]}}
        for code in RULES
    ]}
    return json.dumps({
        "$schema": SCHEMA,
        "version": "2.1.0",
        "runs": [{"tool": {"driver": driver}, "results": results}],
    }, ensure_ascii=False, indent=2)
