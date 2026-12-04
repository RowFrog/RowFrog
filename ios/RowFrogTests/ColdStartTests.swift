import XCTest

@testable import RowFrog

private final class NoNetwork: URLProtocol {
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() { client?.urlProtocol(self, didFailWithError: URLError(.notConnectedToInternet)) }
    override func stopLoading() {}
}

/// What a cold start shows first (ColdStart.prime, decision 0046; combined test plan row 18):
/// the kept club list and the home base's kept forecast are there before the first frame,
/// and the -RWStayLoading screenshot hook keeps the stand-in cards.
@MainActor
final class ColdStartTests: XCTestCase {
    private var folder: URL!
    private var defaults: UserDefaults!
    private let base = URL(string: "https://api.rowfrog.com/v1")!
    private static let sampleLakes = URL(fileURLWithPath: #filePath)
        .deletingLastPathComponent().deletingLastPathComponent().deletingLastPathComponent()
        .appending(path: "testdata/api/v1/lakes/index")

    override func setUp() {
        super.setUp()
        folder = FileManager.default.temporaryDirectory.appending(path: UUID().uuidString)
        defaults = UserDefaults(suiteName: "ColdStartTests")
        defaults.removePersistentDomain(forName: "ColdStartTests")
        AppSettings.shared.pickedModels = [:]
    }

    override func tearDown() {
        UserDefaults.standard.removeObject(forKey: DefaultsKey.stayLoading)
        defaults.removePersistentDomain(forName: "ColdStartTests")
        try? FileManager.default.removeItem(at: folder)
        super.tearDown()
    }

    private func api() -> APIClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [NoNetwork.self]
        return APIClient(baseURL: base, session: URLSession(configuration: configuration), cache: KeptFiles(folder: folder))
    }

    /// The last visit: the sample club list and a forecast for MRC 1880 kept on disk, MRC 1880 saved as home base.
    private func lastVisit() throws -> LocationStore {
        let lakes = try Data(contentsOf: Self.sampleLakes)
        let files = KeptFiles(folder: folder)
        files.keep(lakes, etag: #"W/"l-1""#, for: base.appending(path: "lakes/index"))
        let hour = ISO8601DateFormatter().string(from: .now.addingTimeInterval(1800))
        let forecast = """
            {"clubId": "mrc-1880", "lakeId": "starnberger-see", "generatedAt": "\(ISO8601DateFormatter().string(from: .now.addingTimeInterval(-600)))",
             "attribution": [], "daylight": [],
             "hours": [{"time": "\(hour)", "light": "green", "reasons": [], "windSpeedMs": 2, "temperatureC": 10}]}
            """
        files.keep(Data(forecast.utf8), etag: #"W/"f-1""#, for: base.appending(path: "clubs/mrc-1880/forecast"))
        let before = LocationStore(defaults: defaults)
        before.setCatalog(try APIClient.decoder.decode([Lake].self, from: lakes))
        let club = try XCTUnwrap(before.catalog.first { $0.id == "mrc-1880" })
        before.add(club)
        // A new start: the saved ids come back from the defaults, the club list is empty until read.
        return LocationStore(defaults: defaults)
    }

    func testTheHomeBaseOpensWithItsKeptForecastInTheFirstFrame() throws {
        let locations = try lastVisit()
        XCTAssertTrue(locations.saved.isEmpty, "no club list before the cold start reads it")
        let forecasts = ForecastStore(api: api())
        ColdStart.prime(locations: locations, forecasts: forecasts, api: api())
        XCTAssertEqual(locations.saved.first?.id, "mrc-1880")
        XCTAssertEqual(forecasts.forecast("mrc-1880")?.clubId, "mrc-1880")
        XCTAssertEqual(forecasts.status("mrc-1880"), .updating)
    }

    /// RootView's init runs again on every rebuild of the scene; the stores and the cold start
    /// must not (probe in #804: 2 to 19 times per launch before).
    func testTheStoresAreMadeOncePerLaunch() {
        LaunchStores.forget()
        defer { LaunchStores.forget() }
        var made = 0
        let make = {
            made += 1
            return LocationStore(defaults: self.defaults)
        }
        let first = LaunchStores.shared(api: api(), make: make)
        let second = LaunchStores.shared(api: api(), make: make)
        XCTAssertTrue(first.isNew)
        XCTAssertFalse(second.isNew, "a rebuild would read the last visit again")
        XCTAssertTrue(first.stores.locations === second.stores.locations)
        XCTAssertTrue(first.stores.forecasts === second.stores.forecasts)
        XCTAssertEqual(made, 1)
    }

    func testWithNothingKeptTheStandInCardsShow() {
        let locations = LocationStore(defaults: defaults)
        let forecasts = ForecastStore(api: api())
        ColdStart.prime(locations: locations, forecasts: forecasts, api: api())
        XCTAssertTrue(locations.saved.isEmpty)
        XCTAssertNil(forecasts.forecast("mrc-1880"))
    }

    func testTheStayLoadingHookKeepsTheStandInCards() throws {
        let locations = try lastVisit()
        UserDefaults.standard.set(true, forKey: DefaultsKey.stayLoading)
        let forecasts = ForecastStore(api: api())
        ColdStart.prime(locations: locations, forecasts: forecasts, api: api())
        XCTAssertTrue(locations.saved.isEmpty)
        XCTAssertNil(forecasts.forecast("mrc-1880"))
    }
}
