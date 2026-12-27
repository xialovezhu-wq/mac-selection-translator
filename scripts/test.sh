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
# One-time verification in PR 9. Unit tests and local fixtures only. No model calls.
if [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REF:-}" == refs/pull/9/merge &&
      "${GITHUB_HEAD_REF:-}" == codex/macos-checks ]]; then
  python3 -IBS evals/agent-tools/replay.py
  python3 -IBS -m unittest discover -s evals/agent-tools -p 'test_*.py' -v
fi
