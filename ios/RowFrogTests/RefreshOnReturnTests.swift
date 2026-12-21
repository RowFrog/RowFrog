import XCTest

@testable import RowFrog

/// Answers every forecast request with a small forecast and notes the club asked for.
private final class ForecastStub: URLProtocol {
    private static let lock = NSLock()
    private static var _asked: [String] = []
    static var asked: [String] {
        get { lock.withLock { _asked } }
        set { lock.withLock { _asked = newValue } }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let parts = request.url!.pathComponents
        let club = parts[parts.firstIndex(of: "clubs")! + 1]
        Self.lock.withLock { Self._asked.append(club) }
        let json = """
            {"clubId": "\(club)", "lakeId": "starnberger-see", "generatedAt": "2026-10-28T13:51:00+00:00",
             "attribution": [], "hours": [], "daylight": []}
            """
        let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(json.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }

    override func stopLoading() {}
}

@MainActor
final class RefreshOnReturnTests: XCTestCase {
    private func store() -> ForecastStore {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [ForecastStub.self]
        let api = APIClient(
            baseURL: URL(string: "https://example.invalid/v1")!,
            session: URLSession(configuration: configuration), cache: nil)
        return ForecastStore(api: api)
    }

    override func setUp() {
        super.setUp()
        ForecastStub.asked = []
        AppSettings.shared.pickedModels = [:]
    }

    func testTheShownClubLoadsFirstThenTheOthers() async {
        let forecasts = store()
        await forecasts.refreshOnReturn(first: ["b"], then: ["a", "b", "c"])
        XCTAssertEqual(ForecastStub.asked.first, "b")
        XCTAssertEqual(Set(ForecastStub.asked), ["a", "b", "c"])
        XCTAssertEqual(ForecastStub.asked.count, 3, "the shown club loads once")
        XCTAssertNotNil(forecasts.loadedAt["a"])
        XCTAssertTrue(forecasts.loading.isEmpty)
    }

    func testClubsLoadedInTheLastTenMinutesAreLeftAlone() async {
        let forecasts = store()
        await forecasts.load("a")
        ForecastStub.asked = []
        await forecasts.refreshOnReturn(first: ["a"], then: ["a", "b"])
        XCTAssertEqual(ForecastStub.asked, ["b"])
    }

    func testADownloadForOneClubDoesNotRedrawAnother() async {
        let forecasts = store()
        await forecasts.load("a")
        await forecasts.load("b")
        let redrawn = expectation(description: "the page of b was redrawn")
        redrawn.isInverted = true
        withObservationTracking {
            _ = forecasts.state("b")
            _ = forecasts.status("b")
            _ = forecasts.forecasts["b"]
        } onChange: {
            redrawn.fulfill()
        }
        await forecasts.reload(["a"])
        await fulfillment(of: [redrawn], timeout: 0.2)
        XCTAssertEqual(ForecastStub.asked.filter { $0 == "a" }.count, 2)
    }

    func testAClubsFirstForecastRedrawsWhatAskedForIt() async {
        let forecasts = store()
        let redrawn = expectation(description: "the page asking for a was redrawn")
        redrawn.assertForOverFulfill = false
        withObservationTracking {
            _ = forecasts.state("a")
        } onChange: {
            redrawn.fulfill()
        }
        await forecasts.load("a")
        await fulfillment(of: [redrawn], timeout: 1)
        XCTAssertNotNil(forecasts.state("a")?.forecast)
        XCTAssertEqual(forecasts.states.keys.sorted(), ["a"])
    }

    func testAnUnchangedForecastCountsAsTheSame() throws {
        func forecast(_ generated: String, club: String = "a") throws -> ClubForecast {
            let json = """
                {"clubId": "\(club)", "lakeId": "starnberger-see", "generatedAt": "\(generated)",
                 "attribution": [], "hours": [], "daylight": []}
                """
            return try APIClient.decoder.decode(ClubForecast.self, from: Data(json.utf8))
        }
        let shown = try forecast("2026-10-28T13:51:00+00:00")
        XCTAssertTrue(ForecastStore.isSame(shown, try forecast("2026-10-28T13:51:00+00:00")))
        XCTAssertFalse(ForecastStore.isSame(shown, try forecast("2026-10-28T14:21:00+00:00")))
        XCTAssertFalse(ForecastStore.isSame(shown, try forecast("2026-10-28T13:51:00+00:00", club: "b")))
    }

    func testThePageSaysWhenTheDataIsFromAndWhenTheServerUpdated() {
        // Decision 0135: ICON-D2-RUC run of 13 UTC, ready 13:47 UTC, file built 14:00 UTC (MRC 1880, 21 Dec 2026),
        // both times local ("Data from 14:00 · Updated 15:00" in Germany), no UTC hour.
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = .current
        let started = calendar.startOfDay(for: .now).addingTimeInterval(13 * 3600)
        let ready = started.addingTimeInterval(47 * 60)
        let updated = started.addingTimeInterval(3600)
        let run = WeatherRun(model: "ICON-D2-RUC", started: started, available: ready)
        let line = LocationPageView.updatedLine(run: run, updated: updated, calendar: calendar)
        XCTAssertEqual(line, tr("Data from %@ · Updated %@", Format.time(started), Format.time(updated)))
        XCTAssertFalse(line.contains("UTC"), line)
        XCTAssertFalse(line.contains(Format.time(ready)), line)
        // A run from another day says which day.
        let old = WeatherRun(model: "ICON-D2", started: started.addingTimeInterval(-2 * 86400), available: ready)
        let oldLine = LocationPageView.updatedLine(run: old, updated: updated, calendar: calendar)
        XCTAssertTrue(oldLine.contains(Format.dayTime(old.started, calendar: calendar)), oldLine)
        // Without a run (the club list, picked models without a known run): only the update time.
        let plain = LocationPageView.updatedLine(run: nil, updated: updated)
        XCTAssertTrue(plain.contains(Format.time(updated)), plain)
        XCTAssertFalse(plain.contains("·"), plain)
    }
}
