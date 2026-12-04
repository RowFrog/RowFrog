import XCTest

@testable import RowFrog

/// The diagnosis log shared from Settings > Developer (DiagnosisLog): lines land in its file,
/// the last step is kept for the next launch, and the file keeps its newer half once it
/// passes 256 KB (combined test plan row 2). The simulator's own log is put back afterwards.
/// On the main actor, and waiting for the log's queue instead of polling the file: the test host
/// is the app itself, which notes and steps on the main thread while it starts. Polling for 5 s
/// failed twice on 4 Dec 2026 (nothing written yet, the host's lines in between).
@MainActor
final class DiagnosisLogTests: XCTestCase {
    private var kept: Data?
    private var keptPhase: Any?
    private var keptPhaseAt: Any?

    override func setUp() {
        DiagnosisLog.waitForWrites()
        kept = try? Data(contentsOf: DiagnosisLog.url)
        keptPhase = UserDefaults.standard.object(forKey: "RWDiagnosisLastPhase")
        keptPhaseAt = UserDefaults.standard.object(forKey: "RWDiagnosisLastPhaseAt")
    }

    override func tearDown() {
        // The log writes on its own queue: wait for this test's last line before putting the file back.
        DiagnosisLog.waitForWrites()
        if let kept { try? kept.write(to: DiagnosisLog.url) } else { try? FileManager.default.removeItem(at: DiagnosisLog.url) }
        UserDefaults.standard.set(keptPhase, forKey: "RWDiagnosisLastPhase")
        UserDefaults.standard.set(keptPhaseAt, forKey: "RWDiagnosisLastPhaseAt")
    }

    /// The log's text once everything noted so far is written.
    private func logText() -> String {
        DiagnosisLog.waitForWrites()
        return (try? String(contentsOf: DiagnosisLog.url, encoding: .utf8)) ?? ""
    }

    func testANoteBecomesOneLineWithTimeAndMemory() {
        let marker = "unit test note \(UUID().uuidString)"
        DiagnosisLog.note(marker)
        let text = logText()
        let line = text.split(separator: "\n").first { $0.contains(marker) }.map(String.init) ?? ""
        XCTAssertTrue(line.hasSuffix(" MB " + marker), line)
        XCTAssertNotNil(ISO8601DateFormatter().date(from: String(line.prefix { $0 != " " })), "starts with the time: \(line)")
        XCTAssertTrue(DiagnosisLog.exists)
    }

    func testAStepIsKeptForTheNextLaunch() {
        let marker = "unit test step \(UUID().uuidString)"
        DiagnosisLog.step(marker)
        XCTAssertTrue(UserDefaults.standard.string(forKey: "RWDiagnosisLastPhase")?.hasPrefix(marker + " at ") == true)
        let at = UserDefaults.standard.object(forKey: "RWDiagnosisLastPhaseAt") as? Date
        XCTAssertLessThan(abs(at?.timeIntervalSinceNow ?? 99), 5)
        XCTAssertTrue(logText().contains(marker))
    }

    func testABigLogKeepsItsNewerHalfFromALineStart() throws {
        // 300 KB of numbered lines, past the 256 KB limit.
        let lines = (0..<6_000).map { String(format: "old line %05d ", $0) + String(repeating: "x", count: 35) }
        try FileManager.default.createDirectory(at: DiagnosisLog.url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data((lines.joined(separator: "\n") + "\n").utf8).write(to: DiagnosisLog.url)
        let marker = "unit test after trim \(UUID().uuidString)"
        DiagnosisLog.note(marker)
        let text = logText()
        XCTAssertLessThanOrEqual(text.utf8.count, 128 * 1024 + 200, "about half the limit is kept")
        XCTAssertTrue(text.hasPrefix("old line "), "starts at a whole line: \(text.prefix(40))")
        XCTAssertTrue(text.contains("old line 05999"), "the newest old lines are kept")
        XCTAssertFalse(text.contains("old line 00000"), "the oldest lines are gone")
        XCTAssertTrue(text.contains(marker))
    }
}
