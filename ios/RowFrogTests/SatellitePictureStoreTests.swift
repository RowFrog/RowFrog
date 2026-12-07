import XCTest

@testable import RowFrog

/// The picture store's kept copies (Caches/Satellite) belong to one drawing of a pass:
/// a day's picture drawn again gets a new content mark ("v"), so the copy kept for the
/// old drawing is not taken for it and the picture downloads again (7 Dec 2026: the
/// iPad kept Außenalster's first 4 Dec picture, with a grey strip, beside a caption
/// and "i" for the new one).
@MainActor
final class SatellitePictureStoreTests: XCTestCase {
    private let store = SatellitePictureStore(api: .published())
    private var written: [URL] = []

    override func tearDown() {
        for file in written { try? FileManager.default.removeItem(at: file) }
        super.tearDown()
    }

    private func shot(_ v: String?) throws -> SatellitePicture.Shot {
        let mark = v.map { #", "v": "\#($0)""# } ?? ""
        let json = #"{"date": "2026-12-04", "lakeCloud": 1.0, "image": "satellite-latest.jpg"\#(mark)}"#
        return try APIClient.decoder.decode(SatellitePicture.Shot.self, from: Data(json.utf8))
    }

    private func keep(_ url: URL) throws {
        let file = SatellitePictureStore.cacheFile(for: url)
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("jpg".utf8).write(to: file)
        written.append(file)
    }

    func testANewDrawingOfTheSameDayIsNotTakenFromTheKeptCopy() throws {
        let lake = "test-store-\(UUID().uuidString.prefix(8))"
        let first = try XCTUnwrap(store.url(lake, file: "satellite-latest.jpg", date: try shot("aaaaaaaa").addressDay))
        let again = try XCTUnwrap(store.url(lake, file: "satellite-latest.jpg", date: try shot("bbbbbbbb").addressDay))
        try keep(first)
        XCTAssertTrue(store.isKept(first))
        XCTAssertNotEqual(first, again)
        XCTAssertNotEqual(SatellitePictureStore.cacheFile(for: first), SatellitePictureStore.cacheFile(for: again))
        // Not kept: image(_:) downloads it instead of showing the old drawing.
        XCTAssertFalse(store.isKept(again))
    }

    func testTheSameDrawingIsTakenFromTheKeptCopy() throws {
        let lake = "test-store-\(UUID().uuidString.prefix(8))"
        let url = try XCTUnwrap(store.url(lake, file: "satellite-latest.jpg", date: try shot("aaaaaaaa").addressDay))
        try keep(url)
        let same = try XCTUnwrap(store.url(lake, file: "satellite-latest.jpg", date: try shot("aaaaaaaa").addressDay))
        XCTAssertTrue(store.isKept(same))
    }

    func testIceMapAddressCarriesItsMark() throws {
        let json = #"{"date": "2026-12-07", "seenShare": 1.0, "iceShare": 0.3, "bbox": [11, 48, 11.1, 48.1], "image": "ice.png", "v": "cccccccc"}"#
        let ice = try APIClient.decoder.decode(SatellitePicture.IceMap.self, from: Data(json.utf8))
        XCTAssertEqual(ice.addressDay, "2026-12-07-cccccccc")
    }
}
