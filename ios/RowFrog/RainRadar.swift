import MapKit
import SwiftUI
import TipKit

/// Reads DWD's radar at the launch point for the rain radar card (see
/// `RainRadar` in Models.swift). The app asks DWD directly (open data, no
/// account), so the radar is as fresh as DWD's 5-minute updates whatever
/// hosts the backend.
struct RadarClient {
    /// Made once: a new ISO 8601 formatter for every radar request and answer cost time for nothing (review of 29 Nov 2026).
    /// Thread safe; UTC with whole seconds, the default.
    static let isoTime = ISO8601DateFormatter()

    static let wms = URL(string: "https://maps.dwd.de/geoserver/dwd/wms")!
    /// DWD's RV value at a point is the rain of the 5 minutes up to its time, in mm
    /// (the layer's description says mm/h, but only its map colours are per hour;
    /// checked 6 Dec 2026 against DWD's hourly RS product). Times 12 is mm per hour.
    static let perHour = 60.0 / 5
    /// A reading that has not answered within 20 seconds counts as failed, so the
    /// rain tile says so instead of waiting a minute. DWD usually answers in one or
    /// two, but on some evenings its server takes over 10 (11 Nov 2026: the first
    /// reading timed out at 10 s on both the owner's iPhone and iPad).
    static let session: URLSession = {
        let config = URLSessionConfiguration.default
        config.timeoutIntervalForRequest = 20
        config.timeoutIntervalForResource = 20
        return URLSession(configuration: config)
    }()
    var session: URLSession = Self.session

    func load(lat: Double, lon: Double) async throws -> RainRadar {
        let now = try await reading(lat: lat, lon: lon, time: nil)
        let reference = now.reference
        let steps = try await withThrowingTaskGroup(of: RadarStep.self) { group in
            for minutes in stride(from: 0, through: 120, by: 15) {
                let time = reference.addingTimeInterval(Double(minutes) * 60)
                group.addTask { try await reading(lat: lat, lon: lon, time: time).step }
            }
            var steps: [RadarStep] = []
            for try await step in group { steps.append(step) }
            return steps.sorted { $0.time < $1.time }
        }
        return RainRadar(reference: reference, steps: steps)
    }

    private func reading(lat: Double, lon: Double, time: Date?) async throws -> (step: RadarStep, reference: Date) {
        let d = 0.01
        var components = URLComponents(url: Self.wms, resolvingAgainstBaseURL: false)!
        components.queryItems = [
            .init(name: "SERVICE", value: "WMS"),
            .init(name: "VERSION", value: "1.3.0"),
            .init(name: "REQUEST", value: "GetFeatureInfo"),
            .init(name: "LAYERS", value: "dwd:Niederschlagsradar"),
            .init(name: "QUERY_LAYERS", value: "dwd:Niederschlagsradar"),
            .init(name: "CRS", value: "EPSG:4326"),
            // WMS 1.3.0 with EPSG:4326 takes latitude first.
            .init(name: "BBOX", value: "\(lat - d),\(lon - d),\(lat + d),\(lon + d)"),
            .init(name: "WIDTH", value: "101"),
            .init(name: "HEIGHT", value: "101"),
            .init(name: "I", value: "50"),
            .init(name: "J", value: "50"),
            .init(name: "INFO_FORMAT", value: "application/json"),
        ]
        if let time {
            components.queryItems?.append(.init(name: "TIME", value: RadarClient.isoTime.string(from: time)))
        }
        let (data, response) = try await session.data(from: components.url!)
        if let http = response as? HTTPURLResponse, !(200..<300).contains(http.statusCode) {
            throw URLError(.badServerResponse)
        }
        return try Self.reading(from: data)
    }

    /// One GetFeatureInfo answer as a step in mm per hour, and the radar picture it belongs to.
    static func reading(from data: Data) throws -> (step: RadarStep, reference: Date) {
        guard let props = try JSONDecoder().decode(FeatureInfo.self, from: data).features.first?.properties,
            let at = RadarClient.isoTime.date(from: props.time),
            let reference = RadarClient.isoTime.date(from: props.reference)
        else {
            throw URLError(.cannotParseResponse)
        }
        return (RadarStep(time: at, mmPerHour: max(0, props.value ?? 0) * perHour), reference)
    }

    private struct FeatureInfo: Decodable {
        struct Feature: Decodable { let properties: Properties }
        struct Properties: Decodable {
            let value: Double?
            let time: String
            let reference: String

            enum CodingKeys: String, CodingKey {
                case value = "RV_ANALYSIS"
                case time = "TIME"
                case reference = "REFERENCE_TIME"
            }
        }
        let features: [Feature]
    }
}

/// DWD's radar at each launch point, read once for everything on a club page
/// that shows it: the rain tile, the top tile's rain value, the hour view and
/// the radar card (when switched on). A page swiped back to, or a view opened
/// over it, shows the last reading without asking DWD again (10 requests a time).
@Observable
@MainActor
final class RadarStore {
    static let shared = RadarStore()
    /// DWD's 5 minutes; 15 in Low Power Mode and when saving data.
    static var refresh: TimeInterval { PowerState.shared.lowPower || DataSaver.shared.saving ? 900 : 300 }

    /// Each launch point's radar: the last reading and when it came, whether a
    /// read is running (the rain tile shows a waiting symbol meanwhile) and the
    /// failed reads in a row, one state at a time (Loadable).
    private(set) var states: [Coordinate: Loadable<RainRadar, RadarFailure>] = [:]

    /// After a failed read: again after 30 seconds, 1 minute and 2 minutes, then at the usual pace.
    static let retries: [TimeInterval] = [30, 60, 120]
    /// A pull-down skips the radar when it was read this recently.
    static let pullGap: TimeInterval = 60

    func radar(at point: Coordinate) -> RainRadar? { states[point]?.value }

    /// The radar at `point` could not be read and there is no reading still worth showing.
    func failed(_ point: Coordinate) -> Bool {
        guard let failure = states[point]?.failure else { return false }
        return states[point]?.value?.ahead(of: failure.at) == nil
    }

    /// The wait before the next try after `count` failed reads in a row.
    static func retryDelay(after count: Int) -> TimeInterval {
        count >= 1 && count <= retries.count ? min(retries[count - 1], refresh) : refresh
    }

    /// Keeps the reading at `point` fresh for as long as the calling task runs.
    func follow(_ point: Coordinate) async {
        // Screenshot hook: `-RWSampleRadar YES` puts made-up rain on the radar from
        // 30 minutes on, to show the rain tile while DWD's radar is dry.
        if UserDefaults.standard.bool(forKey: DefaultsKey.sampleRadar) {
            let now = RadarWindow.base(nil)
            let values = [0, 0, 0.6, 1.8, 3.2, 1.1, 0, 0, 0]
            states[point] = .loaded(
                RainRadar(
                    reference: now,
                    steps: values.enumerated().map {
                        RadarStep(time: now.addingTimeInterval(Double($0.offset) * 900), mmPerHour: $0.element)
                    }))
            return
        }
        // Screenshot hook: `-RWRadarLoading YES` keeps waiting for DWD's answer.
        if UserDefaults.standard.bool(forKey: DefaultsKey.radarLoading) {
            states[point] = .loading(lastFailure: nil)
            return
        }
        // Screenshot hook: `-RWRadarFailed YES` acts as if DWD did not answer.
        if UserDefaults.standard.bool(forKey: DefaultsKey.radarFailed) {
            states[point] = .failed(RadarFailure(inRow: 1, at: .now))
            return
        }
        while !Task.isCancelled {
            // Back within 5 minutes: no new requests until the 5 minutes are up.
            if let at = states[point]?.loadedAt, Date.now.timeIntervalSince(at) < Self.refresh {
                try? await Task.sleep(for: .seconds(Self.refresh - Date.now.timeIntervalSince(at)))
                continue
            }
            // Another view of the same page (or a pull-down) is reading it already.
            if isLoading(point) {
                try? await Task.sleep(for: .seconds(2))
                continue
            }
            if await read(point) { continue }
            if Task.isCancelled { return }
            try? await Task.sleep(for: .seconds(Self.retryDelay(after: states[point]?.failure?.inRow ?? 1)))
        }
    }

    /// Pull-down on a club page: reads the radar again unless it was read
    /// less than a minute ago (DWD makes a new picture every 5 minutes).
    func reload(_ point: Coordinate) async {
        if [DefaultsKey.sampleRadar, DefaultsKey.radarFailed, DefaultsKey.radarLoading].contains(where: UserDefaults.standard.bool(forKey:)) { return }
        if !failed(point), let at = states[point]?.loadedAt, Date.now.timeIntervalSince(at) < Self.pullGap { return }
        while isLoading(point) {
            try? await Task.sleep(for: .milliseconds(250))
            if Task.isCancelled { return }
        }
        if let at = states[point]?.loadedAt, Date.now.timeIntervalSince(at) < Self.pullGap { return }
        await read(point)
    }

    /// One read of DWD's radar at `point`; true when it worked.
    @discardableResult
    private func read(_ point: Coordinate) async -> Bool {
        states[point] = .started(from: states[point])
        do {
            let radar = try await RadarClient().load(lat: point.lat, lon: point.lon)
            states[point] = .loaded(radar)
            return true
        } catch {
            if Task.isCancelled {
                states[point] = states[point]?.calledOff()
                return false
            }
            // No reading, or one too old to show: the rain tile says the radar is missing (failed(_:)).
            let inRow = (states[point]?.failure?.inRow ?? 0) + 1
            states[point] = .started(from: states[point]).failing(with: RadarFailure(inRow: inRow, at: .now))
            return false
        }
    }

    private func isLoading(_ point: Coordinate) -> Bool { states[point]?.isLoading ?? false }

    /// Why there is no radar to show at `point`: still being read, or it could
    /// not be read. Nil while a reading is there (or the page never asked).
    func status(at point: Coordinate) -> RadarStatus? {
        if states[point]?.value?.ahead(of: .now) != nil { return nil }
        if isLoading(point) { return .loading }
        return failed(point) ? .missing : nil
    }
}

/// Why the radar at a launch point is not fresh: how many reads failed in a
/// row (for the quicker retries) and when the last one did.
struct RadarFailure: Equatable {
    var inRow: Int
    var at: Date
}

/// Follows DWD's radar at a launch point while its page is in front and the
/// app is open. A swiping TabView keeps the pages beside it alive too, and
/// they wait, showing what was loaded last.
private struct FollowsRadar: ViewModifier {
    let point: Coordinate
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.isCurrentPage) private var isCurrentPage

    func body(content: Content) -> some View {
        content.task(id: [point.lat, point.lon, scenePhase == .active && isCurrentPage ? 1 : 0]) {
            guard scenePhase == .active, isCurrentPage else { return }
            await RadarStore.shared.follow(point)
        }
    }
}

extension View {
    func followsRadar(_ point: Coordinate) -> some View { modifier(FollowsRadar(point: point)) }
}

/// The radar map's frames: from an hour ago to DWD's nowcast two hours ahead.
@MainActor
enum RadarWindow {
    /// The latest radar picture's time when not known yet: now, to 5 minutes.
    static func base(_ reference: Date?) -> Date {
        reference ?? Date(timeIntervalSince1970: (Date.now.timeIntervalSince1970 / 300).rounded(.down) * 300)
    }

    /// Every `step` minutes; 30 when saving data.
    static func frames(reference: Date? = nil, step: Int) -> [Date] {
        let base = base(reference)
        return stride(from: -60, through: 120, by: step).map { base.addingTimeInterval(Double($0) * 60) }
    }

    static var step: Int { DataSaver.shared.saving ? 30 : 15 }

    /// Whether the radar has a picture for `date`.
    static func covers(_ date: Date) -> Bool {
        (-3600.0...7200).contains(date.timeIntervalSinceNow)
    }

    /// The frame nearest `date`, while the radar covers it.
    static func nearest(_ date: Date, in frames: [Date]) -> Date? {
        guard covers(date) else { return nil }
        return frames.min { abs($0.timeIntervalSince(date)) < abs($1.timeIntervalSince(date)) }
    }
}

/// The rain radar card: a one-line summary and a bar per 15 minutes. A tap
/// opens the radar map. Off by default: the rain tile in Current conditions
/// shows the radar; "Arrange this page" switches the card on.
struct RainRadarCard: View {
    let point: Coordinate
    var clubID: String?
    @State private var showingMap = UserDefaults.standard.bool(forKey: DefaultsKey.openRadarMap)
    private var store: RadarStore { .shared }

    var body: some View {
        let radar = store.radar(at: point)
        Button {
            showingMap = true
        } label: {
            Card(title: tr("Rain radar"), symbol: "umbrella") {
                if let radar {
                    HStack {
                        Text(radar.summary).font(.headline)
                        Spacer(minLength: 0)
                        Label(tr("Map"), systemImage: "chevron.right")
                            .labelStyle(TrailingIcon())
                            .font(.caption.weight(.semibold))
                            .foregroundStyle(.tint)
                    }
                    bars(radar)
                    Text(tr("Radar: Deutscher Wetterdienst (DWD), CC BY 4.0"))
                        .font(.caption2)
                        .foregroundStyle(.secondary)
                } else if store.failed(point) {
                    Text(tr("Radar not available right now")).foregroundStyle(.secondary)
                } else {
                    ProgressView()
                }
            }
        }
        .buttonStyle(.plain)
        .accessibilityHint(tr("Opens the rain radar map"))
        .fullScreenCover(isPresented: $showingMap) {
            RadarMapScreen(point: point, clubID: clubID, reference: radar?.reference, step: RadarWindow.step)
                .diagnosisNamed("radar map")
        }
        .onChange(of: showingMap) { if showingMap { RainRadarTip().invalidate(reason: .actionPerformed) } }
    }

    private func bars(_ radar: RainRadar) -> some View {
        VStack(spacing: 4) {
            HStack(alignment: .bottom, spacing: 4) {
                ForEach(radar.steps, id: \.self) { step in
                    RoundedRectangle(cornerRadius: 2)
                        .fill(step.mmPerHour >= RainRadar.rainFrom ? Color.blue : Color.secondary.opacity(0.25))
                        .frame(height: 4 + 36 * min(step.mmPerHour / 10, 1))
                        .frame(maxWidth: .infinity)
                        .accessibilityLabel("\(Format.time(step.time)): \(Format.rain(step.mmPerHour))")
                }
            }
            .frame(height: 40, alignment: .bottom)
            HStack {
                Text(tr("Now"))
                Spacer()
                Text("+1 h")
                Spacer()
                Text("+2 h")
            }
            .font(.caption2)
            .foregroundStyle(.secondary)
        }
    }
}

private struct TrailingIcon: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 3) {
            configuration.title
            configuration.icon
        }
    }
}

/// The rain radar as a map around the club: DWD's radar pictures from an
/// hour ago to DWD's nowcast two hours ahead, every 15 minutes, with a
/// slider, a play button and a loop switch. Every picture is loaded first,
/// as one image of the region around the club, so playing never waits for
/// map tiles and the picture never drops out between steps.
struct RadarMapScreen: View {
    let point: Coordinate
    let clubID: String?
    /// The radar picture the nowcast starts from; now (to 5 minutes) when not known yet.
    let reference: Date?
    @Environment(\.dismiss) private var dismiss
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @State private var index: Int
    @State private var playing = false
    @State private var loader: RadarFrames
    @State private var showingLegend = false
    @AppStorage(DefaultsKey.radarLoop) private var loops = true
    private let frames: [Date]
    /// Rounds played with repeat on, about half a minute.
    private static let rounds = 3
    /// The frame for the latest radar picture.
    private let nowIndex: Int

    /// `step`: minutes between pictures; 30 when saving data (7 pictures instead of 13).
    /// The controls' height, so the map's legal link stays above them.
    @State private var controlsHeight: CGFloat = 0

    init(point: Coordinate, clubID: String? = nil, reference: Date?, step: Int = 15) {
        self.point = point
        self.clubID = clubID
        self.reference = reference
        let frames = RadarWindow.frames(reference: reference, step: step)
        self.frames = frames
        nowIndex = 60 / step
        _index = State(initialValue: 60 / step)
        _loader = State(initialValue: RadarFrames(point: point, times: frames, nowIndex: 60 / step))
    }

    // The panels and buttons over the map stop growing at the largest standard
    // text size: larger, they covered the map and their lines broke apart.
    var body: some View { screen.dynamicTypeSize(...DynamicTypeSize.xxxLarge) }

    @ViewBuilder
    private var screen: some View {
        NavigationStack {
            ZStack(alignment: .bottom) {
                RadarMapView(
                    point: point, clubID: clubID, region: loader.region, image: loader.images[frames[index]],
                    bottomInset: controlsHeight
                )
                // To every edge with floating buttons, as the lake view and the weather maps
                // (MapTopBar): a navigation bar left a dark band at the top (owner, 13 Nov 2026).
                .ignoresSafeArea()
                controls
                    .onGeometryChange(for: CGFloat.self) {
                        $0.size.height
                    } action: {
                        controlsHeight = $0
                    }
            }
            .overlay(alignment: .top) {
                MapTopBar(title: tr("Rain radar"), close: { dismiss() })
            }
            .toolbar(.hidden, for: .navigationBar)
            .sheet(isPresented: $showingLegend) { RadarLegendSheet() }
            .task { await loader.load() }
            // Starts playing on its own once every picture is there, except in Low
            // Power Mode and with Reduce Motion on: then the play button starts it.
            .onChange(of: loader.complete) { _, complete in
                if complete, !PowerState.shared.lowPower, !reduceMotion { playing = true }
            }
            .task(id: playing) {
                guard playing else { return }
                if index == frames.count - 1 { index = 0 }
                // Repeating stops after a few rounds, back on the latest picture;
                // the play button starts it again.
                var rounds = 0
                while playing, !Task.isCancelled {
                    // A little longer on the latest picture and at the end, so they can be read.
                    try? await Task.sleep(for: .milliseconds(index == nowIndex || index == frames.count - 1 ? 1400 : 600))
                    guard playing, !Task.isCancelled else { return }
                    if index < frames.count - 1 {
                        index += 1
                    } else if loops, rounds < Self.rounds - 1 {
                        rounds += 1
                        index = 0
                    } else {
                        playing = false
                        index = nowIndex
                    }
                }
            }
        }
    }

    private var controls: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(Format.time(frames[index])).font(.headline.monospacedDigit())
                Text(index < nowIndex ? tr("radar") : index == nowIndex ? tr("latest radar picture") : tr("forecast"))
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                Spacer()
                if !loader.complete {
                    ProgressView(value: Double(loader.images.count), total: Double(frames.count))
                        .frame(width: 60)
                        .accessibilityLabel(tr("Loading the radar pictures"))
                }
                Button {
                    showingLegend = true
                } label: {
                    Image(systemName: "info.circle")
                }
                .accessibilityLabel(tr("What the colours mean"))
            }
            RadarColourBar()
            HStack(spacing: 12) {
                Button {
                    playing.toggle()
                } label: {
                    Image(systemName: playing ? "pause.fill" : "play.fill").font(.title3)
                }
                .accessibilityLabel(playing ? tr("Pause") : tr("Play"))
                Slider(
                    value: Binding(
                        get: { Double(index) },
                        set: {
                            index = Int($0.rounded())
                            playing = false
                        }),
                    in: 0...Double(frames.count - 1), step: 1)
                Button {
                    loops.toggle()
                } label: {
                    Image(systemName: "repeat")
                        .font(.body.weight(.semibold))
                        .foregroundStyle(loops ? Color.accentColor : .secondary)
                        .padding(6)
                        .background(loops ? Color.accentColor.opacity(0.18) : .clear, in: RoundedRectangle(cornerRadius: 8))
                }
                .accessibilityLabel(tr("Play 3 times"))
                .accessibilityAddTraits(loops ? .isSelected : [])
            }
            HStack {
                Text("−1 h")
                Spacer()
                Text(tr("Now"))
                Spacer()
                Text("+1 h")
                Spacer()
                Text("+2 h")
            }
            .font(.caption2)
            .foregroundStyle(.secondary)
            if loader.failedCount > 0, loader.done {
                Text(tr("%@ of %@ pictures could not be loaded.", "\(loader.failedCount)", "\(frames.count)"))
                    .font(.caption2)
                    .foregroundStyle(.orange)
            }
            Text(tr("Radar: Deutscher Wetterdienst (DWD), CC BY 4.0"))
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .padding()
        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 16))
        .padding()
    }
}

/// One colour of DWD's radar layer and the rain it stands for, in mm per hour.
struct RadarColour {
    let hex: UInt32
    let from: Double
    let to: Double?

    var color: Color {
        Color(red: Double(hex >> 16 & 0xFF) / 255, green: Double(hex >> 8 & 0xFF) / 255, blue: Double(hex & 0xFF) / 255)
    }

    /// "0.4–1 mm/h", "≥ 150 mm/h".
    var range: String {
        let n = Self.number
        guard let to else { return "≥ \(n(from)) mm/h" }
        return "\(n(from))–\(n(to)) mm/h"
    }

    /// "0,1", "7,5", "10": a decimal only where there is one.
    static func number(_ v: Double) -> String {
        Format.number(v, digits: v.rounded() == v ? 0 : 1)
    }
}

/// The colours of DWD's layer dwd:Niederschlagsradar, as its legend gives them
/// (GetLegendGraphic, checked with scripts/radar_probe.py on 25 Oct 2026).
enum RadarColours {
    static let all: [RadarColour] = [
        RadarColour(hex: 0x33FFFF, from: 0.1, to: 0.2),
        RadarColour(hex: 0x1ACC9A, from: 0.2, to: 0.4),
        RadarColour(hex: 0x019934, from: 0.4, to: 1),
        RadarColour(hex: 0x4DB31B, from: 1, to: 2),
        RadarColour(hex: 0x99CC01, from: 2, to: 3),
        RadarColour(hex: 0xCCE601, from: 3, to: 5),
        RadarColour(hex: 0xFFFF01, from: 5, to: 7.5),
        RadarColour(hex: 0xFFC401, from: 7.5, to: 10),
        RadarColour(hex: 0xFF8901, from: 10, to: 15),
        RadarColour(hex: 0xFF4501, from: 15, to: 30),
        RadarColour(hex: 0xFE0000, from: 30, to: 45),
        RadarColour(hex: 0xE5004C, from: 45, to: 75),
        RadarColour(hex: 0xCC0098, from: 75, to: 100),
        RadarColour(hex: 0x6600CB, from: 100, to: 150),
        RadarColour(hex: 0x0000FE, from: 150, to: nil),
    ]
}

/// A thin colour bar from light to heavy rain with a few numbers under it.
private struct RadarColourBar: View {
    var body: some View {
        VStack(spacing: 2) {
            HStack(spacing: 0) {
                ForEach(RadarColours.all.indices, id: \.self) { i in
                    RadarColours.all[i].color.frame(height: 6)
                }
            }
            .clipShape(Capsule())
            // The numbers sit under the start of their colour.
            GeometryReader { geo in
                let step = geo.size.width / CGFloat(RadarColours.all.count)
                ForEach([0, 4, 8, 11], id: \.self) { i in
                    Text(RadarColour.number(RadarColours.all[i].from))
                        .fixedSize()
                        .position(x: step * CGFloat(i) + (i == 0 ? 8 : 0), y: 6)
                }
                Text("mm/h").fixedSize().position(x: geo.size.width - 14, y: 6)
            }
            .frame(height: 12)
            .font(.caption2)
            .foregroundStyle(.secondary)
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(tr("Colours from light blue for light rain over green and yellow to red and purple for heavy rain"))
    }
}

/// What each colour on the radar map means.
private struct RadarLegendSheet: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            List {
                Section {
                    ForEach(RadarColours.all.indices, id: \.self) { i in
                        let colour = RadarColours.all[i]
                        HStack(spacing: 12) {
                            RoundedRectangle(cornerRadius: 4).fill(colour.color).frame(width: 28, height: 18)
                            Text(colour.range).monospacedDigit()
                            Spacer()
                            Text(RainRadar.intensity(colour.from)).foregroundStyle(.secondary)
                        }
                    }
                } footer: {
                    Text(
                        tr(
                            "Rain as measured by DWD's radar (past and latest picture) and as DWD expects it to move (forecast). Snow and hail show as rain. Radar: Deutscher Wetterdienst (DWD), CC BY 4.0"
                        ))
                }
            }
            .navigationTitle(tr("What the colours mean"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                CloseToolbarItem { dismiss() }
            }
        }
        .presentationDetents([.medium, .large])
    }
}

/// Loads DWD's radar picture for every frame as one image of the region
/// around the club, a few at a time, with retries. Frames that fail stay
/// empty and the slider skips nothing, so the time is still clear.
@Observable
@MainActor
final class RadarFrames {
    let region: RadarRegion
    let times: [Date]
    /// The WMS layer and server: DWD's rain radar, or another live map (lightning, fog, UV).
    let layer: String
    let server: URL
    private(set) var images: [Date: UIImage] = [:]
    private(set) var failedCount = 0
    private(set) var done = false
    var complete: Bool { images.count == times.count }

    /// The latest picture's place in `times`; loading starts there.
    let nowIndex: Int

    init(
        point: Coordinate, times: [Date], layer: String = RadarRegion.rainLayer, server: URL = RadarClient.wms, nowIndex: Int = 4,
        region: RadarRegion? = nil
    ) {
        self.region = region ?? RadarRegion(center: point)
        self.times = times
        self.layer = layer
        self.server = server
        self.nowIndex = nowIndex
    }

    func load() async {
        guard !done else { return }
        // Opened again for the same club before DWD's next radar picture:
        // the pictures of the last opening, with nothing to load.
        let region = region, layer = layer, server = server
        if let saved = Self.saved[layer], saved.region == region, saved.times == times {
            for (time, data) in saved.data where images[time] == nil { images[time] = UIImage(data: data) }
        } else {
            Self.saved[layer] = (region, times, [:])
        }
        // The latest picture first, then outwards, so the map shows something at once.
        let order = times.indices.sorted { abs($0 - nowIndex) < abs($1 - nowIndex) }.map { times[$0] }.filter { images[$0] == nil }
        await withTaskGroup(of: (Date, Data?).self) { group in
            // DWD's server is slow with many parallel requests; three at a time.
            var next = 0
            while next < min(3, order.count) {
                let time = order[next]
                group.addTask { (time, await Self.fetch(region.url(time: time, layer: layer, server: server))) }
                next += 1
            }
            while let (time, data) = await group.next() {
                if let data, let image = UIImage(data: data) {
                    images[time] = image
                    if Self.saved[layer]?.region == region, Self.saved[layer]?.times == times { Self.saved[layer]?.data[time] = data }
                } else {
                    failedCount += 1
                }
                if next < order.count {
                    let time = order[next]
                    group.addTask { (time, await Self.fetch(region.url(time: time, layer: layer, server: server))) }
                    next += 1
                }
            }
        }
        done = true
    }

    /// The last map's pictures per layer as the server sent them (about 2 MB for the radar).
    private static var saved: [String: (region: RadarRegion, times: [Date], data: [Date: Data])] = [:]

    private nonisolated static func fetch(_ url: URL) async -> Data? {
        for attempt in 0..<3 {
            if attempt > 0 { try? await Task.sleep(for: .seconds(Double(attempt))) }
            var request = URLRequest(url: url)
            request.timeoutInterval = 20
            if let (data, response) = try? await URLSession.shared.data(for: request),
                (response as? HTTPURLResponse)?.statusCode == 200,
                UIImage(data: data) != nil
            {
                return data
            }
            if Task.isCancelled { return nil }
        }
        return nil
    }
}

/// The square of map around the club the radar pictures cover, about
/// 400 km across, in web-mercator so the picture lies straight on the map.
struct RadarRegion: Hashable {
    let minX: Double, minY: Double, maxX: Double, maxY: Double
    static let pixels = 1024
    static let rainLayer = "dwd:Niederschlagsradar"
    private static let radius = 6_378_137.0

    init(center: Coordinate) {
        let x = Self.x(lon: center.lon), y = Self.y(lat: center.lat)
        // 200 km of map each way; mercator stretches it to about 300 km at 47° N.
        let half = Self.defaultHalf
        minX = x - half
        maxX = x + half
        minY = y - half
        maxY = y + half
    }

    /// A square around a map's visible area, when it is zoomed out or moved past
    /// the first one: at least as big, and at most about 2,000 km across.
    init(covering area: MapArea) {
        let x0 = Self.x(lon: area.west), x1 = Self.x(lon: area.east)
        let y0 = Self.y(lat: area.south), y1 = Self.y(lat: area.north)
        let half = min(max(Self.defaultHalf, max(x1 - x0, y1 - y0) / 2 * 1.25), 1_500_000)
        let x = (x0 + x1) / 2, y = (y0 + y1) / 2
        minX = x - half
        maxX = x + half
        minY = y - half
        maxY = y + half
    }

    /// The usual square around the club, or a wider one when the area on screen reaches past it.
    static func around(_ point: Coordinate, showing area: MapArea) -> RadarRegion {
        let usual = RadarRegion(center: point)
        return usual.covers(area) ? usual : RadarRegion(covering: area)
    }

    /// Whether the pictures already cover a visible area.
    func covers(_ area: MapArea) -> Bool {
        minX <= Self.x(lon: area.west) && maxX >= Self.x(lon: area.east)
            && minY <= Self.y(lat: area.south) && maxY >= Self.y(lat: area.north)
    }

    private static let defaultHalf = 300_000.0
    private static func x(lon: Double) -> Double { lon * .pi / 180 * radius }
    private static func y(lat: Double) -> Double { log(tan(.pi / 4 + lat * .pi / 360)) * radius }

    /// The corners as map coordinates, for the overlay.
    var northWest: CLLocationCoordinate2D { Self.coordinate(x: minX, y: maxY) }
    var southEast: CLLocationCoordinate2D { Self.coordinate(x: maxX, y: minY) }

    private static func coordinate(x: Double, y: Double) -> CLLocationCoordinate2D {
        CLLocationCoordinate2D(latitude: (2 * atan(exp(y / radius)) - .pi / 2) * 180 / .pi, longitude: x / radius * 180 / .pi)
    }

    /// The WMS request for the whole region at one time.
    func url(time: Date, layer: String = RadarRegion.rainLayer, server: URL = RadarClient.wms) -> URL {
        var components = URLComponents(url: server, resolvingAgainstBaseURL: false)!
        components.queryItems = [
            .init(name: "SERVICE", value: "WMS"),
            .init(name: "VERSION", value: "1.3.0"),
            .init(name: "REQUEST", value: "GetMap"),
            .init(name: "LAYERS", value: layer),
            .init(name: "STYLES", value: ""),
            .init(name: "CRS", value: "EPSG:3857"),
            .init(name: "BBOX", value: "\(minX),\(minY),\(maxX),\(maxY)"),
            .init(name: "WIDTH", value: "\(Self.pixels)"),
            .init(name: "HEIGHT", value: "\(Self.pixels)"),
            // 8-bit PNG: DWD's maps have few colours, so they look the same at half the size.
            // The satellite's fog picture has many and stays full PNG.
            .init(name: "FORMAT", value: server == RadarClient.wms ? "image/png8" : "image/png"),
            .init(name: "TRANSPARENT", value: "TRUE"),
            .init(name: "TIME", value: RadarClient.isoTime.string(from: time)),
        ]
        return components.url!
    }
}

/// The map with the launch point and one radar picture over the region.
private struct RadarMapView: UIViewRepresentable {
    let point: Coordinate
    var clubID: String?
    let region: RadarRegion
    let image: UIImage?
    /// The controls' height at the bottom, which Apple's legal link stays above.
    var bottomInset: CGFloat = 0

    func makeUIView(context: Context) -> MKMapView {
        let map = MKMapView()
        map.delegate = context.coordinator
        map.pointOfInterestFilter = .excludingAll
        let center = CLLocationCoordinate2D(latitude: point.lat, longitude: point.lon)
        map.setRegion(MKCoordinateRegion(center: center, span: MKCoordinateSpan(latitudeDelta: 1.2, longitudeDelta: 1.6)), animated: false)
        let pin = MKPointAnnotation()
        pin.coordinate = center
        map.addAnnotation(pin)
        context.coordinator.splitter.track(pin, clubID: clubID, isOwn: true)
        map.addOverlay(RadarImageOverlay(region: region), level: .aboveRoads)
        return map
    }

    func updateUIView(_ map: MKMapView, context: Context) {
        // One overlay for all frames; only its picture changes, so nothing flashes.
        context.coordinator.pending = image
        context.coordinator.renderer?.show(image)
        map.keepLegalClear(bottom: bottomInset, leading: 0)
    }

    func makeCoordinator() -> Coordinator { Coordinator(symbol: LocationStore.markSymbol(for: clubID)) }

    final class Coordinator: NSObject, MKMapViewDelegate {
        let symbol: String
        var renderer: RadarImageRenderer?
        var pending: UIImage?
        /// The club's pin and its launch point's oars apart when zoomed in (`ClubMarks`).
        let splitter = ClubPinSplitter()

        func mapViewDidChangeVisibleRegion(_ mapView: MKMapView) {
            splitter.update(mapView)
        }

        init(symbol: String) { self.symbol = symbol }

        func mapView(_ mapView: MKMapView, rendererFor overlay: MKOverlay) -> MKOverlayRenderer {
            guard let overlay = overlay as? RadarImageOverlay else { return MKOverlayRenderer(overlay: overlay) }
            let renderer = RadarImageRenderer(overlay: overlay)
            renderer.alpha = 0.75
            renderer.show(pending)
            self.renderer = renderer
            return renderer
        }

        /// The club as on the other maps: blue, with a house for the home base.
        func mapView(_ mapView: MKMapView, viewFor annotation: MKAnnotation) -> MKAnnotationView? {
            if let oars = annotation as? LaunchOarsPin { return ClubPinSplitter.view(for: oars) }
            guard annotation is MKPointAnnotation else { return nil }
            let view = MKMarkerAnnotationView(annotation: annotation, reuseIdentifier: nil)
            view.glyphImage = UIImage(systemName: symbol)
            view.markerTintColor = .systemBlue
            view.displayPriority = .required
            return view
        }
    }
}

/// Where the radar picture lies on the map.
final class RadarImageOverlay: NSObject, MKOverlay {
    let boundingMapRect: MKMapRect
    let coordinate: CLLocationCoordinate2D

    init(region: RadarRegion) {
        let nw = MKMapPoint(region.northWest), se = MKMapPoint(region.southEast)
        boundingMapRect = MKMapRect(x: nw.x, y: nw.y, width: se.x - nw.x, height: se.y - nw.y)
        coordinate = MKMapPoint(x: boundingMapRect.midX, y: boundingMapRect.midY).coordinate
    }
}

/// Draws the current radar picture over its region.
final class RadarImageRenderer: MKOverlayRenderer {
    private var image: CGImage?

    func show(_ picture: UIImage?) {
        let next = picture?.cgImage
        guard next !== image else { return }
        // A frame still loading keeps the last picture rather than an empty map.
        if next == nil, image != nil { return }
        image = next
        setNeedsDisplay()
    }

    override func draw(_ mapRect: MKMapRect, zoomScale: MKZoomScale, in context: CGContext) {
        guard let image else { return }
        let rect = self.rect(for: overlay.boundingMapRect)
        // Core Graphics draws images upside down in the map's flipped context.
        context.saveGState()
        context.translateBy(x: rect.minX, y: rect.maxY)
        context.scaleBy(x: 1, y: -1)
        context.interpolationQuality = .none
        context.draw(image, in: CGRect(origin: .zero, size: rect.size))
        context.restoreGState()
    }
}

/// The rain tile's small graphic while the radar is read: thin bars for the
/// radar's quarter hours, a line, then wider, paler bars for the forecast's
/// next hours. One scale for both, in mm per hour.
struct RadarSparkBars: View {
    let radar: [Double]
    let forecast: [Double]

    var body: some View {
        let top = max((radar + forecast).max() ?? 1, 0.1)
        HStack(alignment: .bottom, spacing: 3) {
            HStack(alignment: .bottom, spacing: 1) {
                ForEach(Array(radar.enumerated()), id: \.offset) { _, v in
                    bar(v, top: top, width: 2, wet: v >= RainRadar.rainFrom)
                }
            }
            Rectangle().fill(.secondary.opacity(0.5)).frame(width: 1, height: 30)
            HStack(alignment: .bottom, spacing: 2) {
                ForEach(Array(forecast.enumerated()), id: \.offset) { _, v in
                    bar(v, top: top, width: 4, wet: v >= 0.1).opacity(0.55)
                }
            }
        }
        .frame(height: 36, alignment: .bottom)
        .accessibilityHidden(true)
    }

    private func bar(_ v: Double, top: Double, width: CGFloat, wet: Bool) -> some View {
        RoundedRectangle(cornerRadius: 1)
            .fill(wet ? Color.blue : Color.secondary.opacity(0.3))
            .frame(width: width, height: max(2, 28 * min(v, top) / top))
    }
}

/// Why the rain tile has no radar bars.
enum RadarStatus { case loading, missing }

/// The small radar symbol in the precipitation tile's title line: the bars come
/// from the radar (status nil), the radar is still being read (faint, pulsing),
/// or (struck through) it could not be read and the bars are the forecast's only.
/// A symbol rather than words, so the tile's lines keep their length.
struct RadarMark: View {
    var status: RadarStatus? = nil

    var body: some View {
        Image(systemName: "dot.radiowaves.left.and.right")
            .font(.caption2.weight(.semibold))
            .foregroundStyle(.secondary)
            .opacity(status == .loading ? 0.5 : 1)
            .symbolEffect(.pulse, options: .repeating, isActive: status == .loading)
            .overlay {
                if status == .missing {
                    Capsule().frame(width: 1.5).frame(maxHeight: .infinity)
                        .rotationEffect(.degrees(-45))
                        .foregroundStyle(.secondary)
                }
            }
            .accessibilityLabel(
                status == .missing
                    ? tr("Radar not available right now")
                    : status == .loading ? tr("Loading the radar") : tr("Radar"))
    }
}

/// Rain from a moment on in the words the rain tile, the top tile and the
/// rain view share: the radar for its two hours, the forecast after them.
/// The radar measures how much falls, not what, so snow, hail and drizzle
/// are named from the forecast's weather code for that hour.
struct RainOutlook {
    /// The radar from the moment on (`RainRadar.ahead(of:)`).
    let radar: RainRadar
    /// The forecast hours, in order.
    let hours: [ForecastHour]

    /// The forecast's kind for the hour around `date`; "Rain" when it has none.
    func kind(at date: Date) -> String {
        let hour = hours.last { $0.time <= date } ?? hours.first
        return hour.flatMap { Sky(hour: $0).precipitationKind } ?? tr("Rain")
    }

    /// What falls now, e.g. "Light rain" or "Snow"; nil while dry.
    var now: String? {
        guard let first = radar.steps.first, radar.rainingNow else { return nil }
        let kind = kind(at: first.time)
        return kind == tr("Rain") ? RainRadar.intensity(first.mmPerHour) : kind
    }

    /// The next change: what comes, when, and whether the radar says so (else the forecast).
    var next: (text: String, fromRadar: Bool)? {
        if now != nil, let first = radar.steps.first {
            // Raining: it ends, or gets heavier, whichever comes first; else the forecast's end.
            let heavier = radar.steps.first { Self.level($0.mmPerHour) > Self.level(first.mmPerHour) }
            if let dry = radar.dryAgain, heavier.map({ dry.time < $0.time }) ?? true {
                return (tr("Dry from %@", Format.time(dry.time)), true)
            }
            if let heavier {
                return (tr("Heavier from %@", Format.time(heavier.time)), true)
            }
            // The first dry forecast hour that ends after the radar's end, from its
            // start but not before the radar's end (rows are the hour from their time, decision 0043).
            if let dry = hours.first(where: { $0.time.addingTimeInterval(3600) > radar.end && ($0.precipitationMm ?? 0) < 0.1 }) {
                return (tr("Until about %@", Format.time(max(dry.time, radar.end))), false)
            }
            return (tr("No end in sight"), false)
        }
        if let first = radar.firstRain {
            return (tr("%@ from %@", kind(at: first.time), Format.time(first.time)), true)
        }
        return nil
    }

    /// One line for the radar's two hours, e.g. "Snow from 15:20".
    var summary: String {
        if let falling = now {
            if let dry = radar.dryAgain { return tr("%@ now, dry from %@", falling, Format.time(dry.time)) }
            return tr("%@ for the next 2 hours", falling)
        }
        if let first = radar.firstRain { return tr("%@ from %@", kind(at: first.time), Format.time(first.time)) }
        return tr("No rain in the next 2 hours")
    }

    /// Light, moderate, heavy: as `RainRadar.intensity`.
    private static func level(_ mmPerHour: Double) -> Int {
        mmPerHour < RainRadar.rainFrom ? -1 : mmPerHour < 2.5 ? 0 : mmPerHour < 10 ? 1 : 2
    }
}

extension MKMapView {
    /// Moves Apple's "Maps" mark and its legal link out from under a panel or
    /// card over the map: Apple asks for both to stay visible, and the panels
    /// hid them (detail check 14 Nov 2026). MapKit places them inside the
    /// layout margins, on top of the safe area.
    func keepLegalClear(bottom: CGFloat, leading: CGFloat) {
        let margins = UIEdgeInsets(top: 0, left: leading + 8, bottom: bottom + 4, right: 8)
        guard layoutMargins != margins else { return }
        insetsLayoutMarginsFromSafeArea = true
        layoutMargins = margins
    }
}
