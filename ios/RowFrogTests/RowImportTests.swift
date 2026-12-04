import CoreLocation
import XCTest

@testable import RowFrog

/// A row file shared from another app (RowFileInbox): it becomes a route on the lake whose
/// clubs are nearest to where the row went, or says why not (combined test plan row 2).
@MainActor
final class RowImportTests: XCTestCase {
    private let suite = "RowImportTests"
    private let launch = CLLocationCoordinate2D(latitude: 47.99667, longitude: 11.34745)

    override func setUp() {
        UserDefaults(suiteName: suite)?.removePersistentDomain(forName: suite)
    }

    private func store() throws -> RouteStore {
        RouteStore(defaults: try XCTUnwrap(UserDefaults(suiteName: suite)))
    }

    private func lake(_ id: String, _ name: String, clubAt point: CLLocationCoordinate2D) -> Lake {
        let at = Coordinate(lat: point.latitude, lon: point.longitude)
        let club = Club(
            id: "\(id)-club", name: "Club on \(name)", shortName: nil, address: "Seestraße 1, 82319 Starnberg", website: nil,
            launchPoint: at, launchPointVerified: true)
        return Lake(id: id, name: name, center: at, clubs: [club])
    }

    private var row: RowTrack {
        RouteImport.sampleTrack(
            along: [launch, CLLocationCoordinate2D(latitude: 47.983, longitude: 11.338), CLLocationCoordinate2D(latitude: 47.965, longitude: 11.331)],
            outAndBack: true)
    }

    func testARowBecomesARouteOnTheNearestLake() throws {
        let routes = try store()
        let lakes = [
            lake("ammersee", "Ammersee", clubAt: CLLocationCoordinate2D(latitude: 48.0, longitude: 11.12)),
            lake("starnberger-see", "Starnberger See", clubAt: launch),
        ]
        switch RowFileInbox.importRow(row, lakes: lakes, store: routes) {
        case .success(let (route, title)):
            XCTAssertEqual(title, "Starnberger See")
            XCTAssertEqual(route.lakeId, "starnberger-see")
            XCTAssertEqual(routes.routes(on: "starnberger-see").map(\.id), [route.id], "saved in the store it was given")
        case .failure(let error):
            XCTFail("No route: \(error.message)")
        }
    }

    func testARowFarFromEveryClubFindsNoLake() throws {
        let routes = try store()
        // The club is about 7 km from the row's nearest point, more than nearKm (3 km).
        let far = [lake("chiemsee", "Chiemsee", clubAt: CLLocationCoordinate2D(latitude: 47.9, longitude: 11.35))]
        guard case .failure(.noLake) = RowFileInbox.importRow(row, lakes: far, store: routes) else {
            return XCTFail("A row 7 km from every club found a lake")
        }
        guard case .failure(.noLake) = RowFileInbox.importRow(row, lakes: [], store: routes) else {
            return XCTFail("A row found a lake without any lakes")
        }
        XCTAssertTrue(routes.routes.isEmpty)
    }

    func testARowTooShortForARouteSaysSo() throws {
        let routes = try store()
        let short = RowTrack(
            points: [
                .init(lat: launch.latitude, lon: launch.longitude, time: nil),
                .init(lat: launch.latitude + 0.0001, lon: launch.longitude, time: nil),
            ], source: .file)
        let result = RowFileInbox.importRow(short, lakes: [lake("starnberger-see", "Starnberger See", clubAt: launch)], store: routes)
        guard case .failure(.tooShort) = result else {
            return XCTFail("An 11 m row became a route")
        }
        XCTAssertTrue(routes.routes.isEmpty)
    }

    func testEachImportErrorHasItsOwnMessage() {
        let errors: [RowImportError] = [.unreadable, .noLake, .tooShort, .notOnLake("Ammersee")]
        let messages = errors.map(\.message)
        XCTAssertEqual(Set(messages).count, errors.count)
        XCTAssertTrue(messages.allSatisfy { !$0.isEmpty })
        XCTAssertTrue(RowImportError.notOnLake("Ammersee").message.contains("Ammersee"))
    }
}
