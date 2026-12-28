"""Run the local DocBook audit stylesheet."""
import argparse
from bisect import bisect_left
from collections import Counter
import json
from hashlib import sha256
import os
from pathlib import Path
import stat
import sys
from tempfile import NamedTemporaryFile
from xml.parsers import expat

from saxonche import PySaxonApiError, PySaxonProcessor

from .sarif import render_sarif

STYLESHEET = Path(__file__).resolve().with_name("audit.xsl")
ROOTS = {"http://docbook.org/ns/docbook " + name for name in ("book", "article")}
MAX_BYTES = 32 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_GRAPH_RECEIPT_BYTES = 128 * 1024 * 1024
MAX_DOCUMENTS = 32
MAX_DOCUMENT_NAMES = 128
MAX_DOCUMENT_NAME_LENGTH = 1024
SUMMARY_LIMIT = 8


def read_regular_file(path, limit):
    # Nonblocking open avoids hanging on a FIFO, then validate the same
    # descriptor that will be read. Regular files ignore O_NONBLOCK.
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("input must be a regular file")
        with os.fdopen(fd, "rb", closefd=False) as file:
            return file.read(limit + 1)
    finally:
        os.close(fd)


def read_docbook(path, limit=MAX_BYTES, *, corpus=False):
    data = read_regular_file(path, limit)
    if len(data) > limit:
        if corpus:
            raise ValueError("combined document input exceeds 32 MiB")
        raise ValueError("input exceeds 32 MiB")
    text = data.decode("utf-8-sig")
    parser = expat.ParserCreate(encoding="UTF-8", namespace_separator=" ")
    root = None

    def no_doctype(*_):
        raise ValueError("DOCTYPE declarations are not accepted")

    def first_element(name, _attributes):
        nonlocal root
        if root is None:
            root = name
            if root not in ROOTS:
                raise ValueError("expected a DocBook 5 book or article")

    def utf8_only(_version, encoding, _standalone):
        if encoding is not None and encoding.casefold() not in ("utf-8", "utf8"):
            raise ValueError("input must declare UTF-8 or omit the encoding")

    parser.XmlDeclHandler = utf8_only
    parser.StartElementHandler = first_element
    parser.StartDoctypeDeclHandler = no_doctype
    parser.Parse(text, True)
    return text, len(data)


def read_revision(path, role):
    try:
        return read_docbook(path)[0]
    except (ValueError, OSError, expat.ExpatError) as error:
        raise ValueError(f"{role} input: {error}") from error


def unique_fields(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate manifest field {key!r}")
        result[key] = value
    return result


def document_names(config, paths):
    if "document-names" not in config:
        return {}
    names = config["document-names"]
    if not isinstance(names, dict):
        raise ValueError("document-names must be an object mapping names to listed paths")
    if not 1 <= len(names) <= MAX_DOCUMENT_NAMES:
        raise ValueError(f"document-names must list 1 to {MAX_DOCUMENT_NAMES} names")
    for name, target in names.items():
        if (not 1 <= len(name) <= MAX_DOCUMENT_NAME_LENGTH or "#" in name
                or not all("!" <= char <= "~" for char in name)):
            raise ValueError(f"invalid document name {name!r}")
        if not isinstance(target, str) or target not in paths:
            raise ValueError(f"document name {name!r} must name a listed document path")
    return names


def canonical_relative_path(name):
    return (name.isprintable()
            and not any(ch in name for ch in "\\:#?%")
            and not any(part in ("", ".", "..") for part in name.split("/")))


def document_paths(manifest):
    if not manifest.is_file():
        raise ValueError("manifest must be a regular file")
    data = read_regular_file(manifest, MAX_MANIFEST_BYTES)
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest exceeds 64 KiB")
    try:
        config = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    except RecursionError as error:
        raise ValueError("manifest is nested too deeply") from error
    if (not isinstance(config, dict) or set(config) - {"documents", "document-names"}
            or not isinstance(config.get("documents"), list)):
        raise ValueError("manifest must contain only a documents array and optional document-names")
    names = config["documents"]
    if not 1 <= len(names) <= MAX_DOCUMENTS:
        raise ValueError(f"manifest must list 1 to {MAX_DOCUMENTS} documents")

    root = manifest.parent.resolve()
    paths = {}
    identities = {}
    for name in names:
        if not isinstance(name, str):
            raise ValueError("document paths must be strings")
        if not canonical_relative_path(name):
            raise ValueError(f"noncanonical document path {name!r}")
        if name in paths:
            raise ValueError(f"duplicate document path {name!r}")
        try:
            path = root.joinpath(*name.split("/")).resolve(strict=True)
            if not path.is_relative_to(root):
                raise ValueError("resolves outside the manifest directory")
            info = path.stat()
            if not stat.S_ISREG(info.st_mode):
                raise ValueError("not a regular file")
        except (OSError, RuntimeError, ValueError) as error:
            raise ValueError(f"document {name!r}: {error}") from error
        identity = info.st_dev, info.st_ino
        if identity in identities:
            raise ValueError(f"document {name!r} names the same file as {identities[identity]!r}")
        identities[identity] = name
        paths[name] = path
    return sorted(paths.items()), document_names(config, paths)


def read_corpus(manifest):
    remaining = MAX_BYTES
    documents = []
    paths, names = document_paths(manifest)
    for name, path in paths:
        try:
            xml, size = read_docbook(path, remaining, corpus=True)
        except (ValueError, OSError, expat.ExpatError) as error:
            raise ValueError(f"document {name!r}: {error}") from error
        remaining -= size
        documents.append((name, xml))
    return documents, names


def read_corpus_revision(path, role):
    try:
        return read_corpus(path)
    except (ValueError, OSError, expat.ExpatError) as error:
        raise ValueError(f"{role} corpus: {error}") from error


def bind_corpus(processor, executable, revision, *, prefix=""):
    documents, names = revision
    sources = {path: processor.parse_xml(xml_text=xml) for path, xml in documents}
    executable.set_parameter(prefix + "corpus", processor.make_map2(sources, encoding="UTF-8"))
    if names:
        paths = {name: processor.make_string_value(path) for name, path in names.items()}
        executable.set_parameter(
            prefix + "document-names", processor.make_map2(paths, encoding="UTF-8"))
    return sources


def compile_audit(processor, locations):
    executable = processor.new_xslt30_processor().compile_stylesheet(
        stylesheet_file=str(STYLESHEET)
    )
    if locations:
        executable.set_parameter("include-locations", processor.make_boolean_value(True))
    return executable


def audit_corpus(documents, locations):
    entries = []
    with PySaxonProcessor(license=False) as processor:
        executable = compile_audit(processor, locations)
        sources = bind_corpus(processor, executable, documents)
        for name, source in sources.items():
            executable.set_parameter("source-path", processor.make_string_value(name))
            result = json.loads(executable.transform_to_string(xdm_node=source))
            entries.append({"path": name, "report": result})
    result = {"format": 3, "kind": "corpus", "documents": entries}
    return json.dumps(result, ensure_ascii=False, indent=2), result


def dependency_graph(documents, baseline=None, rename=None, *, plan=False, review=None, cover=False, components=False):
    with PySaxonProcessor(license=False) as processor:
        executable = compile_audit(processor, False)
        bind_corpus(processor, executable, documents)
        if review is not None:
            executable.set_parameter("review-paths-json", processor.make_string_value(json.dumps(review)))
            rendered = executable.call_template_returning_string("review-scope")
            result = json.loads(rendered)
            if result["kind"] == "invalid-review-scope":
                raise ValueError(result["reason"])
            return rendered
        if rename is not None:
            for key, value in zip(("rename-document", "rename-old", "rename-new"), rename):
                executable.set_parameter(key, processor.make_string_value(value))
            executable.set_parameter("include-locations", processor.make_boolean_value(True))
            executable.set_parameter("plan-rename", processor.make_boolean_value(plan))
            rendered = executable.call_template_returning_string("preview-anchor-rename")
            result = json.loads(rendered)
            if result["kind"] == "invalid-anchor-rename":
                raise ValueError(result["reason"])
            return rendered
        if baseline is not None:
            bind_corpus(processor, executable, baseline, prefix="baseline-")
            return executable.call_template_returning_string("compare-component-plans" if components else "compare-dependency-graphs")
        if components:
            return executable.call_template_returning_string("component-plan")
        return executable.call_template_returning_string("dependency-reachability-cover" if cover else "dependency-graph")


def canonical_json(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")


def graph_input_identity(revision):
    if revision is None:
        return None
    documents, names = revision
    # Hash the exact validated text passed to Saxon (the input reader removes
    # an optional UTF-8 BOM). Do not reopen manifest paths or hash unrelated files.
    return {
        "documents": [
            {"path": path, "utf8-sha256": sha256(xml.encode("utf-8")).hexdigest()}
            for path, xml in sorted(documents)
        ],
        "document-names": names,
    }


def graph_receipt(current, baseline, rendered, *, operation=None):
    envelope = {
        "format": 1,
        "kind": "gutter-graph-receipt",
        "stylesheet-sha256": sha256(STYLESHEET.read_bytes()).hexdigest(),
        "current": graph_input_identity(current),
        "baseline": graph_input_identity(baseline),
        "report": json.loads(rendered),
    }
    if operation is not None:
        envelope["kind"] = "gutter-graph-analysis-receipt"
        envelope["operation"] = operation
    receipt = canonical_json(envelope)
    if len(receipt) > MAX_GRAPH_RECEIPT_BYTES:
        raise ValueError("graph receipt exceeds 128 MiB")
    return receipt


def compare_corpora(current, baseline, locations, *, baseline_state=False):
    with PySaxonProcessor(license=False) as processor:
        executable = compile_audit(processor, locations)
        if baseline_state:
            executable.set_parameter("include-baseline-state", processor.make_boolean_value(True))
        bind_corpus(processor, executable, current)
        bind_corpus(processor, executable, baseline, prefix="baseline-")
        report = executable.call_template_returning_string("compare-corpora")
    return report, json.loads(report)


def audit_document(current, baseline, locations, *, baseline_state=False):
    with PySaxonProcessor(license=False) as processor:
        executable = compile_audit(processor, locations)
        source = processor.parse_xml(xml_text=current)
        if baseline is not None:
            executable.set_parameter("baseline", processor.parse_xml(xml_text=baseline))
            if baseline_state:
                executable.set_parameter("include-baseline-state", processor.make_boolean_value(True))
        report = executable.transform_to_string(xdm_node=source)
    return report, json.loads(report)


def find_source_lines(xml, requested):
    """Resolve only emitted XPaths, replaying the already validated buffer."""
    if not requested:
        return {}
    ordered = sorted(requested)
    parser = expat.ParserCreate(encoding="UTF-8", namespace_separator=" ")
    lines = {}
    path = ""
    frames = [(0, Counter())]
    skipped_depth = 0

    def has_prefix(prefix):
        i = bisect_left(ordered, prefix)
        return i < len(ordered) and ordered[i].startswith(prefix)

    def start(name, _):
        nonlocal path, skipped_depth
        if skipped_depth:
            skipped_depth += 1
            return
        uri, _, local = name.rpartition(" ")
        stem = f"{path}/Q{{{uri}}}{local}["
        if not has_prefix(stem):
            skipped_depth = 1
            return
        siblings = frames[-1][1]
        siblings[name] += 1
        candidate = f"{stem}{siblings[name]}]"
        if candidate in requested:
            lines[candidate] = parser.CurrentLineNumber
        if has_prefix(candidate + "/"):
            frames.append((len(path), Counter()))
            path = candidate
        else:
            skipped_depth = 1

    def end(_):
        nonlocal path, skipped_depth
        if skipped_depth:
            skipped_depth -= 1
        else:
            length, _siblings = frames.pop()
            path = path[:length]

    parser.StartElementHandler = start
    parser.EndElementHandler = end
    parser.Parse(xml, True)
    if len(lines) != len(requested):
        raise ValueError("could not resolve every finding to a source line")
    return lines


def add_source_lines(result, current, baseline):
    def annotate(findings, xml):
        if not findings:
            return
        if xml is None:
            raise ValueError("could not find the source revision for a finding")
        lines = find_source_lines(
            xml, {path for finding in findings for path in finding["locations"]})
        for finding in findings:
            finding["lines"] = [lines[path] for path in finding["locations"]]

    if result.get("kind") == "comparison":
        annotate(result["introduced"] + result["persisting"], current)
        annotate(result["resolved"], baseline)
    else:
        annotate(result["findings"], current)
    result["format"] = 5


def add_corpus_source_lines(result, current, baseline):
    current_files = dict(current[0])
    old_files = dict(baseline[0]) if baseline is not None else {}
    for entry in result["documents"]:
        path = entry["path"]
        try:
            add_source_lines(entry["report"], current_files.get(path), old_files.get(path))
        except ValueError as error:
            raise ValueError(f"document {path!r}: {error}") from error
    result["format"] = 7 if baseline is not None else 6


def finding_label(count):
    return f"{count} finding" if count == 1 else f"{count} findings"


def emit_report(rendered, result, input_name, summary, *, sarif=False):
    comparison = result.get("kind") in ("comparison", "corpus-comparison")
    key = "introduced" if comparison else "findings"
    entries = result.get("documents", [{"path": input_name, "report": result}])
    affected = [(entry["path"], entry["report"][key])
                for entry in entries if entry["report"][key]]
    sys.stdout.write(rendered + "\n")
    if summary:
        active_count = sum(len(findings) for _, findings in affected)
        if comparison:
            persisting = sum(len(entry["report"]["persisting"]) for entry in entries)
            resolved = sum(len(entry["report"]["resolved"]) for entry in entries)
            detail = f"{active_count} introduced, {persisting} persisting, {resolved} resolved"
        else:
            detail = finding_label(active_count)
        print(f"gutter: {detail}; {len(affected)} of {len(entries)} documents affected", file=sys.stderr)
        for path, findings in affected[:SUMMARY_LIMIT]:
            count = len(findings)
            detail = f"{count} introduced" if comparison else finding_label(count)
            codes = Counter(finding["code"] for finding in findings)
            breakdown = ", ".join(f"{code}: {codes[code]}" for code in sorted(codes))
            earliest = min((line for finding in findings for line in finding.get("lines", ())),
                           default=None)
            hint = f"; first at line {earliest}" if earliest is not None else ""
            print(f"  {json.dumps(path)}: {detail} ({breakdown}){hint}", file=sys.stderr)
        if len(affected) > SUMMARY_LIMIT:
            hidden = len(affected) - SUMMARY_LIMIT
            noun = "document" if hidden == 1 else "documents"
            output = "SARIF" if sarif else "JSON"
            print(f"  {hidden} more affected {noun}; see {output} for details", file=sys.stderr)
    return int(bool(affected))


def write_sarif_sidecar(path, rendered):
    """Publish a complete file without replacing an existing destination."""
    staged = None
    try:
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                dir=path.parent, prefix=".gutter-", delete=False) as handle:
            staged = Path(handle.name)
            handle.write(rendered + "\n")
        os.link(staged, path)
    except FileExistsError as error:
        raise ValueError(f"SARIF output {str(path)!r} already exists") from error
    except OSError as error:
        raise ValueError(f"could not save SARIF output {str(path)!r}: {error.strerror}") from error
    finally:
        if staged is not None:
            staged.unlink()


def remove_sarif_state(result):
    """Keep the native format unchanged after the SARIF adapter has read it."""
    details = (entry["report"] for entry in result["documents"]) if "documents" in result else (result,)
    for detail in details:
        if detail.get("kind") == "comparison":
            for group in ("introduced", "persisting"):
                for finding in detail[group]:
                    finding.pop("baseline-state", None)


def portable_source_name(path):
    """Report a CI-relative path without revealing external absolute paths."""
    normalized = Path(os.path.abspath(path))
    cwd = Path.cwd()
    if normalized.is_relative_to(cwd):
        return normalized.relative_to(cwd).as_posix()
    # Some platforms expose the working directory under a second filesystem
    # name (for example /var and /private/var on macOS).
    try:
        resolved, resolved_cwd = normalized.resolve(), cwd.resolve()
    except (OSError, RuntimeError):
        return normalized.name
    if resolved.is_relative_to(resolved_cwd):
        return resolved.relative_to(resolved_cwd).as_posix()
    return normalized.name


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--baseline", type=Path, help="only fail for findings introduced since this manual")
    mode.add_argument("--corpus", action="store_true", help="audit the documents listed in a JSON manifest")
    parser.add_argument("--graph", action="store_true", help="emit native corpus navigation and dependency graph")
    graph_receipts = parser.add_mutually_exclusive_group()
    graph_receipts.add_argument("--component-plan", action="store_true",
                                help="emit dependency-first review waves grouped by mutually reachable documents")
    graph_receipts.add_argument("--reachability-cover", action="store_true",
                                help="emit a derived acyclic reachability cover, not actual link edits")
    graph_receipts.add_argument("--preview-anchor-rename", nargs=3, metavar=("DOC", "OLD", "NEW"),
                                help="preview audit/graph changes from one hypothetical DocBook ID rename")
    graph_receipts.add_argument("--plan-anchor-rename", nargs=3, metavar=("DOC", "OLD", "NEW"),
                                help="plan resolved reference rewrites and verify in-memory audit delta")
    graph_receipts.add_argument("--review-document", action="append", metavar="DOC",
                                help="plan conservative upstream review scope; repeat for changed documents")
    graph_receipts.add_argument("--graph-receipt", action="store_true",
                                help="emit a canonical graph receipt bound to inputs and stylesheet")
    graph_receipts.add_argument("--verify-graph-receipt", type=Path,
                                help="recompute and verify exact receipt bytes from explicitly supplied manifests")
    analysis_receipts = parser.add_mutually_exclusive_group()
    analysis_receipts.add_argument("--analysis-receipt", action="store_true",
                                   help="bind exact what-if or review-scope analysis to a replayable receipt")
    analysis_receipts.add_argument("--verify-analysis-receipt", type=Path,
                                   help="recompute exact what-if or review-scope receipt from explicit inputs")
    parser.add_argument("--baseline-corpus", type=Path, help="compare with an older manifest (requires --corpus)")
    parser.add_argument("--locations", action="store_true", help="include exact XML element locations")
    parser.add_argument("--source-lines", action="store_true",
                        help="include exact element paths and 1-based source lines")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--sarif", action="store_true", help="emit SARIF 2.1.0 for an audit or comparison")
    output.add_argument("--sarif-out", type=Path,
                        help="save a new SARIF file while emitting line-aware JSON to stdout")
    parser.add_argument("--sarif-prefix", metavar="DIR",
                        help="prefix corpus SARIF source paths with a repository-relative directory")
    parser.add_argument("--sarif-path", metavar="FILE",
                        help="use a repository-relative SARIF path for a standalone manual")
    parser.add_argument("--sarif-introduced-only", action="store_true",
                        help="export only baseline gate failures in SARIF")
    parser.add_argument("--summary", action="store_true", help="also print a short CI summary to stderr")
    parser.add_argument("input", type=Path, help="current DocBook manual or JSON manifest with --corpus")
    args = parser.parse_args()
    if args.baseline_corpus is not None and not args.corpus:
        parser.error("--baseline-corpus requires --corpus")
    if args.sarif and (args.locations or args.source_lines):
        parser.error("--sarif supplies its own source locations")
    wants_sarif = args.sarif or args.sarif_out is not None
    if args.sarif_introduced_only and (
        not wants_sarif or (args.baseline is None and args.baseline_corpus is None)
    ):
        parser.error("--sarif-introduced-only requires a baseline comparison and either --sarif or --sarif-out")
    sarif_prefix = args.sarif_prefix
    if sarif_prefix is not None:
        if not (args.corpus and wants_sarif):
            parser.error("--sarif-prefix requires --corpus and either --sarif or --sarif-out")
        if not canonical_relative_path(sarif_prefix):
            parser.error("--sarif-prefix must be a canonical relative directory")
    sarif_path = args.sarif_path
    if sarif_path is not None:
        if args.corpus or not wants_sarif:
            parser.error("--sarif-path requires a standalone manual and either --sarif or --sarif-out")
        if not canonical_relative_path(sarif_path):
            parser.error("--sarif-path must be a canonical relative file path")
    source_lines = args.source_lines or wants_sarif
    locations = args.locations or source_lines
    analysis = args.analysis_receipt or args.verify_analysis_receipt is not None
    if analysis and not (args.graph and (args.preview_anchor_rename or args.plan_anchor_rename or args.review_document or args.component_plan)):
        parser.error("analysis receipts require a graph what-if, review-scope or component-plan operation")
    if args.reachability_cover and (not args.graph or args.baseline_corpus is not None):
        parser.error("--reachability-cover requires --graph without a baseline")
    if args.component_plan and not args.graph:
        parser.error("--component-plan requires --graph")
    if (args.graph_receipt or args.verify_graph_receipt is not None or args.preview_anchor_rename or args.plan_anchor_rename or args.review_document) and not args.graph:
        parser.error("graph receipt options require --graph")
    if args.graph:
        if (args.preview_anchor_rename or args.plan_anchor_rename or args.review_document) and args.baseline_corpus:
            parser.error("what-if and review-scope commands cannot combine with --baseline-corpus")
        if not args.corpus or args.locations or args.source_lines or wants_sarif or args.summary:
            parser.error("--graph requires a corpus and cannot combine with audit output options")
        try:
            current = read_corpus_revision(args.input, "current")
            baseline = (read_corpus_revision(args.baseline_corpus, "baseline")
                        if args.baseline_corpus is not None else None)
            rendered = dependency_graph(current, baseline, args.preview_anchor_rename or args.plan_anchor_rename,
                                        plan=args.plan_anchor_rename is not None, review=args.review_document,
                                        cover=args.reachability_cover, components=args.component_plan)
            if args.graph_receipt or args.verify_graph_receipt is not None or analysis:
                operation = None
                if analysis and args.component_plan:
                    operation = {"kind": "component-plan-comparison" if baseline is not None else "component-plan"}
                elif analysis:
                    operation = ({"kind": "review-scope", "documents": sorted(args.review_document)}
                                 if args.review_document is not None else
                                 {"kind": "anchor-rename-plan" if args.plan_anchor_rename else "anchor-rename-preview",
                                  "rename": args.plan_anchor_rename or args.preview_anchor_rename})
                receipt = graph_receipt(current, baseline, rendered, operation=operation)
                verify_path = args.verify_analysis_receipt or args.verify_graph_receipt
                if verify_path is not None:
                    supplied = read_regular_file(verify_path, MAX_GRAPH_RECEIPT_BYTES)
                    if len(supplied) > MAX_GRAPH_RECEIPT_BYTES:
                        raise ValueError("graph receipt exceeds 128 MiB")
                    if supplied != receipt:
                        raise ValueError("graph receipt does not match current inputs, stylesheet and report")
                    sys.stdout.buffer.write(canonical_json({
                        "kind": "graph-replay", "verified": True,
                        "receipt-sha256": sha256(receipt).hexdigest(),
                    }))
                else:
                    sys.stdout.buffer.write(receipt)
            else:
                print(rendered)
            return 0
        except (ValueError, OSError, expat.ExpatError, PySaxonApiError) as error:
            print(f"gutter: {error}", file=sys.stderr)
            return 2
    try:
        if args.corpus:
            if args.baseline_corpus is not None:
                current = read_corpus_revision(args.input, "current")
                baseline = read_corpus_revision(args.baseline_corpus, "baseline")
                report, result = compare_corpora(
                    current, baseline, locations, baseline_state=wants_sarif)
            else:
                current = read_corpus(args.input)
                baseline = None
                report, result = audit_corpus(current, locations)
            if source_lines:
                add_corpus_source_lines(result, current, baseline)
        else:
            current = read_revision(args.input, "current")
            baseline = read_revision(args.baseline, "baseline") if args.baseline is not None else None
            report, result = audit_document(current, baseline, locations, baseline_state=wants_sarif)
            if source_lines:
                add_source_lines(result, current, baseline)
        if wants_sarif:
            source = None if args.corpus else (sarif_path or portable_source_name(args.input))
            baseline_source = ((sarif_path or portable_source_name(args.baseline))
                               if args.baseline is not None else None)
            sarif_report = render_sarif(
                result, source=source, baseline_source=baseline_source, corpus_prefix=sarif_prefix,
                introduced_only=args.sarif_introduced_only,
            )
            if args.sarif:
                report = sarif_report
            else:
                remove_sarif_state(result)
                report = json.dumps(result, ensure_ascii=False, indent=2)
                write_sarif_sidecar(args.sarif_out, sarif_report)
        elif args.source_lines:
            report = json.dumps(result, ensure_ascii=False, indent=2)
    except (ValueError, OSError, expat.ExpatError, PySaxonApiError) as error:
        print(f"gutter: {error}", file=sys.stderr)
        return 2
    return emit_report(report, result, args.input.name, args.summary, sarif=args.sarif)
