import AppKit
import AVFoundation
import ApplicationServices
import ScreenCaptureKit
import ImageIO
import UniformTypeIdentifiers
import Vision

struct DesktopError: LocalizedError {
    let message: String
    init(_ value: String) { message = value }
    var errorDescription: String? { message }
}

private typealias Object = [String: Any]

/// Called only from the capture worker. Never wait on Qt's GUI thread.
private final class Capture: @unchecked Sendable {
    private let ready = DispatchSemaphore(value: 0)
    private var result: Result<String, Error>?

    func frame(full: Bool) throws -> String {
        guard !Thread.isMainThread else { throw DesktopError("请从采集线程调用 ScreenCaptureKit") }
        guard CGPreflightScreenCaptureAccess() else {
            throw DesktopError("请允许千跃访问屏幕录制并重新打开应用")
        }
        let task = Task.detached {
            do {
                let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
                guard let display = content.displays.first(where: { $0.displayID == CGMainDisplayID() }) else {
                    throw DesktopError("未找到主显示器")
                }
                let ownApps = content.applications.filter { $0.processID == getpid() }
                let ownWindows = content.windows.filter { $0.owningApplication?.processID == getpid() }
                let filter = ownApps.isEmpty
                    ? SCContentFilter(display: display, excludingWindows: ownWindows)
                    : SCContentFilter(display: display, excludingApplications: ownApps, exceptingWindows: [])
                let config = SCStreamConfiguration()
                let mode = full ? CGDisplayCopyDisplayMode(CGMainDisplayID()) : nil
                config.width = mode?.pixelWidth ?? 1920
                config.height = mode?.pixelHeight ?? 1080
                config.preservesAspectRatio = false
                config.scalesToFit = true
                config.showsCursor = true
                try Task.checkCancellation()
                let image = try await SCScreenshotManager.captureImage(contentFilter: filter, configuration: config)
                let data = NSMutableData()
                guard let dst = CGImageDestinationCreateWithData(data, UTType.jpeg.identifier as CFString, 1, nil)
                else { throw DesktopError("无法创建 JPEG 编码器") }
                CGImageDestinationAddImage(dst, image, [kCGImageDestinationLossyCompressionQuality: 0.90] as CFDictionary)
                guard CGImageDestinationFinalize(dst) else { throw DesktopError("窗口图像编码失败") }
                self.result = .success(data.base64EncodedString(options: []))
            } catch { self.result = .failure(error) }
            self.ready.signal()
        }
        guard ready.wait(timeout: .now() + 3) == .success, let result else {
            task.cancel()
            throw DesktopError("屏幕采集超时")
        }
        return try result.get()
    }
}

private func read(_ element: AXUIElement, _ key: String) -> CFTypeRef? {
    var value: CFTypeRef?
    guard AXUIElementCopyAttributeValue(element, key as CFString, &value) == .success else { return nil }
    return value
}

/// The short control names that uia_inspector.py uses on Windows.
private let kinds = ["AXButton": "Btn", "AXLink": "Link", "AXCheckBox": "Chk", "AXRadioButton": "Radio",
                     "AXPopUpButton": "Combo", "AXComboBox": "Combo", "AXTextField": "Input",
                     "AXTextArea": "Input", "AXTab": "Tab", "AXMenuButton": "Menu"]

private func controls(_ root: AXUIElement, _ screen: CGRect) -> (items: [Object], complete: Bool) {
    var queue = [(el: root, page: false)], items = [Object](), index = 0
    let deadline = ContinuousClock.now + .milliseconds(350)
    while index < queue.count && items.count < 60 && .now < deadline {
        let (el, inPage) = queue[index]
        index += 1
        AXUIElementSetMessagingTimeout(el, 0.08)
        let role = read(el, kAXRoleAttribute) as? String ?? ""
        let page = inPage || role == "AXWebArea"
        if let children = read(el, kAXChildrenAttribute) as? [AXUIElement] {
            queue.append(contentsOf: children.prefix(max(0, 720 - queue.count)).map { ($0, page) })
        }
        guard let kind = kinds[role],
              read(el, kAXSubroleAttribute) as? String != "AXSecureTextField",
              read(el, kAXEnabledAttribute) as? Bool != false else { continue }
        var pos = CGPoint.zero, size = CGSize.zero
        guard let p = read(el, kAXPositionAttribute), CFGetTypeID(p) == AXValueGetTypeID(),
              let s = read(el, kAXSizeAttribute), CFGetTypeID(s) == AXValueGetTypeID(),
              AXValueGetValue(p as! AXValue, .cgPoint, &pos), AXValueGetValue(s as! AXValue, .cgSize, &size)
        else { continue }
        let box = CGRect(origin: pos, size: size)
        guard !box.isEmpty, screen.contains(box) else { continue }
        let name = [kAXTitleAttribute,kAXDescriptionAttribute,kAXPlaceholderValueAttribute]
            .compactMap { read(el, $0) as? String }.first { !$0.isEmpty } ?? ""
        items.append(["id": "u\(index)", "t": kind, "n": String(name.prefix(60)),
                      "doc": page && ["Input", "Combo"].contains(kind),
                      "aid": String((read(el, kAXIdentifierAttribute) as? String ?? "").prefix(48)),
                      "x": Int(1000 * (box.midX - screen.minX) / screen.width),
                      "y": Int(1000 * (box.midY - screen.minY) / screen.height)])
    }
    return (items, index == queue.count && queue.count < 720)
}

private func context(_ inspect: Bool) -> Object {
    let screen = CGDisplayBounds(CGMainDisplayID())
    let front = NSWorkspace.shared.frontmostApplication
    let pid = front?.processIdentifier ?? 0
    let name = front?.localizedName ?? ""
    let window = activeWindow()
    var title = name
    var items = [Object](), complete = false
    if pid > 0 && pid != getpid() && AXIsProcessTrusted() {
        let app = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(app, 0.1)
        if let raw = read(app, kAXFocusedWindowAttribute), CFGetTypeID(raw) == AXUIElementGetTypeID() {
            let window = raw as! AXUIElement
            AXUIElementSetMessagingTimeout(window, 0.1)
            if let caption = read(window, kAXTitleAttribute) as? String { title += " | " + caption }
            if inspect { (items, complete) = controls(window, screen) }
        }
    }
    // Never pair one window's controls with another window's ID.
    if activeWindow() != window { (items, complete) = ([], false) }
    let names = NSWorkspace.shared.runningApplications.compactMap { app in
        app.activationPolicy == .regular && app.processIdentifier != getpid() ? app.localizedName : nil
    }
    return ["screen_w": Int(screen.width), "screen_h": Int(screen.height), "foreground_title": title,
            "foreground_process": name, "foreground_id": String(window),
            "foreground_app": front?.bundleURL?.deletingPathExtension().lastPathComponent ?? "",
            "open_windows": names, "uia": items, "uia_complete": complete, "platform": "macOS"]
}

private func activeWindow() -> Int {
    guard let pid = NSWorkspace.shared.frontmostApplication?.processIdentifier, pid != getpid() else { return 0 }
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    let windows = CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [Object] ?? []
    let match = windows.first { ($0[kCGWindowOwnerPID as String] as? pid_t) == pid &&
                                ($0[kCGWindowLayer as String] as? Int) == 0 }
    return match?[kCGWindowNumber as String] as? Int ?? 0
}

/// The app that a click at this point brings to the front, or 0 for the menu bar and the bare desktop.
private func clickOwner(_ point: CGPoint) -> Int {
    let front = NSWorkspace.shared.frontmostApplication?.processIdentifier
    let options: CGWindowListOption = [.optionOnScreenOnly, .excludeDesktopElements]
    for window in CGWindowListCopyWindowInfo(options, kCGNullWindowID) as? [Object] ?? [] {
        // The Dock and other helpers keep invisible windows across the whole screen, so skip their layers.
        guard let pid = window[kCGWindowOwnerPID as String] as? pid_t, pid != getpid(),
              window[kCGWindowLayer as String] as? Int == 0 || pid == front,
              let bounds = window[kCGWindowBounds as String] as? NSDictionary,
              CGRect(dictionaryRepresentation: bounds)?.contains(point) == true else { continue }
        return Int(pid)
    }
    return 0
}

private func windowOp(_ op: String) throws {
    guard AXIsProcessTrusted() else { throw DesktopError("需要在系统设置中允许辅助功能") }
    guard let pid = NSWorkspace.shared.frontmostApplication?.processIdentifier, pid != getpid(),
          let raw = read(AXUIElementCreateApplication(pid), kAXFocusedWindowAttribute),
          CFGetTypeID(raw) == AXUIElementGetTypeID() else { throw DesktopError("未找到前台窗口") }
    let window = raw as! AXUIElement
    var status = AXError.failure
    if op == "minimize" {
        status = AXUIElementSetAttributeValue(window, kAXMinimizedAttribute as CFString, kCFBooleanTrue)
    } else if op == "close" {
        if let button = read(window, kAXCloseButtonAttribute), CFGetTypeID(button) == AXUIElementGetTypeID() {
            status = AXUIElementPerformAction(button as! AXUIElement, kAXPressAction as CFString)
        }
    } else if let screen = NSScreen.screens.first {
        // AppKit measures from the bottom left, accessibility from the top left.
        let area = screen.visibleFrame
        var size = area.size, origin = CGPoint(x: area.minX, y: screen.frame.height - area.maxY)
        if op != "maximize" { size.width /= 2 }
        if op == "snap_right" { origin.x += size.width }
        if let place = AXValueCreate(.cgPoint, &origin), let extent = AXValueCreate(.cgSize, &size) {
            status = AXUIElementSetAttributeValue(window, kAXPositionAttribute as CFString, place)
            let resized = AXUIElementSetAttributeValue(window, kAXSizeAttribute as CFString, extent)
            if status == .success { status = resized }
        }
    }
    guard status == .success else { throw DesktopError("前台窗口不支持此操作") }
}

/// Word boxes in image pixels, in the line format of win_ocr.py.
private func recognize(_ encoded: String, _ lang: String) throws -> [Object] {
    guard let data = Data(base64Encoded: encoded), let source = CGImageSourceCreateWithData(data as CFData, nil),
          let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { throw DesktopError("无效图像") }
    let width = CGFloat(image.width), height = CGFloat(image.height)
    let search = VNRecognizeTextRequest()
    search.recognitionLanguages = [lang, "en-US"]
    search.usesLanguageCorrection = false
    try VNImageRequestHandler(cgImage: image).perform([search])
    let latin = { (c: Character) in c.isASCII && (c.isLetter || c.isNumber) }
    return (search.results ?? []).compactMap { $0.topCandidates(1).first }.map { line in
        let text = line.string
        var words = [Object](), start = text.startIndex
        while start < text.endIndex {
            // A Latin word is one box. Every Chinese or Japanese character gets its own.
            var end = text.index(after: start)
            while latin(text[start]), end < text.endIndex, latin(text[end]) { end = text.index(after: end) }
            if !text[start].isWhitespace, let box = try? line.boundingBox(for: start..<end)?.boundingBox {
                words.append(["t": String(text[start..<end]), "x": Int(box.minX * width),
                              "y": Int((1 - box.maxY) * height), "w": Int(box.width * width),
                              "h": Int(box.height * height)])
            }
            start = end
        }
        return ["words": words]
    }
}

private func installedApps() -> [[String]] {
    let files = FileManager.default
    return ["/Applications", "/Applications/Utilities", "/System/Applications", "/System/Applications/Utilities",
            NSHomeDirectory() + "/Applications"].flatMap { folder in
        ((try? files.contentsOfDirectory(atPath: folder)) ?? []).filter { $0.hasSuffix(".app") }
            .map { [files.displayName(atPath: folder + "/" + $0), folder + "/" + $0] }
    }
}

private func request(_ args: Object) throws -> Any {
    let cmd = args["cmd"] as? String ?? ""
    if cmd == "permissions" {
        let mic: String
        switch AVCaptureDevice.authorizationStatus(for: .audio) {
        case .authorized: mic = "authorized"
        case .notDetermined: mic = "notDetermined"
        case .denied: mic = "denied"
        case .restricted: mic = "restricted"
        @unknown default: mic = "unknown"
        }
        return ["screen": CGPreflightScreenCaptureAccess(), "ax": AXIsProcessTrusted(), "mic": mic]
    }
    if cmd == "requestScreen" { return CGRequestScreenCaptureAccess() }
    if cmd == "requestAX" {
        return AXIsProcessTrustedWithOptions([kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary)
    }
    if cmd == "frame" { return try Capture().frame(full: args["full"] as? Bool == true) }
    if cmd == "context" { return context(args["inspect"] as? Bool == true) }
    if cmd == "window" { return activeWindow() }
    if cmd == "front" {
        return [Int(NSWorkspace.shared.frontmostApplication?.processIdentifier ?? 0), activeWindow()]
    }
    if cmd == "owner" { return clickOwner(CGPoint(x: args["x"] as? Int ?? 0, y: args["y"] as? Int ?? 0)) }
    if cmd == "window_op" { try windowOp(args["op"] as? String ?? ""); return true }
    if cmd == "ocr" { return try recognize(args["image"] as? String ?? "", args["lang"] as? String ?? "zh-Hans") }
    if cmd == "apps" { return installedApps() }
    if cmd == "dismiss" {
        // NSApp.deactivate() leaves this app frontmost. Activate the owner of the window behind it.
        guard NSWorkspace.shared.frontmostApplication?.processIdentifier == getpid() else { return true }
        if args["keep"] as? Bool == true { return false }
        let windows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [Object] ?? []
        let owners = windows.filter { ($0[kCGWindowLayer as String] as? Int) == 0 }
            .compactMap { $0[kCGWindowOwnerPID as String] as? pid_t }
        guard let next = owners.first(where: { $0 != getpid() }),
              NSRunningApplication(processIdentifier: next)?.activate(options: []) == true else { return false }
        // NSWorkspace only refreshes while the main run loop turns.
        for _ in 0..<20 where !Thread.isMainThread {
            if NSWorkspace.shared.frontmostApplication?.processIdentifier == next { return true }
            Thread.sleep(forTimeInterval: 0.025)
        }
        return Thread.isMainThread
    }
    if cmd == "size" {
        let bounds = CGDisplayBounds(CGMainDisplayID())
        return [Int(bounds.width), Int(bounds.height)]
    }
    if cmd == "focus" {
        let name = (args["name"] as? String ?? "").lowercased()
        let query = (args["query"] as? String ?? "").lowercased()
        let candidates = NSWorkspace.shared.runningApplications.filter {
            $0.processIdentifier != getpid() && $0.activationPolicy == .regular &&
            ($0.localizedName?.lowercased() == name || $0.localizedName?.lowercased() == query ||
             $0.bundleURL?.deletingPathExtension().lastPathComponent.lowercased() == name ||
             $0.bundleIdentifier?.lowercased() == name)
        }
        guard candidates.count == 1, let match = candidates.first else { return false }
        guard match.activate(options: []) else { return false }
        for _ in 0..<20 {
            if NSWorkspace.shared.frontmostApplication?.processIdentifier == match.processIdentifier { return true }
            Thread.sleep(forTimeInterval: 0.025)
        }
        return false
    }
    return try inputOrSpeech(cmd, args)
}

@_cdecl("qd_request")
public func qdRequest(_ data: UnsafePointer<CChar>) -> UnsafeMutablePointer<CChar>? {
    autoreleasepool {
        let reply: Object
        do {
            guard let args = try JSONSerialization.jsonObject(with: Data(String(cString: data).utf8)) as? Object
            else { throw DesktopError("无效请求") }
            reply = ["result": try request(args)]
        } catch { reply = ["error": error.localizedDescription] }
        guard let bytes = try? JSONSerialization.data(withJSONObject: reply) else { return nil }
        return strdup(String(decoding: bytes, as: UTF8.self))
    }
}

@_cdecl("qd_free")
public func qdFree(_ ptr: UnsafeMutablePointer<CChar>) { free(ptr) }
