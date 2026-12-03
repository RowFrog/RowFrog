import XCTest

@testable import RowFrog

/// Saving data (DataSaver, combined test plan row 18): satellite pictures wait for a tap,
/// the radar map takes half-hour steps and the radar card refreshes every 15 minutes, only
/// in Low Data Mode or on mobile data with "Save mobile data" on. Forecasts always load.
@MainActor
final class DataSaverTests: XCTestCase {
    private var savedSetting = false

    override func setUp() {
        super.setUp()
        savedSetting = AppSettings.shared.saveMobileData
    }

    override func tearDown() {
        AppSettings.shared.saveMobileData = savedSetting
        super.tearDown()
    }

    func testLowDataModeAlwaysSavesMobileDataOnlyWhenSwitchedOn() {
        XCTAssertTrue(DataSaver.saves(lowDataMode: true, mobile: false, saveMobileData: false))
        XCTAssertTrue(DataSaver.saves(lowDataMode: true, mobile: true, saveMobileData: false))
        XCTAssertTrue(DataSaver.saves(lowDataMode: false, mobile: true, saveMobileData: true))
        XCTAssertFalse(DataSaver.saves(lowDataMode: false, mobile: true, saveMobileData: false))
        // Wi-Fi without Low Data Mode never saves, whatever the setting.
        XCTAssertFalse(DataSaver.saves(lowDataMode: false, mobile: false, saveMobileData: true))
        XCTAssertFalse(DataSaver.saves(lowDataMode: false, mobile: false, saveMobileData: false))
    }

    /// The test runs on the Simulator's Wi-Fi without Low Data Mode: nothing waits and the
    /// radar keeps its full pace, also with "Save mobile data" switched on.
    func testOnWiFiNothingIsHeldBack() throws {
        try XCTSkipIf(DataSaver.shared.lowDataModeOn || DataSaver.shared.mobile, "this runner's network saves data")
        for setting in [false, true] {
            AppSettings.shared.saveMobileData = setting
            XCTAssertFalse(DataSaver.shared.saving)
            XCTAssertTrue(SatellitePictureStore.shared.mayDownload("starnberger-see"))
            XCTAssertEqual(RadarWindow.step, 15)
        }
    }
}
