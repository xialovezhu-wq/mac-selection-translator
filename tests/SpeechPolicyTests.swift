import Foundation

@main
struct SpeechPolicyTests {
    static func main() throws {
        let us = SpeechVoice(identifier: "com.apple.test.us", name: "US", language: "en-US", quality: 3, qualityName: "优质", recommended: true)
        let gb = SpeechVoice(identifier: "com.apple.test.gb", name: "Daniel", language: "en-GB", quality: 1, qualityName: "基础", recommended: true)
        let gbEnhanced = SpeechVoice(identifier: "com.apple.test.gb.enhanced", name: "Enhanced", language: "en-GB", quality: 2, qualityName: "增强", recommended: true)
        let voices = [us, gb, gbEnhanced]
        let automatic = try resolveSpeechVoice(language: "en-GB", preferred: nil,
                                               catalog: { voices }, create: { $0 })
        precondition(automatic.instance == gbEnhanced.identifier && automatic.fallback == nil)
        let chosen = try resolveSpeechVoice(language: "en-GB", preferred: gb.identifier,
                                            catalog: { voices }, create: { $0 })
        precondition(chosen.instance == gb.identifier && chosen.fallback == nil)
        let missing = try resolveSpeechVoice(language: "en-GB", preferred: "com.apple.missing",
                                             catalog: { voices }, create: { $0 })
        precondition(missing.choice.language == "en-GB" && missing.fallback != nil)
        do {
            _ = try resolveSpeechVoice(language: "en-GB", preferred: nil,
                                       catalog: { [us] }, create: { _ -> String? in preconditionFailure("Wrong accent") })
            preconditionFailure("Must not switch accent silently")
        } catch SpeechFailure.noVoiceForAccent {}

        let legacy = SpeechVoice(identifier: "com.apple.test.old", name: "Legacy", language: "en-GB",
                                 quality: 3, qualityName: "test", recommended: false)
        var attempts: [String] = []
        func create(_ id: String) -> String? {
            attempts.append(id)
            return id == gbEnhanced.identifier ? nil : id
        }
        for preferred in [nil, "missing", gbEnhanced.identifier] as [String?] {
            attempts = []
            let resolved = try resolveSpeechVoice(language: "en-GB", preferred: preferred,
                                                   catalog: { voices + [legacy] }, create: create)
            precondition(attempts == [gbEnhanced.identifier, gb.identifier])
            precondition(resolved.instance == gb.identifier && resolved.choice.identifier == resolved.instance)
            precondition((resolved.fallback != nil) == (preferred != nil))
        }
        let explicit = try resolveSpeechVoice(language: "en-GB", preferred: legacy.identifier,
                                               catalog: { voices + [legacy] }, create: create)
        precondition(explicit.instance == legacy.identifier && explicit.fallback == nil)

        var reads = 0
        attempts = []
        let refreshed = try resolveSpeechVoice(language: "en-GB", preferred: "missing", catalog: {
            reads += 1
            return reads == 1 ? [gbEnhanced] : voices
        }, create: create)
        precondition(reads == 2 && attempts == [gbEnhanced.identifier, gb.identifier])
        precondition(refreshed.instance == gb.identifier && refreshed.fallback != nil)
        reads = 0
        attempts = []
        do {
            _ = try resolveSpeechVoice(language: "en-GB", preferred: nil, catalog: {
                reads += 1
                return [gbEnhanced, gbEnhanced, legacy, us]
            }, create: create)
            preconditionFailure("An uncreatable catalog must fail")
        } catch SpeechFailure.voiceCreationFailed {
            precondition(reads == 2 && attempts == [gbEnhanced.identifier])
        }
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
