import XCTest

@testable import RowFrog

/// KeptPrefetch (decision 0120): a cold start reads the first page's kept files on a side thread
/// while the app sets up; ColdStart.prime takes each read once, and what it leaves is dropped.
final class KeptPrefetchTests: XCTestCase {
    private var folder: URL!
    private var defaults: UserDefaults!
    private let base = URL(string: "https://api.rowfrog.com/v1")!

    override func setUp() {
        super.setUp()
        folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defaults = UserDefaults(suiteName: "KeptPrefetchTests")
        defaults.removePersistentDomain(forName: "KeptPrefetchTests")
    }

    override func tearDown() {
        KeptPrefetch.shared.end()
        defaults.removePersistentDomain(forName: "KeptPrefetchTests")
        try? FileManager.default.removeItem(at: folder)
        super.tearDown()
    }

    private func api() -> APIClient {
        APIClient(baseURL: base, cache: KeptFiles(folder: folder))
    }

    private func keep(_ json: String, at path: String) {
        KeptFiles(folder: folder).keep(Data(json.utf8), etag: #"W/"1""#, for: base.appending(path: path))
    }

    private static let forecast = """
        {"clubId": "mrc-1880", "lakeId": "starnberger-see", "generatedAt": "2026-12-14T09:00:00+00:00",
         "attribution": [], "hours": [], "daylight": []}
        """

    private static let countries = """
        [{"code": "de", "name": "Germany", "nameDe": "Deutschland", "clubs": 3,
          "bounds": {"south": 47.9, "west": 11.2, "north": 48.0, "east": 11.4}}]
        """

    func testAReadIsTakenOnceAndWaitedFor() {
        let prefetch = KeptPrefetch()
        let slow = DispatchSemaphore(value: 0)
        prefetch.start("a") {
            slow.wait()
            return "kept a"
        }
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.05) { slow.signal() }
        XCTAssertEqual(prefetch.take("a") as? String, "kept a", "waits for the read")
        XCTAssertNil(prefetch.take("a"), "a read is used once")
        XCTAssertNil(prefetch.take("never started"))
    }

    func testAFileReadAheadButMissingIsKnownToBeMissing() throws {
        let prefetch = KeptPrefetch()
        prefetch.start("gone") { nil }
        let taken = try XCTUnwrap(prefetch.take("gone"), "it was read ahead")
        XCTAssertNil(taken)
    }

    func testReadsNotTakenAreDroppedAtTheEnd() {
        let prefetch = KeptPrefetch()
        prefetch.start("a") { "kept a" }
        prefetch.end()
        XCTAssertNil(prefetch.take("a"))
        prefetch.start("b") { "kept b" }
        XCTAssertNil(prefetch.take("b"), "no reads start after the end")
    }

    func testTheReadsThatHangOnAFileAreKnownOnceItIsTaken() {
        let prefetch = KeptPrefetch()
        prefetch.start("forecast", read: { "lake-1" }, then: { lake in prefetch.start("view of \(lake)") { "view" } })
        XCTAssertEqual(prefetch.take("forecast") as? String, "lake-1")
        XCTAssertEqual(prefetch.take("view of lake-1") as? String, "view")
    }

    func testAColdStartReadsTheHomeBasesFilesAhead() throws {
        keep(Self.forecast, at: "clubs/mrc-1880/forecast")
        keep(Self.countries, at: "countries/index")
        defaults.set("mrc-1880", forKey: DefaultsKey.homeClub)
        defaults.set(["at"], forKey: LocationStore.savedCountriesKey)
        let prefetch = KeptPrefetch()
        let client = api()
        prefetch.startColdStart(api: client, defaults: defaults, region: "DE") { _ in nil }

        let forecast = try XCTUnwrap(prefetch.take(client.keptKey("clubs/mrc-1880/forecast")) as? APIClient.KeptForecast)
        XCTAssertEqual(forecast.forecast.lakeId, "starnberger-see")
        XCTAssertNotNil(prefetch.take(client.keptKey("lakes/starnberger-see/view")), "the lake view hangs on the forecast")
        XCTAssertNotNil(prefetch.take(client.keptKey("countries/de/lakes")), "the phone's country")
        XCTAssertNotNil(prefetch.take(client.keptKey("countries/at/lakes")), "a saved club's country")
        XCTAssertNotNil(prefetch.take(client.keptKey("countries/index")))
    }

    func testOwnPlacesAndTheScreenshotHookReadNothingAhead() {
        defaults.set(OwnPlace.idPrefix + "1", forKey: DefaultsKey.homeClub)
        let prefetch = KeptPrefetch()
        let client = api()
        prefetch.startColdStart(api: client, defaults: defaults, region: nil) { _ in nil }
        XCTAssertNil(prefetch.take(client.keptKey("clubs/\(OwnPlace.idPrefix)1/forecast")))

        defaults.set(true, forKey: DefaultsKey.stayLoading)
        let hooked = KeptPrefetch()
        hooked.startColdStart(api: client, defaults: defaults, region: "DE") { _ in nil }
        XCTAssertNil(hooked.take(client.keptKey("countries/index")))
    }

    func testTheAppsFirstReadOfAFileCanComeFromTheSideThread() {
        keep(Self.countries, at: "countries/index")
        let client = api()
        KeptPrefetch.shared.reset()
        KeptPrefetch.shared.start(client.keptKey("countries/index")) { [Country]() }
        let early: [Country]? = client.keptNow("countries/index")
        XCTAssertEqual(early?.count, 0, "the read from the side thread")
        let later: [Country]? = client.keptNow("countries/index")
        XCTAssertEqual(later?.first?.code, "de", "then the file itself")
    }
}
