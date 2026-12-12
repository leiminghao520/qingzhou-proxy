import Foundation
import QingzhouKit

// 只在本次启动期间持有模型，长期存活的辅助服务回调弱引用模型。
@MainActor struct ConnectionCoordinator {
    let model: AppModel

    func apply(_ tx: StoreTransaction, store: NodeStore, reconfigure: Bool) async throws {
        let releaseProtection = tx.previous.protectsDisconnect && !tx.next.protectsDisconnect
        try await RuntimeTransaction.apply(tx, connected: reconfigure && model.connection == .connected, validate: {
            try PolicyValidator.validate(tx.next)
            if model.connection != .connected, releaseProtection { try await model.capture.releaseDisconnectProtection() }
            try store.prepareHistory(tx)
            model.activeHistoryTransactionID = tx.historyTransactionID
            if reconfigure, model.connection == .connected, !tx.next.nodes.isEmpty {
                let control = try CoreControlContext.make()
                try await model.core.validate(config: ConfigBuilder.build(state: tx.next, credentials: model.credentials, control: control))
            }
        }, stop: {
            if model.capture.running || model.proxy.hasRecovery || model.connection == .connected {
                try await disconnect(preserveExternal: false)
            }
            if releaseProtection { try await model.capture.releaseDisconnectProtection() }
        }, start: {
            try await start($0, profileID: tx.nextCatalog?.currentProfileID ?? store.catalog.currentProfileID)
        }, commit: {
            tx.connectionVerified = reconfigure && model.connection == .connected
            try store.commit(tx)
        }, abort: {
            store.abort(tx)
        }, restartPrevious: {
            try await start($0, profileID: store.catalog.currentProfileID)
        })
    }

    func disconnect(preserveExternal: Bool) async throws {
        model.cancelStartup()
        model.runtimeState = nil
        model.activeRecovery = nil
        model.invalidateDiagnostic()
        model.activeBypasses = nil
        model.stopTelemetry()
        model.connection = .disconnecting
        do {
            if preserveExternal { try await model.capture.emergencyRecover(preserveExternal: true) }
            else { try await model.capture.stop() }
            model.dependencies.downloader.networkEnvironmentChanged()
        } catch {
            model.recoveryPending = true
            model.connection = .error
            throw error
        }
        model.recoveryPending = model.proxy.hasRecovery
        model.connection = .disconnected
        model.connectivityResults = []
        model.reachability = "尚未检测"
        model.recordEvent(.connection, .succeeded, .disconnected)
        model.log("本次连接已停止；本地代理恢复完成，辅助服务是否恢复取决于本次接管状态")
    }

    func connect() async {
        let context = model.beginStartup()
        do {
            guard !model.recoveryPending, !model.proxy.hasRecovery else { throw ProxyError("请先恢复原代理") }
            try await ensureHelper(context)
            try model.checkStartup(context.generation)
            if model.claudeSafetyEnabled {
                var preferences = model.claudeSafetyPreferences
                preferences.proxyPaused = false
                try ClaudeSafetyStore.save(preferences, to: model.claudeSafetyRecordURL)
                model.claudeSafetyPreferences = preferences
            }
            try await start(model.state, profileID: nil, context: context)
            try model.checkStartup(context.generation)
            guard model.capture.running, !model.networkChanged else { throw ProxyError("连接期间核心退出或网络变化") }
            model.log(model.reachability)
        } catch {
            await recoverConnection(error, context: context)
        }
    }

    private func ensureHelper(_ context: ConnectionContext) async throws {
        let status = try? await model.capture.helperStatus()
        try model.checkStartup(context.generation)
        guard status?.supportsManagedSystemProxy != true else { return }
        guard CredentialAuthorization.allowsInteraction else { throw ConnectionFailure(.permission, "自动连接需要可复用的辅助服务授权，请手动连接或在设置中安装辅助服务") }
        guard !model.helperAuthorizationAttempted else { throw ConnectionFailure(.permission, "辅助服务尚未就绪，请在设置中安装或更新；不再自动重复申请授权") }
        model.helperAuthorizationAttempted = true
        try Data().write(to: model.directory.appendingPathComponent("helper-authorization-requested"), options: .atomic)
        // 首次安装集中申请管理员授权，日常连接只复用已安装服务。
        await model.capture.helper.closeChannel()
        try model.checkStartup(context.generation)
        try await HelperInstaller.install(app: Bundle.main.bundleURL)
        try model.checkStartup(context.generation)
        let installed = try await HelperReadiness.wait { try await model.capture.helperStatus() }
        guard installed.supportsManagedSystemProxy == true else { throw ProxyError("安装后的辅助服务不支持系统代理授权复用") }
    }

    private func recoverConnection(_ original: Error, context: ConnectionContext) async {
        guard model.startup === context else { return }
        do {
            try await model.capture.emergencyRecover(preserveExternal: true)
            guard model.startup === context, !context.cancelled else { return }
            model.recoveryPending = false
        } catch {
            guard model.startup === context, !context.cancelled else { return }
            model.recoveryPending = true
            model.report(error)
        }
        model.stopTelemetry()
        model.connection = .error
        model.report(original)
        if !model.recoveryPending {
            do {
                try await model.verifyConnectionReleased()
                guard model.startup === context, !context.cancelled else { return }
                model.networkReleased = true
            } catch {
                guard model.startup === context, !context.cancelled else { return }
                model.recoveryPending = true
                model.report(error)
            }
        }
        if !model.recoveryPending, model.userWantsConnection, ConnectionFailureKind.classify(original) == .network {
            model.wakeNeedsRebuild = true
            model.routineRecovery = true
            model.wakeIntent = (UUID(), model.eventSessionID, model.currentProfileID, model.epoch)
            model.networkWaiting = true
            model.beginWakeRecovery()
        } else { model.userWantsConnection = false }
    }

    func start(_ next: AppState, profileID: UUID?) async throws {
        try await start(next, profileID: profileID, context: model.beginStartup())
    }

    private func start(_ next: AppState, profileID: UUID?, context: ConnectionContext) async throws {
        try model.checkStartup(context.generation)
        model.invalidateDiagnostic()
        model.eventSessionID = UUID()
        model.recordEvent(.connection, .started, .userRequest, profileID: profileID)
        model.startupStartedAt = context.beginTiming()
        var succeeded = false
        defer {
            if model.startup === context {
                model.networkReconnecting = false
                model.startupStage = nil
                model.startupStartedAt = nil
                model.recordEvent(.connection, succeeded ? .succeeded : .failed, succeeded ? .connected : .startFailed, profileID: profileID)
            }
            model.log(context.summary(succeeded: succeeded))
        }
        try await startWithRecovery(next, generation: context.generation) { runtime in
            try model.checkStartup(context.generation)
            try await attempt(runtime, context: context, profileID: profileID ?? model.currentProfileID)
        }
        try model.checkStartup(context.generation)
        succeeded = true
    }

    private func attempt(_ next: AppState, context: ConnectionContext, profileID: UUID?) async throws {
        let timing = context.beginAttempt()
        let began = ProcessInfo.processInfo.systemUptime
        model.networkReconnecting = false
        model.log("连接准备 attempt=\(context.attempts) capture=\(next.captureMode.rawValue) dns=\(next.dnsPreference.rawValue)")
        model.startupStage = "准备网络与核心"
        defer {
            context.finishAttempt(timing)
            for sample in timing.samples {
                model.log(sample.summary)
                if !sample.succeeded, model.startup === context, let phase = NetworkEventPhase(rawValue: sample.stage) {
                    model.recordEvent(.connection, .failed, .startFailed, profileID: profileID, phase: phase)
                }
            }
        }
        if next.captureMode == .systemProxy { try NetworkSafety.check() }
        let control = try CoreControlContext.make()
        try PolicyValidator.validate(next)
        model.core.secrets = model.secrets(next, control)
        model.networkChanged = false
        model.coreFailed = false
        model.helperFailureReason = nil
        await observe(context, attempt: context.attempts)
        let client = CoreAPIClient(context: control)
        context.attach(client)
        let capture = model.capture
        try await Self.runAttempt(usesTunnel: next.captureMode.usesTunnel, check: {
            try model.checkStartup(context.generation)
        }, prepare: {
            try await capture.start(next, credentials: model.credentials, control: control)
            try model.checkStartup(context.generation)
            timing.begin("fallback")
            model.startupStage = "检查代理通道"
            try await client.waitUntilReady()
            try model.checkStartup(context.generation)
            guard CoreController.listening(next.listenPort) else { throw ProxyError("本地代理入口未监听") }
            try await client.initializeFallbacks(state: next)
        }, preflight: {
            timing.begin("preCaptureProbe")
            let results = try await probe(next, client: client, context: context, captured: false)
            try validate(results, state: next, captured: false)
            if ConnectivityHealth.evaluate(results) != .healthy {
                model.log("连通性探测尚未通过，继续连接并在后台复查；不因网站或测速超时退出")
            }
            guard !model.networkChanged, !model.coreFailed else { throw ProxyError("启动期间核心或网络发生变化") }
        }, activate: {
            timing.begin("captureActivation")
            model.startupStage = "应用接管"
            try await capture.activateTunnel()
            model.log("连接里程碑 captureApplied elapsedMs=\(Int((ProcessInfo.processInfo.systemUptime-began)*1000))")
        }, verify: {
            timing.begin("postCaptureProbe")
            model.startupStage = "验证实际网络"
            // 路由与 DNS 核验和接管后探测并行，退出作用域时取消未完成的请求。
            async let status = capture.wakeStatus()
            let results = try await probe(next, client: client, context: context, captured: true)
            let reply = try await status
            try model.checkStartup(context.generation)
            try verifyCapture(reply, mode: next.captureMode)
            try validate(results, state: next, captured: true)
        }, applyProxy: {
            timing.begin("systemProxyActivation")
            try await capture.activateSystemProxy(port: next.listenPort, exceptions: next.bypassProxyExceptions)
            try model.checkStartup(context.generation)
            if next.captureMode == .systemProxy { try await model.proxy.verifyApplied() }
            guard capture.running else { throw ProxyError("核心已经退出") }
        }, recover: { original in
            timing.finish(succeeded: false)
            model.log("启动失败阶段：" + (model.startupStage ?? "未知") + "；原因：" + original.localizedDescription)
            if model.startup === context, context.isActive(timing) { model.startupStage = "连接失败，正在恢复自有接管并保留外部网络" }
            timing.begin("recovery")
            await client.shutdown()
            guard model.startup === context else { throw CancellationError() }
            // 恢复前不追加诊断请求，避免把诊断超时叠加到恢复预算。
            do {
                try await capture.emergencyRecover(preserveExternal: true)
                timing.finish()
            } catch {
                timing.finish(succeeded: false)
                if model.startup === context, !context.cancelled { model.recoveryPending = true }
                throw ProxyError("启动失败：" + original.localizedDescription + "；" + error.localizedDescription)
            }
        })
        try model.checkStartup(context.generation)
        timing.finish()
        model.dependencies.downloader.networkEnvironmentChanged()
        let businessStage = model.connectivityHealth == .healthy ? "businessVerified" : "businessDegraded"
        model.log("连接里程碑 " + businessStage + " elapsedMs=\(Int((ProcessInfo.processInfo.systemUptime-began)*1000))")
        model.runtimeState = next
        model.connection = .connected
        model.activeBypasses = next.effectiveBypasses
        model.bypassApplyFailure = nil
        model.recoveryPending = false
        model.startTelemetry(client, profileID: profileID)
    }

    // 每个可能挂起的步骤完成后先核对代次，再进入下一步或发布成功。
    static func runAttempt(usesTunnel: Bool, check: () throws -> Void,
                           prepare: () async throws -> Void, preflight: () async throws -> Void,
                           activate: () async throws -> Void, verify: () async throws -> Void,
                           applyProxy: () async throws -> Void, recover: (Error) async throws -> Void) async throws {
        do {
            try check()
            try await prepare()
            try check()
            try await preflight()
            try check()
            try await activate()
            try check()
            if usesTunnel {
                try await verify()
                try check()
            }
            try await applyProxy()
            try check()
        } catch {
            try await recover(error)
            throw error
        }
    }

    private func observe(_ context: ConnectionContext, attempt: Int) async {
        await model.capture.helper.setTimingObserver { [weak model] samples in
            Task { @MainActor in
                guard let model, model.startup === context, context.accepts(attempt) else { return }
                for sample in samples { model.log(sample.summary) }
            }
        }
        await model.capture.helper.setProgressObserver { [weak model] phase in
            Task { @MainActor in
                guard let model, model.startup === context, context.accepts(attempt), !model.stopRequested else { return }
                model.startupStage = HelperProgress.label(phase)
            }
        }
    }

    private func probe(_ next: AppState, client: CoreAPIClient, context: ConnectionContext, captured: Bool) async throws -> [ConnectivityResult] {
        let results = try await context.runProbe {
            await model.connectivityProbe(captured ? nil : next.listenPort, client, next.mode)
        }
        try model.checkStartup(context.generation)
        model.connectivityResults = results
        model.reachability = ConnectivityResult.combinedSummary(results)
        for result in results { model.log((captured ? "接管后 · " : "") + result.summary) }
        return results
    }

    private func validate(_ results: [ConnectivityResult], state: AppState, captured: Bool) throws {
        if state.dnsPreference == .httpsProxy, results.contains(where: { $0.status == .failed && $0.category == "DNS" }) {
            throw ConnectionFailure(.dns, captured ? "接管后代理 DNS 解析失败" : "代理 DNS 解析失败")
        }
        guard StartupConnectivityPolicy.allows(results, mode: state.mode) else { throw model.wakeStartupError(results) }
    }

    private func verifyCapture(_ status: TunReply, mode: CaptureMode) throws {
        guard status.running else { throw ProxyError("TUN 保护流程已停止核心：" + status.message) }
        guard status.routesVerified == true, status.dnsVerified == true, status.protectionVerified == true,
              mode != .compatible || status.proxyVerified == true else {
            model.log("接管核验未通过：routes=\(String(describing:status.routesVerified)) dns=\(String(describing:status.dnsVerified)) protection=\(String(describing:status.protectionVerified)) proxy=\(String(describing:status.proxyVerified)) reason=\(status.wakeRecoveryReason?.rawValue ?? "unverified")；" + Redactor.redact(status.message))
            if status.wakeRecoveryReason == .networkNotReady { throw NetworkEnvironmentNotReady(status.message) }
            throw ProxyError("接管核验未通过：" + status.message + "；" + (status.wakeRecoveryReason?.label ?? "保护状态未验证"))
        }
    }
}
