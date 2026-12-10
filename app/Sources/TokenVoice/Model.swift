import TokenVoiceCore
import Foundation

@MainActor
final class Model: ObservableObject {
    @Published var state: SpeakState?
    @Published var reachable = false
    /// Set when tokenvoiced answers but its state can't be decoded (app and tokenvoiced out of step).
    @Published var problem: String?
    @Published var notes: [String] = []
    /// A Download from a reply's note that tokenvoiced refused or didn't answer (S24).
    @Published var downloadError: String?
    /// Published so the panel's views stop animating (the status dot's pulse) while it is hidden.
    @Published var panelVisible = false {
        didSet { if panelVisible { refresh() } else if !expanded.isEmpty { expanded = [] } }
    }
    /// Sessions showing all their replies; compact again once the panel closes (`mvp.md` §5).
    @Published private(set) var expanded: Set<String> = []
    /// Settings is to open on Integrations, Shell filter: a hint's "Open Integrations" (S27).
    @Published var showShellIntegrations = false
    var showSettings: () -> Void = {}
    /// The onboarding or Settings window is open (download progress, test sentence): poll fast too.
    /// Poll at once when setup comes on screen; window events repeat the same value often.
    var setupVisible = false { didSet { if setupVisible && !oldValue { refresh() } } }

    /// `/state` requests sent so far, and the number of the one `state` came from: an answer
    /// from before a download step must not speak for it (`Onboarding.update`).
    private(set) var pollsSent = 0
    private(set) var statePoll = 0

    let client: DaemonClient
    private var poller: Task<Void, Never>?

    init(client: DaemonClient) {
        self.client = client
    }

    var summary: String {
        if let problem { return problem }
        guard reachable, let state else { return "tokenvoiced not running" }
        return state.summary
    }

    func openShellIntegrations() {
        showShellIntegrations = true
        showSettings()
    }

    func startPolling() {
        poller = Task { [weak self] in
            while !Task.isCancelled {
                await self?.poll()
                let fast = (self?.panelVisible ?? false) || (self?.setupVisible ?? false)
                try? await Task.sleep(nanoseconds: fast ? 500_000_000 : 2_000_000_000)
            }
        }
    }

    func refresh() {
        Task { await poll() }
    }

    private func poll() async {
        pollsSent += 1
        let n = pollsSent
        do {
            let s = try await client.state()
            if s != state { statePoll = n; state = s }
            reachable = true
            problem = nil
        } catch is DecodingError {
            reachable = true
            problem = "Can't read tokenvoiced state (app and tokenvoiced out of step)"
        } catch {
            reachable = false
            problem = nil
        }
    }

    func command(_ action: String) {
        Task {
            await client.command(action)
            await poll()
        }
    }

    /// Pauses a voice preview when its page or window goes away; a reply playing is left alone.
    func stopPreview() {
        if state?.previewPlaying == true { command("pause") }
    }

    /// Download from a reply's note (S24). The reply then waits for play.
    func download(lang: String) {
        Task {
            do { try await client.downloadModels(langs: [lang]); downloadError = nil }
            catch { downloadError = "Download failed: \(error.localizedDescription)" }
            await poll()
        }
    }

    func setVoice(_ on: Bool?) {
        Task {
            await client.setVoice(on)
            await poll()
        }
    }

    func mute(session: String?, muted: Bool?) {
        Task {
            await client.mute(session: session, muted: muted)
            await poll()
        }
    }

    /// "Show N more" opens a session's older replies; "Show fewer" folds them back.
    func toggleExpanded(_ session: String) {
        if expanded.contains(session) { expanded.remove(session) } else { expanded.insert(session) }
    }

    func dismiss(_ session: String) {
        Task {
            await client.dismiss(session: session)
            await poll()
        }
    }

    func show(_ session: String) {
        Task {
            await client.show(session: session)
            await poll()
        }
    }

    func setVoice(session: String, voiceId: String?) {
        Task {
            await client.setVoice(session: session, voiceId: voiceId)
            await poll()
        }
    }

    func revoke(_ session: String) {
        Task {
            await client.revoke(session: session)
            await poll()
        }
    }

    func undo(_ session: String) {
        Task {
            await client.undo(session: session)
            await poll()
        }
    }

    /// `name` is "speed" or "volume".
    func set(_ name: String, value: Double? = nil, step: Int = 0) {
        Task {
            await client.set(name, value: value, step: step)
            await poll()
        }
    }

    func open(_ replyId: String) {
        Task {
            await client.open(replyId: replyId)
            await poll()
        }
    }
}
