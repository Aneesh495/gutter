#!/usr/bin/env bash
# Save both reports before returning the underlying documentation gate.
set -euo pipefail

if [[ $# != 3 ]]; then
    printf 'Usage: bash %s BASELINE_MANIFEST CURRENT_MANIFEST REPORT_DIR\n' "$0" >&2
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
args=(--corpus "--baseline-corpus=$1")

fail() {
    printf '%s\n' "$1" >> "$summary"
    cat -- "$summary" >&2
    exit 2
}

native_status=0
"$command" "${args[@]}" --summary --source-lines -- "$2" > "$json" 2> "$summary" || native_status=$?
if [[ "$native_status" -gt 1 ]]; then
    fail "Gutter: no reports saved (JSON comparison exited $native_status)."
fi

sarif_status=0
"$command" "${args[@]}" --sarif -- "$2" > "$sarif" 2>> "$summary" || sarif_status=$?
if [[ "$native_status" != "$sarif_status" ]]; then
    fail "Gutter: no reports saved (JSON and SARIF comparisons disagreed: $native_status/$sarif_status)."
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
exit "$native_status"
