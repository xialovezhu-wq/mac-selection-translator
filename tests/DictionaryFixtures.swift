import Foundation
import CoreServices

// Only the test build links these two Dictionary Services replacements.
// Entries model raw publisher text. The production helper still parses every field.
private let entries = [
    "appendix a. notes": "Appendix A. Notes B. noun | pronunciation | ① 附注",
    "proper": "proper noun | noun ① 专有名词",
    "look up": "lookup | noun ① 查询表",
    "survey": "survey A. noun | pronunciation | 调查",
    "record": "record² B. noun & transitive verb | pronunciation | 记录",
    "appendix a. glossary": "Appendix A. Glossary | noun 术语表",
    "proper noun": "proper noun | noun 专有名词",
    "surveying": "survey | noun 调查",
    "hello": "hello | noun ① 你好 ▸ hello there 例句",
    "performance": "performance | noun 表现",
    "response": "response | noun 回复",
    "beautiful": "beautiful | adjective 美丽的",
    "mouse": "mouse | noun 鼠标",
    "quickly": "quickly | adverb 迅速地",
    "idealist": "idealist | noun 理想主义者",
    "idealists": "idealist | noun 理想主义者",
    "student": "student | noun 学生",
    "students": "student | noun 学生",
    "study": "study | verb 学习",
    "studies": "study | verb 学习",
    "box": "box 1 | noun 盒子",
    "boxes": "box 1 | noun 盒子",
    "child": "child | noun 孩子",
    "children": "children | plural → child",
    "go": "go | verb 去",
    "went": "went | past tense → go"
]

func DCSGetTermRangeInString(_ dictionary: DCSDictionary?, _ text: CFString, _ offset: CFIndex) -> CFRange {
    if (text as String) == "surveying" {
        return CFRange(location: 0, length: "survey".utf16.count)
    }
    let found = entries[(text as String).lowercased()] != nil
    return CFRange(location: found ? 0 : kCFNotFound, length: found ? CFStringGetLength(text) : 0)
}

func DCSCopyTextDefinition(_ dictionary: DCSDictionary?, _ text: CFString, _ range: CFRange) -> Unmanaged<CFString>? {
    guard let entry = entries[(text as String).lowercased()] else { return nil }
    return .passRetained(entry as CFString)
}

// This fixture target shadows just the installed model. The production helper
// still decides whether the output counts as Chinese and builds the response.
struct LanguageAvailability {
    enum Status { case installed, supported, unsupported }
    func status(from: Locale.Language, to: Locale.Language) async -> Status { .installed }
}

struct TranslationSession {
    let installedSource: Locale.Language
    let target: Locale.Language
    struct Response { let targetText: String }

    func translate(_ text: String) async throws -> Response {
        let translations = ["hello": "你好", "surveying": "测绘", "proper": "合适的", "look up": "查阅",
                            "quuxnotarealword": "音译词", "casefold": "CASEFOLD"]
        return Response(targetText: translations[text] ?? text)
    }
}
