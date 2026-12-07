import TokenVoiceCore
import AppKit
import SwiftUI

// The glass workspace look approved in the S8b prototype (spikes/s8b_ui_prototype, branch
// prototype/s8b-ui), recoloured to the website (tokenvoice-site): white glass over a pale blue
// mesh in Light Mode, graphite glass over the black-and-navy "silk" in Dark Mode, brand blue
// #1A89F8 for actions. The prototype's Adjust-glass
// controls are fixed at their "Frosted" values, and the room is drawn here, not downloaded
// (the app reaches no host but loopback, fitness #8).

/// `Theme.hex` with the alpha as a byte, as the website's CSS writes it.
func rgba(_ v: UInt32, _ a: UInt8 = 0xFF) -> Color { Theme.hex(v, Double(a) / 255) }

struct GlassPalette {
    var ink, muted, accent, line, shade, surface: Color
    var rowSurface, positiveSurface, pending, segment: Color
    var button, buttonInk, field, err, removed: Color
    /// The website's Glass window: the sidebar, a frosted card, its white edge, the small
    /// upper-case labels, the picked sidebar row and its text, and the white chips.
    var sidebar, card, cardEdge, label, navActive, navActiveInk, control: Color
    var room: [Color]
    /// The backdrop's two lights: a soft one top right and a deeper blue bottom left.
    var glow, deep: Color

    static let light = GlassPalette(
        ink: rgba(0x1F1A12), muted: rgba(0x5A5144), accent: rgba(0x0F6CD0), line: rgba(0x1F1A12, 0x1A),
        shade: rgba(0xFFFFFF, 0x73), surface: rgba(0xFFFFFF),
        rowSurface: rgba(0xFFFFFF, 0x8C), positiveSurface: rgba(0x1A89F8, 0x24),
        pending: rgba(0x805B20), segment: rgba(0x1F1A12, 0x0F),
        button: rgba(0x1A89F8), buttonInk: rgba(0xFFFFFF), field: rgba(0xFFFFFF, 0x8C), err: rgba(0xA93D1A), removed: rgba(0xC0392B),
        sidebar: rgba(0xFFFFFF, 0x73), card: rgba(0xFFFFFF, 0x99), cardEdge: rgba(0xFFFFFF, 0xB3), label: rgba(0x8A7F6E),
        navActive: rgba(0x1A89F8, 0x1F), navActiveInk: rgba(0x0F6CD0), control: rgba(0xFFFFFF, 0xB3),
        room: [rgba(0xFFFFFF), rgba(0xFFFFFF)],
        glow: rgba(0x89C0FA, 0xBF), deep: rgba(0x80BDFF, 0x8C))

    static let dark = GlassPalette(
        ink: rgba(0xF2F2F4), muted: rgba(0xA1A1A6), accent: rgba(0x6CB4FB), line: rgba(0xFFFFFF, 0x1F),
        shade: rgba(0x000000, 0x40), surface: rgba(0x2B2C30),
        rowSurface: rgba(0xFFFFFF, 0x12), positiveSurface: rgba(0x1A89F8, 0x33),
        pending: rgba(0xE1C383), segment: rgba(0xFFFFFF, 0x12),
        button: rgba(0x1A89F8), buttonInk: rgba(0xFFFFFF), field: rgba(0xFFFFFF, 0x10), err: rgba(0xE58560), removed: rgba(0xD64541),
        sidebar: rgba(0xFFFFFF, 0x0A), card: rgba(0xFFFFFF, 0x0F), cardEdge: rgba(0xFFFFFF, 0x1A), label: rgba(0x8E8E93),
        navActive: rgba(0x1A89F8, 0x33), navActiveInk: rgba(0x6CB4FB), control: rgba(0xFFFFFF, 0x14),
        room: [rgba(0x04182E), rgba(0x000000), rgba(0x000000), rgba(0x02101F)],
        glow: rgba(0x1A89F8, 0x2E), deep: rgba(0x0F6CD0, 0x33))

    /// The buttons' brand blue, lit from the top (the panel's too).
    var buttonFill: LinearGradient { Theme.brandFill }
}

private struct GlassPaletteKey: EnvironmentKey { static let defaultValue = GlassPalette.light }
extension EnvironmentValues {
    var gw: GlassPalette { get { self[GlassPaletteKey.self] } set { self[GlassPaletteKey.self] = newValue } }
}

/// Light or Dark for the main and setup windows, or whatever the system uses.
enum WindowAppearance: String, CaseIterable {
    case system, light, dark
    static let key = "windowAppearance"
    var name: String { rawValue.capitalized }
    var scheme: ColorScheme? { self == .light ? .light : self == .dark ? .dark : nil }
}

/// Sets the window's appearance from the choice and puts the matching palette into the environment.
/// `fixed` pins a window to one appearance (setup is always light) and ignores the choice.
/// The window's appearance, not `preferredColorScheme`, carries it: the title bar and dialogs follow,
/// and System goes back to the macOS look (`preferredColorScheme(nil)` kept the last forced one).
struct GlassThemed<Content: View>: View {
    @AppStorage(WindowAppearance.key) var appearance: WindowAppearance = .system
    weak var window: NSWindow?
    var fixed: ColorScheme? = nil
    @ViewBuilder var content: Content
    var body: some View {
        Inner(content: content).onAppear { apply() }.onChange(of: appearance) { apply() }
    }
    func apply() {
        window?.appearance = (fixed ?? appearance.scheme).flatMap { NSAppearance(named: $0 == .dark ? .darkAqua : .aqua) }
    }
    struct Inner: View {
        @Environment(\.colorScheme) var scheme
        let content: Content
        var body: some View { content.environment(\.gw, scheme == .dark ? .dark : .light) }
    }
}

// MARK: - Surfaces

/// The fixed glass material: "Frosted" in the prototype (blur 22, opacity 0.3, edge 0.6).
enum GlassMaterial {
    static let opacity = 0.3
    static let edge = 0.6
    static let tint = rgba(0xFFFFFF)
}

struct GlassCard: ViewModifier {
    @Environment(\.gw) var p
    var radius: CGFloat
    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: radius, style: .continuous)
        content
            .background {
                ZStack {
                    shape.fill(.regularMaterial)
                    shape.fill(p.surface.opacity(GlassMaterial.opacity))
                    shape.fill(GlassMaterial.tint.opacity(0.12))
                }
            }
            .overlay(shape.strokeBorder(Color.white.opacity(GlassMaterial.edge * 0.34), lineWidth: 1))
            .overlay(shape.strokeBorder(LinearGradient(colors: [Color.white.opacity(GlassMaterial.edge), .clear],
                                                       startPoint: .top, endPoint: UnitPoint(x: 0.5, y: 0.06)), lineWidth: 1))
            .shadow(color: rgba(Brand.shadow, 0x30), radius: 26, y: 18)
    }
}

/// The website's frosted card: white at 60 %, a white edge, 14 pt corners, a soft blue shadow.
struct GlassPanel: ViewModifier {
    @Environment(\.gw) var p
    var padding: CGFloat
    func body(content: Content) -> some View {
        let shape = RoundedRectangle(cornerRadius: 14, style: .continuous)
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .topLeading)
            .background(shape.fill(p.card))
            .overlay(shape.strokeBorder(p.cardEdge, lineWidth: 1))
            .shadow(color: rgba(Brand.shadow, 0x14), radius: 15, y: 10)
    }
}

/// Up 12 pt, from 45 % opacity and a 3 pt blur, staggered by `index`.
struct Reveal: ViewModifier {
    @Environment(\.accessibilityReduceMotion) var reduce
    let index: Int
    @State var on = false
    func body(content: Content) -> some View {
        content
            .opacity(on || reduce ? 1 : 0.45)
            .offset(y: on || reduce ? 0 : 12)
            .blur(radius: on || reduce ? 0 : 3)
            .onAppear {
                withAnimation(.timingCurve(0.215, 0.61, 0.355, 1, duration: 0.48).delay(Double(index) * 0.045)) { on = true }
            }
    }
}

extension View {
    func glassCard(_ radius: CGFloat = 27) -> some View { modifier(GlassCard(radius: radius)) }
    func glassPanel(_ padding: CGFloat = 20) -> some View { modifier(GlassPanel(padding: padding)) }
    func reveal(_ i: Int) -> some View { modifier(Reveal(index: i)) }
}

/// The room behind the glass: the website's mesh, painted (the app loads nothing from the web).
struct Backdrop: View {
    @Environment(\.gw) var p
    var body: some View {
        ZStack {
            LinearGradient(colors: p.room, startPoint: .topLeading, endPoint: .bottomTrailing)
            RadialGradient(colors: [p.glow, .clear], center: UnitPoint(x: 0.85, y: 0.10),
                           startRadius: 0, endRadius: 560)
            RadialGradient(colors: [p.deep, .clear], center: UnitPoint(x: 0.10, y: 0.90),
                           startRadius: 0, endRadius: 460)
            p.shade
        }
        .ignoresSafeArea()
    }
}

// MARK: - Type

/// The page heading, as on the website: "Voices." in a 48 pt serif, then an italic tail
/// in the brand blues, and one muted line under it.
struct Heading: View {
    @Environment(\.gw) var p
    let title: String
    let tail: String
    let subtitle: String
    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            (Text(title + ". ")
             + Text(tail).italic().foregroundStyle(LinearGradient(
                colors: [rgba(Brand.blue), rgba(Brand.blueLight), rgba(Brand.blueDeep)], startPoint: .leading, endPoint: .trailing)))
                .font(.system(size: 48, design: .serif))
                .tracking(-0.5)
                .lineLimit(1).minimumScaleFactor(0.6)
            Text(subtitle).font(.system(size: 15)).foregroundStyle(p.muted)
        }
    }
}

struct PanelTitle<Trailing: View>: View {
    @Environment(\.gw) var p
    let title: String
    @ViewBuilder var trailing: Trailing
    var body: some View {
        HStack {
            SectionLabel(text: title, color: p.label)
            Spacer()
            trailing.font(.system(size: 12)).foregroundStyle(p.muted)
        }
        .padding(.bottom, 6)
    }
}

// MARK: - Controls

struct GlassButtonStyle: ButtonStyle {
    var primary = true
    func makeBody(configuration: Configuration) -> some View { Face(configuration: configuration, primary: primary) }
    struct Face: View {
        let configuration: Configuration
        let primary: Bool
        @Environment(\.gw) var p
        @Environment(\.isEnabled) var enabled
        @State var hover = false
        var body: some View {
            let shape = RoundedRectangle(cornerRadius: 10, style: .continuous)
            configuration.label
                .font(.system(size: 13, weight: .medium))
                .foregroundStyle(primary ? p.buttonInk : p.ink)
                .padding(.horizontal, 14).frame(minHeight: 32)
                .background {
                    if primary {
                        shape.fill(p.buttonFill)
                            .shadow(color: p.button.opacity(hover ? 0.45 : 0.35), radius: hover ? 14 : 11, y: 8)
                    } else {
                        shape.fill(p.control).brightness(hover ? -0.03 : 0)
                    }
                }
                .overlay(shape.strokeBorder(primary ? Color.white.opacity(0.35) : p.line, lineWidth: primary ? 0.5 : 1))
                .scaleEffect(configuration.isPressed ? 0.97 : 1)
                .opacity(enabled ? 1 : 0.5)
                .contentShape(shape)
                .onHover { hover = $0 }
                .animation(.easeOut(duration: 0.15), value: hover)
        }
    }
}

struct TextLinkStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View { Face(configuration: configuration) }
    struct Face: View {
        let configuration: Configuration
        @Environment(\.gw) var p
        @State var hover = false
        var body: some View {
            configuration.label.font(.system(size: 13)).foregroundStyle(p.accent).opacity(hover ? 0.75 : 1)
                .contentShape(Rectangle()).onHover { hover = $0 }
        }
    }
}

/// The website's segmented control: a quiet track, the picked option in the brand gradient.
/// `fill` stretches the options to the width given; `mono` sets them in monospace (speeds).
struct Segment<T: Hashable>: View {
    @Environment(\.gw) var p
    let options: [T]
    let label: (T) -> String
    @Binding var selection: T
    var fill = false
    var mono = false
    var body: some View {
        HStack(spacing: 4) {
            ForEach(options, id: \.self) { o in
                let on = selection == o
                Button { selection = o } label: {
                    Text(label(o)).font(.system(size: 12, weight: on ? .medium : .regular, design: mono ? .monospaced : .default))
                        .foregroundStyle(on ? p.buttonInk : p.muted)
                        .lineLimit(1).fixedSize()
                        .padding(.horizontal, fill ? 4 : 12)
                        .frame(maxWidth: fill ? .infinity : nil).frame(height: 30)
                        .background {
                            if on {
                                RoundedRectangle(cornerRadius: 9, style: .continuous)
                                    .fill(p.buttonFill)
                                    .shadow(color: p.button.opacity(0.3), radius: 7, y: 6)
                            }
                        }
                        .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(on ? .isSelected : [])
            }
        }
        .padding(4)
        .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(p.segment))
    }
}

/// The 34 pt rounded icon tile at the start of a row.
struct Tile: View {
    @Environment(\.gw) var p
    let icon: String
    var positive = false
    var size: CGFloat = 34
    /// The agent's own mark, drawn instead of the symbol when there is one.
    var logo: BrandLogo? = nil
    var body: some View {
        Group {
            if let logo, let img = logo.image {
                Image(nsImage: img).resizable().renderingMode(.template).interpolation(.high).scaledToFit()
                    .frame(width: size * 0.48, height: size * 0.48)
                    .foregroundStyle(logo.tint ?? p.ink)
            } else {
                Icon(name: icon, size: size * 0.42, weight: .regular)
                    .foregroundStyle(positive ? p.accent : p.ink)
            }
        }
            .frame(width: size, height: size)
            .background(RoundedRectangle(cornerRadius: size * 0.3, style: .continuous)
                .fill(positive ? p.positiveSurface : p.rowSurface))
    }
}

/// A list row with a hairline above it unless it is the first.
struct Row<Content: View>: View {
    @Environment(\.gw) var p
    var first = false
    @ViewBuilder var content: Content
    var body: some View {
        HStack(spacing: 14) { content }
            .padding(.vertical, 14)
            .overlay(alignment: .top) { if !first { Rectangle().fill(p.line).frame(height: 1) } }
    }
}

/// The logo mark, no tile; the fourth petal follows the appearance (black on light, white on dark).
struct AppIcon: View {
    @Environment(\.colorScheme) var scheme
    var size: CGFloat = 56
    var body: some View {
        let dark = scheme == .dark
        Image(nsImage: NSImage(size: NSSize(width: size, height: size), flipped: false) { r in
            Logo.drawMark(in: r, dark: dark); return true
        })
        .id(dark)
        .accessibilityLabel("TokenVoice")
    }
}

struct Checkbox: View {
    @Environment(\.gw) var p
    let on: Bool
    var enabled = true
    let toggle: () -> Void
    var body: some View {
        Button(action: toggle) {
            RoundedRectangle(cornerRadius: 5, style: .continuous)
                .fill(on ? p.button : p.field)
                .frame(width: 17, height: 17)
                .overlay { if on { Icon(name: "checkmark", size: 9.5, weight: .bold).foregroundStyle(p.buttonInk) } }
                .overlay(RoundedRectangle(cornerRadius: 5, style: .continuous).strokeBorder(p.line, lineWidth: on ? 0 : 1))
        }
        .buttonStyle(.plain)
        .disabled(!enabled)
        .opacity(enabled ? 1 : 0.4)
    }
}

/// A 5 pt progress track.
struct ProgressTrack: View {
    @Environment(\.gw) var p
    let fraction: Double
    var height: CGFloat = 5
    var body: some View {
        GeometryReader { g in
            ZStack(alignment: .leading) {
                RoundedRectangle(cornerRadius: 5).fill(p.line)
                RoundedRectangle(cornerRadius: 5).fill(p.accent).frame(width: g.size.width * fraction)
            }
        }
        .frame(height: height)
        .animation(.easeOut(duration: 0.12), value: fraction)
    }
}

/// A quiet bouncing waveform while something plays.
/// Speech-shaped bars that fill with the playback position (like the panel's waveform):
/// the part already heard is lit, so the bars move with the voice, not on a timer.
struct Wave: View {
    @Environment(\.gw) var p
    /// Each bar's loudness, 0...1, while the voice is loaded; nil draws the resting shape.
    let levels: [Double]?
    var bars = 32

    static func heights(_ count: Int) -> [CGFloat] {
        var h: UInt32 = 2_166_136_261
        return (0..<count).map { k in
            h = h &* 1_103_515_245 &+ 12345
            let r = Double(h) / 4_294_967_296
            let env = pow(sin(.pi * (Double(k) + 0.5) / Double(count)), 0.6)
            return CGFloat((5 + env * (5 + r * 15)).rounded())
        }
    }

    /// The bars from the voice at `t`: each bar listens a fixed, scattered moment behind now
    /// (up to a quarter second), averaged over a short window,, so neighbours move on their own; the scatter has no order,
    /// so nothing travels sideways. Each rises to its share of the resting shape.
    static func levels(_ timeline: SpeakTimeline, at t: Double, bars: Int) -> [Double] {
        let shape = heights(bars)
        let top = shape.max() ?? 1
        var h: UInt32 = 0x9E37_79B9
        return shape.map { height in
            h = h &* 1_664_525 &+ 1_013_904_223
            let lag = Double(h >> 8) / Double(1 << 24) * 0.25
            // averaged over the last ~0.2 s, so a bar swells and settles instead of jumping
            let calm = (0..<7).map { timeline.level(at: t - lag - Double($0) * 0.03) }.reduce(0, +) / 7
            return pow(calm, 0.8) * (0.45 + 0.55 * Double(height / top))
        }
    }

    var body: some View {
        let hs = levels.map { $0.map { CGFloat(4 + $0 * 24) } } ?? Self.heights(bars)
        HStack(spacing: 2) {
            ForEach(0..<bars, id: \.self) { i in
                Capsule().fill(levels == nil ? p.line : p.accent).frame(width: 3, height: hs[i])
            }
        }
        .frame(height: 30)
        .accessibilityElement()
        .accessibilityLabel("Voice")
    }
}

/// The accent toast at the bottom centre.
struct Toast: View {
    @Environment(\.gw) var p
    let text: String
    var failed = false
    /// Something was removed: red, so it doesn't read like a success.
    var removed = false
    var fill: Color { failed ? p.err : removed ? p.removed : p.button }
    var body: some View {
        HStack(spacing: 7) {
            Icon(name: failed ? "exclamationmark.triangle" : removed ? "minus.circle" : "checkmark", size: 10, weight: .bold)
            Text(text).font(.system(size: 12, weight: .medium)).lineLimit(2)
        }
        .foregroundStyle(failed || removed ? Color.white : p.buttonInk)
        .padding(.horizontal, 14).padding(.vertical, 9)
        .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(fill))
        .shadow(color: rgba(Brand.shadow, 0x40), radius: 16, y: 10)
        .transition(.move(edge: .bottom).combined(with: .opacity))
    }
}

struct ErrorLine: View {
    @Environment(\.gw) var p
    let text: String
    var body: some View {
        HStack(alignment: .top, spacing: 6) {
            Icon(name: "exclamationmark.triangle", size: 10)
            Text(text).font(.system(size: 11)).fixedSize(horizontal: false, vertical: true)
        }
        .foregroundStyle(p.err).padding(.top, 8).padding(.leading, 4)
    }
}

/// A window with no title bar of its own: the view draws the room and the glass, and the
/// traffic lights float over it. It takes focus, unlike the panel.
@MainActor
final class GlassWindow<Content: View> {
    let window: NSWindow
    let size: NSSize

    init(title: String, size: NSSize, autosave: String, scheme: ColorScheme? = nil, resizable: Bool = false,
         minSize: NSSize? = nil, @ViewBuilder content: () -> Content) {
        self.size = size
        window = NSWindow(contentRect: NSRect(origin: .zero, size: size),
                          styleMask: NSWindow.StyleMask([.titled, .closable, .miniaturizable, .fullSizeContentView])
                              .union(resizable ? .resizable : []),
                          backing: .buffered, defer: true)
        window.title = title
        window.titlebarAppearsTransparent = true
        window.titleVisibility = .hidden
        // Not movable by its background: a SwiftUI slider then drags the window, not its knob.
        // `WindowDragArea` marks where a drag moves the window.
        window.isMovableByWindowBackground = false
        window.isReleasedWhenClosed = false
        window.contentView = NSHostingView(rootView: GlassThemed(window: window, fixed: scheme) { ZStack { Backdrop(); WindowDragArea(); content() } })
        if resizable {
            window.minSize = minSize ?? size
            // The green button enters full screen (its own Space), not just zoom.
            window.collectionBehavior.insert(.fullScreenPrimary)
            // Leaving full screen goes back to the window's own size, centred, not a half-filled screen.
            exitWatch = NotificationCenter.default.addObserver(forName: NSWindow.didExitFullScreenNotification,
                                                               object: window, queue: .main) { [weak self] _ in
                MainActor.assumeIsolated { self?.restore() }
            }
        }
        window.setFrameAutosaveName(autosave)
        if !window.setFrameUsingName(autosave) { restore() }
    }

    private var exitWatch: NSObjectProtocol?

    /// The window's own size (shrunk to fit a small screen), centred on its screen.
    func restore() {
        let v = (window.screen ?? NSScreen.main)?.visibleFrame
        let w = min(size.width, v?.width ?? size.width), h = min(size.height, v?.height ?? size.height)
        window.setContentSize(NSSize(width: w, height: h))
        window.center()
    }

    func show() {
        NSApp.activate(ignoringOtherApps: true)
        if window.isMiniaturized { window.deminiaturize(nil) }
        window.makeKeyAndOrderFront(nil)
    }

    func close() { window.close() }
    /// On screen or minimized to the Dock: either way the window is still open.
    var presence: AppPresence.Window {
        window.isMiniaturized ? .minimized : window.isVisible ? .visible : .closed
    }
}
