import CryptoKit
import Foundation
import SystemConfiguration

// 只保留不可逆的路线标识，不写入订阅、地址、账号或 Wi-Fi 名称。
public struct RouteObservation: Codable, Sendable {
    public let time: Date
    public let node: String?
    public let network: String?
    public let service: String
    public let category: String
    public let outcome: String
    public let latency_ms: Int?
    public let failure: String?

    private static func label(_ value: String) -> String {
        SHA256.hash(data: Data(value.utf8)).prefix(10).map { String(format: "%02x", $0) }.joined()
    }

    public static func nodeLabel(_ id: UUID) -> String {
        label("route/" + id.uuidString)
    }

    public static func networkLabel(profile: UUID?) -> String? {
        guard let profile,
              let global = SCDynamicStoreCopyValue(nil, "State:/Network/Global/IPv4" as CFString) as? [String: Any],
              let interface = global["PrimaryInterface"] as? String,
              let router = global["Router"] as? String,
              !interface.hasPrefix("utun") else { return nil }
        return label(profile.uuidString + "/" + interface + "/" + router)
    }

    public init(time: Date, node: UUID?, network: String?, kind: String, success: Bool, elapsed: Int?, failure: String? = nil) {
        self.time = time
        self.node = node.map(Self.nodeLabel)
        self.network = network
        self.service = kind == "probe" ? "https" : "recovery"
        self.category = kind
        self.outcome = success ? "succeeded" : "failed"
        self.latency_ms = elapsed
        self.failure = failure
    }
}

public actor RouteJournal {
    public static let shared = RouteJournal()
    public init() {}

    public func append(_ rows: [RouteObservation], directory: URL) throws {
        guard !rows.isEmpty else { return }
        let url = directory.appendingPathComponent("route-observations.jsonl")
        let manager = FileManager.default
        var data = Data()
        if manager.fileExists(atPath: url.path) {
            let info = try manager.attributesOfItem(atPath: url.path)
            guard info[.type] as? FileAttributeType == .typeRegular,
                  (info[.size] as? NSNumber)?.intValue ?? Int.max <= 4_000_000 else { throw CocoaError(.fileReadTooLarge) }
            data = try Data(contentsOf: url)
        }
        let encoder = JSONEncoder()
        for row in rows {
            data.append(try encoder.encode(row))
            data.append(10)
        }
        let lines = data.split(separator: 10).suffix(8000)
        var bounded = Data()
        for line in lines {
            bounded.append(line)
            bounded.append(10)
        }
        try bounded.write(to: url, options: .atomic)
    }
}
