import XCTest

@testable import RowFrog

/// FileErrors: a failed file write is logged and reported as false instead of being
/// dropped, and removing a file that is already gone counts as done.
final class FileErrorsTests: XCTestCase {
    private let folder = FileManager.default.temporaryDirectory.appending(path: "FileErrorsTests-\(UUID().uuidString)")

    override func tearDown() {
        try? FileManager.default.removeItem(at: folder)
    }

    func testAWorkingWriteReportsTrue() throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let file = folder.appending(path: "a.txt")
        XCTAssertTrue(FileErrors.attempt("test write") { try Data("x".utf8).write(to: file) })
        XCTAssertEqual(try Data(contentsOf: file), Data("x".utf8))
    }

    func testAFailingWriteReportsFalse() {
        let file = folder.appending(path: "missing/folder/a.txt")
        XCTAssertFalse(FileErrors.attempt("test write") { try Data("x".utf8).write(to: file) })
    }

    func testRemovingAFileThatIsGoneCountsAsDone() {
        XCTAssertTrue(FileErrors.remove(folder.appending(path: "never-there.txt"), "test remove"))
    }

    func testRemovingAFileRemovesIt() throws {
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let file = folder.appending(path: "b.txt")
        try Data("y".utf8).write(to: file)
        XCTAssertTrue(FileErrors.remove(file, "test remove"))
        XCTAssertFalse(FileManager.default.fileExists(atPath: file.path))
    }
}
