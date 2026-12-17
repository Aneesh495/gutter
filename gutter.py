"""Run the local DocBook audit stylesheet."""
import argparse
import json
from pathlib import Path
import stat
import sys
from xml.parsers import expat

from saxonche import PySaxonApiError, PySaxonProcessor

STYLESHEET = Path(__file__).resolve().parent / "src/audit.xsl"
ROOTS = {"http://docbook.org/ns/docbook " + name for name in ("book", "article")}
MAX_BYTES = 32 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_DOCUMENTS = 32


def read_docbook(path, limit=MAX_BYTES, *, corpus=False):
    with path.open("rb") as file:
        data = file.read(limit + 1)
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


def document_paths(manifest):
    if not manifest.is_file():
        raise ValueError("manifest must be a regular file")
    with manifest.open("rb") as file:
        data = file.read(MAX_MANIFEST_BYTES + 1)
    if len(data) > MAX_MANIFEST_BYTES:
        raise ValueError("manifest exceeds 64 KiB")
    try:
        config = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    except RecursionError as error:
        raise ValueError("manifest is nested too deeply") from error
    if not isinstance(config, dict) or set(config) != {"documents"} or not isinstance(config["documents"], list):
        raise ValueError("manifest must contain only a documents array")
    names = config["documents"]
    if not 1 <= len(names) <= MAX_DOCUMENTS:
        raise ValueError(f"manifest must list 1 to {MAX_DOCUMENTS} documents")

    root = manifest.parent.resolve()
    paths = {}
    identities = {}
    for name in names:
        if not isinstance(name, str):
            raise ValueError("document paths must be strings")
        parts = name.split("/")
        if (not name.isprintable() or any(ch in name for ch in "\\:#?%")
                or any(part in ("", ".", "..") for part in parts)):
            raise ValueError(f"noncanonical document path {name!r}")
        if name in paths:
            raise ValueError(f"duplicate document path {name!r}")
        try:
            path = root.joinpath(*parts).resolve(strict=True)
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
    return sorted(paths.items())


def read_corpus(manifest):
    remaining = MAX_BYTES
    documents = []
    for name, path in document_paths(manifest):
        try:
            xml, size = read_docbook(path, remaining, corpus=True)
        except (ValueError, OSError, expat.ExpatError) as error:
            raise ValueError(f"document {name!r}: {error}") from error
        remaining -= size
        documents.append((name, xml))
    return documents


def read_corpus_revision(path, role):
    try:
        return read_corpus(path)
    except (ValueError, OSError, expat.ExpatError) as error:
        raise ValueError(f"{role} corpus: {error}") from error


def corpus_map(processor, documents):
    sources = {name: processor.parse_xml(xml_text=xml) for name, xml in documents}
    return sources, processor.make_map2(sources, encoding="UTF-8")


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
        sources, corpus = corpus_map(processor, documents)
        executable.set_parameter("corpus", corpus)
        for name, source in sources.items():
            executable.set_parameter("source-path", processor.make_string_value(name))
            result = json.loads(executable.transform_to_string(xdm_node=source))
            entries.append({"path": name, "report": result})
    sys.stdout.write(json.dumps({"format": 3, "kind": "corpus", "documents": entries},
                                ensure_ascii=False, indent=2) + "\n")
    return int(any(entry["report"]["findings"] for entry in entries))


def compare_corpora(current, baseline, locations):
    with PySaxonProcessor(license=False) as processor:
        executable = compile_audit(processor, locations)
        _, current_map = corpus_map(processor, current)
        _, baseline_map = corpus_map(processor, baseline)
        executable.set_parameter("corpus", current_map)
        executable.set_parameter("baseline-corpus", baseline_map)
        report = executable.call_template_returning_string("compare-corpora")
    result = json.loads(report)
    sys.stdout.write(report + "\n")
    return int(any(entry["report"]["introduced"] for entry in result["documents"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--baseline", type=Path, help="only fail for findings introduced since this manual")
    mode.add_argument("--corpus", action="store_true", help="audit the documents listed in a JSON manifest")
    parser.add_argument("--baseline-corpus", type=Path, help="compare with an older manifest (requires --corpus)")
    parser.add_argument("--locations", action="store_true", help="include exact XML element locations")
    parser.add_argument("input", type=Path, help="current DocBook manual or JSON manifest with --corpus")
    args = parser.parse_args()
    if args.baseline_corpus is not None and not args.corpus:
        parser.error("--baseline-corpus requires --corpus")
    try:
        if args.baseline_corpus is not None:
            current = read_corpus_revision(args.input, "current")
            baseline = read_corpus_revision(args.baseline_corpus, "baseline")
            return compare_corpora(current, baseline, args.locations)
        if args.corpus:
            return audit_corpus(read_corpus(args.input), args.locations)
        xml = read_revision(args.input, "current")
        baseline = read_revision(args.baseline, "baseline") if args.baseline is not None else None
        with PySaxonProcessor(license=False) as processor:
            executable = compile_audit(processor, args.locations)
            source = processor.parse_xml(xml_text=xml)
            if baseline is not None:
                executable.set_parameter("baseline", processor.parse_xml(xml_text=baseline))
            report = executable.transform_to_string(xdm_node=source)
        result = json.loads(report)
    except (ValueError, OSError, expat.ExpatError, PySaxonApiError) as error:
        print(f"gutter: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(report + "\n")
    return int(bool(result["introduced" if args.baseline is not None else "findings"]))


if __name__ == "__main__":
    sys.exit(main())
