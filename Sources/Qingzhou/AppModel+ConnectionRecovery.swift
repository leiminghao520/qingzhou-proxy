import Foundation
import QingzhouKit

extension AppModel {
    var effectiveState:AppState {guard let runtimeState else{return state};var current=state;current.captureMode=runtimeState.captureMode;current.dnsPreference=runtimeState.dnsPreference;return current}
    var connectionTitle:String {
        if recovering || connection == .disconnecting {return "正在恢复原网络设置"}
        if recoveryPending {return "网络恢复未完成，需要处理"}
        if capture.disconnectProtectionArmed && connection != .connected {return "断线保护已保留 · 等待重连或手动解除"}
        if networkWaiting {return networkReleased ? "等待网络恢复 · 汐航已停止接管":"等待网络恢复 · 将自动重连"}
        if wakeRecovery.active || networkReconnecting {return "正在自动恢复连接"}
        if selectionNetworkUncertain {return "网络状态待确认"}
        if connection == .connected,connectivityHealth != .healthy {return connectivityHealth == .unhealthy ? "当前线路检测异常":"已接管 · 网络待确认"}
        if connection == .connected,activeRecovery != nil {return "已连接 · 使用备用方案"}
        if networkReleased {return "汐航已停止接管，已恢复原网络设置"}
        if connection == .error {return issueTitle ?? "连接未完成，请检查网络"}
        return connection.rawValue
    }
    var effectivePathSummary:String {
        let current=effectiveState
        return current.captureMode.label+" · DNS："+(current.dnsPreference == .system ? "系统 DNS":"代理 HTTPS DNS")+" · "+(connection == .connected ? actualName:current.label(current.activePolicy))
    }
    func retryOriginal() async {
        guard !locked else{return}
        busy=true
        await cancelWakeRecoveryAndWait()
        do {if connection == .connected {try await disconnectInternal(preserveExternal:true)}}catch{busy=false;report(error);return}
        forceOriginalOnce=true
        busy=false
        await connect()
    }
    func adoptRecovery() {
        guard !locked,connection == .connected,let current=runtimeState,let record=activeRecovery else{return}
        do {
            var next=state;next.captureMode=current.captureMode;next.dnsPreference=current.dnsPreference
            try persist(next)
            try recoveryStore.stableOriginal(key:record.key)
            activeRecovery=nil;log("用户已采用当前备用方案")
        }catch{report(error)}
    }
}
