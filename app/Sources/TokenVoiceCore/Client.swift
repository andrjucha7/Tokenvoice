import Foundation

/// Talks to tokenvoiced on 127.0.0.1 with the bearer token from the data dir.
public final class DaemonClient: @unchecked Sendable {
    public enum Failure: Error, Equatable, LocalizedError {
        /// `http` carries tokenvoiced's `{"error": …}` text.
        case noToken, unreachable(String), http(Int, String)

        public var errorDescription: String? {
            switch self {
            case .noToken: return "tokenvoiced isn't set up (no token)"
            case .unreachable: return "tokenvoiced isn't running"
            case let .http(code, text): return text.isEmpty ? "tokenvoiced answered \(code)" : text
            }
        }
    }

    let port: Int
    let tokenURL: URL
    let session: URLSession

    public init(port: Int = Paths.port, dataDir: URL = Paths.dataDir) {
        self.port = port
        self.tokenURL = dataDir.appendingPathComponent("token")
        let cfg = URLSessionConfiguration.ephemeral
        cfg.timeoutIntervalForRequest = 2
        cfg.connectionProxyDictionary = [:]  // loopback only; never through a proxy
        self.session = URLSession(configuration: cfg)
    }

    func request(_ method: String, _ path: String, body: [String: Any]? = nil) throws -> URLRequest {
        guard let token = try? String(contentsOf: tokenURL, encoding: .utf8)
            .trimmingCharacters(in: .whitespacesAndNewlines), !token.isEmpty
        else { throw Failure.noToken }
        var req = URLRequest(url: URL(string: "http://127.0.0.1:\(port)\(path)")!)
        req.httpMethod = method
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if method != "GET" {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try JSONSerialization.data(withJSONObject: body ?? [:])
        }
        return req
    }

    public func send(_ method: String, _ path: String, body: [String: Any]? = nil) async throws -> Data {
        try await send(try request(method, path, body: body))
    }

    func send(_ req: URLRequest) async throws -> Data {
        let data: Data
        let resp: URLResponse
        do {
            (data, resp) = try await session.data(for: req)
        } catch {
            throw Failure.unreachable(error.localizedDescription)
        }
        let code = (resp as? HTTPURLResponse)?.statusCode ?? 0
        guard code == 200 else {
            let text = (try? JSONSerialization.jsonObject(with: data) as? [String: Any])?["error"] as? String
            throw Failure.http(code, text ?? "")
        }
        return data
    }

    public func state() async throws -> SpeakState {
        try SpeakState.decode(try await send("GET", "/state"))
    }

    public func command(_ action: String) async {
        _ = try? await send("POST", "/command", body: ["action": action])
    }

    /// `on: nil` toggles.
    public func setVoice(_ on: Bool?) async {
        _ = try? await send("POST", "/voice", body: on.map { ["on": $0] } ?? [:])
    }

    /// `session: nil` means the focused session; `muted: nil` toggles.
    public func mute(session: String?, muted: Bool?) async {
        var body: [String: Any] = [:]
        if let session { body["session"] = session }
        if let muted { body["muted"] = muted }
        _ = try? await send("POST", "/mute", body: body)
    }

    /// Hides the session until its next reply.
    public func dismiss(session: String) async {
        _ = try? await send("POST", "/session/\(session)/dismiss")
    }

    /// Puts a dismissed session back in the panel, without speaking anything (S17).
    public func show(session: String) async {
        _ = try? await send("POST", "/session/\(session)/show")
    }

    /// Hides the session and deletes its history after 5 s unless undone.
    public func revoke(session: String) async {
        _ = try? await send("POST", "/session/\(session)/revoke")
    }

    public func undo(session: String) async {
        _ = try? await send("POST", "/session/\(session)/undo")
    }

    /// Gives a session its own voice, any of the five (D24); `nil` goes back to the language's voice.
    public func setVoice(session: String, voiceId: String?) async {
        _ = try? await send("POST", "/session/\(session)/voice", body: ["voice_id": voiceId ?? NSNull()])
    }


    /// `name` is "speed" or "volume"; give a value (one of the steps) or a step of +1/-1.
    public func set(_ name: String, value: Double? = nil, step: Int = 0) async {
        var body: [String: Any] = [:]
        if let value { body["value"] = value }
        if step != 0 { body["step"] = step }
        _ = try? await send("POST", "/\(name)", body: body)
    }

    public func open(replyId: String) async {
        _ = try? await send("POST", "/open/\(replyId)")
    }

    func focusAppRequest(_ bundleId: String) throws -> URLRequest {
        try request("POST", "/focus/app", body: ["bundle_id": bundleId])
    }

    /// Tells tokenvoiced which app came to the front (D15). False when it didn't get there.
    @discardableResult
    public func focusApp(_ bundleId: String) async -> Bool {
        (try? await send(focusAppRequest(bundleId))) != nil  // the request the checks look at
    }

    public func healthy() async -> Bool {
        (try? await send("GET", "/health")) != nil
    }
}

/// The launch post of FrontmostWatcher (D15). tokenvoiced may still be starting, so it tries
/// again, each time with the app in front then: a switch while it waits must win over the app
/// that was in front at launch.
public enum LaunchFocus {
    public static func announce(
        retries: Int,
        frontmost: @escaping @Sendable () async -> String?,
        post: @escaping @Sendable (String) async -> Bool,
        pause: @escaping @Sendable () async -> Void
    ) async {
        for _ in 0..<retries where !Task.isCancelled {
            if let id = await frontmost(), await post(id) { return }
            await pause()
        }
    }
}

extension DaemonClient {
    /// Runs `call`, asking again every `every` seconds while tokenvoiced is still starting (not
    /// answering yet, or no token written yet on a first launch), for at most `within` seconds.
    /// Any other error, and the last one after the wait, is thrown.
    /// tokenvoiced answers only once the English voice is loaded: about 5 s warm, 15–18 s cold.
    public static func whenStarted<T>(within: Double = 60, every: Double = 0.5,
                                      _ call: () async throws -> T) async throws -> T {
        let end = Date().addingTimeInterval(within)
        while true {
            do { return try await call() } catch let f as Failure {
                switch f {
                case .noToken, .unreachable: if Date() >= end { throw f }
                case .http: throw f
                }
            }
            try await Task.sleep(nanoseconds: UInt64(every * 1_000_000_000))
        }
    }
}
