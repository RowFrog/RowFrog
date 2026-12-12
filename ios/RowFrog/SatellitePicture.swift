import MapKit
import SwiftUI

/// A satellite picture or ice map through SatellitePictureStore's caches.
struct CachedSatelliteImage<Content: View>: View {
    let url: URL?
    /// False while the app saves data and the user has not asked for the picture.
    var download = true
    @ViewBuilder let content: (UIImage?) -> Content
    @MainActor private var store: SatellitePictureStore { .shared }

    var body: some View {
        content(url.flatMap { store.images[$0] })
            .task(id: "\(url?.absoluteString ?? "")|\(download)") {
                if let url { await store.image(url, download: download) }
            }
    }
}

/// What can be drawn over the picture.
enum SatelliteLayer: String, CaseIterable, Identifiable {
    // Shore, clubs and routes first, then as on the lake view: rowing light, wind, waves; ice last.
    case shore, clubs, routes, light, wind, waves, ice
    var id: String { rawValue }

    /// Waves and rowing light both colour the water, so only one is on at a time.
    var colorsWater: Bool { self == .waves || self == .light }

    var title: String {
        switch self {
        case .shore: tr("Shore")
        case .clubs: tr("Clubs")
        case .routes: tr("Routes")
        case .wind: tr("Wind")
        case .waves: tr("Waves")
        case .light: tr("Rowing light")
        case .ice: tr("Ice map")
        }
    }

    var symbol: String {
        switch self {
        case .shore: "scribble"
        case .clubs: "mappin"
        case .routes: "point.topleft.down.to.point.bottomright.curvepath"
        case .wind: "wind"
        case .waves: "water.waves"
        case .light: "light.beacon.max"
        case .ice: "snowflake"
        }
    }
}

/// The layers a person switched on, kept on the device.
@MainActor
@Observable
final class SatelliteLayers {
    static let shared = SatelliteLayers()
    private static let key = "RWSatelliteLayers"

    var on: Set<SatelliteLayer> {
        didSet { UserDefaults.standard.set(on.map(\.rawValue).sorted(), forKey: Self.key) }
    }

    init() {
        let saved = UserDefaults.standard.stringArray(forKey: Self.key) ?? []
        on = Set(saved.compactMap(SatelliteLayer.init(rawValue:)))
    }

    func toggle(_ layer: SatelliteLayer) {
        if on.contains(layer) {
            on.remove(layer)
        } else {
            if layer.colorsWater { on = on.filter { !$0.colorsWater } }
            on.insert(layer)
        }
    }
}

/// "Satellite picture": the lake from space. Shows the latest picture; when it
/// is cloudy, a switch offers the clearest one. Shore, clubs, saved routes, wind,
/// waves or the rowing light, and (in winter) the ice map can be drawn over it.
/// Tap for full screen.
/// Hidden when there is no picture; the page loads it (see LocationPageView).
struct SatellitePictureCard: View {
    let lakeID: String
    /// The page's club, marked like on the lake view.
    var clubID: String?
    /// Lake, river or canal, for the wording.
    var water: WaterKind = .lake
    /// A lake's picture covers the lake; a river section's or a club place's ("club-<id>") the area around the club.
    private var overLake: Bool { water == .lake && !lakeID.hasPrefix("club-") }
    @MainActor private var store: SatellitePictureStore { .shared }
    /// The picture picked on the card; until then the one it opens on (SatellitePicture.startKind).
    @State private var pickedKind: SatellitePicture.Kind?
    /// The page's visible height, which follows turning the device and resizing the window.
    @Environment(\.pageHeight) private var pageHeight
    /// The card's height without the picture: title, picker, caption and switches.
    /// Changed only by more than a point, as the picture's size follows it: two
    /// heights measured a fraction apart sent it back and forth for ever, which
    /// froze the app (most often on turning the phone or swiping between clubs).
    @State private var chromeHeight: CGFloat = 0
    /// The last measured heights of the card and its picture; kept out of the
    /// view's state, as only their difference matters.
    @State private var measured = MeasuredHeights()
    /// Screenshot hook: `-RWOpenSatellite YES` opens the picture full screen.
    @State private var showingFull = UserDefaults.standard.bool(forKey: DefaultsKey.openSatellite)

    /// The tallest the picture may be so the card fits the page with a margin above and below.
    private var pictureLimit: CGFloat {
        guard let pageHeight, chromeHeight > 0 else { return max(300, UIScreen.main.bounds.height - 360) }
        return max(240, (pageHeight - chromeHeight - 32).rounded(.down))
    }

    private final class MeasuredHeights {
        var card: CGFloat = 0
        var picture: CGFloat = 0
    }

    private func measuredChrome() {
        let chrome = (measured.card - measured.picture).rounded()
        if measured.card > 0, abs(chrome - chromeHeight) > 1 { chromeHeight = chrome }
    }

    /// Where the page's visible height comes from (LocationPageView).
    struct PageHeightKey: EnvironmentKey {
        static let defaultValue: CGFloat? = nil
    }

    var body: some View {
        Group {
            if let picture = store.pictures[lakeID], let shot = picture.shot(kind(of: picture)) {
                Card(title: tr("Satellite picture"), symbol: "globe.europe.africa") {
                    if picture.hasChoice {
                        SatelliteKindPicker(picture: picture, kind: Binding(get: { kind(of: picture) }, set: { pickedKind = $0 }))
                    }
                    Button {
                        // Saving data: the first tap loads the pictures, the next opens them.
                        if waitsForTap(picture, shot) { store.allowDownloads(lakeID) } else { showingFull = true }
                    } label: {
                        // The whole card fits on one screen: the picture takes what the page
                        // leaves after the picker, the caption and the switches, never wider
                        // than the card. Measured again on every turn or window resize.
                        SatelliteImage(lakeID: lakeID, picture: picture, shot: shot, clubID: clubID)
                            .clipShape(RoundedRectangle(cornerRadius: 10))
                            .onGeometryChange(for: CGFloat.self) {
                                $0.size.height
                            } action: {
                                measured.picture = $0
                                measuredChrome()
                            }
                            .frame(maxHeight: pictureLimit)
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.plain)
                    .accessibilityLabel(overLake ? tr("Satellite picture of the lake") : tr("Satellite picture of the water around the club"))
                    SatelliteCaption(picture: picture, shot: shot, overLake: overLake)
                    SatelliteLayerChips(lakeID: lakeID, picture: picture, clubID: clubID)
                }
                .onGeometryChange(for: CGFloat.self) {
                    $0.size.height
                } action: {
                    measured.card = $0
                    measuredChrome()
                }
                .fullScreenCover(isPresented: $showingFull) {
                    SatellitePictureScreen(lakeID: lakeID, picture: picture, kind: kind(of: picture), clubID: clubID, overLake: overLake)
                        .diagnosisNamed("satellite picture")
                }
            }
        }
        // Runs once the picture shows (LocationPageView loads the picture itself):
        // the overlays need the lake view.
        .task { await LakeViewStore.shared.load(lakeID) }
    }

    /// The picture shown: the one picked, else the one the card opens on.
    private func kind(of picture: SatellitePicture) -> SatellitePicture.Kind {
        pickedKind ?? picture.startKind(clubID: clubID)
    }

    private func waitsForTap(_ picture: SatellitePicture, _ shot: SatellitePicture.Shot) -> Bool {
        guard !store.mayDownload(lakeID), let url = store.url(lakeID, file: shot.image, date: shot.addressDay) else { return false }
        return !store.isKept(url)
    }
}

/// "Latest, 21 Oct" | "Clearest, 12 Oct".
struct SatelliteKindPicker: View {
    let picture: SatellitePicture
    @Binding var kind: SatellitePicture.Kind

    var body: some View {
        Picker(tr("Satellite picture"), selection: $kind) {
            ForEach(picture.kinds) { kind in
                Text(label(kind)).tag(kind)
            }
        }
        .pickerStyle(.segmented)
    }

    /// "Latest, 22 Oct"; with three pictures just "Latest", as the grey line below names the day.
    private func label(_ kind: SatellitePicture.Kind) -> String {
        if picture.kinds.count > 2 {
            switch kind {
            case .latest: return tr("Latest")
            // "Fast klar": the sky's "Überwiegend klar" didn't fit its third.
            case .mostlyClear: return tr("Mostly clear", key: "Mostly clear (picture)")
            case .clearest: return tr("Clearest")
            }
        }
        // Short, so both labels fit their halves: "Latest, 23 Oct".
        let day = picture.shot(kind)?.day.map { $0.formatted(.dateTime.day().month(.abbreviated).locale(Format.locale)) } ?? ""
        switch kind {
        case .latest: return tr("Latest, %@", day)
        case .mostlyClear: return tr("Mostly clear, %@", day)
        case .clearest: return tr("Clearest, %@", day)
        }
    }
}

/// "Wednesday, 21 Oct · lake 35% cloudy", the ice map's day when it is shown, and the credit.
/// The line names no satellite: the "i" explains Sentinel-2 and the credit names Copernicus Sentinel
/// (owner, 14 Nov 2026: the wording fits one line on the smallest iPhone).
struct SatelliteCaption: View {
    let picture: SatellitePicture
    let shot: SatellitePicture.Shot
    /// Whether the cloud share is the lake's; on rivers it is the picture's box around the club.
    var overLake = true
    @MainActor private var layers: SatelliteLayers { .shared }
    @State private var explaining = false

    var body: some View {
        VStack(alignment: .leading, spacing: 2) {
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                // One line at the standard text size for every picture, so the picture above keeps
                // its size when switching; larger text sizes may wrap (wrap, never shrink).
                Text(line)
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                // On a picture with a grey area the "i" is filled and blue, and its message
                // explains the grey area first; the line keeps its width and height
                // (owner's pick 21 Nov 2026, option 2; docs/decisions/0056).
                Button {
                    explaining = true
                } label: {
                    Image(systemName: shot.hasGap ? "info.circle.fill" : "info.circle")
                        .font(.footnote)
                }
                .buttonStyle(.plain)
                .foregroundStyle(shot.hasGap ? AnyShapeStyle(Color.accentColor) : AnyShapeStyle(.secondary))
                .accessibilityLabel(shot.hasGap ? tr("Grey area") : tr("Why only every few days?"))
            }
            .alert(shot.hasGap ? tr("Grey area") : tr("Why only every few days?"), isPresented: $explaining) {
                Button(tr("OK"), role: .cancel) {}
            } message: {
                Text(explanation)
            }
            if layers.on.contains(.ice), let ice = picture.ice {
                Text(tr("Satellite ice map, %@", SatellitePicture.parser.date(from: ice.date).map { Format.day($0) } ?? ice.date))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            if let attribution = picture.attribution {
                Text(SatelliteCaption.credit(attribution))
                    .font(.caption2)
                    .foregroundStyle(.secondary)
            }
        }
    }

    /// The Copernicus notice in the app's language. The API sends the English notice of the
    /// Commission's legal notice; German shows the German wording of the Federal Agency for
    /// Cartography and Geodesy's (BKG) translation of it, "Enthält veränderte Copernicus
    /// Sentinel-Daten [Jahr]" (owner asked 12 Dec 2026; Regulation 1159/2013 Art. 8 asks for the
    /// source and the change, in no set language). Any other text shows as sent.
    static func credit(_ attribution: String) -> String {
        let english = "Contains modified Copernicus Sentinel data "
        guard attribution.hasPrefix(english) else { return attribution }
        return tr("Contains modified Copernicus Sentinel data %@", String(attribution.dropFirst(english.count)))
    }

    private var explanation: String {
        let sentinel = tr(
            "Sentinel-2 photographs each lake from about 800 km up, every 2 to 5 days in the late morning, as its two satellites circle the Earth. It takes pictures in daylight like a camera and cannot see through clouds, so the latest picture may be cloudy and the clearest one older."
        )
        guard shot.hasGap else { return sentinel }
        let day = shot.day.map { Format.day($0) } ?? shot.date
        return tr(
            "On %@ the satellite photographed only part of this view: its strip of pictures ended here. The grey area is not in this picture, and the cloud share counts only the part it photographed.",
            day) + "\n\n" + sentinel
    }

    private var line: String {
        let day = shot.day.map { Format.day($0) } ?? shot.date
        let cloud = (shot.lakeCloud * 100).rounded()
        if !overLake {
            if cloud < 1 { return tr("%@ · no cloud", day) }
            return tr("%@ · %@%% cloudy", day, Format.number(cloud))
        }
        if cloud < 1 { return tr("%@ · lake free of cloud", day) }
        return tr("%@ · lake %@%% cloudy", day, Format.number(cloud))
    }
}

/// One small switch per layer that has something to show on this lake.
struct SatelliteLayerChips: View {
    let lakeID: String
    let picture: SatellitePicture
    var clubID: String? = nil
    /// The full view: the club page's boat button beside the legend while a
    /// layer coloured for the boat is on (owner's pick B, 5 Nov 2026).
    var boatButton = false
    @MainActor private var layers: SatelliteLayers { .shared }
    @State private var showingLegend = false

    var body: some View {
        ScrollView(.horizontal, showsIndicators: false) {
            HStack(spacing: 8) {
                Button {
                    showingLegend = true
                } label: {
                    Image(systemName: "list.bullet.rectangle")
                        .font(.footnote.weight(.medium))
                        .padding(.horizontal, 10)
                        .padding(.vertical, 6)
                        .background(Color.secondary.opacity(0.15), in: Capsule())
                }
                .buttonStyle(.plain)
                .accessibilityLabel(tr("Legend"))
                if boatButton, let clubID, !layers.on.isDisjoint(with: [.light, .waves, .shore]) {
                    PageBoatButton(clubID: clubID, now: nil, waterC: nil, tipEdge: .bottom)
                        .background(Color.secondary.opacity(0.15), in: Capsule())
                }
                ForEach(available) { layer in
                    let on = layers.on.contains(layer)
                    Button {
                        layers.toggle(layer)
                    } label: {
                        Label(layer.title, systemImage: layer.symbol)
                            .font(.footnote.weight(.medium))
                            .padding(.horizontal, 10)
                            .padding(.vertical, 6)
                            .background(on ? Color.accentColor.opacity(0.85) : Color.secondary.opacity(0.15), in: Capsule())
                            .foregroundStyle(on ? Color.white : Color.primary)
                    }
                    .buttonStyle(.plain)
                    .accessibilityAddTraits(on ? .isSelected : [])
                }
            }
        }
        .sheet(isPresented: $showingLegend) { SatelliteLegend(lakeID: lakeID, picture: picture, clubID: clubID) }
    }

    private var available: [SatelliteLayer] {
        let view = LakeViewStore.shared.views[lakeID, club: clubID]
        return SatelliteLayer.allCases.filter { layer in
            switch layer {
            case .shore: view != nil
            case .clubs: !(view?.clubs.isEmpty ?? true)
            case .routes: !RouteStore.shared.routes(on: lakeID).isEmpty
            case .wind, .waves, .light: !(view?.hours.isEmpty ?? true)
            case .ice: picture.ice != nil
            }
        }
    }
}

/// The picture with the switched-on layers drawn over it.
struct SatelliteImage: View {
    let lakeID: String
    let picture: SatellitePicture
    let shot: SatellitePicture.Shot
    var clubID: String?
    /// The full view draws shore, routes, clubs and wind on the screen above the zoomed picture.
    var marksOnScreen = false
    /// The full view's zoom, for the 10 m tiles of big lakes.
    var zoom: ZoomTracker?
    @MainActor private var store: SatellitePictureStore { .shared }
    @MainActor private var layers: SatelliteLayers { .shared }

    var body: some View {
        CachedSatelliteImage(url: store.url(lakeID, file: shot.image, date: shot.addressDay), download: store.mayDownload(lakeID)) { image in
            if let image {
                Image(uiImage: image).resizable().scaledToFit()
            } else if !store.mayDownload(lakeID) {
                // Saving data and not on the phone yet: the card's tap loads it.
                Color.secondary.opacity(0.15).overlay {
                    VStack(spacing: 6) {
                        Image(systemName: "arrow.down.circle").font(.title)
                        Text(tr("Tap to load the picture")).font(.subheadline.weight(.semibold))
                        Text(tr("Saving data: satellite pictures load only when asked for."))
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .multilineTextAlignment(.center)
                    }
                    .padding()
                }
            } else {
                Color.secondary.opacity(0.15).overlay { ProgressView() }
            }
        }
        .aspectRatio(picture.aspectRatio, contentMode: .fit)
        .overlay { sharpOverlay }
        .overlay { iceOverlay }
        .overlay {
            // The full view puts it on the screen, where it doesn't zoom.
            if !marksOnScreen { SatelliteColdBadge(lakeID: lakeID, picture: picture, clubID: clubID) }
        }
        .overlay {
            if !marksOnScreen {
                SatelliteOverlay(lakeID: lakeID, picture: picture, layers: layers.on, clubID: clubID, cloudy: shot.lakeCloud >= 0.5, shot: shot)
            }
        }
        .frame(maxWidth: .infinity)
    }

    /// Full view only: the overview (the three biggest lakes), then the 10 m tiles
    /// in sight once zoomed in further than the picture below them is sharp.
    @ViewBuilder
    private var sharpOverlay: some View {
        if marksOnScreen, let zoom, let sharp = picture.sharp, shot.tiles != nil {
            ZStack {
                if let overview = shot.overview {
                    CachedSatelliteImage(url: store.url(lakeID, file: overview, date: shot.addressDay)) { image in
                        if let image { Image(uiImage: image).resizable() }
                    }
                }
                // The overview is 2500 px on its longer side, the card's picture `width` wide.
                let overviewWidth = CGFloat(sharp.width) * 2500 / CGFloat(max(sharp.width, sharp.height, 1))
                SharpTiles(
                    lakeID: lakeID, shot: shot, sharp: sharp, zoom: zoom,
                    below: shot.overview == nil ? CGFloat(picture.width ?? 0) : overviewWidth)
            }
            .allowsHitTesting(false)
        }
    }

    @ViewBuilder
    private var iceOverlay: some View {
        if layers.on.contains(.ice), let ice = picture.ice, let box = picture.bbox, box.count == 4, ice.bbox.count == 4,
            let url = store.url(lakeID, file: ice.image, date: ice.addressDay)
        {
            GeometryReader { geo in
                let w = geo.size.width, h = geo.size.height
                let x0 = (ice.bbox[0] - box[0]) / (box[2] - box[0]) * w
                let x1 = (ice.bbox[2] - box[0]) / (box[2] - box[0]) * w
                let y0 = (box[3] - ice.bbox[3]) / (box[3] - box[1]) * h
                let y1 = (box[3] - ice.bbox[1]) / (box[3] - box[1]) * h
                CachedSatelliteImage(url: url) { image in
                    if let image { Image(uiImage: image).resizable().interpolation(.none) }
                }
                .frame(width: x1 - x0, height: y1 - y0)
                .position(x: (x0 + x1) / 2, y: (y0 + y1) / 2)
            }
            .allowsHitTesting(false)
        }
    }
}

/// Shore, clubs, routes and wind, from the lake view and the saved routes, in the picture's own lon/lat box.
struct SatelliteOverlay: View {
    let lakeID: String
    let picture: SatellitePicture
    let layers: Set<SatelliteLayer>
    var clubID: String?
    /// Over mostly white cloud the shore is drawn dark with a light edge, over a clear lake light with a dark edge.
    var cloudy = false
    /// The pass shown, so wind arrows can be dark where the picture under them is white.
    var shot: SatellitePicture.Shot?
    /// Drawn on the screen above a zoomable picture: the picture's size at zoom 1,
    /// how far it is zoomed and moved. Lines, marks and names then keep their size.
    var screen: (size: CGSize, zoom: CGFloat, offset: CGPoint)?
    @MainActor private var view: LakeView? { LakeViewStore.shared.views[lakeID, club: clubID] }
    /// The wind map's wind, for the arrows on land.
    @MainActor private var land: LandWind? {
        guard let view, !view.hours.isEmpty else { return nil }
        return ModelMapStore.shared.landWind(at: view.grid.centre, time: view.hours[view.hourIndex()].time)
    }

    @MainActor private var brightness: PictureBrightness? {
        let store = SatellitePictureStore.shared
        guard let shot, let url = store.url(lakeID, file: shot.image, date: shot.addressDay) else { return nil }
        return store.brightness(url)
    }

    /// The lake's colours, drawn off the main thread (owner, 4 Dec 2026), with what they
    /// were drawn for: a new hour keeps the last one's colours until its own are there.
    @State private var colours: (lakeID: String, layer: LakeLayer, drawnFor: String, image: CGImage)?

    private var colourLayer: LakeLayer { layers.first(where: \.colorsWater) == .waves ? .waves : .light }

    @MainActor private var coloursKey: String {
        guard let view, !view.hours.isEmpty, layers.contains(where: \.colorsWater) else { return "" }
        let hour = view.hours[view.hourIndex()].time.timeIntervalSince1970
        let drawnFor = LakeRaster.drawnFor(view.hours[view.hourIndex()], layer: colourLayer)
        return "\(view.lakeId)|\(view.generatedAt.timeIntervalSince1970)|\(hour)|\(drawnFor)|\(colourLayer.rawValue)|\(view.limits.hashValue)"
    }

    @MainActor private func colourImage(_ view: LakeView?) -> CGImage? {
        guard let view, !view.hours.isEmpty, layers.contains(where: \.colorsWater) else { return nil }
        if let ready = LakeRaster.cached(view, hour: view.hours[view.hourIndex()], layer: colourLayer) { return ready }
        let drawnFor = LakeRaster.drawnFor(view.hours[view.hourIndex()], layer: colourLayer)
        guard let colours, colours.lakeID == view.lakeId, colours.layer == colourLayer, colours.drawnFor == drawnFor else { return nil }
        return colours.image
    }

    var body: some View {
        let view = self.view, land = self.land, brightness = self.brightness
        let colourImage = self.colourImage(view)
        Canvas { context, size in
            guard let box = picture.bbox, box.count == 4 else { return }
            let full = screen?.size ?? size, zoom = screen?.zoom ?? 1, offset = screen?.offset ?? .zero
            func point(_ lon: Double, _ lat: Double) -> CGPoint {
                CGPoint(
                    x: (lon - box[0]) / (box[2] - box[0]) * full.width * zoom - offset.x,
                    y: (box[3] - lat) / (box[3] - box[1]) * full.height * zoom - offset.y)
            }
            let shadow = GraphicsContext.Shading.color(.black.opacity(0.6))
            if let fill = layers.first(where: \.colorsWater), let view, !view.hours.isEmpty, let image = colourImage {
                // The lake view's cells for the selected hour, clipped to the shore.
                var shore = Path()
                for ring in view.outline where ring.count > 1 {
                    shore.addLines(ring.map { point($0[0], $0[1]) })
                    shore.closeSubpath()
                }
                let g = view.grid
                let corner = point(g.westEdge, g.north), far = point(g.east, g.southEdge)
                var water = context
                water.clip(to: shore, style: FillStyle(eoFill: true))
                water.opacity = LakeRaster.waterOpacity
                water.draw(
                    Image(decorative: image, scale: 1).interpolation(.high),
                    in: CGRect(x: corner.x, y: corner.y, width: far.x - corner.x, height: far.y - corner.y)
                )
                // Darkness or an official warning for the whole lake: stripes, as on the lake map.
                if fill == .light, let stripes = view.hours[view.hourIndex()].lakeWide.stripes {
                    let red = stripes == .red, gap: CGFloat = red ? 8 : 14, fall = view.stripesFall
                    var lines = Path()
                    for x in stride(from: -size.height, to: size.width, by: gap) {
                        lines.move(to: CGPoint(x: x, y: fall ? 0 : size.height))
                        lines.addLine(to: CGPoint(x: x + size.height, y: fall ? size.height : 0))
                    }
                    var striped = context
                    striped.clip(to: shore, style: FillStyle(eoFill: true))
                    striped.stroke(lines, with: .color(red ? .red.opacity(0.75) : .orange.opacity(0.8)), lineWidth: red ? 1.5 : 1.2)
                }
            }
            // Wind under the lines and marks, so shore, routes and clubs stay on top.
            if layers.contains(.wind), let view {
                SatelliteWind.draw(
                    in: context, view: view, land: land, box: box, size: full, zoom: zoom, offset: offset, visible: size,
                    brightness: brightness)
            }
            if layers.contains(.shore), let view {
                var path = Path()
                for ring in view.outline where ring.count > 1 {
                    path.addLines(ring.map { point($0[0], $0[1]) })
                    path.closeSubpath()
                }
                // Cold water: the lake view's blue shore, with an edge that stands out from
                // dark water (white) or from cloud (dark). Otherwise white, or dark over cloud.
                let cold = view.coldShore
                let (edge, core): (Color, Color) =
                    switch (cold, cloudy) {
                    case let (cold?, false): (.white.opacity(0.9), cold.color)
                    case let (cold?, true): (.black.opacity(0.7), cold.color)
                    case (nil, true): (.white.opacity(0.85), Color(red: 0.05, green: 0.12, blue: 0.3))
                    case (nil, false): (.black.opacity(0.7), .white)
                    }
                let width: CGFloat = cold == .cold ? 2.2 : 1.5
                context.stroke(path, with: .color(edge), lineWidth: width + 2)
                context.stroke(path, with: .color(core), lineWidth: width)
            }
            if layers.contains(.routes) {
                for route in RouteStore.shared.routes(on: lakeID) where route.points.count > 1 {
                    var path = Path()
                    path.addLines(route.points.map { point($0.lon, $0.lat) })
                    context.stroke(path, with: shadow, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
                    context.stroke(path, with: .color(.yellow), style: StrokeStyle(lineWidth: 2.5, lineCap: .round, lineJoin: .round))
                }
            }
            if layers.contains(.clubs), let view {
                // As on the lake view: a grey round mark with a rower, the page's club
                // blue with a house. Names go right, left, above or below the mark,
                // wherever they don't touch another; with no room the mark stays alone.
                var taken: [CGRect] = []
                // Zoomed in far enough, a club stands on its place (`ClubMarks`), and
                // oars mark its launch point when one is set.
                var oars: [(own: Bool, at: CGPoint)] = []
                let marks = view.clubs.map { club -> (LakeClub, CGPoint) in
                    let launch = point(club.launchPoint.lon, club.launchPoint.lat)
                    guard let house = ClubMarks.clubhouse(forID: club.id) else { return (club, launch) }
                    let at = point(house.longitude, house.latitude)
                    guard ClubMarks.shouldSplit(apart: hypot(at.x - launch.x, at.y - launch.y), now: false) else { return (club, launch) }
                    if ClubMarks.showsOars(forID: club.id) { oars.append((club.id == clubID, launch)) }
                    return (club, at)
                }
                for (_, p) in marks { taken.append(CGRect(x: p.x - 9, y: p.y - 9, width: 18, height: 18)) }
                for mark in oars {
                    taken.append(CGRect(x: mark.at.x - 9, y: mark.at.y - 9, width: 18, height: 18))
                    let dot = Path(ellipseIn: CGRect(x: mark.at.x - 9, y: mark.at.y - 9, width: 18, height: 18))
                    context.fill(dot, with: .color(mark.own ? .blue : Color(white: 0.45)))
                    context.stroke(dot, with: .color(.white), lineWidth: 1.5)
                    context.draw(
                        Text(Image(systemName: ClubMarks.launchSymbol)).font(.system(size: 9, weight: .bold)).foregroundStyle(.white),
                        at: mark.at, anchor: .center
                    )
                }
                // The page's club last, so it stays on top of clubs sharing its boathouse.
                for (club, p) in marks.sorted(by: { ($0.0.id == clubID ? 1 : 0) < ($1.0.id == clubID ? 1 : 0) }) {
                    let own = club.id == clubID
                    let dot = Path(ellipseIn: CGRect(x: p.x - 9, y: p.y - 9, width: 18, height: 18))
                    context.fill(dot, with: .color(own ? .blue : Color(white: 0.45)))
                    context.stroke(dot, with: .color(.white), lineWidth: 1.5)
                    context.draw(
                        Text(Image(systemName: own ? LocationStore.markSymbol(for: club.id) : "figure.rower")).font(.system(size: 10, weight: .bold))
                            .foregroundStyle(.white),
                        at: p, anchor: .center
                    )
                }
                for (club, p) in marks.sorted(by: { ($0.0.id == clubID ? 0 : 1, $0.1.y) < ($1.0.id == clubID ? 0 : 1, $1.1.y) }) {
                    let label = context.resolve(Text(club.shortName).font(.caption2.weight(.semibold)).foregroundStyle(.white))
                    let labelSize = label.measure(in: CGSize(width: 200, height: 40))
                    let spots: [(CGRect, UnitPoint)] = [
                        (CGRect(x: p.x + 12, y: p.y - labelSize.height / 2, width: labelSize.width, height: labelSize.height), .leading),
                        (CGRect(x: p.x - 12 - labelSize.width, y: p.y - labelSize.height / 2, width: labelSize.width, height: labelSize.height), .trailing),
                        (CGRect(x: p.x - labelSize.width / 2, y: p.y - 11 - labelSize.height, width: labelSize.width, height: labelSize.height), .bottom),
                        (CGRect(x: p.x - labelSize.width / 2, y: p.y + 11, width: labelSize.width, height: labelSize.height), .top),
                    ]
                    guard
                        let spot = spots.first(where: { rect, _ in
                            let padded = rect.insetBy(dx: -2, dy: -1)
                            // The pill must stay on the picture, not run off its edge.
                            let inside = CGRect(origin: .zero, size: size).insetBy(dx: 5, dy: 2).contains(rect)
                            return inside && !taken.contains { $0.intersects(padded) }
                        })
                    else { continue }
                    taken.append(spot.0)
                    let pill = Path(roundedRect: spot.0.insetBy(dx: -4, dy: -1), cornerRadius: 6)
                    context.fill(pill, with: .color(.black.opacity(0.55)))
                    context.draw(label, in: spot.0)
                }
            }
        }
        .allowsHitTesting(false)
        // Again once the lake has loaded, which can be after the picture.
        .task(id: "\(layers.contains(.wind)) \(view != nil)") {
            if layers.contains(.wind), let view { await ModelMapStore.shared.loadLandWind(at: view.grid.centre) }
        }
        .task(id: coloursKey) {
            guard let view, !view.hours.isEmpty, !coloursKey.isEmpty else { return }
            let layer = colourLayer, hour = view.hours[view.hourIndex()]
            if let image = await LakeRaster.drawn(view, hour: hour, layer: layer), !Task.isCancelled {
                colours = (view.lakeId, layer, LakeRaster.drawnFor(hour, layer: layer), image)
            }
        }
    }
}

/// The wind arrows on a satellite picture, as on the lake map: an even grid
/// over the whole picture, more arrows as it zooms in, the same size on screen.
/// On the water the wind is worked out between the lake's forecast points, on
/// land it is the wind map's. The arrow nearest each forecast
/// point carries its speed.
enum SatelliteWind {
    /// Draws on `context`, whose points are the screen's: the picture is `size`
    /// at zoom 1 and shows `zoom` times larger, its corner `offset` above and
    /// left of the drawing's corner; `visible` is the size drawn on. Each arrow and
    /// number is white with a dark edge, or black with a white edge where the
    /// picture under it is white (cloud, snow), judged from `brightness`.
    static func draw(
        in context: GraphicsContext, view: LakeView, land: LandWind?, box: [Double], size: CGSize,
        zoom: CGFloat, offset: CGPoint, visible: CGSize, brightness: PictureBrightness? = nil
    ) {
        guard !view.hours.isEmpty, box.count == 4, size.width > 0, size.height > 0, zoom > 0 else { return }
        let hour = view.hours[view.hourIndex()]
        func point(_ lon: Double, _ lat: Double) -> CGPoint {
            CGPoint(x: (lon - box[0]) / (box[2] - box[0]) * size.width, y: (box[3] - lat) / (box[3] - box[1]) * size.height)
        }
        let rings = view.outline.filter { $0.count > 2 }.map { ring in ring.map { point($0[0], $0[1]) } }
        let water = CGMutablePath()
        for ring in rings {
            water.addLines(between: ring)
            water.closeSubpath()
        }
        let widthM = (box[2] - box[0]) * 111_320 * cos((box[1] + box[3]) / 2 * .pi / 180)
        let samples = zip(view.points, hour.wind).compactMap { p, wind -> WindArrows.Sample? in
            guard let from = wind.fromDeg, let speed = wind.speedMs else { return nil }
            return WindArrows.Sample(point: point(p.lon, p.lat), towardDeg: from + 180, speedMs: speed)
        }
        // The part of the picture on screen, in its own points; arrows stay on the picture.
        let area = CGRect(x: offset.x / zoom, y: offset.y / zoom, width: visible.width / zoom, height: visible.height / zoom)
            .intersection(CGRect(origin: .zero, size: size))
        let spacing = WindArrows.spacing / zoom
        // On land the wind map's forecast, at the place the picture shows.
        var onLand: ((CGPoint) -> (towardDeg: Double, speedMs: Double)?)?
        if let land {
            onLand = { p in
                let lat = box[3] - Double(p.y / size.height) * (box[3] - box[1])
                let lon = box[0] + Double(p.x / size.width) * (box[2] - box[0])
                return land.at(MKMapPoint(CLLocationCoordinate2D(latitude: lat, longitude: lon)))
            }
        }
        let blend = CGFloat(WindArrows.blendM / widthM) * size.width
        let arrows = WindArrows.arrows(
            in: area, spacing: spacing, water: water, from: samples,
            land: onLand, shore: WindArrows.Shore(rings: rings), blend: blend)
        func screen(_ p: CGPoint) -> CGPoint { CGPoint(x: p.x * zoom - offset.x, y: p.y * zoom - offset.y) }

        // Whether the picture is white under a point of the picture, within `reach` screen points.
        func bright(_ p: CGPoint, reach: CGFloat) -> Bool {
            guard let brightness else { return false }
            return brightness.isBright(
                around: CGPoint(x: p.x / size.width, y: p.y / size.height),
                radius: reach / zoom / max(size.width, size.height))
        }
        func colors(bright: Bool) -> (edge: Color, core: Color) {
            bright ? (.white.opacity(0.9), .black) : (.black.opacity(0.6), .white)
        }
        let style = StrokeStyle(lineWidth: 2, lineCap: .round, lineJoin: .round)
        // On land as on the water, at full strength: only black or white, by what lies under each arrow.
        for light in [false, true] {
            var path = Path()
            for a in arrows {
                let length = WindArrows.length(a.speedMs)
                guard bright(a.at, reach: length / 2) == light else { continue }
                path.addPath(LakeArrow.path(at: screen(a.at), towardDeg: a.towardDeg, length: length))
            }
            guard !path.isEmpty else { continue }
            let (edge, core) = colors(bright: light)
            context.stroke(path, with: .color(edge), style: StrokeStyle(lineWidth: 3.5, lineCap: .round, lineJoin: .round))
            context.stroke(path, with: .color(core), style: style)
        }
        // Each forecast point's speed, at the tail of the arrow nearest it, with a
        // halo in the edge colour so it reads on cloud and on dark water alike.
        for s in samples {
            var best: WindArrows.Arrow?
            var bestD = Double(spacing * spacing)
            for a in arrows {
                let dx = Double(a.at.x - s.point.x), dy = Double(a.at.y - s.point.y)
                let d = dx * dx + dy * dy
                if d <= bestD {
                    best = a
                    bestD = d
                }
            }
            guard let best else { continue }
            let r = best.towardDeg * .pi / 180
            let half = WindArrows.length(best.speedMs) / 2 + 6
            let offsetX = -CGFloat(sin(r)) * half, offsetY = CGFloat(cos(r)) * half
            let (edge, core) = colors(bright: bright(CGPoint(x: best.at.x + offsetX / zoom, y: best.at.y + offsetY / zoom), reach: 6))
            let at = screen(best.at)
            var number = context
            number.addFilter(.shadow(color: edge, radius: 1))
            number.addFilter(.shadow(color: edge, radius: 1))
            number.draw(
                Text(Format.windNumber(s.speedMs)).font(.caption2.weight(.bold)).foregroundStyle(core),
                at: CGPoint(x: at.x + offsetX, y: at.y + offsetY), anchor: .center
            )
        }
    }
}

/// How far a zoomable view is zoomed and moved, for layers drawn on the screen above it.
@Observable
final class ZoomTracker {
    var scale: CGFloat = 1
    var offset: CGPoint = .zero
    /// The scroll view's size on screen.
    var viewSize: CGSize = .zero

    /// The part of the content in sight, in the content's own points.
    var visible: CGRect {
        CGRect(x: offset.x / scale, y: offset.y / scale, width: viewSize.width / scale, height: viewSize.height / scale)
    }
}
