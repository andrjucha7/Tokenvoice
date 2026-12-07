// swift-tools-version:5.9
import PackageDescription

// Checks run as an executable (`swift run TokenVoiceChecks`): with Command Line Tools only,
// neither XCTest nor Swift Testing runs under `swift test`.
let package = Package(
    name: "TokenVoice",
    platforms: [.macOS(.v14)],
    targets: [
        .target(name: "TokenVoiceCore"),
        .executableTarget(name: "TokenVoice", dependencies: ["TokenVoiceCore"]),
        .executableTarget(name: "TokenVoiceChecks", dependencies: ["TokenVoiceCore"]),
    ]
)
