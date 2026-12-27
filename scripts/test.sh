#!/bin/bash
set -euo pipefail
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
cd "$project_dir"
python3 -m unittest discover -s tests -p 'test_*.py'
case "$(uname -m)" in
  arm64) speech_test_target=arm64-apple-macosx15.0 ;;
  *) speech_test_target=x86_64-apple-macosx15.0 ;;
esac
xcrun swiftc -parse-as-library -target "$speech_test_target" src/SpeechEngine.swift tests/SpeechPolicyTests.swift -o build/test-speech-policy
build/test-speech-policy
python3 -I -S scripts/test_lua.py
# Temporary paired comparison for PR 9 only.
if [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_EVENT_NAME:-}" == pull_request &&
      "${GITHUB_REPOSITORY:-}" == xialovezhu-wq/mac-selection-translator &&
      "${GITHUB_HEAD_REF:-}" == codex/macos-checks && "${GITHUB_REF:-}" == refs/pull/9/merge &&
      -z "${MAC_SELECTION_AB_CHILD:-}" ]]; then
  python3 -I -S scripts/bench.py
fi
