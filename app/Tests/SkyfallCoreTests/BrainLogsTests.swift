import Foundation
import Testing
@testable import SkyfallCore

/// Each brain start used to replace brain.log, including the automatic
/// restart after the brain stopped, so the error that stopped it was gone.
@Suite struct BrainLogsTests {
    func tempLog() -> (URL, () -> Void) {
        let dir = FileManager.default.temporaryDirectory.appendingPathComponent("brainlogs-\(UUID().uuidString)")
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        return (dir.appendingPathComponent("brain.log"), { try? FileManager.default.removeItem(at: dir) })
    }

    func read(_ url: URL) -> String? { try? String(contentsOf: url, encoding: .utf8) }

    func mode(_ url: URL) -> Int? {
        (try? FileManager.default.attributesOfItem(atPath: url.path)[.posixPermissions] as? NSNumber)?.intValue
    }

    @Test func previousNamesAreNumberedBeforeTheExtension() {
        let log = URL(fileURLWithPath: "/tmp/x/brain.log")
        #expect(BrainLogs.previous(log).map(\.lastPathComponent) == ["brain.1.log", "brain.2.log", "brain.3.log"])
        #expect(BrainLogs.previous(log, keep: 0).isEmpty)
    }

    @Test func aRestartKeepsTheLogThatHeldTheError() throws {
        let (log, done) = tempLog()
        defer { done() }
        BrainLogs.rotate(log)
        #expect(read(log) == "")
        try "Traceback (most recent call last):\nImportError: python-socks is required\n".write(to: log, atomically: true, encoding: .utf8)
        BrainLogs.rotate(log)  // the automatic restart
        #expect(read(log) == "", "the new run starts empty")
        #expect(read(BrainLogs.previous(log)[0])?.contains("python-socks") == true)
        #expect(mode(log) == 0o600)
    }

    @Test func onlyTheLastThreeAreKeptAndAllStayPrivate() throws {
        let (log, done) = tempLog()
        defer { done() }
        for run in 1...5 {
            BrainLogs.rotate(log)
            try "run \(run)\n".write(to: log, atomically: false, encoding: .utf8)
            try FileManager.default.setAttributes([.posixPermissions: 0o644], ofItemAtPath: log.path)
        }
        BrainLogs.rotate(log)
        let older = BrainLogs.previous(log)
        #expect(older.map(read) == ["run 5\n", "run 4\n", "run 3\n"])
        #expect(!FileManager.default.fileExists(atPath: log.deletingLastPathComponent().appendingPathComponent("brain.4.log").path))
        for url in [log] + older { #expect(mode(url) == 0o600, "\(url.lastPathComponent)") }
    }

    @Test func tailsReadOnlyTheRequestedBytes() throws {
        let (log, done) = tempLog()
        defer { done() }
        #expect(BrainLogs.tail(log, maxBytes: 20) == nil)
        let handle = try #require(BrainLogs.rotate(log))
        try handle.seek(toOffset: 128 * 1024 * 1024)
        try handle.write(contentsOf: Data("last line".utf8))
        try handle.close()
        #expect(BrainLogs.tail(log, maxBytes: 4) == "line")
        #expect(BrainLogs.tail(log, maxBytes: 0) == "")
        #expect(BrainLogs.tail(log, maxBytes: -1) == nil)
    }

    @Test func linksAndUnexpectedDirectoriesAreLeftAlone() throws {
        let (log, done) = tempLog()
        defer { done() }
        let fm = FileManager.default
        let other = log.deletingLastPathComponent().appendingPathComponent("other")
        try "private".write(to: other, atomically: true, encoding: .utf8)
        for hard in [true, false] {
            if hard { try fm.linkItem(at: other, to: log) }
            else { try fm.createSymbolicLink(at: log, withDestinationURL: other) }
            #expect(BrainLogs.rotate(log) == nil)
            #expect(BrainLogs.tail(log, maxBytes: 99) == nil)
            #expect(read(other) == "private")
            try fm.removeItem(at: log)
        }
        let folder = try #require(BrainLogs.previous(log).last)
        try fm.createDirectory(at: folder, withIntermediateDirectories: false)
        let child = folder.appendingPathComponent("keep")
        try "safe".write(to: child, atomically: true, encoding: .utf8)
        try "prior run".write(to: log, atomically: true, encoding: .utf8)
        #expect(BrainLogs.rotate(log) == nil)
        #expect(read(log) == "prior run")
        #expect(read(child) == "safe")
    }

    @Test func anEmptyLogIsNotMovedAside() {
        let (log, done) = tempLog()
        defer { done() }
        BrainLogs.rotate(log)
        BrainLogs.rotate(log)  // started and stopped with nothing said
        #expect(!FileManager.default.fileExists(atPath: BrainLogs.previous(log)[0].path))
    }
}
