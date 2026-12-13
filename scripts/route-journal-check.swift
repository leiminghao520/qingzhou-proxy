import Foundation

@main struct JournalCheck {
    static func main() async throws {
        let directory = URL(fileURLWithPath: CommandLine.arguments[1])
        let id = UUID()
        let row = RouteObservation(time: Date(), node: id, network: nil, kind: "probe", success: true, elapsed: 80)
        let journal = RouteJournal()
        try await journal.append([row], directory: directory)
        try await journal.append([row], directory: directory)
        let raw = try String(contentsOf: directory.appendingPathComponent("route-observations.jsonl"), encoding: .utf8)
        let lines = raw.split(separator: "\n")
        precondition(lines.count == 2 && !raw.contains(id.uuidString))
        let sample = try JSONDecoder().decode(RouteObservation.self, from: Data(lines[0].utf8))
        precondition(sample.latency_ms == 80 && sample.node == RouteObservation.nodeLabel(id))
        print("匿名样本写入与回读通过")
    }
}
