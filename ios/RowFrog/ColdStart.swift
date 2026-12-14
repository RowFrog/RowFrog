import SwiftUI

/// What a cold start shows first (decision 0046). The app reads what the last
/// visit showed of the first page (the club catalog, the home base's forecast,
/// its lake view and satellite picture, and the page's background picture)
/// before it draws its first frame, so the page opens complete with
/// "Updating…" while the new data loads. iOS keeps the launch screen up for
/// these few milliseconds. Before, the page showed a spinner, then stand-in
/// cards, then the kept forecast, and the lake view and pictures came last
/// (owner's screen recording, 16 Nov 2026).
///
/// With nothing kept (the first start, or a club never opened), the stand-in
/// cards show, with a light sweep (LoadingCards).
@MainActor
enum ColdStart {
    /// Reads what the last visit showed; returns how long each part took, for the start-up
    /// timings ("catalog 20 ms, forecast 15 ms, …"), so the next cut can be picked from them.
    @discardableResult
    static func prime(locations: LocationStore, forecasts: ForecastStore, api: APIClient) -> String {
        // What the side thread read ahead and nobody took is dropped (KeptPrefetch, decision 0120).
        defer { KeptPrefetch.shared.end() }
        guard !UserDefaults.standard.bool(forKey: DefaultsKey.stayLoading) else { return "" }
        var parts = PartTimes()
        parts.time("catalog") { locations.primeCatalog(api) }
        guard let club = locations.saved.first else { return parts.line }
        parts.time("forecast") { forecasts.primeKept(club.id) }
        if let forecast = forecasts.forecasts[club.id] {
            parts.time("lake view") { LakeViewStore.shared.primeKept(forecast.lakeId) }
            let lake = locations.lake(of: club)
            // As LocationPageView.satelliteID: a river stretch without an outline has the club's own picture.
            let satelliteID = lake?.hasOutline == false ? "club-\(club.id)" : forecast.lakeId
            parts.time("satellite") { SatellitePictureStore.shared.primeKept(satelliteID, clubID: club.id) }
        }
        // The page's picture, which otherwise is read off the main thread and fades in later.
        let choice = AppSettings.shared.background(for: .clubPages, clubID: club.id)
        if case .satellite = choice { return parts.line }
        parts.time("picture") { _ = BackgroundLibrary.image(for: choice, clubID: club.id) }
        return parts.line
    }

    /// How long each part of prime took, in the order they ran.
    struct PartTimes {
        private(set) var parts: [(name: String, seconds: TimeInterval)] = []

        mutating func time(_ name: String, _ work: () -> Void) {
            let start = Date.now
            work()
            parts.append((name, Date.now.timeIntervalSince(start)))
        }

        var line: String { parts.map { "\($0.name) \(StartTimes.ms($0.seconds)) ms" }.joined(separator: ", ") }
    }
}

/// The stores the app runs on, made once per launch. SwiftUI builds RootView again whenever the
/// app's scene is drawn anew. `@State` keeps only the first value, but RootView's init used to run
/// in full each time: new stores and a new ColdStart.prime, 2 to 19 times per launch at 0.2 to
/// 0.4 s each on the CI simulators (probe in #804, 4 Dec 2026), and in demo mode each new store
/// cleared the demo clubs' defaults again.
@MainActor
enum LaunchStores {
    struct Stores {
        let locations: LocationStore
        let forecasts: ForecastStore
    }

    private static var made: Stores?

    /// The stores, made by the first call; later calls get the same ones. `isNew` is true only for
    /// the first call, which then reads what the last visit showed (ColdStart.prime).
    static func shared(api: APIClient, make: () -> LocationStore) -> (stores: Stores, isNew: Bool) {
        if let made { return (made, false) }
        let locations = make()
        locations.countryLoader = { try await api.lakes(country: $0) }
        // Own places get their forecast on the phone; the store knows where they are.
        let forecasts = ForecastStore(api: api) { [weak locations] id in locations?.ownPlace(id) }
        let stores = Stores(locations: locations, forecasts: forecasts)
        made = stores
        return (stores, true)
    }

    /// Tests only: forget the stores, as a new launch would.
    static func forget() { made = nil }
}
