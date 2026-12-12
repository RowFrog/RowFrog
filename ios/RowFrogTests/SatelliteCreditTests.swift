import XCTest

@testable import RowFrog

/// The Copernicus notice under the satellite picture follows the app's language: German shows
/// the German wording of BKG's translation of the Commission's legal notice (owner 12 Dec 2026,
/// German iPhone showed the English notice under German text).
@MainActor
final class SatelliteCreditTests: XCTestCase {
    func testCopernicusNoticeIsTranslatedWithItsYears() {
        XCTAssertEqual(German.table["Contains modified Copernicus Sentinel data %@"], "Enthält veränderte Copernicus Sentinel-Daten %@")
        XCTAssertEqual(SatelliteCaption.credit("Contains modified Copernicus Sentinel data 2026"),
                       tr("Contains modified Copernicus Sentinel data %@", "2026"))
        XCTAssertEqual(SatelliteCaption.credit("Contains modified Copernicus Sentinel data 2025, 2026"),
                       tr("Contains modified Copernicus Sentinel data %@", "2025, 2026"))
    }

    func testOtherCreditsShowAsSent() {
        XCTAssertEqual(SatelliteCaption.credit("Copernicus Land Monitoring Service, Lake Ice Extent"),
                       "Copernicus Land Monitoring Service, Lake Ice Extent")
    }
}
