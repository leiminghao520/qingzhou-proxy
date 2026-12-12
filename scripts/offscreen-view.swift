import AppKit
import QingzhouKit

// 离屏只检查本进程视图，文件名单独标注，避免误当作原生窗口材质证据。
@MainActor func saveOffscreenView(_ view: NSView, to url: URL) throws {
    view.layoutSubtreeIfNeeded()
    guard !view.bounds.isEmpty, let image = view.bitmapImageRepForCachingDisplay(in: view.bounds) else {
        throw ProxyError("离屏渲染失败 \(url.lastPathComponent) \(view.bounds)")
    }
    view.cacheDisplay(in: view.bounds, to: image)
    guard let data = image.representation(using: .png, properties: [:]) else { throw ProxyError("离屏图像编码失败") }
    let target = url.deletingLastPathComponent().appendingPathComponent(url.deletingPathExtension().lastPathComponent + "-offscreen.png")
    try data.write(to: target)
    print("OFFSCREEN " + target.lastPathComponent)
}

// 无桌面会话时系统会把窗口约束到虚拟屏幕的 1×0，保留夹具指定的布局尺寸。
@MainActor final class CheckWindow: NSWindow {
    override func constrainFrameRect(_ frameRect: NSRect, to screen: NSScreen?) -> NSRect {
        if CommandLine.arguments.contains("--offscreen") { return frameRect }
        return super.constrainFrameRect(frameRect, to: screen)
    }
}
