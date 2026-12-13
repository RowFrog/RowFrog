import Foundation
import os

/// File writes the app can do without (kept copies, satellite pictures, widget pictures,
/// the diagnosis log) used to drop their errors with `try?`. A failure still stops
/// nothing, but it now shows in the Console app under subsystem "com.rowfrog.RowFrog",
/// category "files" (coding guideline, Errors; decision 0113 quick wins).
enum FileErrors {
    private static let log = Logger(subsystem: "com.rowfrog.RowFrog", category: "files")

    /// Runs `work`; when it throws, logs what failed and returns false.
    @discardableResult
    static func attempt(_ what: String, _ work: () throws -> Void) -> Bool {
        do {
            try work()
            return true
        } catch {
            log.error("\(what, privacy: .public) failed: \(error.localizedDescription, privacy: .public)")
            return false
        }
    }

    /// Removes a file. One that is already gone is fine; any other failure is logged.
    @discardableResult
    static func remove(_ url: URL, _ what: String) -> Bool {
        do {
            try FileManager.default.removeItem(at: url)
            return true
        } catch let error as CocoaError where error.code == .fileNoSuchFile {
            return true
        } catch {
            log.error("\(what, privacy: .public) failed: \(error.localizedDescription, privacy: .public)")
            return false
        }
    }
}
