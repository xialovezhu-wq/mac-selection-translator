#!/bin/bash
set -euo pipefail
project_dir="$(cd "$(dirname "$0")/.." && pwd)"
cd "$project_dir"
python3 -m unittest discover -s tests -p 'test_*.py'
case "$(uname -m)" in
  arm64) speech_test_target=arm64-apple-macosx15.0 ;;
  *) speech_test_target=x86_64-apple-macosx15.0 ;;
esac
# Use one frontend for these small test sources. Keep the default unoptimized checks.
xcrun swiftc -whole-module-optimization -parse-as-library -target "$speech_test_target" \
  src/SpeechEngine.swift src/SpeechWindowPlacement.swift tests/SpeechPolicyTests.swift -o build/test-speech-policy
build/test-speech-policy
python3 -I -S scripts/test_lua.py
