import TokenVoiceCore
import Foundation

/// Keeps tokenvoiced running: starts `<python> -m tokenvoice.cli serve` unless one already answers
/// /health, restarts it with backoff when it dies, stops it when the app quits. When another
/// tokenvoiced was already answering, watches it and starts its own once that one goes away.
final class Supervisor {
    let client: DaemonClient
    let config: Config
    private var process: Process?
    private var startedAt = Date()
    private var backoff: TimeInterval = 1
    private var stopping = false
    private(set) var problem: String?

    init(client: DaemonClient, config: Config) {
        self.client = client
        self.config = config
    }

    var python: String {
        Paths.daemonPython(configured: config["tokenvoiced", "python"], resources: Bundle.main.resourceURL,
                           home: FileManager.default.homeDirectoryForCurrentUser)
    }

    /// Bundled sources first (Resources/python), then `tokenvoiced.src` from config for dev runs.
    var sourceDir: String? {
        if let res = Bundle.main.resourceURL?.appendingPathComponent("python"),
           FileManager.default.fileExists(atPath: res.appendingPathComponent("tokenvoice").path) {
            return res.path
        }
        return config["tokenvoiced", "src"]
    }

    /// How often to check on a tokenvoiced this app did not start.
    static let watchInterval: TimeInterval = 5

    func start() {
        Task {
            if await client.healthy() {
                // Someone else's tokenvoiced (`tokenvoice serve` in a terminal, another copy of
                // the app): use it, and take over with our own as soon as it stops answering.
                await MainActor.run { self.watchExternal() }
                return
            }
            await MainActor.run { self.launch() }
        }
    }

    @MainActor
    private func watchExternal() {
        DispatchQueue.main.asyncAfter(deadline: .now() + Self.watchInterval) { [weak self] in
            guard let self, !self.stopping, self.process == nil else { return }
            self.start()
        }
    }

    @MainActor
    private func launch() {
        guard !stopping else { return }
        guard FileManager.default.isExecutableFile(atPath: python) else {
            problem = "Python not found at \(python)"
            return
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = ["-m", "tokenvoice.cli", "serve"]
        var env = ProcessInfo.processInfo.environment
        if let src = sourceDir { env["PYTHONPATH"] = src }
        env["TOKENVOICE_SUPERVISED"] = "1"  // tokenvoiced exits if this app dies
        // Nothing may write into the signed bundle, and nothing outside it may join sys.path
        // (scripts/release_check.py runs the bundled Python with this same environment).
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONNOUSERSITE"] = "1"
        env["PYTHONSAFEPATH"] = "1"  // -m would otherwise put the working directory first
        env["PYTHONHOME"] = nil
        p.environment = env
        let log = Paths.dataDir.appendingPathComponent("tokenvoiced.log")
        try? FileManager.default.createDirectory(at: Paths.dataDir, withIntermediateDirectories: true)
        if !FileManager.default.fileExists(atPath: log.path) {
            FileManager.default.createFile(atPath: log.path, contents: nil)
        }
        if let fh = try? FileHandle(forWritingTo: log) {
            fh.seekToEndOfFile()
            p.standardOutput = fh
            p.standardError = fh
        }
        p.terminationHandler = { [weak self] _ in
            DispatchQueue.main.async { self?.died() }
        }
        do {
            try p.run()
            process = p
            startedAt = Date()
            problem = nil
        } catch {
            problem = "Can't start tokenvoiced: \(error.localizedDescription)"
            died()
        }
    }

    @MainActor
    private func died() {
        process = nil
        guard !stopping else { return }
        if Date().timeIntervalSince(startedAt) > 60 { backoff = 1 }
        let wait = backoff
        backoff = min(backoff * 2, 30)
        problem = problem ?? "tokenvoiced stopped; restarting in \(Int(wait)) s"
        DispatchQueue.main.asyncAfter(deadline: .now() + wait) { [weak self] in self?.start() }
    }

    func stop() {
        stopping = true
        process?.terminate()
    }
}
