import Foundation
import QingzhouKit

// 一次连接意图共用一个代次。每次重试独立计时，迟到的回调不能更新下一次尝试。
@MainActor final class ConnectionContext {
    let generation = UUID()
    private var began: UInt64 = 0
    private(set) var attempts = 0
    private(set) var cancelled = false
    private var probe: Task<[ConnectivityResult], Never>?
    private var client: CoreAPIClient?
    private var currentTiming: ConnectionTiming?

    func check(_ token: UUID) throws {
        try Task.checkCancellation()
        guard !cancelled, generation == token else { throw CancellationError() }
    }

    // 总耗时从辅助服务就绪后开始，沿用连接里程碑的原计时范围。
    func beginTiming() -> TimeInterval {
        began = DispatchTime.now().uptimeNanoseconds
        return ProcessInfo.processInfo.systemUptime
    }

    func beginAttempt() -> ConnectionTiming {
        attempts += 1
        let timing = ConnectionTiming()
        currentTiming = timing
        timing.begin("corePreparation")
        return timing
    }

    func accepts(_ attempt: Int) -> Bool {
        !cancelled && currentTiming != nil && attempts == attempt
    }

    func isActive(_ timing: ConnectionTiming) -> Bool {
        !cancelled && currentTiming === timing
    }

    func attach(_ client: CoreAPIClient) {
        self.client = client
    }

    func finishAttempt(_ timing: ConnectionTiming) {
        timing.finish(succeeded: false)
        guard currentTiming === timing else { return }
        currentTiming = nil
        client = nil
    }

    func runProbe(_ operation: @escaping @MainActor () async -> [ConnectivityResult]) async throws -> [ConnectivityResult] {
        try check(generation)
        let task = Task { await operation() }
        probe = task
        defer { probe = nil }
        let results = await withTaskCancellationHandler(operation: { await task.value }, onCancel: { task.cancel() })
        try check(generation)
        return results
    }

    func cancel() {
        guard !cancelled else { return }
        cancelled = true
        probe?.cancel()
        if let client { Task { await client.shutdown() } }
    }

    func summary(succeeded: Bool) -> String {
        let elapsed = Int((DispatchTime.now().uptimeNanoseconds - began) / 1_000_000)
        return ConnectionStageTiming(stage: "connectionTotal", milliseconds: elapsed, succeeded: succeeded).summary + " attempts=\(attempts)"
    }
}
