import AppKit
import AVFoundation

/// Swift entry points here run in the same process as the PyQt client.
private enum Output {
    static let speaker = AVSpeechSynthesizer()
    static func run(_ cmd: String, _ line: String, _ lang: String) throws -> Bool {
        guard Thread.isMainThread else { throw DesktopError("请在 Qt 主线程调用语音合成") }
        if cmd == "speaking" { return speaker.isSpeaking }
        speaker.stopSpeaking(at: .immediate)
        if cmd == "speak" {
            guard let voice = AVSpeechSynthesisVoice(language: lang)
                ?? AVSpeechSynthesisVoice(language: AVSpeechSynthesisVoice.currentLanguageCode())
            else { throw DesktopError("无可用的合成语音：\(lang)") }
            let phrase = AVSpeechUtterance(string: line)
            phrase.voice = voice
            speaker.speak(phrase)
        }
        return true
    }
}

private func media(_ key: Int) throws {
    guard [0, 1, 7, 16].contains(key) else { throw DesktopError("不支持此媒体键") }
    for phase in [0xA, 0xB] {
        guard let event = NSEvent.otherEvent(with: .systemDefined, location: .zero,
            modifierFlags: NSEvent.ModifierFlags(rawValue: UInt(phase << 8)),
            timestamp: ProcessInfo.processInfo.systemUptime, windowNumber: 0, context: nil, subtype: 8,
            data1: (key << 16) | (phase << 8), data2: -1)?.cgEvent else { throw DesktopError("媒体键事件失败") }
        event.post(tap: .cghidEventTap)
    }
}

func inputOrSpeech(_ cmd: String, _ args: [String: Any]) throws -> Any {
    let text = args["text"] as? String ?? ""
    if ["speak", "silence", "speaking"].contains(cmd) { return try Output.run(cmd, text, args["lang"] as? String ?? "zh-CN") }
    if cmd == "keys" {
        return [53, 58, 61, 2].map { CGEventSource.keyState(.hidSystemState, key: CGKeyCode($0)) }
    }
    let pos = CGEvent(source: nil)?.location ?? .zero
    if cmd == "cursor" { return [Int(pos.x), Int(pos.y)] }
    guard AXIsProcessTrusted() else { throw DesktopError("需要在系统设置中允许辅助功能") }
    let down = args["down"] as? Bool ?? false
    let code = args["key"] as? Int ?? 0
    if cmd == "media" { try media(code); return true }
    let event: CGEvent?
    switch cmd {
    case "key":
        guard (0...127).contains(code) else { throw DesktopError("无效的键码") }
        event = CGEvent(keyboardEventSource: nil, virtualKey: CGKeyCode(code), keyDown: down)
        event?.flags = CGEventFlags(rawValue: args["flags"] as? UInt64 ?? 0)
        if !text.isEmpty {
            let units = Array(text.utf16)
            event?.keyboardSetUnicodeString(stringLength: units.count, unicodeString: units)
        }
    case "scroll":
        let dy = (args["dy"] as? Int32) ?? 0
        event = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 1,
                        wheel1: dy, wheel2: 0, wheel3: 0)
    case "button":
        let right = args["button"] as? String == "right"
        let type: CGEventType = right ? (down ? .rightMouseDown : .rightMouseUp)
                                      : (down ? .leftMouseDown : .leftMouseUp)
        event = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: pos,
                        mouseButton: right ? .right : .left)
        event?.setIntegerValueField(.mouseEventClickState, value: args["count"] as? Int64 ?? 1)
    case "move":
        let screen = CGDisplayBounds(CGMainDisplayID())
        let relative = args["relative"] as? Bool == true
        let x = (args["x"] as? Int ?? 0) + (relative ? Int(pos.x) : 0)
        let y = (args["y"] as? Int ?? 0) + (relative ? Int(pos.y) : 0)
        let location = CGPoint(x: min(max(x, 0), Int(screen.width)-1), y: min(max(y, 0), Int(screen.height)-1))
        let held = args["held"] as? String ?? ""
        let type: CGEventType = held == "left" ? .leftMouseDragged : (held == "right" ? .rightMouseDragged : .mouseMoved)
        event = CGEvent(mouseEventSource: nil, mouseType: type, mouseCursorPosition: location,
                        mouseButton: held == "right" ? .right : .left)
        event?.setIntegerValueField(.mouseEventDeltaX, value: Int64(location.x - pos.x))
        event?.setIntegerValueField(.mouseEventDeltaY, value: Int64(location.y - pos.y))
    default: throw DesktopError("未知原生操作 \(cmd)")
    }
    guard let event else { throw DesktopError("无法创建键鼠事件") }
    event.post(tap: .cghidEventTap)
    return true
}
