"""Run the local DocBook audit stylesheet."""
import argparse
import json
from pathlib import Path
import sys
from xml.parsers import expat

from saxonche import PySaxonApiError, PySaxonProcessor

STYLESHEET = Path(__file__).resolve().parent / "src/audit.xsl"
ROOTS = {"http://docbook.org/ns/docbook " + name for name in ("book", "article")}
MAX_BYTES = 32 * 1024 * 1024


def read_docbook(path):
    with path.open("rb") as file:
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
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
    return text


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    args = parser.parse_args()
    try:
        xml = read_docbook(args.input)
        with PySaxonProcessor(license=False) as processor:
            executable = processor.new_xslt30_processor().compile_stylesheet(
                stylesheet_file=str(STYLESHEET)
            )
            source = processor.parse_xml(xml_text=xml)
            report = executable.transform_to_string(xdm_node=source)
        result = json.loads(report)
    except (ValueError, OSError, expat.ExpatError, PySaxonApiError) as error:
        print(f"gutter: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(report + "\n")
    return int(bool(result["findings"]))


if __name__ == "__main__":
    sys.exit(main())
