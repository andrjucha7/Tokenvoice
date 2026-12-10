// Checks for TokenVoiceCore. Exit code 1 on any failure.
import Foundation
@testable import TokenVoiceCore

var failures = 0
var count = 0

func check(_ ok: @autoclosure () throws -> Bool, _ what: String, line: Int = #line) {
    count += 1
    do {
        if try ok() { return }
        print("FAIL line \(line): \(what)")
    } catch {
        print("FAIL line \(line): \(what) threw \(error)")
    }
    failures += 1
}

func tempDir(token: String?) -> URL {
    let dir = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
    if let token { try? token.write(to: dir.appendingPathComponent("token"), atomically: true, encoding: .utf8) }
    return dir
}

// HotkeySpec
check(HotkeySpec("ctrl+alt+space") == HotkeySpec(keyCode: 49, modifiers: HotkeySpec.control | HotkeySpec.option), "default toggle")
check(HotkeySpec("ctrl+alt+left")?.keyCode == 123, "left arrow")
check(HotkeySpec(" Cmd + Shift + R ") == HotkeySpec(keyCode: 15, modifiers: HotkeySpec.cmd | HotkeySpec.shift), "spaces and case")
for bad in ["space", "ctrl+", "ctrl+banana", "hyper+a", ""] {
    check(HotkeySpec(bad) == nil, "rejects \"\(bad)\"")
}
check(HotkeySpec("ctrl+alt+shift+m") == HotkeySpec(keyCode: 46, modifiers: HotkeySpec.control | HotkeySpec.option | HotkeySpec.shift), "mute default with shift")
for a in HotkeyAction.allCases { check(HotkeySpec(a.defaultSpec) != nil, "default for \(a)") }
check(HotkeySpec("ctrl+alt+up")?.keyCode == 126 && HotkeySpec("ctrl+alt+down")?.keyCode == 125, "up and down arrows")
// "plus" and "minus" are characters: the layout says which key types them (QWERTZ: 30 and 44),
// and without a layout they fall back to the US keys (= and -).
let qwertz: (Character) -> UInt32? = { ["+": 30, "-": 44][$0] }
check(HotkeySpec("ctrl+alt+plus", keyFor: qwertz)?.keyCode == 30, "plus from the layout")
check(HotkeySpec("ctrl+alt+minus", keyFor: qwertz)?.keyCode == 44, "minus from the layout")
check(HotkeySpec("ctrl+alt+plus")?.keyCode == 24 && HotkeySpec("ctrl+alt+minus")?.keyCode == 27, "plus/minus US fallback")
check(Config().hotkeys(keyFor: qwertz).keys[.faster]?.keyCode == 30, "config uses the layout")
check(HotkeyAction.faster.defaultSpec == "ctrl+alt+plus" && HotkeyAction.slower.defaultSpec == "ctrl+alt+minus"
      && HotkeyAction.louder.defaultSpec == "ctrl+alt+up" && HotkeyAction.quieter.defaultSpec == "ctrl+alt+down",
      "speed and volume defaults")

// S16: a spec back to its config text, as the recorder writes it.
for a in HotkeyAction.allCases {
    check(HotkeySpec(a.defaultSpec)?.text() == a.defaultSpec, "text of the \(a) default is its config string")
    check(HotkeySpec(a.defaultSpec, keyFor: qwertz)?.text(keyFor: qwertz) == a.defaultSpec, "and on QWERTZ")
}
check(HotkeySpec(keyCode: 15, modifiers: HotkeySpec.cmd | HotkeySpec.shift).text() == "shift+cmd+r", "modifiers in one order")
check(HotkeySpec(keyCode: 30, modifiers: HotkeySpec.control).text(keyFor: qwertz) == "ctrl+plus", "the layout's + key is written as plus")
check(HotkeySpec(keyCode: 24, modifiers: HotkeySpec.control).text(keyFor: qwertz) == nil, "the US = key isn't + on QWERTZ, and has no name")
check(HotkeySpec(keyCode: 122, modifiers: HotkeySpec.control).text() == nil, "an unnamed key (F1) has no text")

// S16: the shortcut as the Hotkeys section shows it, modifiers in macOS order.
check(HotkeySpec("ctrl+alt+space")?.symbols() == "⌃⌥Space", "toggle as symbols")
check(HotkeySpec("ctrl+alt+shift+m")?.symbols() == "⌃⌥⇧M", "mute as symbols")
check(HotkeySpec("ctrl+alt+left")?.symbols() == "⌃⌥←" && HotkeySpec("ctrl+alt+down")?.symbols() == "⌃⌥↓", "arrows")
check(HotkeySpec("cmd+shift+alt+ctrl+r")?.symbols() == "⌃⌥⇧⌘R", "all four in macOS order")
check(HotkeySpec("ctrl+alt+plus", keyFor: qwertz)?.symbols(keyFor: qwertz) == "⌃⌥+", "plus as the character")
check(HotkeySpec("ctrl+return")?.symbols() == "⌃↩" && HotkeySpec("ctrl+escape")?.symbols() == "⌃⎋", "return and escape")

// S16: a key press in the recorder. Flags are NSEvent.ModifierFlags raw values.
let cocoaCtrl: UInt = 1 << 18, cocoaAlt: UInt = 1 << 19, cocoaShift: UInt = 1 << 17, cocoaCmd: UInt = 1 << 20
let capsLock: UInt = 1 << 16, numericPad: UInt = 1 << 21
check(HotkeySpec(keyCode: 35, cocoaFlags: cocoaCtrl | cocoaAlt) == HotkeySpec("ctrl+alt+p"), "⌃⌥P recorded")
check(HotkeySpec(keyCode: 46, cocoaFlags: cocoaCtrl | cocoaAlt | cocoaShift | cocoaCmd) == HotkeySpec("ctrl+alt+shift+cmd+m"), "all four modifiers")
check(HotkeySpec(keyCode: 35, cocoaFlags: cocoaCmd | capsLock | numericPad) == HotkeySpec("cmd+p"), "caps lock and other flags are ignored")
check(HotkeySpec(keyCode: 35, cocoaFlags: 0) == nil, "no modifier: refused")
check(HotkeySpec(keyCode: 35, cocoaFlags: cocoaShift) == nil, "shift alone: refused (it types a capital)")
check(HotkeySpec(keyCode: 122, cocoaFlags: cocoaCtrl) == nil, "an unnamed key (F1): refused")
check(HotkeySpec(keyCode: 30, cocoaFlags: cocoaCtrl | cocoaAlt, keyFor: qwertz)?.text(keyFor: qwertz) == "ctrl+alt+plus",
      "the layout's + key is recorded as plus")

// S16: why the recorder refuses a key press.
check(HotkeySpec.refusal(keyCode: 35, cocoaFlags: 0) == "Use ⌃, ⌥ or ⌘ with the key, or it would block typing.", "bare key: says why")
check(HotkeySpec.refusal(keyCode: 35, cocoaFlags: cocoaShift)?.hasPrefix("Use ⌃, ⌥ or ⌘") == true, "shift alone counts as bare")
check(HotkeySpec.refusal(keyCode: 122, cocoaFlags: cocoaCtrl) == "TokenVoice can't use that key.", "an unnamed key with a modifier")
check(HotkeySpec.refusal(keyCode: 35, cocoaFlags: cocoaCtrl | cocoaAlt) == nil, "⌃⌥P is no refusal")

// S16: row labels, and which action already has a shortcut.
check(HotkeyAction.toggle.label == "Pause / continue" && HotkeyAction.back.label == "Back 5 seconds"
      && HotkeyAction.mute.label == "Mute the current session", "labels say what the key does (scope.md Controls)")
check(Set(HotkeyAction.allCases.map(\.label)).count == HotkeyAction.allCases.count, "every label differs")
let defaults = Config().hotkeys().keys
check(HotkeyAction.allCases.allSatisfy { defaults[$0] == $0.defaultKey() }, "an empty config has the defaults")
check(HotkeyAction.replay.conflict(HotkeySpec("ctrl+alt+left")!, in: defaults) == .back, "⌃⌥← on replay: back has it")
check(HotkeyAction.back.conflict(HotkeySpec("ctrl+alt+left")!, in: defaults) == nil, "an action's own shortcut is no conflict")
check(HotkeyAction.replay.conflict(HotkeySpec("ctrl+alt+p")!, in: defaults) == nil, "a free shortcut is no conflict")
check(HotkeyAction.toggle.conflict(HotkeySpec("ctrl+alt+m")!, in: defaults) == .voice, "⌃⌥M is voice's")
check(HotkeyAction.toggle.conflict(HotkeySpec("ctrl+alt+shift+m")!, in: defaults) == .mute, "modifiers count: ⌃⌥⇧M is mute's, not voice's")
do {
    // A hand edit gives replay and panel back's shortcut: back, first in the list, keeps it.
    var hand = defaults
    hand[.replay] = defaults[.back]
    hand[.panel] = defaults[.back]
    let (kept, dupes) = HotkeyAction.droppingDuplicates(hand)
    check(kept[.back] == defaults[.back] && kept[.replay] == nil && kept[.panel] == nil,
          "a hand-edited duplicate: the first in the list keeps the shortcut, the later ones lose it")
    check(dupes == [.replay: "hotkeys.replay: same shortcut as back", .panel: "hotkeys.panel: same shortcut as back"],
          "and each later one says whose shortcut it is")
    check(HotkeyAction.droppingDuplicates(defaults).keys == defaults && HotkeyAction.droppingDuplicates(defaults).problems.isEmpty,
          "the defaults have no duplicates")
}
do {
    let hand = "# my keys\n[hotkeys]\ntoggle = \"ctrl+alt+space\"  # play\nback = \"cmd+b\"\n\n[voices]\nde = \"anna\"\n"
    let recorded = ConfigWriter.setting("hotkeys", "toggle", to: .string("ctrl+alt+p"), in: hand)
    check(recorded == hand.replacingOccurrences(of: "\"ctrl+alt+space\"", with: "\"ctrl+alt+p\""),
          "recording a hotkey changes only its value; comments and other keys stay")
    check(Config(parsing: recorded).hotkeys().keys[.toggle] == HotkeySpec("ctrl+alt+p"), "and the app reads it back")
    let added = ConfigWriter.setting("hotkeys", "replay", to: .string("ctrl+alt+r"), in: hand)
    check(Config(parsing: added)["hotkeys", "replay"] == "ctrl+alt+r" && Config(parsing: added)["voices", "de"] == "anna",
          "a reset adds the default under [hotkeys], not under the next section")
}

// Config
let c = Config(parsing: """
# top comment
[hotkeys]
toggle = "cmd+shift+p"   # trailing
replay = "ctrl+alt+#"
[tokenvoiced]
python = /opt/py
""")
check(c["hotkeys", "toggle"] == "cmd+shift+p", "quoted value, trailing comment")
check(c["hotkeys", "replay"] == "ctrl+alt+#", "# inside quotes")
check(c["tokenvoiced", "python"] == "/opt/py", "bare value")
check(c["tokenvoiced", "missing"] == nil, "missing key")
let (keys, problems) = Config(parsing: "[hotkeys]\ntoggle = \"nope\"\nback = \"cmd+b\"").hotkeys()
check(keys[.toggle] == HotkeySpec("ctrl+alt+space"), "bad hotkey falls back")
check(keys[.back] == HotkeySpec("cmd+b"), "custom hotkey")
check(keys.count == HotkeyAction.allCases.count, "every action bound")
check(problems.count == 1, "bad hotkey reported")
check(problems[.toggle] == "hotkeys.toggle: can't use \"nope\"", "the problem is keyed by its action")
check(Config().hotkeys().problems.isEmpty, "every default parses")

// SpeakState
// The same sample the Python contract test checks tokenvoiced against (tests/test_state_contract.py).
let fixture = URL(fileURLWithPath: #filePath)
    .deletingLastPathComponent().appendingPathComponent("../../Fixtures/state.json").standardized
let json = (try? String(contentsOf: fixture, encoding: .utf8)) ?? ""
check(!json.isEmpty, "fixture readable at \(fixture.path)")
if var s = try? SpeakState.decode(Data(json.utf8)) {
    check(s.nowPlaying.positionS == 3.5, "snake_case decode")
    check(s.sessions[0].replies[1].lang == "de", "reply lang")
    check(s.nowPlaying.sentence == "Second reply, first sentence.", "sentence is text")
    check(s.nowPlaying.finished == false, "finished decodes (the Listen page's play button uses it)")
    check(s.armed == "r1" && s.sessions[0].pending == "r1", "armed and pending ids")
    check(s.voice && !s.sessions[0].muted, "voice and muted")
    check(s.speed == 1.25 && s.volume == 70, "speed and volume")
    check(s.hosts == ["switela"], "registered remote hosts")
    check(s.revoking == [.init(id: "s2", label: "TV · Codex · Terminal", until: 1700000205.5)], "a revoke in its undo window")
    check(s.revoking[0].toastText == "TV · Codex · Terminal removed", "the undo toast names the session")
    check(s.revoking[0].secondsLeft(now: Date(timeIntervalSince1970: 1700000202)) == 4, "the toast counts down, rounded up")
    check(s.revoking[0].secondsLeft(now: Date(timeIntervalSince1970: 1700000206)) == 0, "the toast is over after the window")
    check(s.settingsLabel == "1.25× · 70%", "settings label")
    s.volume = 100
    check(s.settingsLabel == "1.25×", "label without default volume")
    s.speed = 1
    check(s.settingsLabel == nil, "no label at the defaults")
    s.volume = 40
    check(s.settingsLabel == "1× · 40%", "label at normal speed")
    check(SpeakState.speeds == [0.75, 1, 1.25, 1.5, 1.75, 2] && SpeakState.volumes == Array(stride(from: 10, through: 100, by: 10)),
          "steps match tokenvoiced")
    check(s.summary == "Error: voice not loaded", "error summary")
    s.nowPlaying.error = nil
    check(s.summary == "▶ Second", "playing summary")
    s.nowPlaying.playing = false
    check(s.summary == "⏸ Second", "paused summary")
    var preview = s
    preview.nowPlaying.replyId = SpeakTimeline.testReplyId
    check(!preview.previewPlaying, "a paused preview needs no stopping")
    preview.nowPlaying.playing = true
    check(preview.previewPlaying, "the test sentence playing is a preview")
    preview.nowPlaying.replyId = s.sessions[0].replies[0].id
    check(!preview.previewPlaying, "a reply playing is not a preview: leaving a page doesn't pause it")
    s.nowPlaying.replyId = nil
    check(s.summary == "Quiet", "quiet summary")
    s.focused = nil
    check(s.summary == "No agent session focused", "unfocused summary")
    s.voice = false
    check(s.summary == "Voice off", "voice off summary")
} else {
    check(false, "state decodes")
}

// An older tokenvoiced sends no hosts.
if let s = try? SpeakState.decode(Data(json.replacingOccurrences(of: "\"hosts\": [\"switela\"],", with: "").utf8)) {
    check(s.hosts == [], "no hosts key decodes as none")
} else {
    check(false, "state without hosts decodes")
}
// S19: a release tokenvoiced lists no hosts (tests/test_build_switch.py), so the menu and the
// Integrations section's Old hooks panel show none; a dev build's keep them.
if let dev = try? SpeakState.decode(Data(json.utf8)),
   let release = try? SpeakState.decode(Data(json.replacingOccurrences(of: "\"hosts\": [\"switela\"],",
                                                                       with: "\"hosts\": [],").utf8)) {
    check(dev.remoteHostsMenu == "Remote Hosts (1)", "a dev build's menu lists its remote hosts")
    check(SpeakState.hookPlaces(hosts: dev.hosts) == "On this Mac and on remote hosts",
          "a dev build's Old hooks panel names the remote hosts")
    check(release.hosts == [] && release.remoteHostsMenu == nil, "a release's menu has no Remote Hosts item")
    check(SpeakState.hookPlaces(hosts: release.hosts) == "On this Mac", "a release's Old hooks panel names no remote hosts")
    check(SpeakState.hookPlaces(hosts: []) == "On this Mac", "the panel without a tokenvoiced names no remote hosts")
} else {
    check(false, "a release state decodes")
}
// ...and no revokes.
if let s = try? SpeakState.decode(Data(json.replacingOccurrences(of: "\"revoking\": [", with: "\"old\": [").utf8)) {
    check(s.revoking == [], "no revoking key decodes as none")
} else {
    check(false, "state without revoking decodes")
}

// Overview panel: what the overview panel shows, worked out from the state.
if var s = try? SpeakState.decode(Data(json.utf8)) {
    var sess = s.sessions[0]
    check(sess.status == .focused, "live and focused session")
    sess.focused = false
    check(sess.status == .open, "live, unfocused session is open")
    sess.live = false
    check(sess.status == .ended, "a session that isn't live has ended")
    check(sess.shortLabel == "PA · main", "short label keeps folder and branch")
    // Review: the session card's subtitle, worked out in Core.
    var sub = sess
    sub.label = "PA · main · Claude · Pane"; sub.live = true; sub.focused = true; sub.muted = false; sub.pending = nil
    check(sub.subtitle(playing: true) == "Claude · Pane · now playing", "playing")
    check(sub.subtitle(playing: false) == "Claude · Pane · current", "the focused session is current")
    sub.focused = false
    check(sub.subtitle(playing: false) == "Claude · Pane · waiting", "an open session waits")
    sub.pending = "r1"
    check(sub.subtitle(playing: false) == "Claude · Pane · new reply", "a pending reply")
    sub.muted = true
    check(sub.subtitle(playing: false) == "Claude · Pane · muted", "muted wins over a new reply")
    sub.live = false; sub.muted = false; sub.pending = nil; sub.label = "PA · main"
    check(sub.subtitle(playing: false) == "ended", "an ended session with only folder and branch")

    // S4: the status dot and the title share one tone.
    check(SpeakState.Session.Status.focused.tone == .green, "the current session is green")
    check(SpeakState.Session.Status.open.tone == .yellow, "a live session that isn't current is yellow")
    check(SpeakState.Session.Status.ended.tone == .grey, "an ended session is grey")
    check(SpeakState.Session.Status.ended.hollow && !SpeakState.Session.Status.focused.hollow
          && !SpeakState.Session.Status.open.hollow, "only an ended session's dot is a hollow ring")

    // S4: compact shows the 3 newest replies, oldest of them on top; "Show N more" opens the rest.
    // tokenvoiced sends replies newest first.
    let ten = (0..<10).map { SpeakState.Reply(id: "r\($0)", title: "t\($0)", created: Double(100 - $0), lang: "en") }
    sess.replies = ten
    check(sess.shownReplies(expanded: false).map(\.id) == ["r2", "r1", "r0"], "compact: the 3 newest, newest last")
    check(sess.shownReplies(expanded: true).map(\.id) == ten.reversed().map(\.id), "expanded: all, newest last")
    check(sess.moreText == "Show 7 more", "10 replies: Show 7 more")
    check(sess.toggleText(expanded: false) == "Show 7 more", "compact: the toggle opens the rest")
    check(sess.toggleText(expanded: true) == "Show fewer", "expanded: the toggle folds it back")
    sess.replies = Array(ten.prefix(4))
    check(sess.moreText == "Show 1 more", "4 replies: Show 1 more")
    sess.replies = Array(ten.prefix(3))
    check(sess.moreText == nil && sess.shownReplies(expanded: false).count == 3, "3 replies: no chevron")
    check(sess.toggleText(expanded: true) == nil, "3 replies: nothing to fold either")
    check(sess.toggleText(expanded: false) == nil, "3 replies: nothing to open")
    check(sess.shownReplies(expanded: true) == sess.shownReplies(expanded: false), "3 replies: expanded shows the same 3")
    var gone = sess
    gone.focused = true; gone.live = false
    check(gone.status.tone == .grey && gone.status.hollow, "a focused session that has ended is a grey ring")
    sess.replies = []
    check(sess.moreText == nil && sess.shownReplies(expanded: false).isEmpty, "no replies: no chevron")

    // 3.5 s of 9 s is 38.9%: floor to 20 segments gives 7/20.
    check(s.nowPlaying.progress == 0.35, "progress snaps down to whole segments")
    s.nowPlaying.bufferedS = 0
    check(s.nowPlaying.progress == 0, "no progress before audio arrives")
    s.nowPlaying.positionS = 12; s.nowPlaying.bufferedS = 9
    check(s.nowPlaying.progress == 1, "progress never passes the end")
    check(SpeakState.clock(0) == "0:00" && SpeakState.clock(65.9) == "1:05" && SpeakState.clock(600) == "10:00", "clock text")
    s.nowPlaying.bufferedS = 72
    check(s.nowPlaying.lengthText == "1:12…", "length is open-ended while still rendering")
    s.nowPlaying.done = true
    check(s.nowPlaying.lengthText == "1:12", "length is final once rendered")

    check(s.panelSummary == "Waiting for focus…", "armed reply waits for focus")
    s.armed = nil
    check(s.panelSummary == "Playing · PA · main", "playing summary names the session")
    s.nowPlaying.playing = false
    check(s.panelSummary == "Paused · PA · main", "paused summary")
    s.nowPlaying.replyId = nil
    check(s.panelSummary == "Idle · waiting for a reply", "idle summary")
    s.sessions = []
    check(s.panelSummary == "No sessions", "no sessions")
    s.voice = false
    check(s.panelSummary == "Voice off · replies still saved", "voice off wins")
    check(s.playback == .nothing, "nothing playing, no reply")
}
if let s = try? SpeakState.decode(Data(json.utf8)) {
    if case let .loaded(r, sess, _) = s.playback { check(r.title == "Second" && sess.id == "s1", "finds the playing reply and its session") }
    else { check(false, "finds the playing reply and its session") }
}

// S21: one "is it playing" rule. The dot, the reply row and the card all read `playback`.
if let base = try? SpeakState.decode(Data(json.utf8)) {
    // The fixture plays r2 ("Second") of s1; s2 (reply r3) is a dismissed session.
    let s1 = base.sessions[0], playingReply = s1.replies.first { $0.id == "r2" }!
    let other = base.dismissed[0], otherReply = other.replies[0]
    func with(_ change: (inout SpeakState) -> Void) -> SpeakState { var s = base; change(&s); return s }
    let playing = base, paused = with { $0.nowPlaying.playing = false }
    // (case, state, what playback must say: nil for nothing, else playing or paused)
    let table: [(String, SpeakState, Bool?)] = [
        ("playing", playing, true),
        ("paused", paused, false),
        ("voice off while the player still plays", with { $0.voice = false }, nil),
        ("voice off while paused", with { $0.voice = false; $0.nowPlaying.playing = false }, nil),
        ("the test sentence", with { $0.nowPlaying.replyId = SpeakTimeline.testReplyId; $0.nowPlaying.sessionId = nil }, nil),
        ("no reply loaded", with { $0.nowPlaying.replyId = nil; $0.nowPlaying.sessionId = nil }, nil),
        ("a reply of a dismissed session", with { $0.nowPlaying.replyId = "r3"; $0.nowPlaying.sessionId = "s2" }, nil),
        ("an unknown reply", with { $0.nowPlaying.replyId = "gone" }, nil),
    ]
    for (what, s, expected) in table {
        switch (s.playback, expected) {
        case (.nothing, nil): break
        case let (.loaded(r, sess, p), want?):
            check(r.id == "r2" && sess.id == "s1" && p == want, "\(what): playback names r2 of s1, playing \(want)")
        default: check(false, "\(what): playback is \(s.playback), expected \(String(describing: expected))")
        }
        // The three agree: the dot pulses, the row is marked and the card shows a reply only as playback says.
        let dot = s.pulses(s1), row = s.mark(of: playingReply)
        let card = s.playback.playing
        check(dot == (expected == true), "\(what): the dot pulses only while playing")
        check(row == expected.map { $0 ? .playing : .paused }, "\(what): the row shows playing, paused or nothing")
        check(card == expected, "\(what): the card agrees")
        check(!s.pulses(other) && s.mark(of: otherReply) == nil, "\(what): another session's dot and rows stay still")
        // The summary line reads the same rule (voice off and an armed reply have their own lines).
        var unarmed = s; unarmed.armed = nil
        let summary = !s.voice ? "Voice off · replies still saved"
            : expected.map { ($0 ? "Playing · " : "Paused · ") + s1.shortLabel } ?? "Idle · waiting for a reply"
        check(unarmed.panelSummary == summary, "\(what): the summary line agrees (\(unarmed.panelSummary))")
        // So does the menu bar's status (a player error has its own line).
        var clean = s; clean.nowPlaying.error = nil
        let menu = !s.voice ? "Voice off" : expected.map { ($0 ? "▶ " : "⏸ ") + playingReply.title } ?? "Quiet"
        check(clean.summary == menu, "\(what): the menu bar agrees (\(clean.summary))")
    }
}

// Paths.migrateLegacyData
do {
    let fm = FileManager.default
    let base = fm.temporaryDirectory.appendingPathComponent(UUID().uuidString)
    let old = base.appendingPathComponent("AgentVoice"), new = base.appendingPathComponent("TokenVoice")
    try! fm.createDirectory(at: old.appendingPathComponent("hooks"), withIntermediateDirectories: true)
    try! "t".write(to: old.appendingPathComponent("token"), atomically: true, encoding: .utf8)
    check(Paths.migrateLegacyData(to: new), "migration moves the AgentVoice folder")
    check((try? String(contentsOf: new.appendingPathComponent("token"), encoding: .utf8)) == "t", "token moved")
    check((try? fm.destinationOfSymbolicLink(atPath: old.path)) != nil, "old path is a symlink")
    check(fm.fileExists(atPath: old.appendingPathComponent("hooks").path), "old hook path still resolves")
    check(!Paths.migrateLegacyData(to: new), "migration runs once")
}

// DaemonClient
let client = DaemonClient(port: 9999, dataDir: tempDir(token: "abc\n"))
if let req = try? client.request("POST", "/command", body: ["action": "toggle"]) {
    check(req.url?.absoluteString == "http://127.0.0.1:9999/command", "loopback URL")
    check(req.value(forHTTPHeaderField: "Authorization") == "Bearer abc", "bearer token, trimmed")
    let body = try? JSONSerialization.jsonObject(with: req.httpBody ?? Data()) as? [String: String]
    check(body == ["action": "toggle"], "JSON body")
} else {
    check(false, "request builds")
}
if let req = try? client.focusAppRequest("com.openai.codex") {
    check(req.url?.path == "/focus/app" && req.httpMethod == "POST", "focus/app is a POST")
    let body = try? JSONSerialization.jsonObject(with: req.httpBody ?? Data()) as? [String: String]
    check(body == ["bundle_id": "com.openai.codex"], "focus/app carries the bundle id")
} else {
    check(false, "focus/app request builds")
}
// LaunchFocus: tokenvoiced is down for the first try, and the user switches apps meanwhile.
final class LaunchLog: @unchecked Sendable {
    var front = "com.apple.Terminal"
    var posts: [String] = []
    var up = false
}
let launch = LaunchLog()
await LaunchFocus.announce(
    retries: 5,
    frontmost: { launch.front },
    post: { id in launch.posts.append(id); return launch.up },
    pause: { launch.front = "com.anthropic.claudefordesktop"; launch.up = true }
)
check(launch.posts.last == "com.anthropic.claudefordesktop", "the launch retry posts the app in front now")
check(launch.posts.count == 2, "the launch retry stops once tokenvoiced has it")
let noToken = DaemonClient(port: 9999, dataDir: tempDir(token: nil))
do {
    _ = try noToken.request("GET", "/state")
    check(false, "missing token throws")
} catch {
    check(error as? DaemonClient.Failure == .noToken, "missing token throws noToken")
}
let started = Date()
let healthy = await DaemonClient(port: 1, dataDir: tempDir(token: "abc")).healthy()
check(!healthy, "nothing on port 1")
check(Date().timeIntervalSince(started) < 2.5, "unreachable fails within the timeout")

// MARK: - S8b: /state models and adapters, /integrations, the onboarding

if let s = try? SpeakState.decode(Data(json.utf8)) {
    check(s.models?.state == .failed && s.models?.doneBytes == 170_000_000 && s.models?.totalBytes == 507_577_266
          && s.models?.error == "english/model.safetensors: network is unreachable", "models decode")
    check(s.models?.languages["de"] == SpeakState.Models(state: .failed, doneBytes: 50_000_000, totalBytes: 253_789_106,
                                                         error: "german/tokenizer.json: network is unreachable"),
          "each language's download decodes")
    check(s.models?.megabytes == "170 / 507 MB" && s.models?.label.hasPrefix("Failed · english") == true, "models label")
    check(s.adapters.count == 1 && s.adapters[0].updateNeeded && s.adapters[0].version == 1 && s.adapters[0].host == "local",
          "adapters decode")
    check(s.adapters[0].fix == "Update Claude in the table", "a local adapter is updated in the table")
    var remote = s.adapters[0]
    remote.host = "switela"
    check(remote.fix == "Run tokenvoice remote setup switela" && remote.title == "Claude hook/1 on switela", "a remote adapter")
}
let older = json.replacingOccurrences(of: #"\"adapters\": \[[^\]]*\],"#, with: "", options: .regularExpression)
    .components(separatedBy: "\n").filter { !$0.contains(#""models":"#) }.joined(separator: "\n")
if let s = try? SpeakState.decode(Data(older.utf8)) {
    check(older != json && s.models == nil && s.adapters == [], "an older tokenvoiced sends no models and adapters")
} else {
    check(false, "state without models and adapters decodes")
}
let nullModels = json.components(separatedBy: "\n").map { $0.contains(#""models":"#) ? #"  "models": null,"# : $0 }
    .joined(separator: "\n")
if let s = try? SpeakState.decode(Data(nullModels.utf8)) {
    check(s.models == nil, "models null decodes")
} else {
    check(false, "state with models null decodes")
}

let igURL = fixture.deletingLastPathComponent().appendingPathComponent("integrations.json")
let igJSON = (try? Data(contentsOf: igURL)) ?? Data()
let report = try? IntegrationsReport.decode(igJSON)
check(report != nil, "integrations fixture decodes")
if let report {
    check(report.items.map(\.item) == IntegrationItem.order, "every item, in order")
    check(report.items.map(\.state) == [.installed, .missing, .updateNeeded, .edited, .missing], "item states")
    check(report.items[1].notFound && report.items[1].stateText == "not found" && report.items[1].action == nil,
          "an undetected harness is not found and has no button")
    check(report.items.map { $0.action?.label ?? "-" } == ["Remove", "-", "Update", "Repair", "Install"], "the table's buttons")
    check(report.changed.count == 2 && report.problem == "/Users/me/.codex/hooks.json: not valid JSON; left it alone",
          "a skipped file is the problem")
    check(report.rc == "~/.zshrc", "the install report names the rc file")
}
check((try? IntegrationsReport.decode(Data(#"{"items": [{"item": "pi", "state": "missing", "detected": false, "version": null, "detail": ""}]}"#.utf8)))?
        .items.first?.version == nil, "GET /integrations has only items, version may be null")
check((try? IntegrationsReport.decode(Data(#"{"changed": [], "skipped": [], "items": []}"#.utf8)))?.rc == nil,
      "a report without rc (an older tokenvoiced) decodes")

// MARK: - S24: a reply in a language that isn't downloaded

if var s = try? SpeakState.decode(Data(json.utf8)) {
    let de = s.sessions[0].replies[1]
    check(de.lang == "de", "the fixture has a German reply")
    check(s.languageNote(for: de) == .init(lang: "de", text: "German didn't download", canDownload: true),
          "a failed language: the row says so and offers Download")
    s.models?.languages["de"] = nil
    check(s.languageNote(for: de) == .init(lang: "de", text: "German isn't downloaded", canDownload: true),
          "a missing language: \"German isn't downloaded\" with Download")
    s.models?.languages["de"] = .init(state: .downloading, doneBytes: 1, totalBytes: 2)
    check(s.languageNote(for: de)?.canDownload == false && s.languageNote(for: de)?.text == "Downloading German…",
          "while it downloads, no Download button")
    s.models?.languages["de"] = .init(state: .present)
    check(s.languageNote(for: de) == nil, "the note goes once the language is installed")
    s.models?.languages["de"] = nil
    s.nowPlaying.replyId = nil
    s.sessions[0].replies.reverse()  // the German reply is the newest
    check(s.cardLanguageNote?.lang == "de", "nothing loaded: the card shows the focused session's newest reply's note")
    s.models?.languages["de"] = .init(state: .present)
    check(s.cardLanguageNote == nil, "and drops it once the language is here")
    s.models = nil
    check(s.languageNote(for: de) == nil, "no models in /state: no note")
}

final class FakeSetup: SetupClient, @unchecked Sendable {
    var items: [IntegrationItem]
    var calls: [String] = []
    var failInstall: String?
    var failDownload = false
    var skipUninstall: String?  // a file uninstall leaves alone, with why
    init(_ items: [IntegrationItem]) { self.items = items }

    func integrations() async throws -> [IntegrationItem] { calls.append("integrations"); return items }
    func install(_ ids: [String]) async throws -> IntegrationsReport {
        calls.append("install " + ids.joined(separator: ","))
        if let failInstall { throw DaemonClient.Failure.http(400, failInstall) }
        for i in items.indices where ids.contains(items[i].item) { items[i].state = .installed }
        return IntegrationsReport(items: items, rc: ids.contains("aliases") ? "~/.bashrc" : nil)
    }
    func uninstall(_ ids: [String]?) async throws -> IntegrationsReport {
        calls.append("uninstall " + (ids?.joined(separator: ",") ?? "*"))
        if let skipUninstall { return IntegrationsReport(skipped: [.init(file: "~/.zshrc", why: skipUninstall)], items: items) }
        for i in items.indices where ids?.contains(items[i].item) ?? true { items[i].state = .missing }
        return IntegrationsReport(items: items)
    }
    func downloadModels(langs: [String]) async throws {
        calls.append("download " + (langs.isEmpty ? "required" : langs.joined(separator: ",")))
        if failDownload { throw DaemonClient.Failure.http(500, "disk full") }
    }
    func speakTest() async throws { calls.append("speak/test") }
}

let fresh = [
    IntegrationItem(item: "pi", state: .missing, detected: false),
    IntegrationItem(item: "claude", state: .missing, detected: true),
    IntegrationItem(item: "codex", state: .edited, detected: true),
    IntegrationItem(item: "aliases", state: .missing, detected: true),
    IntegrationItem(item: "path", state: .installed, detected: true),
]
/// Presses Next and, when it asks to confirm a removal, presses Remove.
func drive(_ o: inout Onboarding, _ client: FakeSetup) async -> Onboarding.Move {
    var move = o.next()
    if case .confirm = move { move = o.next(confirmed: true) }
    if case let .send(step) = move {
        let (err, rep) = await Onboarding.perform(step, with: client)
        o.finished(step, error: err, report: rep)
    }
    return move
}

do {
    let fake = FakeSetup(fresh)
    var o = Onboarding(items: fresh, models: .init(state: .missing))
    check(o.items.map(\.item) == IntegrationItem.order, "onboarding rows in order")
    check(o.ticks == ["claude", "codex", "aliases", "path"], "every item on this Mac starts ticked, installed or not")
    check(o.downloadTicked && o.testTicked, "the download and the test sentence start ticked")
    check(o.isTicked(o.items[4]) && o.canTick(o.items[4]) && o.toRemove.isEmpty, "an installed item is ticked and can be unticked")
    check(o.toInstall == ["claude", "codex", "aliases"], "only what isn't installed yet is installed")
    o.toggle("pi")
    check(!o.ticks.contains("pi") && !o.canTick(o.items[2]), "a harness that isn't here can't be ticked")
    o.toggle("codex"); o.toggle("codex")
    check(o.ticks.contains("codex"), "toggle")
    check(o.items(on: .agents).map(\.item) == ["claude", "codex", "pi"] && o.items(on: .shell).map(\.item) == ["aliases", "path"],
          "agents and shell pages")

    _ = await drive(&o, fake); _ = await drive(&o, fake)
    check(o.page == .shell && o.nextLabel == "Install" && fake.calls.isEmpty, "Welcome and Agents send nothing")
    fake.failInstall = "~/.codex/hooks.json is not valid JSON"
    _ = await drive(&o, fake)
    check(fake.calls == ["install claude,codex,aliases"], "Install posts exactly the ticked items in one request")
    check(o.page == .shell && o.error == "~/.codex/hooks.json is not valid JSON" && o.nextLabel == "Retry",
          "a failed install stays on its page with its error")
    o.back()
    check(o.page == .agents && o.error == nil, "back clears the error")
    _ = await drive(&o, fake)
    fake.failInstall = nil
    _ = await drive(&o, fake)
    check(fake.calls.last == "install claude,codex,aliases" && o.page == .voices && o.codexInstalled, "Retry installs, Next goes on")
    check(o.toInstall.isEmpty && o.items.filter { $0.state == .installed }.count == 4, "installed items count as done")

    check(o.nextLabel == "Download", "Voices offers the download")
    fake.failDownload = true
    _ = await drive(&o, fake)
    check(o.page == .voices && o.error == "disk full", "a refused download stays with its error")
    fake.failDownload = false
    _ = await drive(&o, fake)
    check(fake.calls.suffix(2) == ["download required", "download required"] && o.downloading && !o.canGoNext, "Retry posts the download; Next waits")
    o.update(models: .init(state: .downloading, doneBytes: 254_000_000, totalBytes: 508_000_000))
    check(o.models?.fraction == 0.5 && o.page == .voices, "progress from /state.models")
    o.update(models: .init(state: .failed, doneBytes: 254_000_000, error: "network is unreachable"))
    check(o.error == "network is unreachable" && o.canGoNext && o.nextLabel == "Retry", "a failed download shows its error")
    _ = await drive(&o, fake)
    check(fake.calls.last == "download required" && o.error == nil, "Retry posts /models/download again")
    o.update(models: .init(state: .present, languages: [
        "en": .init(state: .present), "de": .init(state: .failed, error: "german/tokenizer.json: timed out")]))
    check(o.page == .listen && o.error == nil, "English in place moves on to Listen, even if German failed")

    _ = await drive(&o, fake)
    check(fake.calls.last == "speak/test" && o.played && o.page == .listen, "Listen plays the test sentence")
    _ = await drive(&o, fake)
    check(o.page == .done && fake.calls.filter { $0 == "speak/test" }.count == 1, "then Next")
    let closed = await drive(&o, fake)
    check(closed == .finish, "Close finishes")
}

// MARK: - S24: the onboarding chooses the languages

let s24Catalog = SpeakState.Catalog(languages: [
    .init(code: "en", name: "English", sizeBytes: 253_000_000, required: true), .init(code: "de", name: "German", sizeBytes: 254_000_000),
    .init(code: "es", name: "Spanish", sizeBytes: 255_000_000), .init(code: "fr", name: "French", sizeBytes: 256_000_000)], voices: [])
do {
    let fake = FakeSetup(fresh)
    var o = Onboarding(items: fresh, models: .init(state: .missing), catalog: s24Catalog, preferred: ["fr-CH", "de-CH", "en"])
    check(o.languages == ["en", "fr"], "English and the Mac's first preferred language in the catalog start ticked")
    check(o.downloadMegabytes == 509, "the size shown is the ticked languages'")
    o.toggleLanguage("en")
    check(o.languages.contains("en") && !o.canTickLanguage("en"), "English can't be unticked")
    o.toggleLanguage("fr")
    check(o.languages == ["en"] && o.downloadMegabytes == 253, "unticking French drops its size")
    o.toggleLanguage("fr"); o.toggleLanguage("es")
    for _ in 0..<4 { _ = await drive(&o, fake) }
    check(o.page == .voices && fake.calls.last == "download en,es,fr", "Download posts only the ticked languages, in the catalog's order")
    check(!o.canTickLanguage("de"), "the languages are fixed while they download")
    check(Onboarding(items: fresh, models: nil, catalog: s24Catalog, preferred: ["pt-BR", "es-419", "fr"]).languages == ["en", "es"],
          "the first preferred language TokenVoice speaks")
    check(Onboarding(items: fresh, models: nil, catalog: s24Catalog, preferred: ["it-IT", "en-GB", "fr"]).languages == ["en"],
          "English first in the preferred languages ticks nothing more")
    check(Onboarding(items: fresh, models: nil).downloadLangs == [], "without a catalog: no languages named, tokenvoiced fetches its required ones")
    // A fresh launch: /integrations answers before the first /state, so the catalog comes later.
    var late = Onboarding(items: fresh, models: nil, catalog: nil, preferred: ["fr-CH"])
    late.update(catalog: s24Catalog)
    check(late.catalog == s24Catalog && late.languages == ["en", "fr"] && late.downloadLangs == ["en", "fr"],
          "a catalog that arrives after the window opened still offers the choice and pre-ticks French")
    late.toggleLanguage("fr")
    late.update(catalog: s24Catalog)
    check(late.languages == ["en"], "a later /state doesn't undo the user's choice")
}

// MARK: - S25: the catalog says which languages are required, so adding one needs no Swift edit

let s25Catalog = SpeakState.Catalog(languages: s24Catalog.languages.map {
    .init(code: $0.code, name: $0.name, sizeBytes: $0.sizeBytes, required: ["en", "de"].contains($0.code)) }, voices: [])
do {
    var o = Onboarding(items: fresh, models: nil, catalog: s25Catalog, preferred: ["fr-CH"])
    check(o.languages == ["en", "de", "fr"], "every required language starts ticked, with the preferred one")
    o.toggleLanguage("de")
    check(o.languages.contains("de") && !o.canTickLanguage("de") && o.canTickLanguage("fr"), "German, once required, can't be unticked")
    typealias M = SpeakState.Models
    let m = M(state: .present, languages: ["en": M(state: .present), "de": M(state: .present), "fr": M(state: .present)])
    check(m.control(for: s25Catalog.languages[1]) == .required && m.control(for: s25Catalog.languages[3]) == .remove,
          "a required German offers no Remove; French does")
    let s = try? SpeakState.decode(Data(json.utf8))
    check(s?.catalog?.languages.map(\.required) == [true, false, false, false], "the catalog's required flags decode")
}

do {
    // The required languages win: an optional one still downloading neither shows Voices nor holds Next.
    let all = fresh.map { var i = $0; if !i.notFound { i.state = .installed }; return i }
    let fake = FakeSetup(all)
    let busy = SpeakState.Models(state: .downloading, ready: true)
    check(SpeakState.Models(state: .downloading).ready == false && SpeakState.Models(state: .present).ready,
          "without a ready flag, only present voices are ready")
    var o = Onboarding(items: all, models: busy)
    for _ in 0..<3 { _ = await drive(&o, fake) }
    check(o.page == .listen && o.canGoNext, "Voices is skipped while only an optional language downloads")
    var v = Onboarding(items: all, models: .init(state: .downloading))
    for _ in 0..<3 { _ = await drive(&v, fake) }
    check(v.page == .voices && !v.canGoNext, "Voices waits while a required language downloads")
    v.update(models: busy)
    check(v.page == .listen, "Voices moves on once the required languages are here")
    check((try? SpeakState.decode(Data(json.utf8)))?.models?.ready == false, "ready decodes")
    let busyJSON = json.replacingOccurrences(of: #""state": "failed", "ready": false"#, with: #""state": "downloading", "ready": true"#)
    check((try? SpeakState.decode(Data(busyJSON.utf8)))?.models?.ready == true, "ready decodes apart from the state")
}

do {
    // Everything installed, the voices here, nothing to play: every step is passed over.
    let all = fresh.map { var i = $0; if !i.notFound { i.state = .installed }; return i }
    let fake = FakeSetup(all)
    var o = Onboarding(items: all, models: .init(state: .present))
    o.testTicked = false
    for _ in 0..<3 { _ = await drive(&o, fake) }
    check(o.page == .listen, "Voices is skipped when the voices are here")
    o.back()
    check(o.page == .shell, "back skips the Voices page too")
    for _ in 0..<2 { _ = await drive(&o, fake) }
    check(o.page == .done && fake.calls.isEmpty && !o.canGoBack, "nothing changed sends nothing; Done has no Back")

    // The download unticked: no download, and Listen is passed over (nothing to play).
    var u = Onboarding(items: all, models: .init(state: .missing))
    u.downloadTicked = false
    for _ in 0..<3 { _ = await drive(&u, fake) }
    check(u.page == .voices && u.nextLabel == "Next", "an unticked download")
    _ = await drive(&u, fake)
    check(u.page == .done && fake.calls.isEmpty, "no download, and Listen is passed over")
    check(u.codexInstalled, "Codex set up before still gets the /hooks note")
    check(!Onboarding(items: fresh, models: nil).codexInstalled, "no note without Codex")
}

do {
    // S26: Done page: new-terminal note only after the aliases were installed.
    let plain = "Start claude or codex in a terminal. Replies are read when they arrive."
    func finish(_ items: [IntegrationItem], _ fake: FakeSetup, untick: String? = nil) async -> Onboarding {
        var x = Onboarding(items: items, models: .init(state: .present))
        x.testTicked = false
        if let untick { x.toggle(untick) }
        while x.page != .done { _ = await drive(&x, fake) }
        return x
    }
    let fake = FakeSetup(fresh)
    let o = await finish(fresh, fake)
    check(fake.calls.contains { $0.hasPrefix("install ") && $0.contains("aliases") }, "setup installed the aliases")
    check(o.sourceCommand == "source ~/.bashrc", "the command names the rc file from the report")
    check(o.doneMessage == "Open a new Terminal window and start claude or codex there. Replies are read when they arrive.",
          "Done says to open a new Terminal window")

    let n = await finish(fresh, FakeSetup(fresh), untick: "aliases")
    check(n.sourceCommand == nil && n.doneMessage == plain, "no aliases installed: Done reads as before")

    let all = fresh.map { var i = $0; if !i.notFound { i.state = .installed }; return i }
    let a = await finish(all, FakeSetup(all))
    check(a.sourceCommand == nil && a.doneMessage == plain, "aliases there before setup: no note")
    check(Onboarding(items: fresh, models: nil).doneMessage
          == "Start claude or codex in a terminal. Replies are read once the voices are downloaded (Settings…).",
          "the voices still to download")

    // Installed, then Back and unticked: the aliases are gone, so there is nothing to source.
    var b = Onboarding(items: fresh, models: .init(state: .present))
    b.testTicked = false
    let undo = FakeSetup(fresh)
    while b.page != .shell { _ = await drive(&b, undo) }
    _ = await drive(&b, undo)
    check(b.sourceCommand == "source ~/.bashrc" && b.page != .shell, "the aliases went in")
    b.back()
    b.toggle("aliases")
    _ = await drive(&b, undo)
    check(undo.calls.contains("uninstall aliases"), "the aliases came out again")
    while b.page != .done { _ = await drive(&b, undo) }
    check(b.sourceCommand == nil && b.doneMessage == plain, "aliases removed again: no note")
}

do {
    // Unticking an installed item removes it; ticking installs; both in one Next.
    let all = fresh.map { var i = $0; if !i.notFound { i.state = .installed }; return i }
    let fake = FakeSetup(all)
    var o = Onboarding(items: all, models: .init(state: .present))
    o.toggle("path"); o.toggle("codex")
    check(o.toRemove == ["codex", "path"] && o.pending(o.items[4]) && !o.pending(o.items[0]), "unticked installed items are to remove")
    for _ in 0..<2 { _ = await drive(&o, fake) }
    check(o.page == .shell && o.nextLabel == "Apply", "the shell page applies removals")
    _ = await drive(&o, fake)
    check(fake.calls == ["uninstall codex,path"] && o.page == .listen, "Apply posts uninstall with the unticked items")
    check(o.toRemove.isEmpty && !o.isTicked(o.items[4]), "once removed, nothing is left to remove")
    o.back(); o.toggle("path")
    _ = await drive(&o, fake)
    check(fake.calls.last == "install path" && o.nextLabel != "Apply", "ticking it again installs it")
}

do {
    // Apply asks before it removes anything; Cancel changes nothing; installing alone doesn't ask.
    let all = fresh.map { var i = $0; if !i.notFound { i.state = .installed }; return i }
    let fake = FakeSetup(all)
    var o = Onboarding(items: all, models: .init(state: .present))
    o.toggle("path"); o.toggle("codex")
    for _ in 0..<2 { _ = await drive(&o, fake) }
    check(o.needsConfirmation && o.removalTitles == ["Codex", "tokenvoice command"], "Apply needs a confirmation that names what goes")
    let cancelled = o
    check(o.next() == .confirm(removing: ["Codex", "tokenvoice command"]), "Next asks first")
    check(fake.calls.isEmpty && o == cancelled && o.page == .shell, "cancelling makes no calls and keeps the items unticked")
    _ = await drive(&o, fake)
    check(fake.calls == ["uninstall codex,path"], "Remove goes ahead")

    let f2 = FakeSetup(fresh)
    var i = Onboarding(items: fresh, models: .init(state: .present))
    for _ in 0..<2 { _ = await drive(&i, f2) }
    check(!i.needsConfirmation && i.removalTitles.isEmpty, "installing alone needs no confirmation")
    if case .send = i.next() {} else { check(false, "installing alone runs at once") }
}

do {
    // One Next both removes and installs: removals first, then installs.
    let fake = FakeSetup(fresh)
    var o = Onboarding(items: fresh, models: .init(state: .present))
    o.toggle("path")
    for _ in 0..<2 { _ = await drive(&o, fake) }
    _ = await drive(&o, fake)
    check(fake.calls == ["uninstall path", "install claude,codex,aliases"] && o.page == .listen, "Apply removes, then installs")
    check(o.toInstall.isEmpty && o.toRemove.isEmpty, "after Apply nothing is pending")

    // A removal tokenvoiced couldn't finish stops there: nothing is installed, the page shows why.
    let stuck = FakeSetup(fresh)
    stuck.skipUninstall = "edited by hand"
    var q = Onboarding(items: fresh, models: .init(state: .present))
    q.toggle("path")
    for _ in 0..<2 { _ = await drive(&q, stuck) }
    _ = await drive(&q, stuck)
    check(stuck.calls == ["uninstall path"] && q.page == .shell && q.error != nil && q.nextLabel == "Retry",
          "a failed removal installs nothing and offers Retry")

    // A removal that worked stays shown when the install after it fails, and Retry only installs.
    let half = FakeSetup(fresh)
    half.failInstall = "no space"
    var h = Onboarding(items: fresh, models: .init(state: .present))
    h.toggle("path")
    for _ in 0..<2 { _ = await drive(&h, half) }
    _ = await drive(&h, half)
    check(h.error != nil && h.toRemove.isEmpty && h.items.first { $0.item == "path" }?.state == .missing,
          "a failed install keeps the removal's report")
    half.failInstall = nil
    _ = await drive(&h, half)
    check(half.calls == ["uninstall path", "install claude,codex,aliases", "install claude,codex,aliases"],
          "Retry doesn't remove again")
}

do {
    let fake = FakeSetup(fresh)
    let row = fresh[2]  // codex, edited
    check(row.action == .repair("codex"), "edited → Repair")
    let rep = try await row.action!.run(fake)
    check(fake.calls == ["install codex"] && rep.items[2].state == .installed, "Repair posts install with that one item")
    _ = try await IntegrationAction.remove("claude").run(fake)
    check(fake.calls.last == "uninstall claude", "Remove posts uninstall with that one item")
    _ = try await fake.uninstall(nil)
    check(fake.calls.last == "uninstall *", "Uninstall all sends no items")
}

do {
    // A harness whose folder is gone while our entries are still in its files (review S8b):
    // its row offers Remove, and the onboarding doesn't tick it.
    let gone = IntegrationItem(item: "codex", state: .edited, detected: false)
    check(!gone.notFound && gone.action == .remove("codex"), "a leftover harness can be removed")
    check(IntegrationItem(item: "pi", state: .installed, detected: false).action == .remove("pi"), "an installed leftover too")
    let o = Onboarding(items: [gone], models: nil)
    check(o.ticks.isEmpty && !o.canTick(gone), "the onboarding doesn't install a harness that isn't here")
}

do {
    // A /state poll sent before Retry can still say failed (review S8b): the retried
    // download's success clears the old error.
    let fake = FakeSetup(fresh)
    var o = Onboarding(items: fresh, models: .init(state: .failed, error: "network is unreachable"))
    for _ in 0..<3 { _ = await drive(&o, fake) }
    check(o.page == .voices, "on the Voices page")
    let move = o.next()
    o.update(models: .init(state: .failed, error: "network is unreachable"))  // the stale poll
    if case let .send(step) = move { o.finished(step, error: nil) }
    check(o.error == nil && o.downloading, "a retried download drops the old error")
}

do {
    // …and a poll sent before the retry that answers after it finished can't bring it back
    // (review S8b): polls are numbered when sent, and the step records the last one.
    let fake = FakeSetup(fresh)
    var o = Onboarding(items: fresh, models: .init(state: .failed, error: "network is unreachable"))
    for _ in 0..<3 { _ = await drive(&o, fake) }
    let move = o.next()
    if case let .send(step) = move { o.finished(step, error: nil, pollsSent: 7) }
    o.update(models: .init(state: .failed, error: "network is unreachable"), poll: 7)  // sent before
    check(o.error == nil && o.downloading, "a late stale poll keeps the old error away")
    o.update(models: .init(state: .failed, error: "disk full"), poll: 8)  // sent after
    check(o.error == "disk full", "a poll sent after the retry still reports a new failure")
}

do {
    let d = UserDefaults(suiteName: "tokenvoice-checks-\(UUID().uuidString)")!
    check(OnboardingGate.shouldOpen(d), "onboarding opens while onboarded is unset")
    OnboardingGate.markDone(d)
    check(!OnboardingGate.shouldOpen(d), "and not after it is set")
}

do {
    // The real client's requests.
    let c = DaemonClient(port: 9999, dataDir: tempDir(token: "abc"))
    let all = try c.request("POST", "/integrations/uninstall", body: [:])
    check(String(data: all.httpBody ?? Data(), encoding: .utf8) == "{}", "uninstall all posts no items")
    check(DaemonClient.Failure.http(409, "the voices aren't downloaded yet").localizedDescription == "the voices aren't downloaded yet",
          "tokenvoiced's error text is shown")
}

// MARK: - S8b: the Listen page's timeline (GET /speak/test)
do {
    let json = #"""
    {"reply_id": "speak-test", "step_s": 0.04, "levels": [0.0, 1.0, 0.5, 0.0], "done": true, "length_s": 0.16,
                 "sentences": [{"text": "Hi there.", "start_s": 0.0, "end_s": 0.1}, {"text": "Go on.", "start_s": 0.12, "end_s": 0.16}]}
    """#
    let t = try? SpeakTimeline.decode(Data(json.utf8))
    check(t?.levels == [0, 1, 0.5, 0] && t?.sentences.count == 2 && t?.done == true, "timeline decodes")
    if let t {
        check(t.level(at: 0.06) == 1, "a window's level sits at its middle")
        check(abs(t.level(at: 0.08) - 0.75) < 1e-9, "levels in between are blended")
        check(t.level(at: -1) == 0 && t.level(at: 5) == 0, "silent outside the sentence")
        check(t.text == "Hi there. Go on.", "text joins the sentences")
        check(t.spokenCount(at: 0) == 0, "nothing spoken before it starts")
        check(t.spokenCount(at: 0.01) == 2, "the first word shows whole")
        check(t.spokenCount(at: 0.06) == 9, "word by word")
        check(t.spokenCount(at: 0.11) == 9, "the gap keeps the first sentence")
        check(t.spokenCount(at: 0.125) == 12, "into the second sentence")
        check(t.spokenCount(at: 1) == t.text.count, "everything after the end")
    }
    let t0 = Date(timeIntervalSince1970: 1000)
    let clock = PlayClock(position: 1, at: t0, playing: true, speed: 1.5, length: 2)
    check(abs(clock.position(at: t0.addingTimeInterval(0.2)) - 1.3) < 1e-6, "the clock runs on at the speed")
    check(clock.position(at: t0.addingTimeInterval(9)) == 2, "and stops at the end")
    var paused = clock; paused.playing = false
    check(paused.position(at: t0.addingTimeInterval(1)) == 1, "a paused clock stands still")
}

do {
    // The onboarding window opens while tokenvoiced is still starting: it waits for it
    // instead of showing "Can't reach tokenvoiced" at once (S8b try-it).
    var tries = 0
    let answer = try? await DaemonClient.whenStarted(within: 1, every: 0.01) { () async throws -> String in
        tries += 1
        if tries == 1 { throw DaemonClient.Failure.noToken }  // first launch: no token file yet
        if tries < 4 { throw DaemonClient.Failure.unreachable("refused") }
        return "items"
    }
    check(answer == "items" && tries == 4, "a starting tokenvoiced is asked again until it answers")

    var other = 0
    do {
        _ = try await DaemonClient.whenStarted(within: 1, every: 0.01) { () async throws -> String in
            other += 1; throw DaemonClient.Failure.http(500, "broken")
        }
        check(false, "an answer with an error is thrown")
    } catch {
        check(error as? DaemonClient.Failure == .http(500, "broken") && other == 1, "a real error isn't retried")
    }

    let start = Date()
    do {
        _ = try await DaemonClient.whenStarted(within: 0.1, every: 0.02) { () async throws -> String in
            throw DaemonClient.Failure.unreachable("refused")
        }
        check(false, "a tokenvoiced that never starts gives up")
    } catch {
        check(error as? DaemonClient.Failure == .unreachable("refused") && Date().timeIntervalSince(start) < 1,
              "it gives up after the wait with the last error")
    }
}

// MARK: - S9: ConfigWriter (D3: the app writes config.toml, keeping every other byte)

do {
    let hand = """
    # my settings
    [playback]
    pause_on_leave = false   # off for now

    [voices]  # per language
    en = "jane"

    [hotkeys]
    toggle = "cmd+shift+p"
    """
    let flipped = ConfigWriter.setting("playback", "pause_on_leave", to: .bool(true), in: hand)
    check(flipped == hand.replacingOccurrences(of: "pause_on_leave = false   # off", with: "pause_on_leave = true   # off"),
          "a set key changes only its value, keeping its comment")
    let added = ConfigWriter.setting("voices", "de", to: .string("michael"), in: hand)
    check(added == hand.replacingOccurrences(of: "en = \"jane\"\n", with: "en = \"jane\"\nde = \"michael\"\n"),
          "a missing key goes after the section's last line")
    check(Config(parsing: added)["voices", "de"] == "michael" && Config(parsing: added)["voices", "en"] == "jane",
          "the header with a comment is found")
    let section = ConfigWriter.setting("storage", "max_mb", to: .int(50), in: hand)
    check(section == hand + "\n\n[storage]\nmax_mb = 50\n", "a missing section is added at the end")
    check(ConfigWriter.setting("storage", "idle_days", to: .int(3), in: "") == "[storage]\nidle_days = 3\n",
          "an empty file gets the section and key")
    check(ConfigWriter.setting("storage", "max_mb", to: .int(5), in: "[storage]\nmax_mb = 20\n") == "[storage]\nmax_mb = 5\n",
          "a value in the last section")
    let twice = "[a]\nx = 1\n[b]\nx = 2\n"
    check(ConfigWriter.setting("b", "x", to: .int(9), in: twice) == "[a]\nx = 1\n[b]\nx = 9\n", "only that section's key")
    let commented = "[voices]\n# de = \"anna\"\n"
    check(ConfigWriter.setting("voices", "de", to: .string("michael"), in: commented) == commented + "de = \"michael\"\n",
          "a commented-out key is left alone")
    check(ConfigWriter.setting("voices", "en", to: .string(#"a"b\c"#), in: "") == "[voices]\nen = \"a\\\"b\\\\c\"\n",
          "strings are escaped")
    check(ConfigWriter.setting("voices", "en", to: .string("anna"), in: "[voices]\nen=\"jane\"") == "[voices]\nen=\"anna\"",
          "no spaces and no final newline stay as they were")
    let headed = "[voices]\nen = \"jane\"\n\n# How much history to keep\n[storage]\nmax_mb = 20\n"
    check(ConfigWriter.setting("voices", "de", to: .string("michael"), in: headed)
            == "[voices]\nen = \"jane\"\nde = \"michael\"\n\n# How much history to keep\n[storage]\nmax_mb = 20\n",
          "a comment right above the next header stays with that header")

    // The file: created when missing (with its folder), replaced whole, other bytes kept.
    let dir = tempDir(token: nil).appendingPathComponent("TokenVoice")
    let url = dir.appendingPathComponent("config.toml")
    try ConfigWriter.set("storage", "max_mb", to: .int(50), at: url)
    check((try? String(contentsOf: url, encoding: .utf8)) == "[storage]\nmax_mb = 50\n", "a missing file is created")
    try hand.write(to: url, atomically: true, encoding: .utf8)
    try ConfigWriter.set("voices", "en", to: .string("anna"), at: url)
    check((try? String(contentsOf: url, encoding: .utf8)) == hand.replacingOccurrences(of: "en = \"jane\"", with: "en = \"anna\""),
          "the file keeps every other byte")
    check(((try? FileManager.default.contentsOfDirectory(atPath: dir.path)) ?? []) == ["config.toml"], "no temp file is left")
} catch {
    check(false, "ConfigWriter threw \(error)")
}

// MARK: - S9: /state config, catalog and config_problems (the main window's Voices and General)

do {
    let s = try? SpeakState.decode(Data(json.utf8))
    check(s?.config == SpeakState.ConfigInEffect(pauseOnLeave: false, voices: ["en": "jane", "de": "anna", "es": "jane", "fr": "jane"],
                                                 maxMb: 20, idleDays: 7),
          "config in effect decodes")
    check(s?.catalog?.languages.map(\.code) == ["en", "de", "es", "fr"] && s?.catalog?.languages.map(\.name) == ["English", "German", "Spanish", "French"]
          && s?.catalog?.languages[3].sizeBytes == 253_789_543 && s?.catalog?.voices.map(\.id) == ["jane", "michael"], "catalog decodes")
    check(s?.catalog?.storage?.maxMb.choices == [5, 10, 20, 50, 100, 200, 500, 1000] && s?.catalog?.storage?.idleDays.min == 1
          && s?.catalog?.storage?.idleDays.max == 365, "the storage pickers' choices decode")
    check(s?.configProblems == ["playback.pause_on_leave must be true or false"], "config problems decode")
    let five = SpeakState.Catalog(languages: [], voices: [
        .init(id: "jane", name: "Sarah", gender: "female"), .init(id: "anna", name: "Nancy", gender: "female"),
        .init(id: "alba", name: "James", gender: "male"), .init(id: "charles", name: "Steven", gender: "male"),
        .init(id: "michael", name: "David", gender: "male")])
    check(five.groups.map(\.label) == ["Female", "Male"]
          && five.groups.map { $0.voices.map(\.name) } == [["Sarah", "Nancy"], ["James", "Steven", "David"]],
          "the picker groups the five voices by gender, as mvp.md §1 lists them")
    check(s?.catalog?.name(of: "fr") == "French" && s?.catalog?.name(of: "xx") == "xx", "language names come from the catalog")

    // An older tokenvoiced sends none of them.
    let old = json.components(separatedBy: "\n").filter { !$0.contains(#""config""#) && !$0.contains(#""catalog""#) && !$0.contains("config_problems") }
        .joined(separator: "\n")
    let older = try? SpeakState.decode(Data(old.utf8))
    check(older != nil && older?.config == nil && older?.catalog == nil && older?.configProblems == [],
          "an older tokenvoiced without them still decodes")
}

do {
    check(MainSection.allCases.map(\.title) == ["Sessions", "Voices", "Hotkeys", "Integrations", "General"] && MainSection.opening == .voices,
          "the sidebar lists Sessions first and the window opens on Voices")
    let limit = SpeakState.Catalog.Limit(min: 5, max: 1000, choices: [5, 20])
    check(limit.choices(with: 12) == [5, 12, 20] && limit.choices(with: 20) == [5, 20], "a hand-edited limit shows among the choices")
}

// MARK: - S20: each language's row offers the control its download state needs

do {
    typealias M = SpeakState.Models
    let lang = { (code: String) in SpeakState.Catalog.Language(code: code, name: code, sizeBytes: 253_789_543, required: code == "en") }
    let m = M(state: .downloading, languages: [
        "en": M(state: .present, doneBytes: 1, totalBytes: 1), "de": M(state: .present, doneBytes: 1, totalBytes: 1),
        "es": M(state: .downloading, doneBytes: 127_000_000, totalBytes: 254_000_000),
        "it": M(state: .failed, error: "italian/model.safetensors: timed out"),
        "pt": M(state: .missing)])
    check(m.control(for: lang("en")) == .required, "English, once in place, can't be removed")
    check(m.control(for: lang("de")) == .remove, "a downloaded language offers Remove")
    check(m.control(for: lang("es")) == .progress(fraction: 0.5, label: "127 / 254 MB"), "a downloading language shows its own progress")
    check(m.control(for: lang("fr")) == .download(megabytes: 253) && m.control(for: lang("pt")) == .download(megabytes: 253),
          "a language not on this Mac offers Download with its size")
    check(m.control(for: lang("it")) == .retry(error: "italian/model.safetensors: timed out"), "a failed download offers Retry")
    check(m.installed("de") && !m.installed("es") && !m.installed("fr"), "only downloaded languages can be previewed")
}

// MARK: - S20 review: an optional language that failed doesn't mark the voices "Failed"

do {
    typealias M = SpeakState.Models
    let en = M(state: .present, doneBytes: 254_000_000, totalBytes: 254_000_000)
    let esFailed = M(state: .failed, doneBytes: 50_000_000, totalBytes: 254_000_000, error: "spanish/model.safetensors: timed out")
    let m = M(state: .present, languages: ["en": en, "es": esFailed])
    check(m.present && m.failedLanguage?.code == "es"
          && m.failedLanguage?.error == "spanish/model.safetensors: timed out",
          "Spanish failing leaves the voices ready and names Spanish")
    check(m.installedBytes == 254_000_000, "the size counts only the languages on this Mac")
    let enFailed = M(state: .failed, error: "english/model.safetensors: timed out",
                     languages: ["en": M(state: .failed, error: "english/model.safetensors: timed out"), "es": esFailed])
    check(!enFailed.present && enFailed.failedLanguage == nil, "English failing fails the voices")
}

// MARK: - S20 fix review: the failed language and the size follow what is on this Mac

do {
    typealias M = SpeakState.Models
    let deFailed = M(state: .failed, doneBytes: 50_000_000, totalBytes: 254_000_000, error: "german/model.safetensors: timed out")
    let enReady = M(state: .present, doneBytes: 254_000_000, totalBytes: 254_000_000)
    let done = M(state: .present, doneBytes: 304_000_000, totalBytes: 508_000_000,
                 languages: ["en": enReady, "de": deFailed])
    check(done.label == "Downloaded · 254 MB", "the label counts only the languages on this Mac")
    let enLoading = M(state: .downloading, doneBytes: 127_000_000, totalBytes: 254_000_000)
    let loading = M(state: .downloading, doneBytes: 177_000_000, totalBytes: 508_000_000,
                    languages: ["en": enLoading, "de": deFailed])
    check(loading.failedLanguage == nil, "while English downloads, its progress shows, not German's failure")
    let missing = M(state: .missing, totalBytes: 508_000_000,
                    languages: ["en": M(state: .missing, totalBytes: 254_000_000), "de": deFailed])
    check(missing.state == .missing && missing.failedLanguage == nil, "without English, the voices aren't downloaded yet")
}

// MARK: - S9 review: a written setting shows until tokenvoiced has read it (no timer)

do {
    let a = SpeakState.ConfigInEffect(pauseOnLeave: false, voices: ["en": "jane", "de": "jane"], maxMb: 200, idleDays: 30)
    check(a.value(of: "voices.de") == .string("jane") && a.value(of: "playback.pause_on_leave") == .bool(false)
          && a.value(of: "storage.max_mb") == .int(200) && a.value(of: "storage.idle_days") == .int(30)
          && a.value(of: "voices.fr") == nil && a.value(of: "storage.nope") == nil,
          "the config in effect answers each key the window writes, and nothing for others")

    var p = PendingSettings()
    p.wrote("voices.de", .string("michael"), before: a)
    check(p.value("voices.de") == .string("michael"), "the value just written shows")
    p.settle(a, problems: [])
    check(p.value("voices.de") == .string("michael"), "it still shows while tokenvoiced reports the old value (slow or stopped)")
    p.settle(nil, problems: [])
    check(p.value("voices.de") == .string("michael"), "and while tokenvoiced isn't reachable")
    var b = a; b.voices["de"] = "michael"
    p.settle(b, problems: [])
    check(p.value("voices.de") == nil, "it goes once tokenvoiced reports it")

    p.wrote("storage.max_mb", .int(500), before: a)
    var hand = a; hand.maxMb = 50
    p.settle(hand, problems: [])
    check(p.value("storage.max_mb") == nil, "it goes when tokenvoiced reports another value than before (a hand edit came after)")

    p.wrote("playback.pause_on_leave", .bool(true), before: a)
    p.settle(a, problems: ["playback.pause_on_leave must be true or false"])
    check(p.value("playback.pause_on_leave") == nil, "it goes when tokenvoiced reports a problem with that key")

    p.wrote("storage.idle_days", .int(7), before: nil)
    p.settle(a, problems: [])
    check(p.value("storage.idle_days") == nil, "written before tokenvoiced reported any config, the first report settles it")
}

// AppPresence: TokenVoice is a regular app (menus, Dock icon) while any window is open or minimized
check(AppPresence.regular([]) == false, "no windows: menu-bar-only")
check(AppPresence.regular([.closed, .closed]) == false, "both windows closed: menu-bar-only")
check(AppPresence.regular([.closed, .visible]) == true, "one window open: regular")
check(AppPresence.regular([.minimized, .closed]) == true, "a minimized window keeps the Dock icon")
// Review: the fast poll follows what is on screen; a minimized window doesn't count.
check(AppPresence.onScreen([.minimized, .closed]) == false, "a minimized window polls slowly")
check(AppPresence.onScreen([.minimized, .visible]) == true, "a visible window polls fast")

// Review: the removal confirmation's title is worked out in Core.
check(Onboarding.removalTitle(["Codex"]) == "Remove Codex from TokenVoice?", "one item")
check(Onboarding.removalTitle(["Codex", "tokenvoice command"]) == "Remove Codex and tokenvoice command from TokenVoice?", "two items")
check(Onboarding.removalTitle(["A", "B", "C"]) == "Remove A, B and C from TokenVoice?", "three items")

// Review: the volume slider snaps to the steps tokenvoiced accepts.
check(SpeakState.nearestVolume(percent: 64) == 60 && SpeakState.nearestVolume(percent: 66) == 70, "nearest step")
check(SpeakState.nearestVolume(percent: -20) == 10 && SpeakState.nearestVolume(percent: 140) == 100, "clamped to the ends")

// S17: dismissed sessions come with /state, and the Sessions section's search.
if let s = try? SpeakState.decode(Data(json.utf8)) {
    check(s.dismissed.map(\.id) == ["s2"] && s.dismissed[0].replies[0].title == "Café opening hours", "dismissed sessions decode")
    check(s.sessions.map(\.id) == ["s1"], "a dismissed session isn't among the panel's sessions")
} else {
    check(false, "fixture decodes with dismissed")
}
check((try? SpeakState.decode(Data(#"{"voice":true,"speed":1,"volume":100,"focused":null,"armed":null,"sessions":[],"now_playing":{"reply_id":null,"session_id":null,"playing":false,"position_s":0,"buffered_s":0,"done":false}}"#.utf8)))?.dismissed == [],
      "an older tokenvoiced without dismissed decodes with none")
do {
    func reply(_ id: String, _ title: String) -> SpeakState.Reply { .init(id: id, title: title, created: 0, lang: "en") }
    func session(_ id: String, _ label: String, _ path: String, _ titles: [String]) -> SpeakState.Session {
        .init(id: id, label: label, path: path, live: true, focused: false, pending: nil, muted: false,
              replies: titles.enumerated().map { reply("\(id)\($0.offset)", $0.element) })
    }
    let all = [
        session("a", "TokenVoice · Claude", "/Users/me/TokenVoice", ["Fix the scroll bar", "Zurich trip plan"]),
        session("b", "notes · Codex", "/Users/me/Zürich-notes", ["Groceries"]),
        session("c", "site · Pi", "/Users/me/site", ["Deploy", "Scroll fix"]),
    ]
    func ids(_ q: String) -> [String] { SessionSearch.filter(all, query: q).flatMap { [$0.id] + $0.replies.map(\.id) } }
    check(SessionSearch.filter(all, query: "") == all && SessionSearch.filter(all, query: "  ") == all, "an empty query shows everything")
    check(ids("scroll") == ["a", "a0", "c", "c1"], "a title match keeps only the matching replies")
    check(ids("tokenvoice") == ["a", "a0", "a1"], "a label match keeps all its replies")
    check(ids("users/me/site") == ["c", "c0", "c1"], "a path match keeps all its replies")
    check(ids("ZÜRICH") == ["a", "a1", "b", "b0"], "case and accents are ignored, both ways")
    check(ids("nothing like it").isEmpty, "a session with no match is dropped")
}

// MARK: - S10, S32: the acknowledgements and a session's voice; no account left (D24)
if let s = try? SpeakState.decode(Data(json.utf8)) {
    check(s.catalog?.acknowledgements?.contains("CC BY 4.0") == true, "the acknowledgements decode")
    check(s.sessions[0].voiceId == "michael", "a session's own voice decodes")
    let fields = Set(Mirror(reflecting: s).children.compactMap(\.label))
    check(!fields.contains("account"), "State has no account")
} else {
    check(false, "fixture decodes")
}

// MARK: - S31: every session speaks, every voice for everyone (D24)
if let s = try? SpeakState.decode(Data(json.utf8)) {
    let fields = Set(Mirror(reflecting: s).children.compactMap(\.label))
    check(fields.isDisjoint(with: ["plan", "voiceSession"]), "State has no plan and no voice session")
    let sessionFields = Set(Mirror(reflecting: s.sessions[0]).children.compactMap(\.label))
    check(!sessionFields.contains { $0.lowercased().contains("locked") }, "a session has no locked flag")
} else {
    check(false, "fixture decodes without a plan")
}
do {
    // A tokenvoiced from before D24 still sends a plan, a voice session and locked sessions: ignored.
    let before = try? SpeakState.decode(Data(#"{"voice":true,"speed":1,"volume":100,"focused":"a","armed":null,"plan":{"name":"free","voices":["jane"]},"voice_session":{"id":"a","until":1700000600},"sessions":[{"id":"b","label":"B","path":"/b","live":true,"focused":false,"pending":null,"muted":false,"locked":true,"replies":[]}],"now_playing":{"reply_id":null,"session_id":null,"playing":false,"position_s":0,"buffered_s":0,"done":false}}"#.utf8))
    check(before?.sessions.map(\.id) == ["b"], "a /state from before D24 still decodes")
    let five = try? SpeakState.decode(Data(#"{"voice":true,"speed":1,"volume":100,"focused":null,"armed":null,"sessions":[],"now_playing":{"reply_id":null,"session_id":null,"playing":false,"position_s":0,"buffered_s":0,"done":false},"catalog":{"languages":[],"voices":[{"id":"jane","name":"Sarah","gender":"female"},{"id":"anna","name":"Nancy","gender":"female"},{"id":"alba","name":"James","gender":"male"},{"id":"charles","name":"Steven","gender":"male"},{"id":"michael","name":"David","gender":"male"}]}}"#.utf8))
    if let catalog = five?.catalog {
        let offered = catalog.groups.flatMap(\.voices)
        check(offered.map(\.name) == ["Sarah", "Nancy", "James", "Steven", "David"], "the session voice picker offers all five voices")
        check(offered.allSatisfy { catalog.sessionVoiceName($0.id) == $0.name }, "a session's own voice shows its plain name, no 🔒")
        check(catalog.sessionVoiceName(nil) == "Language voice", "no own voice: the language voice")
        check(catalog.sessionVoiceName("nobody") == "Language voice", "a voice the catalog doesn't list: the language voice")
    } else {
        check(false, "a five-voice catalog decodes")
    }
}

// MARK: - S13: which Python starts tokenvoiced
do {
    let res = URL(fileURLWithPath: "/Applications/TokenVoice.app/Contents/Resources")
    let home = URL(fileURLWithPath: "/Users/me")
    let bundled = "/Applications/TokenVoice.app/Contents/Resources/runtime/bin/python3"
    let venv = "/Users/me/.local/share/tokenvoice/venv/bin/python"
    func pick(_ configured: String?, _ present: Set<String>, resources: URL? = res) -> String {
        Paths.daemonPython(configured: configured, resources: resources, home: home, exists: { present.contains($0) })
    }
    check(pick(nil, [bundled, venv]) == bundled, "the release starts the bundled Python")
    check(pick("/opt/py/bin/python", [bundled]) == "/opt/py/bin/python", "[tokenvoiced] python in config.toml wins")
    check(pick(nil, [venv]) == venv, "without a bundled runtime the dev venv")
    check(pick(nil, [venv], resources: nil) == venv, "and without a bundle at all")
}

// MARK: - S13: the app refuses to set itself up from the installer disk
do {
    // The DMG mounts read-only; everything else here sits on a writable disk.
    let installer = { (path: String) in
        Paths.runsFromInstaller(bundlePath: path, readOnly: { $0.hasPrefix("/Volumes/TokenVoice") })
    }
    check(installer("/Volumes/TokenVoice/TokenVoice.app"), "the DMG window's copy")
    check(installer("/private/var/folders/x1/abc/T/AppTranslocation/1234-ABCD/d/TokenVoice.app"),
          "a translocated copy")
    check(!installer("/Applications/TokenVoice.app"), "Applications")
    check(!installer("/Users/me/Applications/TokenVoice.app"), "~/Applications (the dev build)")
    check(!installer("/Users/me/.local/share/tokenvoice/release/TokenVoice.app"), "the release build folder")
    check(!installer("/Volumes/External/Applications/TokenVoice.app"), "Applications on a writable external disk")
}

// MARK: - S27: Unwrapped hint
do {
    if let s = try? SpeakState.decode(Data(json.utf8)) {
        check(s.unwrapped == .init(harness: "claude", place: "terminal", cause: "old-window", rc: "~/.zshrc", at: 1700000300),
              "the unwrapped report decodes, `where` as place")
    } else {
        check(false, "fixture decodes with unwrapped")
    }
    func u(_ cause: String, _ harness: String = "claude", _ place: String = "terminal") -> SpeakState.Unwrapped {
        .init(harness: harness, place: place, cause: cause, rc: "~/.bash_profile", at: 0)
    }
    let old = UnwrappedHint(u("old-window"))
    check(old?.action == .copy("source ~/.bash_profile"), "an old window offers `source <rc>` to copy")
    check(old?.title == "Claude Code isn't read aloud in this window", "the title names the harness")
    check(old?.text.contains("open before setup added the aliases") == true, "and says why")
    check(UnwrappedHint(u("no-aliases", "codex"))?.action == .openIntegrations, "no aliases: Open Integrations")
    check(UnwrappedHint(u("no-aliases", "codex"))?.title == "Codex isn't read aloud", "Codex by name")
    check(UnwrappedHint(u("aliases-outdated"))?.action == .openIntegrations, "outdated aliases: Open Integrations")
    check(UnwrappedHint(u("aliases-outdated"))?.text.contains("need an update") == true, "and says they need an update")
    let ide = UnwrappedHint(u("ide", "claude", "ide"))
    check(ide != nil && ide?.action == nil, "an editor extension: a hint with nothing to click")
    check(ide?.text.contains("Start claude in a terminal") == true, "it says where it does work")
    check(UnwrappedHint(u("something-new")) == nil, "an unknown cause shows nothing")

    // The causes tokenvoiced reports (tests/test_state_contract.py checks its side against the same file).
    let causesFile = fixture.deletingLastPathComponent().appendingPathComponent("unwrapped-causes.json")
    let causes = (try? JSONDecoder().decode([String].self, from: Data(contentsOf: causesFile))) ?? []
    check(causes.count == 4, "unwrapped-causes.json readable")
    for cause in causes {
        check(UnwrappedHint(u(cause)) != nil, "the app has a hint for the cause \(cause)")
    }

    let report = u("old-window")
    check(UnwrappedHint.shown(report, enabled: true, dismissed: "")?.key == "old-window/claude", "shown by default")
    check(UnwrappedHint.shown(nil, enabled: true, dismissed: "") == nil, "nothing to say without a report")
    check(UnwrappedHint.shown(report, enabled: false, dismissed: "") == nil, "the switch off hides it")
    let gone = UnwrappedHint.dismissing("old-window/claude", in: "")
    check(UnwrappedHint.shown(report, enabled: true, dismissed: gone) == nil, "dismissed, it stays away for that cause")
    check(UnwrappedHint.shown(u("old-window", "codex"), enabled: true, dismissed: gone) != nil, "another harness still shows")
    check(UnwrappedHint.shown(u("no-aliases"), enabled: true, dismissed: gone) != nil, "a new cause shows again")
    let both = UnwrappedHint.dismissing("no-aliases/claude", in: gone)
    check(both == "old-window/claude,no-aliases/claude", "dismissals add up")
    check(UnwrappedHint.dismissing("no-aliases/claude", in: both) == both, "dismissing twice keeps one")
}

print(failures == 0 ? "ok: \(count) checks" : "\(failures) of \(count) checks failed")
exit(failures == 0 ? 0 : 1)
