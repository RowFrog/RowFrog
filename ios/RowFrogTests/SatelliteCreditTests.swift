import XCTest

@testable import RowFrog

/// The credits follow the app's language: each " · " part on its own, and the Copernicus notices
/// with their years in BKG's German wording of the Commission's legal notice (owner 12 Dec 2026,
/// German iPhone showed the English notice under German text; decision 0109).
@MainActor
final class SatelliteCreditTests: XCTestCase {
    func testCopernicusNoticesHaveGerman() {
        XCTAssertEqual(German.table["Contains modified Copernicus Sentinel data %@"], "Enthält veränderte Copernicus Sentinel-Daten %@")
        XCTAssertEqual(German.table["Contains modified Copernicus Service information %@"], "Enthält veränderte Copernicus Diensteinformationen %@")
        XCTAssertNotNil(German.table["Ice: Copernicus Land Monitoring Service (Lake Ice Extent)"])
    }

    func testNoticesKeepTheirYearsAndPartsTranslateOneByOne() {
        XCTAssertEqual(trCredit("Contains modified Copernicus Sentinel data 2025, 2026"),
                       tr("Contains modified Copernicus Sentinel data %@", "2025, 2026"))
        XCTAssertEqual(trCredit("Ice: Copernicus Land Monitoring Service (Lake Ice Extent) · Contains modified Copernicus Service information 2026"),
                       tr("Ice: Copernicus Land Monitoring Service (Lake Ice Extent)") + " · "
                           + tr("Contains modified Copernicus Service information %@", "2026"))
    }

    func testOtherCreditsTranslateAsBefore() {
        let weather = "Weather: Deutscher Wetterdienst (DWD) via Open-Meteo, CC BY 4.0"
        XCTAssertEqual(trCredit(weather), tr(weather))
    }
}
