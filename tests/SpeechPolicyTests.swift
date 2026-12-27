import CoreGraphics
import Foundation

@main
struct SpeechPolicyTests {
    private static func checkPlacement(_ visible: CGRect, titleBar: CGFloat, expected: CGRect) {
        var applied: [(CGRect, Bool)] = []
        let layout = SpeechWindowPlacement(visible: visible)
        layout.apply(frameForContent: { content in
            CGRect(x: 0, y: 0, width: content.width, height: content.height + titleBar)
        }, setFrame: { frame, display in
            applied.append((frame, display))
        })
        guard applied.count == 1, let (frame, display) = applied.first,
              !display, frame == expected, visible.contains(frame) else {
            print("Expected one pre-display move to \(expected) inside \(visible), got \(applied)")
            exit(1)
        }
    }

    static func main() throws {
        // A content-only origin of y=303 puts the title bar 8 points off screen.
        checkPlacement(CGRect(x: -1470, y: 124, width: 1470, height: 923), titleBar: 32,
                       expected: CGRect(x: -1446, y: 271, width: 620, height: 752))
        checkPlacement(CGRect(x: 0, y: 0, width: 1920, height: 1000), titleBar: 28,
                       expected: CGRect(x: 24, y: 228, width: 620, height: 748))
        checkPlacement(CGRect(x: 1920, y: -600, width: 600, height: 460), titleBar: 40,
                       expected: CGRect(x: 1944, y: -568, width: 552, height: 404))

        let us = SpeechVoice(identifier: "com.apple.test.us", name: "US", language: "en-US", quality: 3, qualityName: "优质", recommended: true)
        let gb = SpeechVoice(identifier: "com.apple.test.gb", name: "Daniel", language: "en-GB", quality: 1, qualityName: "基础", recommended: true)
        let gbEnhanced = SpeechVoice(identifier: "com.apple.test.gb.enhanced", name: "Enhanced", language: "en-GB", quality: 2, qualityName: "增强", recommended: true)
        let voices = [us, gb, gbEnhanced]
        let automatic = try resolveSpeechVoice(language: "en-GB", preferred: nil, catalog: voices)
        precondition(automatic.0.identifier == gbEnhanced.identifier)
        let chosen = try resolveSpeechVoice(language: "en-GB", preferred: gb.identifier, catalog: voices)
        precondition(chosen.0.identifier == gb.identifier && chosen.1 == nil)
        let missing = try resolveSpeechVoice(language: "en-GB", preferred: "com.apple.missing", catalog: voices)
        precondition(missing.0.language == "en-GB" && missing.1 != nil)
        do {
            _ = try resolveSpeechVoice(language: "en-GB", preferred: nil, catalog: [us])
            preconditionFailure("Must not switch accent silently")
        } catch SpeechFailure.noVoiceForAccent {}
        for text in ["children", "went", "responses", "read", "I usually go to the gym in the morning.", "[[rate 300]] <speak>responses</speak>"] {
            let encoded = try JSONSerialization.data(withJSONObject: ["requestId":"fixture", "text":text, "language":"en-GB", "rate":0.5])
            let decoded = try JSONDecoder().decode(SpeechRequest.self, from: encoded)
            try decoded.validate()
            precondition(decoded.text == text)
        }
        let badRate = SpeechRequest(requestId: "fixture", text: "responses", language: "en-GB", voiceIdentifier: nil, rate: 185, outputPath: nil)
        do { try badRate.validate(); preconditionFailure("Rate must be rejected") }
        catch SpeechFailure.invalidRate {}
        print("Speech policy tests passed")
    }
}
