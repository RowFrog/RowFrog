import Foundation
import Observation

/// The user's saved locations, kept on the device like the Weather app's list.
/// The home base is always first and opens at launch. The list starts empty;
/// the user picks a home base and more clubs in the first-start tour.
///
/// The clubs come one country at a time (countries/<cc>/lakes): at start the
/// countries of the saved clubs, the phone's country and any country within
/// `nearbyKm` of the user; the others when the user searches all countries
/// or browses one. Own places (OwnPlaces.swift) live only on the device.
@Observable
final class LocationStore {
    private(set) var savedIDs: [String]
    private(set) var homeID: String?
    /// Every club loaded so far, used for the list and the search.
    private(set) var catalog: [Club] = []
    private(set) var lakesByClub: [String: Lake] = [:]
    /// Set when the catalog could not be loaded; the message is translated where it shows.
    var catalogFailed = false
    /// The countries the search covers; empty with an older backend, whose one list has every club.
    private(set) var countries: [Country] = []
    private(set) var loadedCountries: Set<String> = []
    /// Places the user put on the map.
    private(set) var ownPlaces: [OwnPlace]
    /// Countries of the saved clubs, so they load at the next start before anything else.
    private(set) var savedCountries: Set<String>

    private let defaults: UserDefaults
    private static let savedKey = "RWSavedClubs"
    private static let homeKey = DefaultsKey.homeClub

    /// The mark of the page's club on every map: a house for the home base,
    /// a rower for any other club (as in the page bar). The page's club is blue,
    /// other clubs grey.
    static func markSymbol(for clubID: String?) -> String {
        clubID != nil && clubID == homeDefaults.string(forKey: homeKey) ? "house.fill" : "figure.rower"
    }
    /// Where the home base is kept: the screenshots' demo list has its own.
    private static var homeDefaults: UserDefaults = .standard
    private static let ownPlacesKey = "RWOwnPlaces"
    private static let savedCountriesKey = "RWSavedCountries"
    /// Countries whose clubs lie this close to the user load at start too, for places near a border.
    static let nearbyKm = 50.0

    init(defaults: UserDefaults = .standard) {
        self.defaults = defaults
        homeID = defaults.string(forKey: Self.homeKey)
        savedIDs = defaults.stringArray(forKey: Self.savedKey) ?? []
        ownPlaces = defaults.data(forKey: Self.ownPlacesKey).flatMap { try? JSONDecoder().decode([OwnPlace].self, from: $0) } ?? []
        savedCountries = Set(defaults.stringArray(forKey: Self.savedCountriesKey) ?? [])
    }

    /// For screenshots (`-RWDemoClubs YES`): MRC 1880 as home base and the other
    /// confirmed clubs, kept apart from the user's own list.
    static func forLaunch() -> LocationStore {
        guard UserDefaults.standard.bool(forKey: DefaultsKey.demoClubs) else { return LocationStore() }
        let suite = "RWDemoClubs"
        let defaults = UserDefaults(suiteName: suite) ?? .standard
        defaults.removePersistentDomain(forName: suite)
        let store = LocationStore(defaults: defaults)
        store.seedsDemoClubs = true
        homeDefaults = defaults
        return store
    }

    private var seedsDemoClubs = false

    /// Saved clubs that the backend knows and own places, home base first.
    var saved: [Club] {
        let byID = Dictionary((catalog + ownPlaces.map(\.club)).map { ($0.id, $0) }, uniquingKeysWith: { a, _ in a })
        return ((homeID.map { [$0] } ?? []) + savedIDs.filter { $0 != homeID }).compactMap { byID[$0] }
    }

    func ownPlace(_ id: String) -> OwnPlace? { ownPlaces.first { $0.id == id } }

    /// A club's or own place's short name, the id when it is not loaded.
    func name(of id: String) -> String {
        (catalog.first { $0.id == id } ?? ownPlace(id)?.club)?.displayName ?? id
    }

    /// Saves a new own place and adds it to the list (as home base when the list is empty).
    func addOwnPlace(_ place: OwnPlace) {
        ownPlaces.append(place)
        persistOwnPlaces()
        add(place.club)
    }

    private func persistOwnPlaces() {
        defaults.set(try? JSONEncoder().encode(ownPlaces), forKey: Self.ownPlacesKey)
    }

    /// The catalog lake nearest `point` within `km`, to name the water of an own place.
    func nearestLake(to point: Coordinate, within km: Double = 2) -> Lake? {
        let lakes = Set(lakesByClub.values)
        return lakes.map { ($0, Self.distance($0.center, point)) }
            .filter { $0.1 <= km }
            .min { $0.1 < $1.1 }?.0
    }

    /// Which countries to load: the saved clubs' countries, the phone's region,
    /// and any country with clubs within `nearbyKm` of `location`. Falls back to
    /// the first country when none of these is covered.
    func countriesToLoad(near location: Coordinate?, region: String? = Locale.current.region?.identifier) -> [String] {
        let known = countries.map(\.code)
        var wanted = savedCountries
        if let region { wanted.insert(region.lowercased()) }
        if let location {
            for c in countries where c.bounds.distance(to: location) <= Self.nearbyKm { wanted.insert(c.code) }
        }
        let codes = known.filter { wanted.contains($0) && !loadedCountries.contains($0) }
        if codes.isEmpty, loadedCountries.isEmpty, let first = known.first { return [first] }
        return codes
    }

    var unloadedCountries: [String] { countries.map(\.code).filter { !loadedCountries.contains($0) } }

    func country(_ code: String) -> Country? { countries.first { $0.code == code } }

    /// Fetches one country's clubs; set by the root view.
    @ObservationIgnored var countryLoader: ((String) async throws -> [Lake])?
    private(set) var loadingCountries: Set<String> = []

    /// Loads the countries not loaded yet, for a search across all countries or browsing one.
    @MainActor
    func ensureLoaded(_ codes: [String]) async {
        for code in codes where !loadedCountries.contains(code) && !loadingCountries.contains(code) {
            guard let countryLoader else { return }
            loadingCountries.insert(code)
            if let lakes = try? await countryLoader(code) { addCountry(code, lakes: lakes) }
            loadingCountries.remove(code)
        }
    }

    /// Three clubs picked at random when the catalog loads, for suggestions without a location.
    private var randomPicks: [String] = []

    /// Clubs offered before the user searches: the five nearest to `location`,
    /// or three picked at random when the location is unknown.
    func suggestions(near location: Coordinate?) -> [Club] {
        if let location {
            return Array(catalog.sorted { Self.distance($0.launchPoint, location) < Self.distance($1.launchPoint, location) }.prefix(5))
        }
        return randomPicks.compactMap { id in catalog.first { $0.id == id } }
    }

    /// Rough distance in km, good enough to sort clubs by.
    static func distance(_ a: Coordinate, _ b: Coordinate) -> Double {
        let x = (b.lon - a.lon) * cos((a.lat + b.lat) / 2 * .pi / 180)
        let y = b.lat - a.lat
        return (x * x + y * y).squareRoot() * 111.2
    }

    /// Every lake of the loaded countries.
    var lakes: [Lake] { Array(Set(lakesByClub.values)) }

    func lake(of club: Club) -> Lake? {
        if club.isOwnPlace { return ownPlace(club.id)?.lake }
        return lakesByClub[club.id]
    }

    func isSaved(_ club: Club) -> Bool { club.id == homeID || savedIDs.contains(club.id) }

    /// Loaded clubs matching every word of the search, by club, abbreviation,
    /// lake, town or state, in `country` (nil for all). Names starting with the
    /// search come first, then the nearest to `location`, then by name.
    func search(_ text: String, country: String? = nil, near location: Coordinate? = nil) -> [Club] {
        let terms = Self.fold(text).split(separator: " ").map(String.init)
        guard !terms.isEmpty else { return [] }
        let matches = catalog.filter { club in
            guard country == nil || club.countryCode == country else { return false }
            let haystack = Self.fold(
                [
                    club.name, club.shortName ?? "", club.abbreviation ?? "", club.address,
                    lake(of: club)?.name ?? "", club.region ?? "",
                ].joined(separator: " "))
            return terms.allSatisfy { haystack.contains($0) }
        }
        let first = terms[0]
        func starts(_ club: Club) -> Bool {
            [club.name, club.shortName ?? "", club.abbreviation ?? ""].contains { Self.fold($0).hasPrefix(first) }
        }
        return matches.sorted { a, b in
            let (sa, sb) = (starts(a), starts(b))
            if sa != sb { return sa }
            if let location {
                let (da, db) = (Self.distance(a.launchPoint, location), Self.distance(b.launchPoint, location))
                if da != db { return da < db }
            }
            return a.name.localizedStandardCompare(b.name) == .orderedAscending
        }
    }

    /// "Dießen" and "diessen" match, as do "Würm" and "wurm" or "Zürich" and "Zurich".
    static func fold(_ text: String) -> String {
        text.replacingOccurrences(of: "ß", with: "ss")
            .folding(options: [.caseInsensitive, .diacriticInsensitive], locale: Locale(identifier: "de_DE"))
    }

    func setCountries(_ list: [Country]) {
        countries = list
    }

    /// Adds one country's waters and clubs, replacing what was loaded for it before.
    func addCountry(_ code: String, lakes: [Lake]) {
        let others = catalog.filter { $0.countryCode != code }
        let otherLakes = Dictionary(grouping: others, by: { lakesByClub[$0.id] }).compactMap { lake, clubs in
            lake.map {
                Lake(
                    id: $0.id, name: $0.name, center: $0.center, clubs: clubs, hasOutline: $0.hasOutline, country: $0.country, kind: $0.kind,
                    section: $0.section)
            }
        }
        loadedCountries.insert(code)
        apply(otherLakes + lakes)
    }

    /// Countries a cold start read from the kept files; `loadCatalog` asks for them again.
    private(set) var primedCountries: [String] = []

    /// Cold start (ColdStart.prime, decision 0046): the countries and clubs kept
    /// from the last download, read straight away, so the saved clubs' pages are
    /// there in the first frame instead of a spinner until the catalog is read.
    func primeCatalog(_ api: APIClient) {
        guard catalog.isEmpty else { return }
        if let list: [Country] = api.keptNow("countries/index"), !list.isEmpty {
            setCountries(list)
            for code in countriesToLoad(near: nil) {
                guard let lakes: [Lake] = api.keptNow("countries/\(code)/lakes") else { continue }
                addCountry(code, lakes: lakes)
                primedCountries.append(code)
            }
        } else if let lakes: [Lake] = api.keptNow("lakes/index") {
            setCatalog(lakes)
        }
    }

    /// The primed countries, once: the catalog load renews them with the others.
    func takePrimedCountries() -> [String] {
        defer { primedCountries = [] }
        return primedCountries
    }

    /// Every club at once, from an older backend without country files.
    func setCatalog(_ lakes: [Lake]) {
        loadedCountries = Set(lakes.flatMap { $0.clubs.map(\.countryCode) })
        apply(lakes)
    }

    private func apply(_ lakes: [Lake]) {
        catalog = lakes.flatMap(\.clubs)
        ClubMarks.register(catalog)
        lakesByClub = Dictionary(lakes.flatMap { lake in lake.clubs.map { ($0.id, lake) } }, uniquingKeysWith: { a, _ in a })
        let known = Set(randomPicks).intersection(catalog.map(\.id))
        if known.count < 3 { randomPicks = catalog.shuffled().prefix(3).map(\.id) }
        if seedsDemoClubs, homeID == nil {
            homeID = "mrc-1880"
            savedIDs = catalog.filter { $0.launchPointVerified && $0.id != homeID }.map(\.id)
            persist()
        }
    }

    /// Adds a club to the list; the first one becomes the home base.
    func add(_ club: Club) {
        guard !isSaved(club) else { return }
        guard homeID != nil else { return makeHome(club) }
        savedIDs.append(club.id)
        noteCountry(of: club)
        persist()
    }

    /// Removes a club from the list; an own place exists only in the list, so it is deleted.
    func remove(_ club: Club) {
        guard club.id != homeID else { return }
        savedIDs.removeAll { $0 == club.id }
        if club.isOwnPlace {
            ownPlaces.removeAll { $0.id == club.id }
            persistOwnPlaces()
        }
        persist()
    }

    private func noteCountry(of club: Club) {
        guard !club.isOwnPlace else { return }
        savedCountries.insert(club.countryCode)
        defaults.set(Array(savedCountries).sorted(), forKey: Self.savedCountriesKey)
    }

    /// Reorders the list as dragged; offsets are into `saved`. The home base stays first.
    func move(fromOffsets source: IndexSet, toOffset destination: Int) {
        var order = saved.map(\.id)
        order.move(fromOffsets: source, toOffset: destination)
        if let homeID {
            order.removeAll { $0 == homeID }
            order.insert(homeID, at: 0)
        }
        // Clubs the backend does not serve right now keep their place at the end.
        savedIDs = order + savedIDs.filter { !order.contains($0) }
        persist()
    }

    func makeHome(_ club: Club) {
        if !savedIDs.contains(club.id) { savedIDs.append(club.id) }
        homeID = club.id
        noteCountry(of: club)
        persist()
    }

    /// For the first-start choice: the new home base takes the old one's place,
    /// so trying several does not fill the list.
    func replaceHome(with club: Club) {
        if let old = homeID, old != club.id { savedIDs.removeAll { $0 == old } }
        makeHome(club)
    }

    private func persist() {
        defaults.set(savedIDs, forKey: Self.savedKey)
        if let homeID { defaults.set(homeID, forKey: Self.homeKey) } else { defaults.removeObject(forKey: Self.homeKey) }
    }
}

/// One club's forecast state, watched on its own (ForecastStore, decision 0108).
@MainActor
@Observable
final class ClubLoad {
    var state: ForecastLoad?

    init(_ state: ForecastLoad?) { self.state = state }
}

/// Forecasts by club, shared by the list and the pages so each loads once.
@MainActor
@Observable
final class ForecastStore {
    /// Where each club's forecast is (ForecastLoad, in ForecastStatus.swift):
    /// one state per club instead of separate lists that could disagree.
    /// Each club's state is watched on its own (decision 0108): a download for one club
    /// redraws only what shows that club. With one dictionary, every club's two writes
    /// per return redrew every page and the root view.
    @ObservationIgnored private var clubs: [String: ClubLoad] = [:]
    /// The clubs that have a state; changes only when a club gets its first one, so a
    /// view that asked for a club with nothing yet is redrawn when it comes.
    private var known: Set<String> = []

    /// Every club's state, for what shows all of them (the list, the return reload).
    var states: [String: ForecastLoad] {
        known.reduce(into: [:]) { all, id in all[id] = clubs[id]?.state }
    }

    /// One club's state; a view reading it is redrawn only when this club changes.
    func state(_ clubID: String) -> ForecastLoad? {
        guard let club = clubs[clubID] else {
            _ = known
            return nil
        }
        return club.state
    }

    private func set(_ clubID: String, _ state: ForecastLoad?) {
        if let club = clubs[clubID] {
            club.state = state
        } else if let state {
            clubs[clubID] = ClubLoad(state)
            known.insert(clubID)
        }
    }
    /// With the boat and limits chosen in the settings, worked out when read,
    /// so a change of limits shows at once.
    var forecasts: Forecasts { Forecasts(store: self) }
    /// The last forecast worked out per club and the limits it used, so pages
    /// that read it many times per frame neither redo the work nor get a new value.
    @ObservationIgnored private var applied: [String: (limits: RowingLimits, forecast: ClubForecast)] = [:]
    /// When the phone last got an answer for a club, new or unchanged. The
    /// forecast's own time is when the server worked it out, which can be
    /// half an hour or more earlier.
    var loadedAt: [String: Date] { states.compactMapValues(\.loadedAt) }
    /// Clubs being loaded right now, so the page can say it is updating.
    var loading: Set<String> { Set(states.filter { $0.value.isLoading }.keys) }
    /// Why the last refresh of a club failed; gone once one works.
    var failures: [String: RefreshFailure] { states.compactMapValues(\.failure) }
    var failed: Set<String> { Set(failures.keys) }
    /// Clubs whose picked model has no forecast yet, so the automatic one is shown.
    private(set) var pickedModelMissing: Set<String> = []
    private let api: APIClient
    /// The own place behind an id, whose forecast the phone works out itself.
    /// Set once in the (nonisolated) init; the closure itself runs on the main actor.
    nonisolated private let ownPlace: @MainActor @Sendable (String) -> OwnPlace?

    nonisolated init(api: APIClient, ownPlace: @escaping @MainActor @Sendable (String) -> OwnPlace? = { _ in nil }) {
        self.api = api
        self.ownPlace = ownPlace
    }

    /// The download running per club. A second caller (the list row and the
    /// page both ask at a start) waits for it instead of asking the server
    /// again (iOS profile, 29 Nov 2026: the forecast came twice per list start).
    @ObservationIgnored private var running: [String: Task<Void, Never>] = [:]

    func load(_ clubID: String, force: Bool = false) async {
        if let task = running[clubID] {
            await task.value
            return
        }
        // A kept forecast shown at a cold start still gets its download.
        let primed = self.primed.remove(clubID) != nil
        if !force, !primed, state(clubID)?.forecast != nil { return }
        // Only a real download is shared, so a forced load never ends with a skipped one.
        let task = Task { await fetch(clubID) }
        running[clubID] = task
        await task.value
        if running[clubID] == task { running[clubID] = nil }
    }

    private func fetch(_ clubID: String) async {
        if UserDefaults.standard.bool(forKey: DefaultsKey.stayLoading) {
            set(clubID, .loading(lastFailure: nil))
            return
        }
        defer { applyTestOutcome(clubID) }
        set(clubID, ForecastLoad.started(from: state(clubID)))
        await showKept(clubID)
        if let model = AppSettings.shared.pickedModel(for: clubID) {
            if let forecast = try? await api.forecast(clubID: clubID, model: model) {
                arrived(forecast, for: clubID)
                pickedModelMissing.remove(clubID)
                return
            }
            pickedModelMissing.insert(clubID)
        } else {
            pickedModelMissing.remove(clubID)
        }
        do {
            let forecast: ClubForecast
            if clubID.hasPrefix(OwnPlace.idPrefix) {
                guard let place = ownPlace(clubID) else { throw URLError(.fileDoesNotExist) }
                forecast = try await PlaceForecaster.load(place.club)
            } else {
                forecast = try await api.forecast(clubID: clubID)
            }
            arrived(forecast, for: clubID)
        } catch {
            // Called off (the view that asked went away): not a failure, the
            // forecast already shown stays and the next load fetches it.
            if error is CancellationError || (error as? URLError)?.code == .cancelled {
                set(clubID, state(clubID)?.calledOff())
                return
            }
            let failure = RefreshFailure(error, ownPlace: clubID.hasPrefix(OwnPlace.idPrefix))
            set(clubID, ForecastLoad.started(from: state(clubID)).failing(with: failure))
        }
    }

    /// A download worked. When it brought the forecast already shown (an unchanged file
    /// answers "304"), the shown one stays with its worked-out copy, so the page
    /// doesn't work out every hour again for the same numbers (decision 0108).
    private func arrived(_ forecast: ClubForecast, for clubID: String) {
        if let shown = state(clubID)?.forecast, Self.isSame(shown, forecast) {
            set(clubID, .shown(shown, loadedAt: .now, updating: false, failure: nil))
            return
        }
        applied[clubID] = nil
        set(clubID, .shown(forecast, loadedAt: .now, updating: false, failure: nil))
    }

    /// The same forecast again; the time it was worked out is compared first, as it is quick.
    nonisolated static func isSame(_ shown: ClubForecast, _ new: ClubForecast) -> Bool {
        shown.generatedAt == new.generatedAt && shown == new
    }

    /// Nothing shown yet (the app has just started): the forecast kept from the
    /// last download shows while the new one loads, and stays with the reason
    /// if that fails, as when the app was only in the background. Its time
    /// says how old it is; an old one gets the out-of-date line.
    private func showKept(_ clubID: String) async {
        guard state(clubID)?.forecast == nil, !clubID.hasPrefix(OwnPlace.idPrefix) else { return }
        let model = AppSettings.shared.pickedModel(for: clubID)
        var kept = await api.keptForecast(clubID: clubID, model: model)
        if kept == nil, model != nil { kept = await api.keptForecast(clubID: clubID) }
        // Another load may have finished meanwhile; its forecast is newer.
        guard let kept, state(clubID)?.forecast == nil else { return }
        applied[clubID] = nil
        set(clubID, .shown(kept.forecast, loadedAt: kept.at, updating: true, failure: state(clubID)?.failure))
    }

    /// Clubs whose kept forecast a cold start put up before the first frame;
    /// their first `load` still downloads.
    @ObservationIgnored private var primed: Set<String> = []

    /// Cold start (ColdStart.prime, decision 0046): the forecast kept from the
    /// last download is read straight away and shown, with "Updating…", in the
    /// very first frame. Before, the page drew stand-in cards first and showed
    /// the kept forecast a moment later (owner's screen recording, 16 Nov 2026).
    func primeKept(_ clubID: String) {
        guard state(clubID) == nil, !clubID.hasPrefix(OwnPlace.idPrefix) else { return }
        let model = AppSettings.shared.pickedModel(for: clubID)
        var kept = api.keptForecastNow(clubID: clubID, model: model)
        if kept == nil, model != nil { kept = api.keptForecastNow(clubID: clubID) }
        guard let kept else { return }
        applied[clubID] = nil
        set(clubID, .shown(kept.forecast, loadedAt: kept.at, updating: true, failure: nil))
        primed.insert(clubID)
    }

    /// Screenshots and UI tests: `-RWForecastFailure refused` (any RefreshFailure
    /// name) ends every load as if its update failed for that reason, keeping
    /// the forecast; add `-RWNoForecast YES` for nothing to show, and
    /// `-RWStaleForecast YES` for out of date as well. Every ForecastStatus can
    /// so be shown without a broken server.
    private func applyTestOutcome(_ clubID: String) {
        let defaults = UserDefaults.standard
        guard let name = defaults.string(forKey: DefaultsKey.forecastFailure),
            let failure = RefreshFailure(name: name)
        else { return }
        set(
            clubID,
            defaults.bool(forKey: DefaultsKey.noForecast)
                ? .failed(failure)
                : ForecastLoad.started(from: state(clubID)).failing(with: failure))
    }

    /// Counts the returns to the app, so the page in front renews its lake view and pictures too.
    private(set) var returns = 0

    /// How old a load may be before coming back to the app loads again.
    static let reloadAfter: TimeInterval = 10 * 60

    /// Back in the app: the clubs on screen first, then all the others, so a
    /// swipe or the list already has new data. Clubs loaded in the last ten
    /// minutes are left as they are; unchanged files cost only a short answer.
    func refreshOnReturn(first: [String], then others: [String]) async {
        returns += 1
        let due = { (id: String) in
            guard let loaded = self.loadedAt[id] else { return true }
            return Date.now.timeIntervalSince(loaded) > Self.reloadAfter
        }
        let firstDue = first.filter(due)
        let othersDue = others.filter { !first.contains($0) && due($0) }
        await Task {
            await reload(firstDue)
            await reload(othersDue)
        }.value
    }

    /// Pull to refresh on a club page: that club first, the others right
    /// after, without making the pull wait for them.
    func refresh(_ clubID: String, then others: [String]) async {
        await refresh([clubID])
        let rest = others.filter { $0 != clubID }
        Task { await reload(rest) }
    }

    /// Pull to refresh: loads in a task of its own. SwiftUI cancels the pull's
    /// task when the page redraws during the download, which called off every
    /// refresh ("cancelled") before the forecast arrived.
    func refresh(_ clubIDs: [String]) async {
        await Task { await reload(clubIDs) }.value
    }

    /// The forecast for a club with the user's boat kept there and its limits.
    func forecast(_ clubID: String) -> ClubForecast? {
        guard let base = state(clubID)?.forecast else { return nil }
        let limits = AppSettings.shared.limits(at: clubID)
        if let cached = applied[clubID], cached.limits == limits { return cached.forecast }
        let forecast = base.applying(limits)
        applied[clubID] = (limits, forecast)
        return forecast
    }

    /// Reloads several locations in parallel, for pull to refresh on the list.
    func reload(_ clubIDs: [String]) async {
        await withTaskGroup(of: Void.self) { group in
            for id in clubIDs {
                group.addTask { await self.load(id, force: true) }
            }
        }
    }
}

/// Why a forecast could not be loaded, in words: what happened, on whose
/// side, and what helps.
enum RefreshFailure: Equatable {
    case offline, timeout, notFound, server(Int), unreadable, other(String)
    /// The server turned the download away (401 or 403): retrying does not help
    /// until it is fixed on our side, as during the GitHub suspension in November 2026.
    case refused(Int)
    /// The phone is online but could not get through to the forecast server.
    case unreachable
    /// An own place's forecast comes from Open-Meteo, not from our server.
    case placeService

    /// A failure by name, for the `-RWForecastFailure` launch argument.
    init?(name: String) {
        switch name {
        case "offline": self = .offline
        case "timeout": self = .timeout
        case "notFound": self = .notFound
        case "server": self = .server(500)
        case "refused": self = .refused(403)
        case "unreachable": self = .unreachable
        case "unreadable": self = .unreadable
        case "placeService": self = .placeService
        case "other": self = .other("test")
        default: return nil
        }
    }

    init(_ error: Error, ownPlace: Bool = false) {
        if let url = error as? URLError {
            switch url.code {
            case .notConnectedToInternet, .networkConnectionLost, .dataNotAllowed, .internationalRoamingOff, .cannotFindHost, .dnsLookupFailed:
                self = .offline
            case .timedOut:
                self = .timeout
            // The phone is online, but our server did not take the call (as on 11 Nov 2026,
            // when the stopgap server was down): a known cause, not an unexpected one.
            case .cannotConnectToHost, .secureConnectionFailed, .badServerResponse:
                self = ownPlace ? .placeService : .unreachable
            default:
                self = ownPlace ? .placeService : .other(url.localizedDescription)
            }
        } else if let http = error as? HTTPStatusError {
            if ownPlace {
                self = .placeService
            } else if http.code == 404 {
                self = .notFound
            } else if http.code == 401 || http.code == 403 {
                self = .refused(http.code)
            } else {
                self = .server(http.code)
            }
        } else if error is DecodingError {
            self = .unreadable
        } else {
            self = ownPlace ? .placeService : .other(error.localizedDescription)
        }
    }

    /// A few words for the line under the club's name.
    var short: String {
        switch self {
        case .offline: tr("no internet connection")
        case .timeout: tr("the server did not answer in time")
        case .unreachable: tr("the server could not be reached")
        case .notFound: tr("no forecast for this club on the server")
        case let .server(code): tr("server error %d", code)
        case let .refused(code): tr("server refused the download (error %d)", code)
        case .unreadable: tr("the forecast could not be read")
        case .placeService: tr("the weather service did not answer")
        case .other: tr("unexpected error")
        }
    }

    /// What happened, where, and what to do.
    var explanation: String {
        switch self {
        case .offline:
            tr(
                "Your phone could not reach the internet, or the connection dropped during the download. Check Wi-Fi or mobile data, and in the iPhone settings whether Row Frog may use mobile data. Then pull down to refresh."
            )
        case .unreachable:
            tr(
                "The forecast server (api.rowfrog.com) could not be reached. Either your connection dropped, or the server did not answer properly, which is on our side. Pull down to try again in a minute."
            )
        case .timeout:
            tr(
                "The forecast server (api.rowfrog.com) did not answer in time. That is usually a slow connection or a short hiccup at the server. Pull down to try again in a minute."
            )
        case .notFound:
            tr(
                "The server has no forecast file for this club yet. Every club gets one with the server's run for all clubs, which comes every 6 hours. Nothing to fix on your phone."
            )
        case let .server(code):
            tr(
                "The forecast server (api.rowfrog.com) answered with error %d. That is on our side, not your phone's, and usually fixes itself. Try again later.",
                code)
        case let .refused(code):
            tr(
                "The forecast server (api.rowfrog.com) refused to hand out the forecast (error %d). That is on our side, not your phone's. Trying again will not help until we have fixed it; until then, check the conditions yourself.",
                code)
        case .unreadable:
            tr(
                "The forecast arrived, but this version of the app could not read it. The server probably sends something newer than the app knows. Update the app; if that doesn't help, tell us."
            )
        case .placeService:
            tr(
                "Your own places get their forecast straight from Open-Meteo, which did not answer properly. That is on their side and usually passes quickly. Try again later."
            )
        case let .other(detail):
            tr("Loading the forecast failed on your phone for an unexpected reason (%@). Pull down to try again; if it keeps failing, please tell us.", detail)
        }
    }
}

@MainActor
struct Forecasts {
    let store: ForecastStore

    subscript(clubID: String) -> ClubForecast? { store.forecast(clubID) }
}
