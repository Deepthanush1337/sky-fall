import Foundation

/// The brain's stderr goes to ~/Library/Logs/Skyfall/brain.log. Each start
/// used to replace that file, including the automatic restart after the
/// brain stopped, so the error that stopped it was gone before anyone could
/// read or send it. Now each start moves the old log aside first:
/// brain.log -> brain.1.log -> brain.2.log -> brain.3.log, and the oldest
/// is deleted. Every file stays readable by this user only (0600).
public enum BrainLogs {
    /// Earlier logs kept next to the current one.
    public static let kept = 3

    /// brain.1.log ... brain.<keep>.log for `log` (brain.log), newest first.
    public static func previous(_ log: URL, keep: Int = kept) -> [URL] {
        guard keep > 0 else { return [] }
        let dir = log.deletingLastPathComponent()
        let stem = log.deletingPathExtension().lastPathComponent
        let ext = log.pathExtension
        return (1...keep).map { i in
            dir.appendingPathComponent(ext.isEmpty ? "\(stem).\(i)" : "\(stem).\(i).\(ext)")
        }
    }

    /// Work with the checked descriptor, never reopen a path after checking
    /// it. A log may be missing or replaced by a link, directory or FIFO.
    private static func reader(_ log: URL) -> FileHandle? {
        let fd = open(log.path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK)
        guard fd >= 0 else { return nil }
        var info = stat()
        guard fstat(fd, &info) == 0, info.st_mode & mode_t(S_IFMT) == mode_t(S_IFREG),
              info.st_uid == geteuid(), info.st_nlink == 1 else {
            close(fd)
            return nil
        }
        return FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    }

    /// Read only the requested suffix, even after a very long session.
    public static func tail(_ log: URL, maxBytes: Int) -> String? {
        guard maxBytes >= 0, let h = reader(log) else { return nil }
        defer { try? h.close() }
        do {
            let end = try h.seekToEnd()
            let count = min(end, UInt64(maxBytes))
            guard count > 0 else { return "" }
            try h.seek(toOffset: end - count)
            return String(decoding: try h.read(upToCount: Int(count)) ?? Data(), as: UTF8.self)
        } catch {
            return nil
        }
    }

    /// Return the private handle for the new run, or nil to start without
    /// logging. Never truncate an existing file or recursively remove a path.
    @discardableResult
    public static func rotate(_ log: URL, keep: Int = kept, fm: FileManager = .default) -> FileHandle? {
        if fm.fileExists(atPath: log.path) {
            guard let current = reader(log), let size = try? current.seekToEnd() else { return nil }
            let older = previous(log, keep: keep)
            if size > 0, let last = older.last {
                let paths = [log] + older
                for path in paths where fm.fileExists(atPath: path.path) {
                    guard let file = reader(path), fchmod(file.fileDescriptor, 0o600) == 0 else { return nil }
                }
                if fm.fileExists(atPath: last.path), unlink(last.path) != 0 { return nil }
                for i in older.indices.reversed() where fm.fileExists(atPath: paths[i].path) {
                    guard rename(paths[i].path, older[i].path) == 0 else { return nil }
                }
            } else if unlink(log.path) != 0 {
                return nil
            }
        }
        let fd = open(log.path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0o600)
        guard fd >= 0 else { return nil }
        return FileHandle(fileDescriptor: fd, closeOnDealloc: true)
    }
}
