import Foundation
import SystemConfiguration
import QingzhouKit

extension ConnectionCoordinator {
    private func recoveryEnvironment()->String {
        if let read=model.dependencies.recoveryEnvironmentOverride {return read()}
        let dynamic=SCDynamicStoreCreate(nil,"汐航回退环境" as CFString,nil,nil)
        let services=BypassNetworkService.read().filter{$0.active && !CapturePlan.isVPN($0.interface) && $0.interface != "lo0"}.sorted{$0.id<$1.id}
        let parts=services.map{service -> String in
            let address=dynamic.flatMap{SCDynamicStoreCopyValue($0,("State:/Network/Service/"+service.id+"/IPv4") as CFString) as? [String:Any]}
            let address6=dynamic.flatMap{SCDynamicStoreCopyValue($0,("State:/Network/Service/"+service.id+"/IPv6") as CFString) as? [String:Any]}
            let dns=dynamic.flatMap{SCDynamicStoreCopyValue($0,("Setup:/Network/Service/"+service.id+"/DNS") as CFString) as? [String:Any]}
            let addresses=((address?["Addresses"] as? [String]) ?? [])+((address6?["Addresses"] as? [String]) ?? [])
            let routers=[address?["Router"] as? String,address6?["Router"] as? String].compactMap{$0}
            return ([service.id,service.interface]+addresses.sorted()+routers+((dns?["ServerAddresses"] as? [String]) ?? []).sorted()).joined(separator:":")
        }
        let helperDate=(try? FileManager.default.attributesOfItem(atPath:HelperPaths.directory+"/QingzhouHelper")[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0
        return parts.joined(separator:"|")+"|"+BuildVersion.current+"|"+String(helperDate)
    }
    func fallbackPlan(for kind:ConnectionFailureKind,state:AppState)->RecoveryPlan? {
        guard !state.protectsDisconnect else{return nil}
        var alternate=state
        switch kind {
        case .dns:
            guard state.dnsPreference == .httpsProxy,state.strictDNS != true,state.shadowrocket==nil else{return nil}
            alternate.dnsPreference = .system
        case .tunnel:
            guard state.captureMode.usesTunnel,(state.trustedCorporateDNS ?? []).isEmpty else{return nil}
            alternate.captureMode = .systemProxy
        default:return nil
        }
        return RecoveryPlan(alternate)
    }
    private func verifyRecoverySafety(_ runtime:AppState,generation:UUID) async throws {
        if let verify=model.dependencies.recoveryReleasedOverride {try await verify()}else{try await model.capture.verifyReleasedForQuit()}
        try model.checkStartup(generation)
        if runtime.captureMode == .systemProxy {
            if let verify=model.dependencies.recoverySafetyOverride {try verify()}else{
                try NetworkSafety.check()
                try NetworkInspection.checkConflicts(routes:NetworkInspection.command("/usr/sbin/netstat",["-rn"]))
            }
        }
    }
    func startWithRecovery(_ next:AppState,generation:UUID,attempt:(AppState) async throws -> Void) async throws {
        try model.checkStartup(generation)
        defer{if model.startup.generation == generation {model.networkReconnecting=false}}
        model.stableRecoveryTask?.cancel();model.stableRecoveryTask=nil
        let key=ConnectionRecoveryStore.key(state:next,environment:recoveryEnvironment())
        let force=model.forceOriginalOnce;model.forceOriginalOnce=false
        let stored=model.recoveryStore.preferred(key:key,now:model.dependencies.now(),force:force)
        let preferred=stored.flatMap{fallbackPlan(for:$0.kind,state:next)==$0.plan ? $0:nil}
        model.runtimeState=nil;model.activeRecovery=nil
        if !force,let record=model.recoveryStore.records[key],!record.verified,model.dependencies.now()<record.retryAfter {
            throw ConnectionFailure(record.kind,"上次连接未能建立可用备用方案，已暂停重复尝试；可手动重试原方案，或等待至 "+record.retryAfter.formatted(date:.omitted,time:.standard))
        }
        if let preferred {
            model.startupStage="使用已验证的备用方案"
            model.log("回退复用 key=\(key) kind=\(preferred.kind.rawValue) failures=\(preferred.failures)")
            do {
                try await verifyRecoverySafety(preferred.plan.applying(to:next),generation:generation)
                try await attempt(preferred.plan.applying(to:next))
                try model.checkStartup(generation)
                guard model.connectivityHealth == .healthy else {throw ConnectionFailure(.unavailable,"备用方案连通性尚未验证")}
                model.runtimeState=preferred.plan.applying(to:next);model.activeRecovery=preferred
            }catch {
                try model.checkStartup(generation)
                if !(error is CancellationError) {try model.recoveryStore.unavailable(key:key,now:model.dependencies.now())}
                throw error
            }
            model.errorMessage=nil
            return
        }
        // 原方案重新验证期间仍保留备用及退避，防止观察期内崩溃后再次从零开始。
        let previousAttempt=model.recoveryStore.records[key]
        if let previousAttempt {try model.recoveryStore.failed(key:key,kind:previousAttempt.kind,plan:previousAttempt.plan,now:model.dependencies.now())}
        var firstKind:ConnectionFailureKind?
        do {
            do {try await attempt(next)} catch {
                try model.checkStartup(generation)
                let kind=ConnectionFailureKind.classify(error);firstKind=kind
                guard kind.retryable,!model.recoveryPending else{throw error}
                model.startupStage="正在恢复连接";model.networkReconnecting=true
                try await model.dependencies.recoveryWait(1)
                try model.checkStartup(generation)
                try await attempt(next)
            }
            try model.checkStartup(generation)
            model.runtimeState=next;model.errorMessage=nil
            if model.recoveryStore.records[key] != nil {observeStableOriginal(key:key,generation:generation)}
        } catch {
            try model.checkStartup(generation)
            let kind=ConnectionFailureKind.classify(error)
            guard kind.retryable,!model.recoveryPending,firstKind == nil || firstKind==kind else{throw error}
            guard let plan=fallbackPlan(for:kind,state:next) else {
                if previousAttempt?.kind != kind {try model.recoveryStore.failed(key:key,kind:kind,plan:RecoveryPlan(next),now:model.dependencies.now())}
                throw error
            }
            // 先持久化失败再尝试备用，进程意外退出也不会丢失退避计数。
            if previousAttempt?.kind != kind {try model.recoveryStore.failed(key:key,kind:kind,plan:plan,now:model.dependencies.now())}
            model.log("回退开始 key=\(key) kind=\(kind.rawValue)；"+Redactor.redact(error.localizedDescription))
            model.startupStage="正在连接备用方案"
            let alternate=plan.applying(to:next)
            do {
                try await verifyRecoverySafety(alternate,generation:generation)
                try await attempt(alternate)
                try model.checkStartup(generation)
                guard model.connectivityHealth == .healthy else {throw ConnectionFailure(.unavailable,"备用方案连通性尚未验证")}
                try model.recoveryStore.verified(key:key,now:model.dependencies.now())
                model.runtimeState=alternate;model.activeRecovery=model.recoveryStore.records[key];model.errorMessage=nil
                model.log("回退成功 key=\(key)；"+model.effectivePathSummary)
            }catch {
                try model.checkStartup(generation)
                if !(error is CancellationError) {try model.recoveryStore.unavailable(key:key,now:model.dependencies.now())}
                throw error
            }
        }
    }
    private func observeStableOriginal(key:String,generation:UUID) {
        model.stableRecoveryTask=Task { @MainActor [weak model] in
            var stableSeconds=0
            while !Task.isCancelled {
                do {try await model?.dependencies.recoveryWait(1)}catch{return}
                guard let model,model.startup.generation==generation,!model.startup.cancelled,model.connection == .connected,!model.recoveryPending else{return}
                let healthy = (model.dependencies.recoveryRuntimeHealthyOverride?() ?? model.capture.running) && !model.coreFailed && !model.wakeRecovery.active && !model.networkReconnecting && !model.networkRechecking && !model.healthPower.suspended && model.connectivityHealth == .healthy
                stableSeconds=healthy ? stableSeconds+1:0
                guard stableSeconds>=60 else{continue}
                do {try model.recoveryStore.stableOriginal(key:key);model.log("原方案已稳定运行 60 秒，解除回退 key="+key)}catch{model.log("回退记录清理失败："+error.localizedDescription)}
                return
            }
        }
    }
}
