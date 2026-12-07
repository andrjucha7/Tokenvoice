// Writes the TokenVoice .iconset (PNG sizes iconutil wants) from Logo.swift.
//   swiftc app/Sources/TokenVoice/Logo.swift scripts/icon/main.swift -o make_icon
//   ./make_icon out/AppIcon.iconset && iconutil -c icns out/AppIcon.iconset
import AppKit

let out = URL(fileURLWithPath: CommandLine.arguments.dropFirst().first ?? "AppIcon.iconset")
try FileManager.default.createDirectory(at: out, withIntermediateDirectories: true)

for base in [16, 32, 128, 256, 512] {
    for scale in [1, 2] {
        let px = base * scale
        guard let rep = NSBitmapImageRep(
            bitmapDataPlanes: nil, pixelsWide: px, pixelsHigh: px, bitsPerSample: 8,
            samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
            bytesPerRow: 0, bitsPerPixel: 0)
        else { fatalError("no bitmap for \(px) px") }
        NSGraphicsContext.saveGraphicsState()
        NSGraphicsContext.current = NSGraphicsContext(bitmapImageRep: rep)
        // macOS icon grid: the tile is about 824 of 1024, centred, drawn smoothly.
        let side = CGFloat(px) * 824 / 1024
        let inset = (CGFloat(px) - side) / 2
        Logo.drawAppIcon(in: NSRect(x: inset, y: inset, width: side, height: side))
        NSGraphicsContext.restoreGraphicsState()
        let name = scale == 1 ? "icon_\(base)x\(base).png" : "icon_\(base)x\(base)@2x.png"
        try rep.representation(using: .png, properties: [:])!.write(to: out.appendingPathComponent(name))
    }
}
print("wrote \(out.path)")
