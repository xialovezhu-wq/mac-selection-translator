#!/bin/bash
set -euo pipefail
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
cd "$project_dir"
python_pid=
case "${MAC_SELECTION_PARALLEL_TESTS:-${CI:-false}}" in
  true)
    python3 scripts/test_ci.py &
    python_pid=$!
    trap 'wait "$python_pid" || :' EXIT
    trap 'exit 129' HUP
    trap 'exit 130' INT
    trap 'exit 143' TERM
    ;;
  *) python3 -m unittest discover -s tests -p 'test_*.py' ;;
esac
case "$(uname -m)" in
  arm64) speech_test_target=arm64-apple-macosx15.0 ;;
  *) speech_test_target=x86_64-apple-macosx15.0 ;;
esac
xcrun swiftc -parse-as-library -target "$speech_test_target" src/SpeechEngine.swift tests/SpeechPolicyTests.swift -o build/test-speech-policy
build/test-speech-policy
if [[ -n "$python_pid" ]]; then
  wait "$python_pid"
  trap - EXIT
fi
python3 -I -S scripts/test_lua.py
# Temporary full comparison for PR 17 only.
if [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_EVENT_NAME:-}" == pull_request &&
      "${GITHUB_REPOSITORY:-}" == xialovezhu-wq/mac-selection-translator &&
      "${GITHUB_HEAD_REF:-}" == codex/parallel-macos-tests && "${GITHUB_REF:-}" == refs/pull/17/merge &&
      -z "${MAC_SELECTION_BENCH_CHILD:-}" ]]; then
  python3 -I -S scripts/bench_phase3.py
fi
