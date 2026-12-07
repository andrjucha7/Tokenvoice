import Foundation

/// `GET /speak/test`: the test sentence as the Listen page draws it. `levels` is the voice's
/// loudness (0...1) per `stepS` window; `sentences` say when each one is spoken, in speech seconds.
public struct SpeakTimeline: Decodable, Equatable, Sendable {
    /// The reply id tokenvoiced plays the test sentence as (`TEST_REPLY_ID` in conductor.py).
    public static let testReplyId = "speak-test"
    public struct Sentence: Decodable, Equatable, Sendable {
        public var text: String
        public var startS: Double
        public var endS: Double
        public init(text: String, startS: Double, endS: Double) { self.text = text; self.startS = startS; self.endS = endS }
    }

    public var replyId: String
    public var stepS: Double
    public var levels: [Double]
    public var sentences: [Sentence]
    /// Fully rendered; until then the levels and sentences cover only the start.
    public var done: Bool
    public var lengthS: Double

    public init(replyId: String = SpeakTimeline.testReplyId, stepS: Double, levels: [Double], sentences: [Sentence], done: Bool = true, lengthS: Double) {
        self.replyId = replyId; self.stepS = stepS; self.levels = levels; self.sentences = sentences
        self.done = done; self.lengthS = lengthS
    }

    public static func decode(_ data: Data) throws -> SpeakTimeline {
        let d = JSONDecoder()
        d.keyDecodingStrategy = .convertFromSnakeCase
        return try d.decode(SpeakTimeline.self, from: data)
    }

    /// The loudness at `t`, between the two nearest windows; 0 before the start and after the end.
    public func level(at t: Double) -> Double {
        guard stepS > 0, !levels.isEmpty, t >= 0 else { return 0 }
        let x = t / stepS - 0.5  // a window's level sits at its middle
        let i = Int(x.rounded(.down))
        if i >= levels.count - 1 { return i == levels.count - 1 ? levels[i] : 0 }
        if i < 0 { return levels[0] }
        let f = x - Double(i)
        return levels[i] * (1 - f) + levels[i + 1] * f
    }

    /// The whole text, sentences joined by a space.
    public var text: String { sentences.map(\.text).joined(separator: " ") }

    /// How many characters of `text` are spoken by `t`: earlier sentences whole, the current
    /// one word by word in step with its share of the time.
    public func spokenCount(at t: Double) -> Int {
        var count = 0
        for (k, s) in sentences.enumerated() {
            let sep = k == 0 ? 0 : 1
            if t >= s.endS { count += sep + s.text.count; continue }
            if t <= s.startS { break }
            let share = (t - s.startS) / max(0.001, s.endS - s.startS)
            let chars = Array(s.text)
            var upTo = Int((share * Double(chars.count)).rounded(.up))
            while upTo < chars.count && chars[upTo] != " " { upTo += 1 }  // finish the word
            count += sep + upTo
            break
        }
        return count
    }
}

/// The play position between two `/state` polls: the last one, run on at `speed` while playing.
public struct PlayClock: Equatable, Sendable {
    public var position: Double
    public var at: Date
    public var playing: Bool
    public var speed: Double
    public var length: Double

    public init(position: Double, at: Date, playing: Bool, speed: Double, length: Double) {
        self.position = position; self.at = at; self.playing = playing; self.speed = speed; self.length = length
    }

    public func position(at now: Date) -> Double {
        guard playing else { return position }
        return min(length, position + max(0, now.timeIntervalSince(at)) * speed)
    }
}

extension DaemonClient {
    /// The test sentence's timeline; throws (404) while it isn't the loaded reply.
    public func speakTimeline() async throws -> SpeakTimeline {
        try SpeakTimeline.decode(try await send("GET", "/speak/test"))
    }
}
