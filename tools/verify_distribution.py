"""Build from an sdist and compare an offline-installed CLI with the checkout."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tarfile import open as open_tar
import tempfile
import venv
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def run(args, cwd, env, *, check=True):
    return subprocess.run(
        [str(arg) for arg in args],
        cwd=cwd,
        env=env,
        capture_output=True,
        check=check,
        timeout=120,
    )


def unpack_release_tests(sdist, destination):
    """Use the fixtures and release example the source archive actually ships."""
    archive_root = sdist.name.removesuffix(".tar.gz")
    required = {
        "examples/revision-gate/run.sh",
        "examples/revision-gate/make_manual.py",
        "tests/test_revision_gate.py",
    }
    required.update(
        path.relative_to(ROOT).as_posix()
        for path in FIXTURES.rglob("*")
        if path.is_file() and path.suffix in {".json", ".xml"}
    )
    with open_tar(sdist, "r:gz") as archive:
        names = {member.name for member in archive.getmembers() if member.isfile()}
        missing = sorted(path for path in required if f"{archive_root}/{path}" not in names)
        if missing:
            raise AssertionError(f"source archive is missing release test files: {', '.join(missing)}")
        archive.extractall(destination, filter="data")
    extracted = destination / archive_root
    for path in sorted(required):
        if (extracted / path).read_bytes() != (ROOT / path).read_bytes():
            raise AssertionError(f"source archive contains the wrong release test file: {path}")
    return extracted


def verify(wheelhouse):
    env = {
        key: value for key, value in os.environ.items()
        if key.upper() not in {"PYTHONPATH", "PYTHONHOME"}
        and not key.upper().startswith("PIP_")
    }
    env.update(
        PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1", PYTHONNOUSERSITE="1",
    )
    with tempfile.TemporaryDirectory(prefix="gutter-dist-") as directory:
        work = Path(directory)
        source = work / "source"
        shutil.copytree(
            ROOT, source,
            ignore=shutil.ignore_patterns(
                ".git", ".venv", "__pycache__", "*.egg-info", "dist", "build", "wheelhouse",
            ),
        )
        distributions = work / "distribution"
        distributions.mkdir()
        run(
            [sys.executable, "-c",
             "from setuptools.build_meta import build_sdist; import sys; build_sdist(sys.argv[1])",
             distributions],
            source, env,
        )
        sdist, = distributions.glob("*.tar.gz")
        packaged = unpack_release_tests(sdist, work / "unpacked")
        run(
            [sys.executable, "-m", "pip", "wheel", "--no-index", "--no-build-isolation",
             "--no-deps", "--wheel-dir", distributions, sdist],
            work, env,
        )
        wheel, = distributions.glob("*.whl")
        with ZipFile(wheel) as archive:
            stylesheet_path = "gutter_audit/audit.xsl"
            if stylesheet_path not in archive.namelist():
                raise AssertionError("the wheel is missing its audit stylesheet")
            stylesheet = archive.read(stylesheet_path)
            if stylesheet != (ROOT / stylesheet_path).read_bytes():
                raise AssertionError("the wheel contains the wrong audit stylesheet")

        venv.EnvBuilder(with_pip=True).create(work / "installed")
        scripts = work / "installed" / ("Scripts" if os.name == "nt" else "bin")
        python = scripts / ("python.exe" if os.name == "nt" else "python")
        command = scripts / ("gutter.exe" if os.name == "nt" else "gutter")
        run(
            [python, "-m", "pip", "install", "--no-index", "--find-links", wheelhouse, wheel],
            work, env,
        )
        shutil.copytree(packaged / "tests" / "fixtures", work / "fixtures")
        bibliography = work / "fixtures" / "bibliography-links.xml"
        bibliography.with_name("bibliography-renamed.xml").write_text(
            bibliography.read_text(encoding="utf-8").replace(
                'xml:id="control"', 'xml:id="controls"'),
            encoding="utf-8",
        )
        zones = work / "fixtures" / "index-zones.xml"
        zones.with_name("index-zones-renamed.xml").write_text(
            zones.read_text(encoding="utf-8").replace('xml:id="warm"', 'xml:id="running"'),
            encoding="utf-8",
        )
        labels = work / "fixtures" / "link-label.xml"
        labels.with_name("link-label-renamed.xml").write_text(
            labels.read_text(encoding="utf-8").replace(
                'xml:id="relay-caption"', 'xml:id="new-caption"'),
            encoding="utf-8",
        )
        terms = work / "fixtures" / "inline-glossary-links.xml"
        terms.with_name("inline-glossary-renamed.xml").write_text(
            terms.read_text(encoding="utf-8").replace(
                'xml:id="thermal"', 'xml:id="heat-cap"'),
            encoding="utf-8",
        )
        synopsis = work / "fixtures" / "synopsis-fragments.xml"
        synopsis.with_name("synopsis-renamed.xml").write_text(
            synopsis.read_text(encoding="utf-8").replace(
                'xml:id="retry-options"', 'xml:id="retries"'),
            encoding="utf-8",
        )
        callouts = work / "fixtures" / "shared-callouts.xml"
        callouts.with_name("shared-callouts-renamed.xml").write_text(
            callouts.read_text(encoding="utf-8").replace(
                'xml:id="restart-marker"', 'xml:id="relay-marker"').replace(
                'arearefs="restart-marker"', 'arearefs="relay-marker"'),
            encoding="utf-8",
        )
        callouts.with_name("shared-callouts-padded.xml").write_text(
            callouts.read_text(encoding="utf-8").replace(
                'linkend="restart-marker"', 'linkend=" &#x9;restart-marker "'),
            encoding="utf-8",
        )
        # Neither invocation depends on cwd being a checkout. The console
        # command is exercised with no inherited import path.
        cases = (
            (("--graph", "--corpus", "--component-plan", "fixtures/corpus/manifest.json"), 0),
            (("--graph", "--corpus", "--component-plan", "--baseline-corpus",
              "fixtures/corpus-baseline/manifest.json", "fixtures/corpus/manifest.json"), 0),
            (("--graph", "--corpus", "--review-document", "chapters/setup.xml",
              "fixtures/corpus/manifest.json"), 0),
            (("--graph", "--corpus", "--plan-anchor-rename", "chapters/setup.xml",
              "sync-clock", "clock", "fixtures/corpus-baseline/manifest.json"), 0),
            (("--graph", "--corpus", "--preview-anchor-rename", "chapters/setup.xml",
              "sync-clock", "clock", "fixtures/corpus-baseline/manifest.json"), 0),
            (("--graph", "--corpus", "fixtures/corpus/manifest.json"), 0),
            (("--graph", "--corpus", "fixtures/corpus-named/manifest.json"), 0),
            (("--graph", "--corpus", "--baseline-corpus",
              "fixtures/corpus-baseline/manifest.json", "fixtures/corpus/manifest.json"), 0),
            (("fixtures/manual.xml",), 0),
            (("--source-lines", "fixtures/shared-callouts.xml"), 0),
            (("--source-lines", "fixtures/shared-callouts-padded.xml"), 0),
            (("--sarif", "--baseline", "fixtures/shared-callouts.xml",
              "fixtures/shared-callouts-renamed.xml"), 1),
            (("--source-lines", "fixtures/synopsis-fragments.xml"), 0),
            (("--sarif", "--baseline", "fixtures/synopsis-fragments.xml",
              "fixtures/synopsis-renamed.xml"), 1),
            (("--source-lines", "fixtures/inline-glossary-links.xml"), 0),
            (("--sarif", "--baseline", "fixtures/inline-glossary-links.xml",
              "fixtures/inline-glossary-renamed.xml"), 1),
            (("--baseline", "fixtures/manual.xml", "fixtures/manual.xml"), 0),
            (("--locations", "--baseline", "fixtures/manual.xml", "fixtures/manual-revised.xml"), 1),
            (("--sarif", "--sarif-path", "docs & notes/manual.xml", "--baseline",
              "fixtures/manual.xml", "fixtures/manual-revised.xml"), 1),
            (("--source-lines", "fixtures/manual.xml"), 0),
            (("--summary", "--source-lines", "--baseline",
              "fixtures/manual.xml", "fixtures/manual-revised.xml"), 1),
            (("--locations", "--corpus", "fixtures/corpus/manifest.json"), 1),
            (("--source-lines", "--corpus", "fixtures/corpus/manifest.json"), 1),
            (("--summary", "--sarif", "--corpus", "fixtures/corpus/manifest.json"), 1),
            (("--sarif", "--corpus", "--sarif-prefix", "docs & notes/manual",
              "--baseline-corpus", "fixtures/corpus-baseline/manifest.json",
              "fixtures/corpus/manifest.json"), 1),
            # Exercise an input error after parsing; usage text intentionally
            # names the different checkout and installed entry points.
            (("--sarif", "--corpus", "fixtures/nonexistent.json"), 2),
            (("--summary", "--locations", "--corpus", "--baseline-corpus",
              "fixtures/corpus-baseline/manifest.json", "fixtures/corpus/manifest.json"), 1),
            (("--summary", "--source-lines", "--corpus", "--baseline-corpus",
              "fixtures/corpus-baseline/manifest.json", "fixtures/corpus/manifest.json"), 1),
            (("--summary", "--sarif", "--corpus", "--baseline-corpus",
              "fixtures/corpus-baseline/manifest.json", "fixtures/corpus/manifest.json"), 1),
            (("--summary", "--sarif", "--corpus", "--baseline-corpus",
              "fixtures/corpus/manifest.json", "fixtures/corpus-baseline/manifest.json"), 0),
            (("--summary", "--locations", "fixtures/xref-label.xml"), 1),
            (("--summary", "--locations", "fixtures/callout-areas.xml"), 1),
            (("--summary", "--source-lines", "fixtures/footnote-refs.xml"), 1),
            (("--summary", "--source-lines", "fixtures/index-ranges.xml"), 1),
            (("--summary", "--source-lines", "fixtures/glossary-links.xml"), 1),
            (("--summary", "--locations", "--corpus", "fixtures/corpus-named/manifest.json"), 1),
            (("--source-lines", "fixtures/bibliography-links.xml"), 0),
            (("--source-lines", "--baseline", "fixtures/bibliography-links.xml",
              "fixtures/bibliography-renamed.xml"), 1),
            (("--source-lines", "--baseline", "fixtures/index-zones.xml",
              "fixtures/index-zones-renamed.xml"), 1),
            (("--source-lines", "--baseline", "fixtures/link-label.xml",
              "fixtures/link-label-renamed.xml"), 1),
            (("--sarif", "--sarif-introduced-only", "--baseline", "fixtures/link-label.xml",
              "fixtures/link-label-renamed.xml"), 1),
            (("--sarif", "--summary", "fixtures/xref-label.xml"), 1),
            (("--sarif", "--baseline", "fixtures/link-label.xml",
              "fixtures/link-label-renamed.xml"), 1),
            (("--summary", "fixtures/nonexistent.xml"), 2),
        )
        for args, code in cases:
            checkout = run([python, ROOT / "gutter.py", *args], work, env, check=False)
            installed = run([command, *args], work, env, check=False)
            expected = (code, checkout.stdout, checkout.stderr)
            actual = (installed.returncode, installed.stdout, installed.stderr)
            if checkout.returncode != code or actual != expected:
                raise AssertionError(
                    f"CLI parity failed for {args}: checkout={checkout!r}, installed={installed!r}"
                )
        # Verify an exact checkout-produced receipt with the actual relocated
        # console entry point, including the source archive's baseline fixture.
        graph_options = ("--graph", "--corpus", "--baseline-corpus",
                         "fixtures/corpus-baseline/manifest.json", "fixtures/corpus/manifest.json")
        source_receipt = run([python, ROOT / "gutter.py", *graph_options, "--graph-receipt"], work, env)
        installed_receipt = run([command, *graph_options, "--graph-receipt"], work, env)
        if source_receipt.stdout != installed_receipt.stdout:
            raise AssertionError("installed graph receipt differs from checkout")
        receipt_path = work / "graph-receipt.json"
        receipt_path.write_bytes(source_receipt.stdout)
        verified = run([command, *graph_options, "--verify-graph-receipt", receipt_path], work, env)
        if b'"verified":true' not in verified.stdout:
            raise AssertionError("relocated graph replay did not confirm verification")
        receipt_path.write_bytes(source_receipt.stdout + b" ")
        rejected = run([command, *graph_options, "--verify-graph-receipt", receipt_path], work, env, check=False)
        if rejected.returncode != 2 or rejected.stdout:
            raise AssertionError("relocated graph replay accepted tampered bytes")
        plan_options = ("--graph", "--corpus", "--plan-anchor-rename",
                        "chapters/setup.xml", "sync-clock", "clock",
                        "fixtures/corpus-baseline/manifest.json")
        analysis = run([python, ROOT / "gutter.py", *plan_options, "--analysis-receipt"], work, env)
        analysis_path = work / "analysis-receipt.json"
        analysis_path.write_bytes(analysis.stdout)
        installed_analysis = run([command, *plan_options, "--analysis-receipt"], work, env)
        if analysis.stdout != installed_analysis.stdout:
            raise AssertionError("relocated analysis receipt differs")
        verified_analysis = run([command, *plan_options, "--verify-analysis-receipt", analysis_path], work, env)
        if b'"verified":true' not in verified_analysis.stdout:
            raise AssertionError("relocated plan replay not verified")
        altered = list(plan_options)
        altered[5] = "other"
        denied = run([command, *altered, "--verify-analysis-receipt", analysis_path], work, env, check=False)
        if denied.returncode != 2 or denied.stdout:
            raise AssertionError("relocated replay accepted a changed plan")
        component_options = ("--graph", "--corpus", "--component-plan", "--baseline-corpus",
                             "fixtures/corpus-baseline/manifest.json", "fixtures/corpus/manifest.json")
        component_receipt = run([python, ROOT / "gutter.py", *component_options, "--analysis-receipt"], work, env)
        component_installed = run([command, *component_options, "--analysis-receipt"], work, env)
        if component_receipt.stdout != component_installed.stdout:
            raise AssertionError("installed component plan differs from source")
        component_path = work / "component-plan-receipt.json"
        component_path.write_bytes(component_receipt.stdout)
        replay = run([command, *component_options, "--verify-analysis-receipt", component_path], work, env)
        if b'"verified":true' not in replay.stdout:
            raise AssertionError("relocated component comparison did not replay")
        changed_operation = ("--graph", "--corpus", "--component-plan", "fixtures/corpus/manifest.json")
        wrong = run([command, *changed_operation, "--verify-analysis-receipt", component_path], work, env, check=False)
        if wrong.returncode != 2 or wrong.stdout:
            raise AssertionError("component replay accepted wrong operation")
        extra = ""
        if os.name == "posix" and shutil.which("bash", path=env.get("PATH")):
            gate_test = run(
                [python, "-I", packaged / "tests" / "test_revision_gate.py", "-v"], work,
                dict(env, GUTTER_TEST_BIN=str(command)),
            )
            sys.stdout.buffer.write(gate_test.stderr)
            extra = " and release gate"
        print(f"{sdist.name} → {wheel.name}: offline install; {len(cases)} CLI parity checks{extra} passed using source archive fixtures; graph receipt replay verified")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheelhouse", type=Path, required=True, help="directory holding SaxonC wheels")
    args = parser.parse_args()
    if not args.wheelhouse.is_dir():
        parser.error("--wheelhouse must point to an existing directory")
    try:
        verify(args.wheelhouse.resolve())
    except subprocess.CalledProcessError as error:
        sys.stderr.buffer.write(error.stdout)
        sys.stderr.buffer.write(error.stderr)
        return error.returncode
    return 0


if __name__ == "__main__":
    sys.exit(main())
