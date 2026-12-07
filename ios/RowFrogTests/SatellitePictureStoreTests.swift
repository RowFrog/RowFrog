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

    // Finding 5: the lists are asked for again when the app comes back, not only once per launch.

    func testListsOlderThanHalfAnHourAreAskedForAgain() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let fetchedAt = [
            "fresh": now.addingTimeInterval(-10 * 60),
            "old": now.addingTimeInterval(-31 * 60),
            "edge": now.addingTimeInterval(-SatellitePictureStore.refreshAfter),
        ]
        let due = SatellitePictureStore.due(loaded: ["fresh", "old", "edge", "keptOnly"], fetchedAt: fetchedAt, now: now)
        XCTAssertEqual(due, ["edge", "keptOnly", "old"], "a list only from the kept copy was never fetched")
    }

    func testNothingLoadedNothingAskedFor() {
        XCTAssertEqual(store.lakesToRefresh(), [])
    }

    // Finding 3: the widget's copy of the club page's satellite picture follows a new picture.

    func testWidgetKeyChangesWithANewPictureOrAMovedLaunchPoint() throws {
        let point = Coordinate(lat: 53.57, lon: 10.0)
        let first = try XCTUnwrap(URL(string: "https://example.org/lakes/aussenalster/satellite-latest.jpg?d=2026-12-04-aaaaaaaa"))
        let again = try XCTUnwrap(URL(string: "https://example.org/lakes/aussenalster/satellite-latest.jpg?d=2026-12-04-bbbbbbbb"))
        let key = WidgetBridge.satelliteKey(url: first, point: point)
        XCTAssertEqual(key, WidgetBridge.satelliteKey(url: first, point: point))
        XCTAssertNotEqual(key, WidgetBridge.satelliteKey(url: again, point: point))
        XCTAssertNotEqual(key, WidgetBridge.satelliteKey(url: first, point: Coordinate(lat: 53.58, lon: 10.0)))
    }
}
