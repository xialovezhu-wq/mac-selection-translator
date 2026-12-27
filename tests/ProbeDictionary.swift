import Foundation
import CoreServices

// Check the OS separately. A broken helper parser must not skip its own tests.
for word in ["hello", "performance", "response", "beautiful", "mouse"] {
    let text = word as CFString
    let range = DCSGetTermRangeInString(nil, text, 0)
    guard range.location == 0, range.length == CFStringGetLength(text),
          let raw = DCSCopyTextDefinition(nil, text, range)?.takeRetainedValue() else { continue }
    if (raw as String).range(of: #"\p{Han}"#, options: .regularExpression) != nil {
        print("available")
        exit(0)
    }
}
print("unavailable")
