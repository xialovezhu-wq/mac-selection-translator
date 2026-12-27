import json
import os
import shlex
import subprocess
import tempfile
import unittest
from functools import lru_cache
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
HELPER = PROJECT / "build/dictionary-helper"


def query(text, helper=HELPER, **options):
    result = subprocess.run([str(helper)], input=json.dumps({"text": text, **options}),
                            text=True, capture_output=True, timeout=10, check=True)
    return json.loads(result.stdout)


def read_health():
    return json.loads(subprocess.check_output([str(HELPER), "--health"], timeout=10))


class HelperTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.health = read_health()
        cls.fixture = None

    @classmethod
    def fixture_helper(cls):
        if (cls.health["dictionaryChinese"] == "available" and os.environ.get("CI") != "true"
                and os.environ.get("ALWAYS_TEST_DICTIONARY_FIXTURE") != "1"):
            return None
        if cls.fixture is None:
            directory = tempfile.TemporaryDirectory()
            cls.addClassCleanup(directory.cleanup)
            helper = Path(directory.name) / "fixture-helper"
            subprocess.run(["xcrun", "swiftc", "-parse-as-library", "src/DictionaryHelper.swift",
                            "tests/DictionaryFixtures.swift", "-o", str(helper)],
                           cwd=PROJECT, check=True, timeout=90)
            cls.fixture = helper
        return cls.fixture

    def check_dictionary(self, helper):
        # Reuse exact inputs only within one pass over this executable.
        @lru_cache(maxsize=None)
        def lookup(text):
            result = query(text, helper)
            self.assertTrue(result["ok"], result)
            self.assertEqual(result["engine"], "apple_dictionary")
            self.assertRegex(result["result"], r"[\u3400-\u9fff]")
            self.assertNotRegex(result["result"], "[A-Za-z]")
            return result

        for word in ["hello", "performance", "response", "beautiful", "mouse"]:
            with self.subTest(word=word):
                lookup(word)
        for selected, canonical in [("idealists", "idealist"), ("Idealists", "idealist"),
                                    ("students", "student"), ("studies", "study"), ("boxes", "box"),
                                    ("children", "child"), ("went", "go")]:
            with self.subTest(selected=selected):
                result = lookup(selected)
                term = result["lookupTerm"]
                self.assertEqual(term if selected in ("children", "went") else term.lower(), canonical)
                self.assertEqual(result["result"], lookup(canonical)["result"])
        for word, expected in [("idealists", "名词"), ("beautiful", "形容词"),
                               ("quickly", "副词"), ("students", "名词")]:
            with self.subTest(pos=word):
                result = lookup(word)
                self.assertIn(expected, result["partsOfSpeech"])
                self.assertEqual(result["partOfSpeechSource"], "dictionary")
                self.assertEqual(result["selectionKind"], "word")
        for word in ["idealists", "idealists,", "“idealists”", "(idealists)"]:
            with self.subTest(punctuation=word):
                result = lookup(word)
                self.assertEqual(result["lookupTerm"], "idealist")
                self.assertIn("名词", result["partsOfSpeech"])
                self.assertIn("理想主义者", result["result"])
        self.assertEqual(lookup("  hello\n")["result"], lookup("hello")["result"])
        self.check_translation(query("hello", helper, forceSentence=True), kind="sentence")

    def test_installed_bilingual_dictionary(self):
        if self.health["dictionaryChinese"] == "unavailable":
            raw = subprocess.check_output(["xcrun", "swift", str(PROJECT / "tests/ProbeDictionary.swift")],
                                          text=True, timeout=60)
            self.assertEqual(raw.strip(), "unavailable", "Apple has Chinese entries but the helper rejected them")
            self.assertNotEqual(os.environ.get("REQUIRE_NATIVE_DICTIONARY"), "1",
                                "The required English-Chinese dictionary is unavailable")
            self.skipTest("No native English-Chinese entries. REQUIRE_NATIVE_DICTIONARY=1 makes this fatal.")
        self.assertEqual(self.health["dictionaryChinese"], "available")
        self.check_dictionary(HELPER)

    def test_dictionary_parser_with_synthetic_entries(self):
        helper = self.fixture_helper()
        if helper is None:
            self.skipTest("Native matrix active. ALWAYS_TEST_DICTIONARY_FIXTURE=1 runs both.")
        if self.health["dictionaryChinese"] != "available":
            self.check_translation(query("hello"), kind="word")
        self.check_dictionary(helper)
        for text, gloss, tags in [("survey", "调查", ["名词"]),
                                  ("record", "记录", ["名词", "及物动词"]),
                                  ("Appendix A. Glossary", "术语表", ["名词"]),
                                  ("Appendix A. Notes", "附注", ["名词"]),
                                  ("proper noun", "专有名词", ["名词"])]:
            with self.subTest(heading=text):
                entry = query(text, helper)
                self.assertTrue(entry["ok"], entry)
                self.assertEqual(entry.get("engine"), "apple_dictionary", entry)
                self.assertEqual(entry["lookupTerm"], text)
                self.assertEqual(entry["result"], gloss)
                self.assertEqual(entry["partsOfSpeech"], tags)
                self.assertEqual(entry["partOfSpeechSource"], "dictionary")
        # A range covering only "survey" must not masquerade as an inflection.
        self.check_translation(query("surveying", helper), kind="word", unknown=True)
        for text, kind in [("proper", "word"), ("look up", "sentence")]:
            with self.subTest(inexact_heading=text):
                self.check_translation(query(text, helper), kind=kind)

    def check_translation(self, result, *, kind, unknown=False):
        self.assertNotIn("lookupTerm", result)
        if result["ok"]:
            self.assertEqual(result["engine"], "apple_translation")
            self.assertEqual(result["selectionKind"], kind)
            self.assertRegex(result["result"], r"[\u3400-\u9fff]")
            return result["result"]
        self.assertNotIn("engine", result)
        if (unknown and result["error"] == "no_chinese_translation"
                and self.health["sentenceTranslation"] in ("not_downloaded", "unsupported")):
            # Translation ran after the class probe. Verify the state change without replaying the input.
            self.assertIs(result["ok"], False)
            self.assertNotIn("result", result)
            self.assertEqual(read_health()["sentenceTranslation"], "installed", result)
            return
        if unknown and self.health["sentenceTranslation"] == "installed":
            self.assertIn(result["error"], ["translation_failed", "no_chinese_translation"])
        else:
            expected = {"requires_macos_26": "dictionary_miss", "not_downloaded": "language_pack_missing",
                        "unsupported": "language_pack_missing"}
            self.assertIn(self.health["sentenceTranslation"], expected, result)
            self.assertEqual(result["error"], expected[self.health["sentenceTranslation"]])

    def test_complete_sentence_translation(self):
        cases = [
            ("She studies English every morning. She wants to become a teacher.", False, ["英语", "老师|教师"]),
            ("Idealists hope to improve the world.", False, ["世界"]),
            ("A beautiful mouse reads the newspaper.", False, ["报"]),
            ("I love you", True, [r"\A我爱你\Z"]),
        ]
        for text, force, patterns in cases:
            with self.subTest(text=text):
                result = query(text, forceSentence=True) if force else query(text)
                translation = self.check_translation(result, kind="sentence")
                if translation is not None:
                    for pattern in patterns:
                        self.assertRegex(translation, pattern)

    def test_selection_cannot_collapse_to_a_different_word(self):
        for text, kind in [("hello-world", "word"), ("look up", "sentence")]:
            with self.subTest(text=text):
                result = query(text)
                if result.get("engine") == "apple_dictionary":
                    self.assertTrue(result["ok"])
                    self.assertEqual(result["lookupTerm"].lower(), text)
                    self.assertRegex(result["result"], r"[\u3400-\u9fff]")
                else:
                    self.check_translation(result, kind=kind)

    def test_unknown_word_does_not_crash_dictionary_services(self):
        # Translation may transliterate a name. It must not invent a dictionary hit.
        for helper in (HELPER, self.fixture_helper()):
            if helper is None:
                continue
            with self.subTest(helper=helper.name):
                reply = query("quuxnotarealword", helper)
                if helper != HELPER and self.health["sentenceTranslation"] != "requires_macos_26":
                    self.assertIs(reply["ok"], True)
                    self.assertEqual(reply["result"], "音译词")
                    self.assertNotIn("error", reply)
                self.check_translation(reply, kind="word", unknown=True)

    def test_english_echo_is_not_a_translation(self):
        helper = self.fixture_helper()
        if helper is None or self.health["sentenceTranslation"] == "requires_macos_26":
            self.skipTest("Requires the synthetic translator and the macOS 26 translation path")
        for text in ("non-han", "casefold"):
            with self.subTest(text=text):
                reply = query(text, helper)
                self.assertIs(reply["ok"], False)
                self.assertEqual(reply["error"], "no_chinese_translation")
                for field in ("lookupTerm", "result", "engine"):
                    self.assertNotIn(field, reply)

    def test_empty_null_and_oversize_are_rejected(self):
        for text in ["", " \n\t", "hello\x00", "x" * 2049, "😀" * 1025]:
            with self.subTest(length=len(text)):
                result = query(text)
                self.assertFalse(result["ok"])
                self.assertEqual(result["error"], "invalid_selection")

    def test_selected_commands_are_inert(self):
        with tempfile.TemporaryDirectory() as directory:
            sentinel = Path(directory) / "SHELL_MUST_NOT_RUN"
            result = query(f'"; $(touch {shlex.quote(str(sentinel))}); echo "')
            self.assertFalse(sentinel.exists())
            self.check_translation(result, kind="sentence", unknown=True)

    def test_malformed_json(self):
        p = subprocess.run([str(HELPER)], input="{broken", text=True,
                           capture_output=True, timeout=10, check=True)
        result = json.loads(p.stdout)
        self.assertFalse(result["ok"])
        self.assertEqual(result["error"], "invalid_request")


if __name__ == "__main__":
    unittest.main()
