import Foundation

/// Mirrors the backend's JSON (see backend/rowfrog/api.py).

struct Coordinate: Codable, Hashable {
    let lat: Double
    let lon: Double
}

struct Club: Codable, Identifiable, Hashable {
    let id: String
    let name: String
    /// Short name for titles, e.g. "MRC 1880"; older backends send none.
    let shortName: String?
    let address: String
    let website: URL?
    let launchPoint: Coordinate
    let launchPointVerified: Bool
    /// Where an unconfirmed club comes from: "drv" (the German Rowing
    /// Association's club list) or "osm" (OpenStreetMap); nil when confirmed.
    var source: String? = nil
    /// The DRV abbreviation, e.g. "BRG".
    var abbreviation: String? = nil
    /// ISO country code in lower case, e.g. "at"; older backends send none (Germany).
    var country: String? = nil
    /// The state or canton where the source names one, e.g. "Wien".
    var region: String? = nil
    /// A launch point of its own: confirmed by the club or checked by hand.
    /// Older backends send none.
    var launchPointSet: Bool? = nil
    /// Where the clubhouse is, when known apart from the launch point (checked by hand).
    var clubhouse: Coordinate? = nil

    /// Whether the forecast is for a launch point of the club's own, rather
    /// than its address or OpenStreetMap place.
    var hasLaunchPoint: Bool { launchPointVerified || launchPointSet == true }

    var displayName: String { shortName ?? name }

    /// The long name with the short one in brackets, e.g. "Münchener Ruder-Club
    /// von 1880 e.V. (MRC 1880)", for titles with room for it (ClubTitle);
    /// nil when the club has no separate short name.
    var fullTitle: String? {
        guard let short = shortName?.trimmingCharacters(in: .whitespaces), !short.isEmpty, short != name else { return nil }
        return "\(name) (\(short))"
    }

    /// A place the user put on the map, kept only on this iPhone (see OwnPlaces.swift).
    var isOwnPlace: Bool { id.hasPrefix(OwnPlace.idPrefix) }
    var countryCode: String { country ?? "de" }

    /// The town from the address, e.g. "Starnberg".
    var town: String? {
        guard let last = address.split(separator: ",").last else { return nil }
        let words = last.split(separator: " ")
        let town = words.drop(while: { $0.allSatisfy(\.isNumber) }).joined(separator: " ")
        return town.isEmpty ? nil : town
    }
}

struct Lake: Codable, Identifiable, Hashable {
    let id: String
    let name: String
    let center: Coordinate
    let clubs: [Club]
    /// Whether the backend has the lake's outline, which the lake view needs; older backends send none.
    var hasOutline: Bool? = nil
    var country: String? = nil
    /// "lake" or "river"; missing from older backends.
    var kind: String? = nil
    /// River sections only (a club's stretch of its river or canal); the lake view is then the River view.
    var section: RiverSection? = nil

    var water: WaterKind { WaterKind(kind: kind, waterway: section?.waterway) }

    /// The name to show. Clubs whose water the catalogs don't name sit under
    /// "Water near <town>", which reads in the app's language.
    var title: String {
        let prefix = "Water near "
        return name.hasPrefix(prefix) ? tr("Water near %@", String(name.dropFirst(prefix.count))) : name
    }

    /// The catalogs didn't name the club's water ("Water near <town>").
    var waterUnknown: Bool { name.hasPrefix("Water near ") }

    /// The country list's name: the water, or the town when the water isn't known,
    /// so such a club sorts under its town's letter.
    /// A river section adds its place, as one river has several: "Main · Offenbach".
    var listTitle: String {
        if waterUnknown { return String(name.dropFirst("Water near ".count)) }
        if let place = section?.place { return name + " · " + place }
        return name
    }

    /// "Starnberger See · Starnberg"; just the town when the water isn't known,
    /// rather than "Water near Aken · Aken".
    static func place(_ lake: Lake?, town: String?) -> String {
        let water = lake?.waterUnknown == true && town != nil ? nil : lake?.title
        return [water, town].compactMap { $0 }.joined(separator: " · ")
    }
}

/// A club's stretch of its river or canal (backend: data/river-sections.json):
/// from the next weir or lock, a river mouth or a fixed length each way.
struct RiverSection: Codable, Hashable {
    /// The town the stretch is named after, e.g. "Offenbach".
    let place: String
    /// "river" or "canal".
    let waterway: String
    let lengthKm: Double
    /// Only in the lake view: where the stretch ends upstream and downstream.
    var up: SectionEnd? = nil
    var down: SectionEnd? = nil
    /// Only in the lake view: the river line as [lon, lat] pairs, pointing downstream.
    var flow: [[[Double]]]? = nil
}

struct SectionEnd: Codable, Hashable {
    /// From the clubs, along the river.
    let km: Double
    /// "weir/lock", "river", "harbour", "mouth", "line end", "km sign", "cap" or "in front" (of the boathouse).
    let end: String
    /// What OpenStreetMap calls it, e.g. "lock Offenbach", "Main joins", "river km 42".
    let what: String
    let at: Coordinate

    /// "Lock", "Weir", "Mouth of the Main" ... for the map's end markers.
    var title: String {
        let words = what.split(separator: " ", maxSplits: 1).map(String.init)
        switch end {
        case "weir/lock":
            let name = words.count > 1 ? " " + words[1] : ""
            switch words.first {
            case "lock", "lock_gate": return tr("Lock") + name
            case "dam": return tr("Dam") + name
            case "waterfall": return tr("Waterfall") + name
            default: return tr("Weir") + name
            }
        case "river":
            return tr("%@ joins", what.replacingOccurrences(of: " joins", with: "").replacingOccurrences(of: " branches off", with: ""))
        case "mouth": return tr("River mouth")
        case "harbour": return tr("Harbour")
        case "km sign": return tr("River km %@", what.replacingOccurrences(of: "river km ", with: ""))
        default: return tr("End of the stretch")
        }
    }

    /// A weir or lock ends the stretch for good; the other ends are where rowers usually turn.
    var isBarrier: Bool { end == "weir/lock" }
}

/// What kind of water a club rows on, for the names of its views.
enum WaterKind: Hashable {
    case lake, river, canal

    init(kind: String?, waterway: String?) {
        if kind == "river" {
            self = waterway == "canal" ? .canal : .river
        } else {
            self = .lake
        }
    }

    /// "Lake view", "River view", "Canal view".
    var viewTitle: String {
        switch self {
        case .lake: tr("Lake view")
        case .river: tr("River view")
        case .canal: tr("Canal view")
        }
    }

    var opensHint: String {
        switch self {
        case .lake: tr("Opens the lake view")
        case .river: tr("Opens the river view")
        case .canal: tr("Opens the canal view")
        }
    }

    var aboutTitle: String {
        switch self {
        case .lake: tr("About the lake view")
        case .river: tr("About the river view")
        case .canal: tr("About the canal view")
        }
    }
}

/// A country the club search covers (GET countries/index).
struct Country: Codable, Identifiable, Hashable {
    let code: String
    let name: String
    let nameDe: String
    /// How many clubs the country's file holds.
    let clubs: Int
    /// The box around the country's clubs.
    let bounds: Bounds

    var id: String { code }

    var localizedName: String { AppSettings.shared.resolvedLanguage == .german ? nameDe : name }

    /// The flag emoji, from the two letters of the code.
    var flag: String { Self.flag(code) }

    static func flag(_ code: String) -> String {
        String(code.uppercased().unicodeScalars.compactMap { UnicodeScalar(127_397 + $0.value) }.map(Character.init))
    }

    struct Bounds: Codable, Hashable {
        let south: Double
        let west: Double
        let north: Double
        let east: Double

        /// Rough distance in km from `point` to the box, 0 inside it.
        func distance(to point: Coordinate) -> Double {
            let lat = min(max(point.lat, south), north)
            let lon = min(max(point.lon, west), east)
            let x = (point.lon - lon) * cos(point.lat * .pi / 180)
            let y = point.lat - lat
            return (x * x + y * y).squareRoot() * 111.2
        }
    }
}

enum Light: String, Codable, Comparable {
    case green, amber, red

    private var rank: Int {
        switch self {
        case .green: 0
        case .amber: 1
        case .red: 2
        }
    }

    static func < (lhs: Light, rhs: Light) -> Bool { lhs.rank < rhs.rank }
}

struct Reason: Codable, Hashable {
    let condition: String
    let light: Light
    /// Set by the app when the user's own limit decided this reason.
    var mine: Bool? = nil
    /// For "weather_warning": what the warning is about ("wind", "thunderstorm",
    /// "rain", "snow", "fog" or "other"); missing from older backends.
    var topic: String? = nil
    /// For "nearby_water": the worst value of `topic` within 1 km of the launch
    /// point (m/s, m of waves or visibility, mm of rain); none for storms and hail.
    var value: Double? = nil

    /// Short label shown under the traffic light.
    var label: String {
        mine == true ? tr("%@ (your limit)", baseLabel) : baseLabel
    }

    /// One sentence saying why this condition changes the advice.
    var explanation: String {
        mine == true ? baseExplanation + " " + tr("You set this limit yourself.") : baseExplanation
    }

    /// For a note: the value is within the user's own limit for `boat` but above the app's.
    func noteText(for boat: Boat) -> String {
        if condition == "cold_margin" {
            return tr(
                "Cold water: the app lowers its wind and gust limits by %@ below %@. Your own limits stay as you set them, so take extra care.",
                Format.wind(RowingLimits.coldWindMarginMs), Format.temperature(RowingLimits.coldWaterC))
        }
        return tr("%@: above the app's usual limit for %@, within yours. Take extra care.", baseLabel, boat.inSentence)
    }

    private var baseLabel: String {
        switch condition {
        case "lake_warning": tr("DWD storm warning")
        case "lake_strong_wind": tr("DWD strong-wind warning")
        case "single_cold": tr("Single in cold water")
        case "freezing_water": tr("Near-freezing water")
        case "weather_warning":
            switch topic {
            case "wind": tr("Wind warning")
            case "thunderstorm": tr("Thunderstorm warning")
            case "rain": tr("Rain warning")
            case "snow": tr("Snow warning")
            case "fog": tr("Fog warning")
            default: tr("Weather warning")
            }
        case "wind": tr("Wind")
        case "gusts": tr("Gusts")
        case Reason.windAndGusts: tr("Wind and gusts")
        case "waves": tr("Waves")
        case "fog": tr("Fog")
        case "heavy_rain": tr("Heavy rain")
        case "hail": tr("Hail")
        case "thunderstorm": tr("Thunderstorm risk")
        case "ice": tr("Ice")
        case "daylight": tr("Sun down")
        case "twilight": tr("Sunset soon")
        case "sunset_soon": tr("Sunset soon")
        case "cold_water": tr("Very cold water")
        case "cool_water": tr("Cold-water shock possible")
        case "shipping_stopped": tr("Shipping stopped")
        case "high_water": tr("High water")
        case "current": tr("Strong current")
        case "lake_lowered": tr("Lake lowered")
        case "lake_drained": tr("Lake drained")
        case "nearby_water": nearbyLabel
        // A reason newer than this build (testdata/reasons.json): never its raw name.
        default: tr("Other condition")
        }
    }

    /// For the Why line: what the water within 1 km is like, with its worst value.
    private var nearbyExplanation: String {
        switch topic {
        case "wind": tr("Wind within 1 km of the launch point reaches %@.", Format.wind(value))
        case "gusts": tr("Gusts within 1 km of the launch point reach %@.", Format.wind(value))
        case "waves": tr("Waves within 1 km of the launch point reach %@.", Format.waves(value))
        case "fog": tr("Fog within 1 km of the launch point: visibility %@.", Format.distance(value))
        case "heavy_rain": tr("Heavy rain within 1 km of the launch point: %@ in the hour.", Format.rain(value))
        case "thunderstorm": tr("Thunderstorms are possible within 1 km of the launch point.")
        case "hail": tr("Hail is forecast within 1 km of the launch point.")
        default: tr("Within 1 km of the launch point the water is worse than at the launch point itself, so the light counts it too.")
        }
    }

    /// "Fog nearby: 300 m", "Wind nearby: 9 m/s".
    private var nearbyLabel: String {
        switch topic {
        case "wind": tr("Wind nearby: %@", Format.wind(value))
        case "gusts": tr("Gusts nearby: %@", Format.wind(value))
        case "waves": tr("Waves nearby: %@", Format.waves(value))
        case "fog": tr("Fog nearby: %@", Format.distance(value))
        case "heavy_rain": tr("Heavy rain nearby: %@", Format.rain(value))
        case "hail": tr("Hail nearby")
        case "thunderstorm": tr("Thunderstorm risk nearby")
        default: tr("Rougher water nearby")
        }
    }

    private var baseExplanation: String {
        switch condition {
        case "lake_warning": tr("DWD has issued a storm warning for the lake; where the lake has storm lights, they flash 90 times a minute.")
        case "lake_strong_wind": tr("DWD has issued a strong-wind warning for the lake; where the lake has storm lights, they flash 40 times a minute.")
        case "single_cold": tr("In a single, row with a coach boat or a partner boat while the water is this cold.")
        case "freezing_water":
            tr("The water is below %@. You are strongly advised not to go out, at least not in a small boat.", Format.temperature(RowingLimits.freezingWaterC))
        case "weather_warning":
            switch topic {
            case "wind": tr("An official wind warning is out for this place.")
            case "thunderstorm": tr("An official thunderstorm warning is out for this place.")
            case "rain": tr("An official rain warning is out for this place.")
            case "snow": tr("An official snow warning is out for this place.")
            case "fog": tr("An official fog warning is out for this place.")
            default: tr("An official weather warning is out for this place.")
            }
        case "wind": tr("Mean wind is above the limit.")
        case "gusts": tr("Gusts are above the limit.")
        case Reason.windAndGusts: tr("Mean wind and gusts are above the limits.")
        case "waves": tr("Waves at the launch point are too high.")
        case "fog": tr("Fog: visibility is poor.")
        case "heavy_rain": tr("Heavy rain of %@ or more in the hour.", Format.rain(4))
        case "hail": tr("Hail is forecast with a thunderstorm.")
        case "thunderstorm": tr("Thunderstorms are possible.")
        case "ice": light == .red ? tr("Ice on the lake is likely (estimate).") : tr("Thin ice at the shore or drift ice is possible (estimate).")
        case "daylight": tr("Row in daylight only.")  // One line; the sun line gives the sunrise (decision 0066)
        case "twilight", "sunset_soon": tr("The last hour before sunset: back ashore by sunset.")
        case "nearby_water": nearbyExplanation
        case "cold_water":
            tr(
                "Very cold water, below %@: wear a life jacket, stay near the shore and row with a second boat nearby.",
                Format.temperature(RowingLimits.coldWaterC))
        case "cool_water": tr("Water is below %@: a capsize can cause cold-water shock. We advise a life jacket.", Format.temperature(15))
        case "shipping_stopped": tr("The river is above the gauge's shipping mark: even motor ships stay in.")
        case "high_water": tr("The river is at or above the shipping mark I or mean high water: strong current, flotsam and flooded banks.")
        case "current": tr("The current is strong (from the nearest gauge).")
        case "lake_lowered": tr("The lake is let down for the winter: shallows, and a long way to the water.")
        case "lake_drained": tr("The lake is let down for the winter: too little water at the club to row.")
        default: tr("A condition this version of the app does not know yet. Updating the app shows what it is.")
        }
    }

    /// The app's own line for mean wind and gusts both over the limits; never sent by the backend.
    static let windAndGusts = "wind_and_gusts"

    /// `reasons` with "wind" and "gusts" as one line where both are there and neither is the
    /// user's own limit (that line says so); it takes the place of the first of them.
    static func joiningWind(_ reasons: [Reason]) -> [Reason] {
        let pair = reasons.filter { ["wind", "gusts"].contains($0.condition) }
        guard pair.count == 2, !pair.contains(where: { $0.mine == true }) else { return reasons }
        let joined = Reason(condition: windAndGusts, light: max(pair[0].light, pair[1].light))
        return reasons.compactMap { reason in
            guard pair.contains(reason) else { return reason }
            return reason == pair[0] ? joined : nil
        }
    }

    /// The condition whose icon stands for this reason.
    var symbol: String {
        if condition.hasSuffix("_warning") { return "exclamationmark.triangle.fill" }
        if ["shipping_stopped", "high_water", "current"].contains(condition) { return RiverConditions.symbol }
        if ["lake_lowered", "lake_drained"].contains(condition) { return LakeLevel.symbol }
        // Water nearby takes the icon of what makes it worse (fog: binoculars).
        let name = condition == "nearby_water" ? topic ?? "waves" : condition
        return (Condition.allCases.first { $0.reasonNames.contains(name) } ?? .wind).symbol
    }
}

struct ForecastHour: Codable, Identifiable, Hashable {
    let time: Date
    let light: Light
    let reasons: [Reason]
    let windSpeedMs: Double?
    let windGustMs: Double?
    let windFromDeg: Double?
    let waveHeightM: Double?
    let fetchM: Double?
    let visibilityM: Double?
    let temperatureC: Double?
    let cloudCoverPct: Double?
    /// Whether the sun is up in the middle of this hour.
    let sunUp: Bool?
    /// Rain, snow or hail in this hour, in mm.
    var precipitationMm: Double? = nil
    /// WMO weather code; see Sky.
    var weatherCode: Int? = nil
    /// How warm it feels, in °C (wind chill, humidity, sun).
    var apparentTemperatureC: Double? = nil
    /// Relative humidity in %, and the dew point in °C.
    var humidityPct: Double? = nil
    var dewPointC: Double? = nil
    /// Air pressure at sea level, in hPa.
    var pressureHpa: Double? = nil
    /// Low, middle and high cloud in % (all cloud is cloudCoverPct).
    var cloudCoverLowPct: Double? = nil
    var cloudCoverMidPct: Double? = nil
    var cloudCoverHighPct: Double? = nil
    /// WHO UV index.
    var uvIndex: Double? = nil
    /// Energy for thunderstorms (CAPE), in J/kg.
    var capeJkg: Double? = nil
    /// Set by the app: conditions above the app's usual limit but within the user's own.
    var notes: [Reason]? = nil
    /// The worst of the water within 1 km of the launch point; only for places with a lake view.
    var nearby: NearbyWater? = nil

    var id: Date { time }

    func with(reasons: [Reason], sunUp: Bool?) -> ForecastHour {
        ForecastHour(
            time: time, light: reasons.map(\.light).max() ?? .green, reasons: reasons,
            windSpeedMs: windSpeedMs, windGustMs: windGustMs, windFromDeg: windFromDeg,
            waveHeightM: waveHeightM, fetchM: fetchM, visibilityM: visibilityM,
            temperatureC: temperatureC, cloudCoverPct: cloudCoverPct, sunUp: sunUp,
            precipitationMm: precipitationMm, weatherCode: weatherCode,
            apparentTemperatureC: apparentTemperatureC,
            humidityPct: humidityPct, dewPointC: dewPointC, pressureHpa: pressureHpa,
            cloudCoverLowPct: cloudCoverLowPct, cloudCoverMidPct: cloudCoverMidPct, cloudCoverHighPct: cloudCoverHighPct,
            uvIndex: uvIndex, capeJkg: capeJkg, notes: notes, nearby: nearby
        )
    }

    /// The worst light among these conditions in this hour, or nil when they are all fine.
    func light(for conditions: Set<String>) -> Light? {
        reasons.filter { conditions.contains($0.condition) }.map(\.light).max()
    }
}

/// The worst conditions on the water within 1 km of the launch point in one
/// hour (on rivers, 1 km up and down the stretch), as the lake view blends them
/// (owner's option C, 6 Nov 2026). The raw values let the app redo the light
/// with a boat's own limits.
struct NearbyWater: Codable, Hashable {
    let light: Light
    let windMs: Double
    let gustMs: Double
    let waveM: Double
    var visM: Double? = nil
    var rainMm: Double? = nil
    /// The light from fog, thunderstorms, heavy rain and hail alone, and which of them sets it.
    let other: Light
    var otherCause: String? = nil
}

extension ForecastHour {
    /// The value whose nearby worst sets the light this hour, if one does: the
    /// top tile then shows that worst value, marked "Nearby" (owner, 6 Nov 2026),
    /// since a rower at the Steg cannot see 15 km when there is fog 300 m out.
    var nearbyCondition: Condition? {
        guard nearby != nil else { return nil }
        return switch reasons.first(where: { $0.condition == "nearby_water" })?.topic {
        case "wind", "gusts": .wind
        case "waves": .waves
        case "fog": .visibility
        case "heavy_rain", "hail": .precipitation
        case "thunderstorm": .thunderstorm
        default: nil
        }
    }

    /// Wind and gusts as the tile shows them: the worst within 1 km while that sets the light.
    var shownWind: (speed: Double?, gust: Double?) {
        guard nearbyCondition == .wind, let n = nearby else { return (windSpeedMs, windGustMs) }
        return (max(windSpeedMs ?? 0, n.windMs), max(windGustMs ?? 0, n.gustMs))
    }

    var shownWaveHeightM: Double? {
        guard nearbyCondition == .waves, let n = nearby else { return waveHeightM }
        return max(waveHeightM ?? 0, n.waveM)
    }

    var shownVisibilityM: Double? {
        guard nearbyCondition == .visibility, let vis = nearby?.visM else { return visibilityM }
        return min(visibilityM ?? vis, vis)
    }

    /// The reasons as lines: where the water within 1 km sets the light for the same
    /// thing as the launch point itself (fog at the Steg amber, within 1 km red), the
    /// Steg's own reason goes into the nearby one, so each thing has one line in the
    /// worse colour (owner's pick A, 22 Nov 2026). The light itself is unchanged.
    /// Mean wind and gusts both over the app's limits read as one line, in the stricter
    /// colour (decision 0136).
    var shownReasons: [Reason] {
        let topic = reasons.first(where: { $0.condition == "nearby_water" })?.topic
        return Reason.joiningWind(reasons.filter { $0.condition != topic })
    }

    /// For a "nearby_water" reason whose thing the launch point also has as a reason:
    /// one sentence with both places ("Fog: visibility 0.7 km at the launch point, only
    /// 0.3 km within 1 km."); nil otherwise, or when a value is missing.
    func nearbyWithLaunchPoint(_ reason: Reason) -> String? {
        guard reason.condition == "nearby_water", let topic = reason.topic,
            let own = reasons.first(where: { $0.condition == topic })
        else { return nil }
        let text: String?
        switch topic {
        case "fog":
            text = visibilityM.flatMap { at in
                reason.value.map {
                    tr("Fog: visibility %@ at the launch point, only %@ within 1 km.", Format.distance(at), Format.distance($0))
                }
            }
        case "wind":
            text = windSpeedMs.flatMap { at in
                reason.value.map {
                    tr("Wind %@ at the launch point, up to %@ within 1 km.", Format.wind(at), Format.wind($0))
                }
            }
        case "gusts":
            text = windGustMs.flatMap { at in
                reason.value.map {
                    tr("Gusts %@ at the launch point, up to %@ within 1 km.", Format.wind(at), Format.wind($0))
                }
            }
        case "waves":
            text = waveHeightM.flatMap { at in
                reason.value.map {
                    tr("Waves %@ at the launch point, up to %@ within 1 km.", Format.waves(at), Format.waves($0))
                }
            }
        case "heavy_rain":
            text = precipitationMm.flatMap { at in
                reason.value.map {
                    tr("Heavy rain: %@ in the hour at the launch point, up to %@ within 1 km.", Format.rain(at), Format.rain($0))
                }
            }
        case "thunderstorm": text = tr("Thunderstorms are possible at the launch point and within 1 km of it.")
        case "hail": text = tr("Hail is forecast at the launch point and within 1 km of it.")
        default: text = nil
        }
        guard let text else { return nil }
        return own.mine == true ? text + " " + tr("You set this limit yourself.") : text
    }
}

struct WaterTemperature: Codable, Hashable {
    let celsius: Double
    let measuredAt: Date
    /// Earlier readings of the station, one per hour, oldest first.
    var history: [WaterReading]? = nil
    /// Where the station is; older backends send none.
    var station: WaterStation? = nil
}

/// The station that measures the water temperature.
struct WaterStation: Codable, Hashable {
    /// "gkd" (Gewässerkundlicher Dienst Bayern), "pegelonline" (federal
    /// waterways, Germany) or "bafu" (Swiss federal stations); older backends send none.
    var network: String?
    var name: String?
    var lat: Double?
    var lon: Double?
    /// From the club's launch point, in metres.
    var distanceM: Double?
    /// The station's page at the Gewässerkundlicher Dienst Bayern.
    var url: URL?

    /// Who runs the station, for the detail sheet's source line.
    var operatorName: String {
        switch network {
        case "pegelonline": tr("PEGELONLINE, the federal waterways and shipping administration (WSV)")
        case "bafu": tr("Swiss Federal Office for the Environment (BAFU)")
        default: tr("Gewässerkundlicher Dienst Bayern (LfU)")
        }
    }

    var coordinate: Coordinate? {
        guard let lat, let lon else { return nil }
        return Coordinate(lat: lat, lon: lon)
    }
}

struct WaterReading: Codable, Hashable {
    let time: Date
    let celsius: Double
}

/// One day of the water forecast: the date as the backend writes it ("2026-10-27").
struct WaterDay: Codable, Hashable {
    let date: String
    let celsius: Double

    /// Midday of that day in the phone's time zone, so it sits inside the day anywhere nearby.
    var day: Date? {
        let parts = date.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return Calendar.current.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2], hour: 12))
    }
}

struct SunDay: Codable, Hashable {
    let sunrise: Date
    let sunset: Date
}

/// An official DWD warning: for the lake (strong wind or storm, shown by the
/// shore lights) or for the place (thunderstorm, gusts, frost, fog ...).
struct DWDWarning: Codable, Hashable, Identifiable {
    let kind: String
    let area: String
    let event: String
    /// "minor", "moderate", "severe" or "extreme", as DWD's levels 1 to 4.
    let severity: String
    let headline: String
    let description: String
    let instruction: String?
    let onset: Date?
    let expires: Date?
    /// A made-up warning for the screenshots, never from DWD.
    var sample: Bool? = nil
    /// The warning in English: DWD's own English text where it publishes one
    /// (official), else only the event and headline translated.
    var english: EnglishWarningText? = nil
    /// "dwd" or "geosphere"; missing from older backends, which had DWD only.
    var source: String? = nil
    /// The issuing service's page for this warning's place, by language ("de", "en");
    /// missing from older backends (backend/rowfrog/warning_links.py).
    var links: [String: String]? = nil

    var id: String { [kind, area, event, onset?.description ?? "", headline].joined(separator: "|") }
    var isDWD: Bool { (source ?? "dwd") == "dwd" }
    /// Short name of the service that issued it, for labels.
    var serviceShort: String { warningServiceShort(source) }
    var isLake: Bool { kind == "lake" }
    /// Frost, black ice, thaw, heat or cold: shown, but left out of the rowing
    /// light (backend/rowfrog/forecast.py, INFO_ONLY_WORDS).
    var isInfoOnly: Bool {
        !isLake && ["FROST", "GLÄTTE", "GLATT", "TAUWETTER", "HITZE", "KÄLTE", "UV"].contains { event.uppercased().contains($0) }
    }
    /// Frost or black ice: the jetty and the boat area can be slippery.
    var isSlippery: Bool {
        !isLake && ["FROST", "GLÄTTE", "GLATT"].contains { event.uppercased().contains($0) }
    }
}

struct EnglishWarningText: Codable, Hashable {
    let event: String
    let headline: String
    let description: String?
    let instruction: String?
    let official: Bool
}

struct Warnings: Codable, Hashable {
    /// "ok" when DWD was checked, "unavailable" when it could not be reached.
    let status: String
    /// DWD's lake warning area for this launch point, nil when the water is not covered.
    let lakeArea: String?
    var items: [DWDWarning]
    /// Whose weather warnings count for the place and whether they were checked;
    /// missing from older backends, which checked DWD for every club.
    var local: LocalWarnings? = nil
    /// Whether the DWD lake area has storm lights on the shore (not every one
    /// has, e.g. the Alster); missing from older backends, which assumed so.
    var shoreLights: Bool? = nil
    /// When those lights run: "apr-oct" or "all-year"; nil where unknown (and from older backends).
    var shoreLightsSeason: String? = nil
    /// When the warnings were checked; earlier than the forecast when the last
    /// check failed and the one before stands in (up to 3 h). Missing from older backends.
    var checkedAt: Date? = nil

    var checked: Bool { status == "ok" }
    /// When the warnings were checked, given the time the forecast file was made.
    func checkedTime(forecastAt generatedAt: Date) -> Date { checkedAt ?? generatedAt }
    /// True when the last check failed and an earlier one is shown: the card then says when that was.
    func isEarlierCheck(forecastAt generatedAt: Date) -> Bool {
        guard let checkedAt else { return false }
        return generatedAt.timeIntervalSince(checkedAt) > 5 * 60
    }
    /// False where the app reads no warning service for the place (Switzerland
    /// for now), so "no warning" must not be said.
    var localChecked: Bool { local?.checked ?? true }
    /// True while the place's warnings are DWD's (Germany, and older backends).
    var isDWD: Bool { (local?.source ?? "dwd") == "dwd" }
}

/// The weather service that warns for a place (DWD, GeoSphere Austria, MeteoSwiss).
struct LocalWarnings: Codable, Hashable {
    /// "dwd", "geosphere" or "meteoswiss"; missing from the first backends with `local`.
    var source: String? = nil
    let service: String?
    let url: String?
    let checked: Bool
}

/// "DWD", "GeoSphere" or "MeteoSwiss", for labels such as "GeoSphere warning: Wind".
func warningServiceShort(_ source: String?) -> String {
    switch source {
    case "geosphere": "GeoSphere"
    case "meteoswiss": "MeteoSwiss"
    default: "DWD"
    }
}

/// Which weather models a forecast comes from: the best local model for the
/// first hours, then longer-range ones (backend weather_models.py).
struct ForecastSource: Codable, Hashable {
    struct Part: Codable, Hashable {
        let model: String
        let provider: String
        let resolutionKm: Double
        let fromHour: Int
        let toHour: Int

        /// "DWD" from "Deutscher Wetterdienst (DWD)".
        var providerShort: String {
            guard let open = provider.lastIndex(of: "("), let close = provider.lastIndex(of: ")"), open < close else { return provider }
            return String(provider[provider.index(after: open)..<close])
        }
    }

    let region: String
    /// The model the user picked instead of the automatic choice (a hidden test).
    var picked: String? = nil
    let parts: [Part]
}

/// A weather model that can be picked instead of the automatic choice, for
/// the confirmed clubs only (a test behind the developer options).
struct ModelChoice: Codable, Hashable, Identifiable {
    let id: String
    let model: String
    let provider: String
    let resolutionKm: Double
    let hours: Int
    /// "ok" or "notAdvised".
    let advice: String
    let note: String

    var notAdvised: Bool { advice == "notAdvised" }
}

extension ClubForecast {
    /// Without a station: the newest satellite reading carried forward to
    /// today with the air temperatures, else the water worked out from the air
    /// temperatures of the last weeks (the backend's, or the ice model's).
    var estimatedWaterC: Double? {
        guard waterTemperature == nil else { return nil }
        if let waterEstimate { return waterEstimate.celsius }
        if let waterModelC { return waterModelC }
        guard let ice, ice.basis == "model" || ice.basis == "satellite" else { return nil }
        return ice.waterTemperatureC
    }

    /// The ice value for the top tile and the widgets, only when it matters:
    /// the estimate says more than open water, or the water is at or below the
    /// backend's open-water mark (3 °C), so the line never says "too warm for ice"
    /// (owner's pick A, 22 Nov 2026; was below 8 °C).
    var iceValue: String? {
        if let ice, ice.status != "unavailable", ice.status != "open" { return ice.title }
        if let c = waterTemperature?.celsius, c <= IceSeason.openWaterC { return ice.map(\.title) ?? tr("No data yet") }
        return nil
    }
}

/// Without a station: a satellite reading of the lake's surface temperature
/// carried forward to today with the daily air temperatures (backend water_estimate.py).
struct WaterEstimate: Codable, Hashable {
    let celsius: Double
    /// "satellite".
    let basis: String
    let reading: SatelliteWaterReading
}

struct SatelliteWaterReading: Codable, Hashable {
    /// "copernicus-lswt" (Sentinel-3, a 10-day mean) or "landsat" (one pass).
    let source: String
    /// "landsat-8" or "landsat-9"; none for Copernicus.
    var platform: String? = nil
    /// Local calendar day, "yyyy-MM-dd"; the middle of the period for Copernicus.
    let date: String
    /// The 10-day period of a Copernicus file, "yyyy-MM-dd".
    var from: String? = nil
    var to: String? = nil
    let celsius: Double

    /// "Landsat 9" or "Copernicus (Sentinel-3)".
    var satelliteName: String {
        if source == "landsat" {
            return platform.map { $0.replacingOccurrences(of: "landsat-", with: "Landsat ") } ?? "Landsat"
        }
        return tr("Copernicus (Sentinel-3)")
    }

    /// "Wed 9 Oct", or for Copernicus "1 Oct – 10 Oct".
    var when: String {
        let day: (String) -> String = { text in IceSatellite.parser.date(from: text).map { Format.day($0) } ?? text }
        if let from, let to { return day(from) + " – " + day(to) }
        return day(date)
    }
}

/// A run of the weather model: when it started computing and when its
/// forecast was ready on Open-Meteo, which the server then loads.
struct WeatherRun: Codable, Hashable {
    /// One model run behind part of the forecast (the DWD ladder: ICON-D2-RUC, ICON-D2, ICON-EU, ICON global).
    struct Part: Codable, Hashable {
        let model: String
        let started: Date
        /// When DWD published the run; nil when the server did not know it.
        var available: Date? = nil
        /// The hours it gives, counted from the hour the file was built in.
        let fromHour: Int
        let toHour: Int
    }

    let model: String
    let started: Date
    /// When the run was ready: on DWD for the ladder, on Open-Meteo otherwise; nil when unknown.
    var available: Date? = nil
    /// Ladder clubs only: every model run with the hours it gives (decision 0135).
    var runs: [Part]? = nil

    /// The runs for the update sheet: the ladder's list, else this run alone.
    var parts: [Part] {
        runs ?? [Part(model: model, started: started, available: available, fromHour: 0, toHour: 0)]
    }
}

struct ClubForecast: Codable, Hashable {
    let clubId: String
    let lakeId: String
    /// A var only for the widget gallery's night and afternoon hooks (`-RWWidgetNight YES`, `-RWWidgetAfternoon YES`).
    var generatedAt: Date
    let waterTemperature: WaterTemperature?
    /// Missing from older backends.
    var warnings: Warnings? = nil
    /// Missing from older backends.
    var ice: IceEstimate? = nil
    /// River clubs only: the gauge's level and the current, for the Current tile
    /// that takes the ice tile's place. Missing on lakes and from older backends.
    var river: RiverConditions? = nil
    /// Lakes lowered on purpose (Forggensee): the level at the lake's gauge; while
    /// lowered, the Water level tile takes the ice tile's place. Missing elsewhere.
    var waterLevel: LakeLevel? = nil
    let attribution: [String]
    /// Missing from older backends.
    var forecastSource: ForecastSource? = nil
    /// Other models this club's forecast can come from; empty for most clubs.
    var modelChoices: [ModelChoice]? = nil
    let daylight: [SunDay]?
    var hours: [ForecastHour]
    /// Yesterday and the next 7 days, for the charts behind the conditions tiles.
    var outlook: [ForecastHour]? = nil
    /// DWD's rain radar at the launch point for the widget, for the clubs people use.
    var radar: RainRadar? = nil
    /// How often the backend renews this club; missing without the usage counter.
    var refresh: Refresh? = nil
    /// The weather model run the forecast comes from; missing from older backends
    /// and when the server could not ask Open-Meteo.
    var weatherRun: WeatherRun? = nil
    /// When the weather in this file came from Open-Meteo; missing from older backends.
    /// The file is written every 30 minutes, the weather only when a new model run is due.
    var weatherAt: Date? = nil

    /// Without a station, for lakes the satellites see; missing from older backends.
    var waterEstimate: WaterEstimate? = nil
    /// Without a station or a recent satellite reading: worked out from the air
    /// temperatures alone, all year; missing from older backends.
    var waterModelC: Double? = nil
    /// Today's water carried on with the forecast air, one value per day (lakes
    /// only); missing from older backends.
    var waterForecast: [WaterDay]? = nil

    /// The forecast water for the day of `date`, nil past the forecast.
    func waterForecastC(on date: Date) -> Double? {
        waterForecast?.first { $0.day.map { Calendar.current.isDate($0, inSameDayAs: date) } ?? false }?.celsius
    }

    /// The model behind an hour when it is coarser than the one the forecast starts with:
    /// ICON-EU for the rest of the night after the 48 hours (owner's option B, 12 Nov 2026).
    /// nil for the hours of the first model, and without a source line.
    func coarserModel(for hour: ForecastHour) -> ForecastSource.Part? {
        guard let parts = forecastSource?.parts, let first = parts.first else { return nil }
        // The backend counts the source line's hours from the hour it built the forecast in.
        let start = Calendar(identifier: .gregorian).dateInterval(of: .hour, for: generatedAt)?.start ?? generatedAt
        let index = Int((hour.time.timeIntervalSince(start) / 3600).rounded(.down))
        guard let part = parts.dropFirst().first(where: { $0.fromHour <= index && index < $0.toHour }) else { return nil }
        return part.resolutionKm > first.resolutionKm ? part : nil
    }

    /// The backend publishes every half hour; after this the forecast counts as out of date.
    static let staleAfter: TimeInterval = 3 * 3600

    /// The weather of a club people use comes with each model run, every 3 hours; after this it
    /// counts as out of date even in a newly written file. From 30 Nov to 2 Dec 2026 Open-Meteo's
    /// run list stood still, no weather loaded, and the files still looked current.
    static let weatherStaleAfter: TimeInterval = 6 * 3600
    /// Clubs nobody opened lately get their weather every 12 hours.
    static let slowWeatherStaleAfter: TimeInterval = 15 * 3600

    /// When the shown data is from: the weather's time when it is older than the file.
    var dataTime: Date { min(generatedAt, weatherAt ?? generatedAt) }

    /// True when the forecast is older than `staleAfter` at `date`, or its weather older than
    /// `weatherStaleAfter`: the app then warns and shows grey instead of green.
    /// `-RWStaleForecast YES` makes every forecast out of date, for screenshots.
    func isStale(at date: Date = .now) -> Bool {
        if UserDefaults.standard.bool(forKey: DefaultsKey.staleForecast) || date.timeIntervalSince(generatedAt) > Self.staleAfter {
            return true
        }
        guard let weatherAt else { return false }
        return date.timeIntervalSince(weatherAt) > (isSlowRefresh ? Self.slowWeatherStaleAfter : Self.weatherStaleAfter)
    }

    /// True for a club nobody opened lately: its file comes every 6 hours and
    /// its weather every 12 until the next half-hourly run takes it up.
    /// `-RWSlowRefresh YES` shows it on every club, for screenshots.
    var isSlowRefresh: Bool {
        UserDefaults.standard.bool(forKey: DefaultsKey.slowRefresh) || refresh?.used == false
    }

    /// How much the pressure changes from this hour to `hours` later, in hPa.
    func pressureChange(after hour: ForecastHour, hours: Int = 3) -> Double? {
        guard let i = self.hours.firstIndex(where: { $0.time == hour.time }), i + hours < self.hours.count,
            let now = hour.pressureHpa, let later = self.hours[i + hours].pressureHpa
        else { return nil }
        return later - now
    }

    /// The forecast hour as it stands at `date`. The hour's daylight light is the strictest
    /// of its minutes, so it is replaced by the light of this minute (DaylightRule): green,
    /// amber in the last hour before sunset ("sunset_soon"), red with the sun down.
    func current(at date: Date = .now) -> ForecastHour? {
        // An older forecast still starts hours ago: take the hour `date` falls in.
        guard let first = hours.last(where: { $0.time <= date }) ?? hours.first else { return nil }
        guard let days = daylight, !days.isEmpty,
            first.reasons.contains(where: { DaylightRule.reasonNames.contains($0.condition) })
        else { return first }
        var reasons = first.reasons.filter { !DaylightRule.reasonNames.contains($0.condition) }
        let light = DaylightRule.light(at: date, days: days)
        switch light {
        case .red: reasons.append(Reason(condition: "daylight", light: .red))
        case .amber: reasons.append(Reason(condition: "sunset_soon", light: .amber))
        case .green: break
        }
        return first.with(reasons: reasons.ordered(), sunUp: light != .red)
    }

    /// A reason's sentence for `hour`. The daylight's say when inside the hour the light
    /// changes. "Now" in the last hour says only to be back by sunset, on one line: the
    /// count down is at the sun itself, on the sun line or the Sunset tile (owner's pick E,
    /// 20 Nov 2026).
    func explanation(_ reason: Reason, in hour: ForecastHour, now: Date = .now) -> String {
        if let both = hour.nearbyWithLaunchPoint(reason) { return both }
        guard DaylightRule.reasonNames.contains(reason.condition), let days = daylight, !days.isEmpty else { return reason.explanation }
        if reason.condition == "sunset_soon" { return tr("Be back ashore by sunset.") }
        let parts = DaylightRule.parts(from: hour.time, days: days)
        if parts.count > 1 {
            // The light from the change on is the one the 48-hour table shows: never better than
            // the hour's own weather, and at the hour's end held to the next hour's (pick B), so
            // the line never says "good to row" above a red table (decision 0121).
            let floor = DaylightRule.weather(hour)
            let next = DaylightRule.weather(hours.first { $0.time == hour.time.addingTimeInterval(3600) })
            return parts.dropFirst().map { part -> String in
                let shown = Swift.max(part.light, floor, part.to >= hour.time.addingTimeInterval(3600) ? next : .green)
                switch part.light {
                case .green:
                    switch shown {
                    case .green: return tr("Sunrise at %@: good to row from then.", Format.time(part.from))
                    case .amber: return tr("Sunrise at %@: row with care from then.", Format.time(part.from))
                    case .red: return tr("Sunrise at %@, but stay ashore after it too.", Format.time(part.from))
                    }
                case .red: return tr("Sunset at %@: stay ashore from then.", Format.time(part.from))
                case .amber:
                    let set = part.from.addingTimeInterval(DaylightRule.sunsetWindow)
                    if shown == .red { return tr("Sunset at %@: back ashore by then.", Format.time(set)) }
                    return tr("Sunset at %@: row with care from %@.", Format.time(set), Format.time(part.from))
                }
            }.joined(separator: " ")
        }
        if parts.first?.light == .amber, let set = days.map(\.sunset).sorted().first(where: { $0 > hour.time }) {
            return tr("Sunset at %@: back ashore by then.", Format.time(set))
        }
        return reason.explanation
    }

    /// Where the sun stands at `date`: up until sunset, or down until the next sunrise.
    func sunState(at date: Date) -> SunState? {
        guard let days = daylight?.sorted(by: { $0.sunrise < $1.sunrise }) else { return nil }
        if let today = days.first(where: { $0.sunrise <= date && date < $0.sunset }) {
            return .up(sunrise: today.sunrise, sunset: today.sunset)
        }
        if let next = days.first(where: { $0.sunrise > date }) {
            return .down(nextSunrise: next.sunrise, nextSunset: next.sunset)
        }
        return nil
    }
}

/// The backend's ice estimate for the lake, from frost and water temperature
/// (see backend/rowfrog/ice.py). It never says ice is safe to walk on.
struct IceEstimate: Codable, Hashable {
    /// "open", "edges" (thin ice at the shore possible), "forming", "frozen",
    /// "drift_ice" (rivers) or "unavailable".
    let status: String
    let light: Light?
    var thicknessCm: Double? = nil
    /// Measured where the lake has a station, else modelled.
    var waterTemperatureC: Double? = nil
    /// "season" (no ice this month), "measured" (the water is too warm),
    /// "satellite" (the satellite picture corrected the model) or "model".
    var basis: String? = nil
    var days: [IceDay]? = nil
    /// The latest satellite picture that saw the lake (larger lakes only).
    var satellite: IceSatellite? = nil

    var title: String {
        switch status {
        case "open": tr("No ice")
        case "edges": tr("Shore ice possible")
        case "forming": tr("Ice forming")
        case "frozen": tr("Ice cover likely")
        case "drift_ice": tr("Drift ice possible")
        default: tr("No data")
        }
    }

    /// One line on how the estimate was made.
    var detail: String {
        if let cm = thicknessCm, cm > 0 {
            return tr("About %@ cm, estimated", Format.number(cm))
        }
        if let satellite, basis == "satellite" || basis == "model" {
            return satellite.summary
        }
        switch basis {
        case "season": return tr("No ice this time of year")
        case "measured": return tr("Water %@, too warm for ice", Format.temperature(waterTemperatureC, digits: 1))
        case "model": return status == "edges" ? tr("Bays and harbours first") : tr("Estimated from frost")
        default: return tr("Check the lake yourself")
        }
    }
}

/// The months the backend works out ice for (ICE_MONTHS in backend/rowfrog/ice.py).
enum IceSeason {
    static let months: Set<Int> = [11, 12, 1, 2, 3, 4]
    /// Measured water above this is open water (OPEN_WATER_C in backend/rowfrog/ice.py).
    static let openWaterC = 3.0

    /// Out of season: the backend said so, or sent nothing in a month without ice.
    static func isOff(_ ice: IceEstimate?, at date: Date = .now) -> Bool {
        if let ice, ice.status != "unavailable" { return ice.basis == "season" }
        return !months.contains(Calendar.current.component(.month, from: date))
    }
}

/// Copernicus Lake Ice Extent: what a cloud-free satellite pass saw of the lake.
struct IceSatellite: Codable, Hashable {
    /// Local calendar day, "yyyy-MM-dd".
    let date: String
    /// Share of the lake that was seen (not under cloud), 0...1.
    let seenShare: Double
    /// Share of the seen part that was ice, 0...1.
    let iceShare: Double

    /// "Satellite, Today: open water" or "Satellite, Mon 20 Jan: 60 % ice".
    var summary: String {
        let day = Self.parser.date(from: date).map { Format.day($0) } ?? date
        if iceShare < 0.1 { return tr("Satellite, %@: open water", day) }
        return tr("Satellite, %@: %@ %% ice", day, Format.number(iceShare * 100))
    }

    static let parser: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()
}

struct IceDay: Codable, Hashable {
    /// Local calendar day, "yyyy-MM-dd".
    let date: String
    let status: String
    var thicknessCm: Double? = nil
}

enum SunState: Hashable {
    case up(sunrise: Date, sunset: Date)
    case down(nextSunrise: Date, nextSunset: Date)
}

/// Rain at the launch point from DWD's radar: now and DWD's nowcast for the
/// next two hours. The app reads it from DWD every 5 minutes while a club page
/// is open (RadarClient); the backend adds it to the forecast files of the
/// clubs people use every 30 minutes, for the widget's radar line.
/// Source: WMS layer dwd:Niederschlagsradar (RV product, 1 km), read at the
/// launch point with GetFeatureInfo; no rain comes back as a tiny negative value.
struct RadarStep: Codable, Hashable {
    let time: Date
    let mmPerHour: Double
}

/// The backend renews the clubs people opened in the last 7 days every half
/// hour (weather after every model run, 3 hours), the others less often.
struct Refresh: Codable, Hashable {
    let used: Bool
    let fileEveryHours: Double
    let weatherEveryHours: Double
}

struct RainRadar: Codable, Hashable {
    /// The radar picture the nowcast starts from.
    let reference: Date
    /// Now and every 15 minutes up to two hours ahead.
    let steps: [RadarStep]

    static let rainFrom = 0.1  // mm/h; less is noise or drizzle that does not count

    var rainingNow: Bool { (steps.first?.mmPerHour ?? 0) >= Self.rainFrom }
    var firstRain: RadarStep? { steps.first { $0.mmPerHour >= Self.rainFrom } }
    var dryAgain: RadarStep? {
        guard rainingNow else { return nil }
        return steps.first { $0.mmPerHour < Self.rainFrom }
    }
    var peak: Double { steps.map(\.mmPerHour).max() ?? 0 }
    /// What falls right now, e.g. "Light rain"; nil while dry.
    var rainNow: String? { rainingNow ? Self.intensity(steps.first?.mmPerHour ?? 0) : nil }
    /// Where the nowcast ends, two hours ahead.
    var end: Date { steps.last?.time ?? reference }

    /// The steps from `date` on, for the widget's later entries; none once
    /// fewer than 30 minutes of the nowcast are left.
    func ahead(of date: Date) -> RainRadar? {
        let left = steps.filter { $0.time > date.addingTimeInterval(-7.5 * 60) }
        guard left.count >= 3 else { return nil }
        return RainRadar(reference: reference, steps: left)
    }

    /// One line, e.g. "Light rain from 21:30".
    var summary: String {
        guard let first = firstRain else { return tr("No rain in the next 2 hours") }
        if rainingNow {
            if let dry = dryAgain { return tr("%@ now, dry from %@", Self.intensity(peak), Format.time(dry.time)) }
            return tr("%@ for the next 2 hours", Self.intensity(peak))
        }
        return tr("%@ from %@", Self.intensity(peak), Format.time(first.time))
    }

    static func intensity(_ mmPerHour: Double) -> String {
        switch mmPerHour {
        case ..<2.5: tr("Light rain")
        case ..<10: tr("Rain")
        default: tr("Heavy rain")
        }
    }
}
