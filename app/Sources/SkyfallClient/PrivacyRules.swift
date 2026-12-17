import AppKit
import Foundation

/// Local rules in global display points. Invalid policies hold frames.
struct PrivacyRules {
    let pins: [CGRect]
    let excluded: Set<String>
    let scan: Bool

    static let current = PrivacyRules(ProcessInfo.processInfo.environment)

    init?(_ env: [String: String]) {
        var rects: [CGRect] = []
        let raw = env["SKYFALL_REDACT_RECTS"] ?? ""
        if !raw.isEmpty {
            for line in raw.components(separatedBy: ";") {
                let parts = line.components(separatedBy: ",")
                let values = parts.compactMap { Int32($0.trimmingCharacters(in: .whitespaces)) }.map { CGFloat($0) }
                guard parts.count == 4, values.count == 4, values[2] > 0, values[3] > 0 else { return nil }
                rects.append(CGRect(x: values[0], y: values[1], width: values[2], height: values[3]))
            }
        }
        pins = rects
        let names = env["SKYFALL_NEVER_SHARE"] ?? ""
        excluded = names.isEmpty ? [] : Set(names.components(separatedBy: ",").map {
            $0.trimmingCharacters(in: .whitespaces).lowercased()
        })
        guard !excluded.contains(""), !excluded.contains(where: { $0.contains("/") }) else { return nil }
        let option = env["SKYFALL_SCAN_TEXT"] ?? ""
        guard ["", "0", "1"].contains(option) else { return nil }
        scan = option == "1"
    }

    static func sensitive(_ value: String) -> Bool {
        value.range(of: #"(?i)(?:\bsk-|ghp_|AIza|bearer |(?:[0-9][ -]*){13})"#,
                    options: .regularExpression) != nil
    }

    func blocked(_ pid: pid_t) -> Bool {
        if excluded.isEmpty { return false }
        guard let app = NSRunningApplication(processIdentifier: pid) else { return true }
        return [app.bundleIdentifier, app.localizedName, app.executableURL?.lastPathComponent]
            .compactMap { $0?.lowercased() }.contains(where: excluded.contains)
    }

    func regions(_ scope: SecureFieldMask.Scope) -> [CGRect]? {
        if excluded.isEmpty && !scan { return pins }
        var pids = Set<pid_t>()
        switch scope {
        case .app(let pid): pids.insert(pid)
        case .screen:
            guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                                         kCGNullWindowID) as? [[String: Any]] else { return nil }
            for item in list {
                guard let pid = item[kCGWindowOwnerPID as String] as? pid_t else { return nil }
                pids.insert(pid)
            }
        }
        var rects = pins
        for pid in pids {
            if blocked(pid) { return nil }
            if scan && pid != getpid() {
                let result = SecureFieldMask.scanSecure(pid: pid)
                guard !result.capped else { return nil }
                rects += result.rects
            }
        }
        return rects
    }
}
