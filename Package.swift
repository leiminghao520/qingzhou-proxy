// swift-tools-version: 6.0
import PackageDescription

// 监护和检查模块默认开启完整并发检查，客户端和辅助服务分模块单独验证。
let strictConcurrency: [SwiftSetting] = [.enableExperimentalFeature("StrictConcurrency")]
let package = Package(
    name: "Qingzhou",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "Qingzhou", targets: ["Qingzhou"]),
        .library(name: "QingzhouKit", targets: ["QingzhouKit"]),
        .executable(name: "QingzhouChecks", targets: ["QingzhouChecks"]),
        .executable(name: "QingzhouRunner", targets: ["QingzhouRunner"]),
        .executable(name: "QingzhouHelper", targets: ["QingzhouHelper"])
    ],
    dependencies: [.package(path: "Vendor/Yams"), .package(path: "Vendor/Pow")],
    targets: [
        .target(name: "CQingzhouRoute", publicHeadersPath: "include"),
        .target(name: "QingzhouKit", dependencies: ["CQingzhouRoute", .product(name: "Yams", package: "Yams")]),
        .executableTarget(name: "Qingzhou", dependencies: ["QingzhouKit", .product(name: "Pow", package: "Pow")]),
        .executableTarget(name: "QingzhouChecks", dependencies: ["QingzhouKit"], swiftSettings: strictConcurrency),
        .executableTarget(name: "QingzhouRunner", swiftSettings: strictConcurrency),
        .executableTarget(name: "QingzhouHelper", dependencies: ["QingzhouKit"])
    ],
    swiftLanguageModes: [.v5]
)
