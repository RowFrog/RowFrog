import XCTest

@testable import RowFrog

/// Answers forecast and lake view requests after a short wait and counts them.
private final class CountingStub: URLProtocol {
    private static let lock = NSLock()
    private static var _asked: [String] = []
    static var asked: [String] {
        get { lock.withLock { _asked } }
        set { lock.withLock { _asked = newValue } }
    }

    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }

    override func startLoading() {
        let path = request.url!.path
        Self.lock.withLock { Self._asked.append(path) }
        // An old file (more than half an hour), as between publish runs.
        let json =
            path.hasSuffix("/view")
            ? """
            {"lakeId": "test-see", "name": "Test See", "generatedAt": "2026-10-20T12:00:00+00:00", "sample": false,
             "attribution": [],
             "grid": {"south": 47.80, "west": 11.30, "dLat": 0.01, "dLon": 0.01, "cols": 2, "rows": 3, "cellM": 1000,
                      "cells": [0, 1, 3, 5], "cellPoint": [1, 1, 0, 0], "cellZone": [1, 1, 0, 0]},
             "zones": ["north", "south"],
             "outline": [[[11.295, 47.795], [11.315, 47.795], [11.315, 47.825], [11.295, 47.825]]],
             "points": [{"lat": 47.82, "lon": 11.31}, {"lat": 47.80, "lon": 11.305}],
             "clubs": [{"id": "c", "shortName": "Club", "launchPoint": {"lat": 47.80, "lon": 11.30}}],
             "hours": [{"time": "2026-10-20T12:00:00+00:00",
                        "lakeWide": {"light": "green", "reasons": []},
                        "lights": "0012", "wavesMm": [30, 50, 200, 340],
                        "wind": [{"speedMs": 5.0, "gustMs": 7.5, "fromDeg": 180}, {"speedMs": 4.0, "gustMs": 6.0, "fromDeg": 190}],
                        "zones": [{"light": "red", "maxWaveM": 0.34}, {"light": "green", "maxWaveM": 0.05}]}]}
            """
            : """
            {"clubId": "a", "lakeId": "test-see", "generatedAt": "2026-10-28T13:51:00+00:00",
             "attribution": [], "hours": [], "daylight": []}
            """
        DispatchQueue.global().asyncAfter(deadline: .now() + 0.2) { [self] in
            let response = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: nil)!
            client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
            client?.urlProtocol(self, didLoad: Data(json.utf8))
            client?.urlProtocolDidFinishLoading(self)
        }
    }

    override func stopLoading() {}
}

/// Several parts of a page ask for the same file at a start; the phone asks the
/// server once (iOS profile, 29 Nov 2026: lake view and forecast came twice).
@MainActor
final class LoadOnceTests: XCTestCase {
    private func api() -> APIClient {
        let configuration = URLSessionConfiguration.ephemeral
        configuration.protocolClasses = [CountingStub.self]
        return APIClient(
            baseURL: URL(string: "https://example.invalid/v1")!,
            session: URLSession(configuration: configuration), cache: nil)
    }

    override func setUp() {
        super.setUp()
        CountingStub.asked = []
        AppSettings.shared.pickedModels = [:]
    }

    func testTwoAsksForOneForecastAtOnceMakeOneRequest() async {
        let forecasts = ForecastStore(api: api())
        async let row: Void = forecasts.load("a")
        async let page: Void = forecasts.load("a", force: true)
        _ = await (row, page)
        XCTAssertEqual(CountingStub.asked.count, 1, "\(CountingStub.asked)")
        XCTAssertNotNil(forecasts.forecasts["a"])
        await forecasts.load("a", force: true)
        XCTAssertEqual(CountingStub.asked.count, 2, "a pull to refresh afterwards still asks")
    }

    func testTheLakeViewIsAskedForOnceAndNotAgainRightAfter() async {
        let lakes = LakeViewStore(api: api())
        async let card: Void = lakes.load("test-see")
        async let refresh: Void = lakes.load("test-see", force: true)
        _ = await (card, refresh)
        XCTAssertEqual(CountingStub.asked.count, 1, "\(CountingStub.asked)")
        XCTAssertNotNil(lakes.states["test-see"]?.value)
        // The file is older than half an hour, but it was asked for a moment ago.
        await lakes.load("test-see")
        XCTAssertEqual(CountingStub.asked.count, 1, "another card coming into sight does not ask again")
        await lakes.load("test-see", force: true)
        XCTAssertEqual(CountingStub.asked.count, 2, "a pull to refresh still asks")
    }
}
