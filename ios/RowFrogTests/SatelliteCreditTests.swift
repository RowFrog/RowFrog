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
        let sentinel = trCredit("Contains modified Copernicus Sentinel data 2025, 2026")
        XCTAssertEqual(sentinel, tr("Contains modified Copernicus Sentinel data %@", "2025, 2026"))
        let ice = "Ice: Copernicus Land Monitoring Service (Lake Ice Extent)"
        let notice = tr("Contains modified Copernicus Service information %@", "2026")
        let credit = trCredit(ice + " · Contains modified Copernicus Service information 2026")
        XCTAssertEqual(credit, tr(ice) + " · " + notice)
    }

    func testOtherCreditsTranslateAsBefore() {
        let weather = "Weather: Deutscher Wetterdienst (DWD) via Open-Meteo, CC BY 4.0"
        XCTAssertEqual(trCredit(weather), tr(weather))
    }
}
