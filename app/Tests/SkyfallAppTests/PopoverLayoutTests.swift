import AppKit
import SwiftUI
import Testing
@testable import SkyfallApp

/// Public #854, #1007: the real SwiftUI command box, laid out off screen with
/// the height limit of a 1920x1080 display (CommandBox.maxHeight). It has its
/// width before AppKit places it, grows to fit, then scrolls a long task inside
/// the limit with the composer still in place, and shrinks back when it ends.
/// After the test in public PR #854.
@MainActor
@Test func commandBoxGrowsToFitThenScrollsWithinTheScreenAndShrinks() async throws {
    _ = NSApplication.shared
    let suite = "ai.skyfall.popover-layout-tests"
    let store = try #require(UserDefaults(suiteName: suite))
    store.removePersistentDomain(forName: suite)
    defer { store.removePersistentDomain(forName: suite) }
    let state = AppState(store: store)
    state.keyIsSaved = { _ in true }
    state.chatgptSignIn = .missing
    state.status = .connected
    state.tasks = []
    let limit: CGFloat = 937  // CommandBox.maxHeight on a 1920x1080 display with the Dock
    let host = NSHostingView(rootView: PopoverView(state: state, maximumHeight: limit))
    let idle = host.fittingSize
    #expect(idle.width == 510 && idle.height < 125)
    let window = CommandPanel(contentRect: NSRect(origin: .zero, size: idle),
                              styleMask: [.borderless], backing: .buffered, defer: false)
    #expect(window.canBecomeKey)
    window.contentView = host
    defer { window.orderOut(nil) }

    func scrollView(in view: NSView) -> NSScrollView? {
        if let scroll = view as? NSScrollView { return scroll }
        for child in view.subviews {
            if let scroll = scrollView(in: child) { return scroll }
        }
        return nil
    }

    // SwiftUI reports the measured activity height on a later layout pass.
    func settle(overflow: Bool) async throws -> CGSize {
        for _ in 0..<200 {
            let size = host.fittingSize
            window.setContentSize(size)
            host.layoutSubtreeIfNeeded()
            if !overflow && size == idle && scrollView(in: host) == nil { return size }
            if overflow, let scroll = scrollView(in: host), let doc = scroll.documentView,
               scroll.contentSize.height > 0, doc.frame.height > scroll.contentSize.height,
               size.height > limit - 120, size.height <= limit { return size }
            try await Task.sleep(for: .milliseconds(10))
        }
        Issue.record("the command box did not settle with overflow = \(overflow)")
        return host.fittingSize
    }

    #expect(try await settle(overflow: false) == idle)
    var task = TaskRecord(id: "1", title: "Test", state: "active", started: Date(), mode: "background")
    task.steps = (1...60).map { Step(id: String($0), line: "test", text: "Step \($0)", status: .done) }
    state.tasks = [task]
    let tall = try await settle(overflow: true)
    #expect(tall.height <= limit && tall.height > idle.height, "never taller than the screen allows")
    let scroll = try #require(scrollView(in: host))
    let document = try #require(scroll.documentView)
    document.scrollToVisible(CGRect(x: 0, y: document.frame.maxY - 1, width: 1, height: 1))
    #expect(scroll.documentVisibleRect.maxY >= document.frame.maxY - 1, "the last step is reachable")
    state.tasks = []
    #expect(try await settle(overflow: false) == idle)
}
