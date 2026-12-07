import TokenVoiceCore
import AppKit
import Combine
import SwiftUI

/// Runs the onboarding and the Integrations section against tokenvoiced. The decisions live in
/// `TokenVoiceCore` (`Onboarding`, `IntegrationAction`); this sends what they ask for and keeps
/// the answers for the views. `/state` (models, adapters) comes from the shared `Model` poller.
@MainActor
final class SetupModel: ObservableObject {
    let client: DaemonClient
    let model: Model

    // Onboarding
    @Published var onboarding: Onboarding?
    @Published var loadError: String?
    var onFinish: () -> Void = {}

    // Integrations
    @Published var items: [IntegrationItem] = []
    @Published var itemsError: String?
    @Published var busy: Set<String> = []
    @Published var toast: (text: String, failed: Bool, removed: Bool)?
    @Published var confirmUninstall = false
    @Published var downloadError: String?

    // Listen page: the test sentence's levels and sentence times, and the play position
    // run on between `/state` polls, so the bars and the text keep step with the voice.
    @Published var timeline: SpeakTimeline?
    @Published var clock: PlayClock?
    private var fetchingTimeline = false

    private var watch: AnyCancellable?
    private var toastTask: Task<Void, Never>?

    init(client: DaemonClient, model: Model) {
        self.client = client
        self.model = model
        watch = model.$state.sink { [weak self] s in
            MainActor.assumeIsolated {
                guard let self else { return }
                if self.onboarding?.catalog == nil { self.onboarding?.update(catalog: s?.catalog) }
                self.onboarding?.update(models: s?.models, poll: self.model.statePoll)
                self.track(s)
            }
        }
    }

    var models: SpeakState.Models? { model.state?.models }
    var staleAdapters: [SpeakState.Adapter] { (model.state?.adapters ?? []).filter(\.updateNeeded) }
    /// The test sentence is playing (tokenvoiced plays it as the reply `speak-test`).
    var testPlaying: Bool { testNow?.playing ?? false }
    /// The test sentence is loaded (playing or paused) and not played to the end.
    var testLoaded: Bool { testNow.map { !($0.finished ?? ($0.done && $0.positionS >= $0.bufferedS - 0.05)) } ?? false }
    private var testNow: SpeakState.NowPlaying? {
        guard let n = model.state?.nowPlaying, n.replyId == SpeakTimeline.testReplyId else { return nil }
        return n
    }

    /// Follows the test sentence in each `/state`: restarts the clock from the polled position
    /// (unless the running clock already agrees, so the bars don't step back), and fetches the
    /// timeline until it covers the whole sentence.
    private func track(_ s: SpeakState?) {
        guard let n = s?.nowPlaying, n.replyId == SpeakTimeline.testReplyId else { clock = nil; return }
        let now = Date()
        let polled = PlayClock(position: n.positionS, at: now, playing: n.playing, speed: s?.speed ?? 1, length: n.bufferedS)
        if let c = clock, c.playing, n.playing, abs(c.position(at: now) - n.positionS) < 0.15 {
            clock?.length = n.bufferedS
            clock?.speed = polled.speed
        } else {
            clock = polled
        }
        if timeline?.done != true && !fetchingTimeline {
            fetchingTimeline = true
            Task {
                defer { fetchingTimeline = false }
                if let t = try? await client.speakTimeline() { timeline = t }
            }
        }
    }

    /// The play / pause button on the Listen page. Like the Voices preview: it pauses while the
    /// sentence plays, and otherwise starts it again from the beginning (no resume mid-sentence).
    func playPause() {
        guard let o = onboarding else { return }
        if testPlaying { model.command("toggle") }
        else if o.played { replay() }
        else if o.running == nil { next() }
    }

    // MARK: Onboarding

    func startOnboarding() {
        loadError = nil
        onboarding = nil
        Task {
            do {
                // On launch tokenvoiced is usually still starting: wait for it, with the spinner.
                let items = try await DaemonClient.whenStarted { try await client.integrations() }
                onboarding = Onboarding(items: items, models: model.state?.models, catalog: model.state?.catalog,
                                        preferred: Locale.preferredLanguages)
            } catch {
                loadError = error.localizedDescription
            }
        }
    }

    func toggle(_ id: String) { onboarding?.toggle(id) }

    /// Items Apply would remove, while the confirmation asks about them.
    @Published var confirmRemoval: [String]?

    func next(confirmed: Bool = false) {
        guard var o = onboarding else { return }
        let move = o.next(confirmed: confirmed)
        onboarding = o
        switch move {
        case .moved: model.stopPreview()
        case .finish: finish()
        case let .send(step): send(step)
        case let .confirm(names): confirmRemoval = names
        }
    }

    func back() {
        onboarding?.back()
        model.stopPreview()
    }

    /// The play button after the first time: plays the sentence again, outside the steps.
    func replay() {
        Task {
            try? await client.speakTest()
            model.refresh()
        }
    }

    func skip() { finish() }

    private func finish() {
        OnboardingGate.markDone(.standard)
        onFinish()
    }

    private func send(_ step: Onboarding.Step) {
        Task {
            let (error, report) = await Onboarding.perform(step, with: client)
            onboarding?.finished(step, error: error, report: report, pollsSent: model.pollsSent)
            if let report { items = IntegrationItem.sorted(report.items) }
            model.refresh()
        }
    }

    // MARK: Integrations

    func loadItems() {
        Task {
            do {
                items = IntegrationItem.sorted(try await client.integrations())
                itemsError = nil
            } catch {
                itemsError = error.localizedDescription
            }
        }
    }

    func run(_ action: IntegrationAction, title: String) {
        apply(busy: [action.item], success: "\(title) \(action.done)", removes: action.removes) { try await action.run($0) }
    }

    /// "Uninstall all…" and the menu's "Uninstall Integrations…", after their confirmation.
    func uninstallAll() {
        apply(busy: Set(IntegrationItem.order), success: "Every integration removed", removes: true) { try await $0.uninstall(nil) }
    }

    /// Runs one integrations call with `busy` set, then shows its problem or `success`.
    private func apply(busy ids: Set<String>, success: String, removes: Bool,
                       _ call: @escaping (DaemonClient) async throws -> IntegrationsReport) {
        busy.formUnion(ids)
        Task {
            defer { busy.subtract(ids) }
            do {
                let report = try await call(client)
                items = IntegrationItem.sorted(report.items)
                if let problem = report.problem { show(problem, failed: true) }
                else { show(success, removed: removes) }
            } catch {
                show(error.localizedDescription, failed: true)
            }
        }
    }

    func download() {
        downloadError = nil
        Task {
            do { try await client.downloadModels(langs: []) } catch { downloadError = error.localizedDescription }
            model.refresh()
        }
    }

    func show(_ text: String, failed: Bool = false, removed: Bool = false) {
        withAnimation(.spring(duration: 0.35)) { toast = (text, failed, removed) }
        toastTask?.cancel()
        toastTask = Task {
            try? await Task.sleep(nanoseconds: failed ? 6_000_000_000 : 2_500_000_000)
            if !Task.isCancelled { withAnimation(.spring(duration: 0.35)) { toast = nil } }
        }
    }
}

/// The SF Symbol for an item's tile.
func icon(for item: String) -> String {
    ["claude": "sparkle", "codex": "chevron.left.forwardslash.chevron.right", "pi": "circle.hexagongrid",
     "aliases": "terminal", "path": "link"][item, default: "puzzlepiece"]
}
