#!/usr/bin/env bash
# Save both reports before returning the underlying documentation gate.
set -euo pipefail

single=false
prefix=
source_path=
case "${1:-}" in
    --single)
        single=true
        shift
        if [[ "${1:-}" == --sarif-path=* ]]; then
            source_path=$1
            shift
        fi
        ;;
    --sarif-prefix=*)
        prefix=$1
        shift
        ;;
esac
introduced_only=false
if [[ "${1:-}" == --sarif-introduced-only ]]; then
    introduced_only=true
    shift
fi
if [[ $# != 3 ]]; then
    printf 'Usage: bash %s [--sarif-prefix=DIR] [--sarif-introduced-only] BASELINE_MANIFEST CURRENT_MANIFEST REPORT_DIR\n' "$0" >&2
    printf '       bash %s --single [--sarif-path=FILE] [--sarif-introduced-only] BASELINE_XML CURRENT_XML REPORT_DIR\n' "$0" >&2
    exit 2
fi

# Each run needs its own directory. Never mix old and new annotations.
umask 077
if ! mkdir -- "$3"; then
    exit 2
fi
report_dir="$(cd -- "$3" && pwd -P)" || exit 2
summary="$report_dir/summary.txt"
json="$report_dir/changes.json.part"
sarif="$report_dir/changes.sarif.part"
trap 'rm -f -- "$json" "$sarif"' EXIT
command=${GUTTER:-gutter}
if "$single"; then
    args=("--baseline=$1")
    if [[ -n "$source_path" ]]; then
        args+=("$source_path")
    fi
else
    args=(--corpus "--baseline-corpus=$1")
    if [[ -n "$prefix" ]]; then
        args+=("$prefix")
    fi
fi
if "$introduced_only"; then
    args+=(--sarif-introduced-only)
fi

fail() {
    printf '%s\n' "$1" >> "$summary"
    cat -- "$summary" >&2
    exit 2
}

status=0
"$command" "${args[@]}" --summary "--sarif-out=$sarif" -- "$2" > "$json" 2> "$summary" || status=$?
if [[ "$status" -gt 1 ]]; then
    fail "Gutter: no reports saved (comparison exited $status)."
fi
if [[ ! -s "$json" || ! -s "$sarif" ]]; then
    fail 'Gutter: no reports saved (a comparison returned an empty report).'
fi

if ! mv -- "$json" "$report_dir/changes.json" ||
   ! mv -- "$sarif" "$report_dir/changes.sarif"; then
    rm -f -- "$report_dir/changes.json" "$report_dir/changes.sarif"
    fail 'Gutter: could not store the report files.'
fi
cat -- "$summary" >&2
exit "$status"
