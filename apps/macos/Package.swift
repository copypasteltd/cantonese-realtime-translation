// swift-tools-version: 5.9
import PackageDescription
// Build on macOS with an already-installed Xcode16+ SDK (macOS15 symbols are guarded).
// SwiftPM builds an executable, NOT a signed .app; build.sh handles explicit packaging.
let package = Package(
    name: "CantoneseCaptionMac",
    platforms: [.macOS(.v13)],
    products: [.executable(name: "CantoneseCaptionMac", targets: ["CantoneseCaptionMac"])],
    targets: [
        .executableTarget(name: "CantoneseCaptionMac", path: "Sources"),
        .testTarget(name: "CantoneseCaptionMacTests", dependencies: ["CantoneseCaptionMac"], path: "Tests")
    ],
    swiftLanguageVersions: [.v5]
)
