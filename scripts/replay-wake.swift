import Foundation
import QingzhouKit

// 不导出原始标识、网络地址和绝对时间。没有明确终态的记录只计缺口。
struct RecoveryCase: Codable {
    let failures: [WakeRecoveryReason]
    let retry: [Int]
    let rebuild: [Int]
    let stopped: WakeRecoveryReason?
    let finalAttempt: Int
}

struct ReplayInput: Codable {
    var cases: [RecoveryCase] = []
    var incomplete = 0
    var malformed = 0
}

@main struct Replay {
    static func decode(_ data: Data) -> ReplayInput {
        var input = ReplayInput()
        var byID: [UUID: [NetworkEvent]] = [:]
        for line in data.split(separator: 10) {
            guard let row = try? JSONDecoder().decode(NetworkEvent.self, from: Data(line)),
                  (1...500).contains(row.count) else {
                input.malformed += 1
                continue
            }
            guard row.category == .recovery, let id = row.recoveryID else { continue }
            byID[id, default: []].append(row)
        }
        for events in byID.values.sorted(by: { $0[0].time < $1[0].time }) {
            guard let end = events.last,
                  end.reason == .wakeRecovered || (end.reason == .wakeStopped && end.recoveryReason != nil),
                  events.dropLast().allSatisfy({ $0.reason != .wakeStopped && $0.reason != .wakeRecovered }),
                  events.allSatisfy({ $0.reason != .wakeCheckFailed || $0.recoveryReason != nil }) else {
                input.incomplete += 1
                continue
            }
            let checks = events.filter { $0.reason == .wakeCheckFailed }.flatMap {
                Array(repeating: $0.recoveryReason!, count: $0.count)
            }
            input.cases.append(RecoveryCase(failures: checks,
                retry: events.filter { $0.reason == .wakeRetryWaiting }.compactMap(\.recoveryAttempt),
                rebuild: events.filter { $0.reason == .reconnecting }.compactMap(\.recoveryAttempt),
                stopped: end.reason == .wakeStopped ? end.recoveryReason : nil, finalAttempt: end.recoveryAttempt ?? 0))
        }
        return input
    }

    @MainActor static func verify(_ sample: RecoveryCase) async -> Bool {
        var delays: [Double] = []
        let engine = WakeRecoveryCoordinator(sleep: { delay in delays.append(delay) })
        var retries: [Int] = []
        var builds: [Int] = []
        var pos = 0
        var ended = false
        engine.changed = { state, _ in
            if state.phase == .retryWaiting { retries.append(state.attempt) }
            if state.phase == .rebuilding { builds.append(state.attempt) }
        }
        // 重放可观测的探测和重建结果，不推断两次记录间真实网络状态。
        engine.start(isCurrent: { true }, check: {
            if pos < sample.failures.count {
                let reason = sample.failures[pos]
                pos += 1
                if reason == .timeout || reason == .unverified { return .inconclusive(reason) }
                return .failed(reason)
            }
            ended = true
            return sample.stopped.map { .stop($0) } ?? .healthy
        }, rebuild: {
            if pos == sample.failures.count, let reason = sample.stopped {
                ended = true
                return .stop(reason)
            }
            return .healthy
        })
        await engine.waitUntilFinished()
        let expected: WakeRecoveryStatus.Phase = sample.stopped == nil ? .recovered : .manual
        return (ended || sample.failures.last?.terminal == true) && pos == sample.failures.count
            && engine.status.phase == expected && engine.status.attempt == sample.finalAttempt
            && engine.status.reason == sample.stopped && retries == sample.retry && builds == sample.rebuild
            && delays.first == 15
    }

    @MainActor static func main() async throws {
        let args = Array(CommandLine.arguments.dropFirst())
        guard let file = args.first else { throw ProxyError("传入事件文件或回放样本") }
        let data = try Data(contentsOf: URL(fileURLWithPath: file))
        guard data.count <= 8 * 1024 * 1024 else { throw ProxyError("样本过大") }
        let input = try file.hasSuffix(".jsonl") ? decode(data) : JSONDecoder().decode(ReplayInput.self, from: data)
        if args.count > 1 {
            try JSONEncoder().encode(input).write(to: URL(fileURLWithPath: args[1]), options: .withoutOverwriting)
        }
        var failed: [Int] = []
        for (index, sample) in input.cases.enumerated() {
            if !(await verify(sample)) { failed.append(index + 1) }
        }
        print("回放 \(input.cases.count) 组，差异序号 \(failed)，不完整 \(input.incomplete) 组，损坏 \(input.malformed) 行")
        if input.cases.isEmpty || !failed.isEmpty || input.malformed > 0 { exit(2) }
    }
}
