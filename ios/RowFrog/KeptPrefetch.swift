import Foundation

/// Cold start (decision 0120): the kept files the first frame needs are read and decoded on a
/// side thread while the app sets up, instead of one after the other on the main thread in
/// ColdStart.prime. Prime takes each one; a read that hasn't finished is waited for, and a file
/// that wasn't read ahead is read as before. Each read is used once, and what prime didn't take
/// is dropped when it ends, so a later read never gets an old copy.
final class KeptPrefetch: @unchecked Sendable {
    static let shared = KeptPrefetch()

    /// The longest prime waits for one read; after it, the file is read as before (a fixed limit
    /// per the coding guideline). A kept file is read in milliseconds.
    static let waitLimit: TimeInterval = 2

    private final class Read: @unchecked Sendable {
        let done = DispatchSemaphore(value: 0)
        var value: Any?
    }

    private let lock = NSLock()
    private var reads: [String: Read] = [:]
    private var ended = false
    private let queue = DispatchQueue(label: "com.rowfrog.kept-prefetch", qos: .userInitiated, attributes: .concurrent)

    /// Starts reading the file `key` names (APIClient.keptKey) on the side thread. `then` runs there with what was read, before
    /// anyone waiting is woken, so the reads it starts are already known to `take`.
    func start(_ key: String, read: @escaping () -> Any?, then: ((Any) -> Void)? = nil) {
        let entry = Read()
        lock.withLock {
            guard !ended, reads[key] == nil else { return }
            reads[key] = entry
            queue.async {
                let value = read()
                entry.value = value
                if let value { then?(value) }
                entry.done.signal()
            }
        }
    }

    /// What was read ahead for `key`, waiting for it if needed: `.some(nil)` when the file
    /// was read ahead but isn't there, nil when it wasn't read ahead.
    func take(_ key: String) -> Any?? {
        guard let entry = lock.withLock({ reads.removeValue(forKey: key) }),
            entry.done.wait(timeout: .now() + Self.waitLimit) == .success
        else { return nil }
        return .some(entry.value)
    }

    /// Prime is done: reads not taken are dropped, and no new ones start.
    func end() {
        lock.withLock {
            ended = true
            reads = [:]
        }
    }

    /// Tests only: as at a new launch.
    func reset() {
        lock.withLock {
            ended = false
            reads = [:]
        }
    }
}

extension KeptPrefetch {
    /// RowFrogApp.init: reads what ColdStart.prime will ask for. The paths come from the saved
    /// clubs and countries; one that prime doesn't ask for only costs a read on the side.
    func startColdStart(
        api: APIClient, defaults: UserDefaults = .standard, region: String? = Locale.current.region?.identifier,
        model: (String) -> String?
    ) {
        guard !defaults.bool(forKey: DefaultsKey.stayLoading) else { return }
        var codes = Set(defaults.stringArray(forKey: LocationStore.savedCountriesKey) ?? [])
        if let region { codes.insert(region.lowercased()) }
        startCatalog(api: api, countries: codes)
        guard let club = defaults.string(forKey: DefaultsKey.homeClub) ?? defaults.stringArray(forKey: LocationStore.savedKey)?.first,
            !club.hasPrefix(OwnPlace.idPrefix)
        else { return }
        startFirstClub(club, model: model(club), api: api)
    }

    /// The country list and the clubs of the given countries (LocationStore.primeCatalog).
    private func startCatalog(api: APIClient, countries: Set<String>) {
        start(api.keptKey("countries/index")) { api.keptDecoded([Country].self, "countries/index") }
        for code in countries.sorted() {
            let path = "countries/\(code)/lakes"
            start(api.keptKey(path)) { api.keptDecoded([Lake].self, path) }
        }
    }

    /// The club's forecast, then its lake view and satellite list, which hang on the forecast's lake.
    private func startFirstClub(_ club: String, model: String?, api: APIClient) {
        let lakeFiles: (Any) -> Void = { [self] value in
            guard let lakeID = (value as? APIClient.KeptForecast)?.forecast.lakeId else { return }
            let view = "lakes/\(lakeID)/view"
            start(api.keptKey(view)) { api.keptDecoded(LakeView.self, view) }
            for path in ["lakes/\(lakeID)/satellite", "lakes/club-\(club)/satellite"] {
                start(api.keptKey(path)) { api.keptDecoded(SatellitePicture.self, path) }
            }
        }
        var forecasts = [APIClient.forecastPath(clubID: club, model: nil)]
        if let model { forecasts.insert(APIClient.forecastPath(clubID: club, model: model), at: 0) }
        for path in forecasts {
            start(api.keptKey(path), read: { api.keptForecastFile(path) }, then: lakeFiles)
        }
    }
}
