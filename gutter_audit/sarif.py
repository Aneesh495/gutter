"""Adapt a source-located corpus report to SARIF without re-auditing it."""
import json
from urllib.parse import quote

SCHEMA = "https://docs.oasis-open.org/sarif/sarif/v2.1.0/errata01/os/schemas/sarif-schema-2.1.0.json"
LABELS = {
    "ambiguous-callout-area": "More than one declaration matches the callout area",
    "ambiguous-label": "More than one declaration matches the cross-reference label",
    "ambiguous-target": "More than one anchor matches the link target",
    "duplicate-anchor": "Anchor ID is declared more than once",
    "empty-callout-areas": "Callout has no area references",
    "invalid-callout-area-id": "Callout area reference is not an XML ID",
    "missing-callout-area": "Callout area was not found",
    "missing-label": "Cross-reference label was not found",
    "missing-target": "Link target was not found",
    "unlisted-document": "Link target document is not in the manifest",
    "unmapped-document-name": "Named document has no manifest binding",
    "wrong-callout-area-kind": "Referenced anchor is not a callout area element",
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


def render_sarif(report):
    """Use manifest-relative URIs and one result per native audit finding."""
    if report.get("format") != 6 or report.get("kind") != "corpus":
        raise ValueError("SARIF requires a source-located corpus audit")
    results = []
    for entry in report["documents"]:
        # The corpus has already validated each logical path. Quote individual
        # URI syntax characters rather than using a host-absolute filename.
        uri = quote(entry["path"], safe="/")
        for finding in entry["report"]["findings"]:
            rule = finding["code"]
            if rule not in RULE_INDEX:
                raise ValueError(f"SARIF has no rule descriptor for {rule!r}")
            first, *related = finding["lines"]
            result = {
                "ruleId": rule,
                "ruleIndex": RULE_INDEX[rule],
                "level": "error",
                "message": message(finding),
                "locations": [location(uri, first)],
            }
            if related:
                result["relatedLocations"] = [
                    {**location(uri, line), "id": index,
                     "message": {"text": "Another declaration of the same anchor."}}
                    for index, line in enumerate(related, 1)
                ]
            results.append(result)
    driver = {"name": "Gutter", "rules": [
        {"id": code, "shortDescription": {"text": LABELS[code]}}
        for code in RULES
    ]}
    return json.dumps({
        "$schema": SCHEMA,
        "version": "2.1.0",
        "runs": [{"tool": {"driver": driver}, "results": results}],
    }, ensure_ascii=False, indent=2)
