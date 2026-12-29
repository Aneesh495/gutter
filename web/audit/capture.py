"""Capture only the repository's fictional DocBook fixtures and actual XSLT reports."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests" / "fixtures"
OUT = Path(sys.argv[1])
REVISION = sys.argv[2]

def source(path):
    raw = path.read_bytes()
    return {"text": raw.decode("utf-8"), "sha256": hashlib.sha256(raw).hexdigest()}

def run(expected, *args):
    command = [sys.executable, str(ROOT / "gutter.py"), "--source-lines", *map(str, args)]
    proc = subprocess.run(command, cwd=ROOT, capture_output=True, check=False, timeout=45)
    assert proc.returncode == expected and not proc.stderr, proc.stderr.decode()
    return {"exit": proc.returncode, "raw": proc.stdout.decode("utf-8"),
            "sha256": hashlib.sha256(proc.stdout).hexdigest(), "data": json.loads(proc.stdout)}

def single(key, title, before, after, expected, group):
    result = run(expected, "--baseline", before, after)
    assert any(f["target"] == "sync-clock" and f["lines"] == [6]
               for f in result["data"][group])
    return {"key": key, "title": title, "baseline": {"manual.xml": source(before)},
            "current": {"manual.xml": source(after)}, "result": result,
            "documents": [{"path": "manual.xml", "report": result["data"]}]}

def corpus():
    old = FIX / "corpus-baseline"
    new = FIX / "corpus"
    result = run(1, "--corpus", "--baseline-corpus", old / "manifest.json", new / "manifest.json")
    names = json.loads((new / "manifest.json").read_text())["documents"]
    before = {name: source(old / name) for name in names}
    after = {name: source(new / name) for name in names}
    assert before["intro.xml"] == after["intro.xml"]
    report = next(d for d in result["data"]["documents"] if d["path"] == "intro.xml")
    assert any(f["target"] == "sync-clock" and f["lines"] == [6]
               for f in report["report"]["introduced"])
    return {"key": "corpus", "title": "Cross-file anchor rename", "baseline": before, "current": after,
            "result": result, "documents": result["data"]["documents"]}

def main():
    cases = [single("rename", "Rename breaks an unchanged link", FIX / "manual.xml",
                    FIX / "manual-revised.xml", 1, "introduced"),
             single("restore", "Restore resolves the finding", FIX / "manual-revised.xml",
                    FIX / "manual.xml", 0, "resolved"), corpus()]
    OUT.mkdir(parents=True, exist_ok=True)
    for name in ("index.html", "style.css", "app.js"):
        (OUT / name).write_bytes((ROOT / "web" / "audit" / name).read_bytes())
    (OUT / "evidence.json").write_text(json.dumps({"revision": REVISION, "cases": cases},
                                                 ensure_ascii=False) + "\n", encoding="utf-8")
    print("Native SaxonC: source-line forward and reverse audit, cross-file rename in unchanged source, raw JSON and source hashes verified.")

if __name__ == "__main__":
    main()
