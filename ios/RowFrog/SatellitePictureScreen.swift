import MapKit
import SwiftUI

/// The picture on its own, filling the screen, with pinch to zoom, drag to
/// move, a double tap to zoom in or back, and the same switches.
struct SatellitePictureScreen: View {
    let lakeID: String
    let picture: SatellitePicture
    @State var kind: SatellitePicture.Kind
    var clubID: String?
    var overLake = true
    @State private var zoom = ZoomTracker()
    @Environment(\.dismiss) private var dismiss
    @Environment(\.displayScale) private var displayScale
    @MainActor private var layers: SatelliteLayers { .shared }

    // The panels and buttons over the map stop growing at the largest standard
    // text size: larger, they covered the map and their lines broke apart.
    var body: some View { screen.dynamicTypeSize(...DynamicTypeSize.xxxLarge) }

    @ViewBuilder
    private var screen: some View {
        NavigationStack {
            VStack(spacing: 10) {
                if picture.hasChoice {
                    SatelliteKindPicker(picture: picture, kind: $kind)
                        .padding(.horizontal)
                }
                GeometryReader { geo in
                    // The whole picture fits at first, however the lake lies.
                    let fit = min(geo.size.width, geo.size.height * picture.aspectRatio)
                    if let shot = picture.shot(kind) {
                        let size = CGSize(width: fit, height: fit / picture.aspectRatio)
                        ZoomableView(size: size, focus: focus(in: size, view: geo.size), tracker: zoom, maxZoom: maxZoom(fit: fit)) {
                            SatelliteImage(lakeID: lakeID, picture: picture, shot: shot, clubID: clubID, marksOnScreen: true, zoom: zoom)
                                .frame(width: fit, height: fit / picture.aspectRatio)
                        }
                        // No .id(kind): switching pictures keeps the zoom and position.
                        .overlay {
                            // On the screen rather than in the picture, so lines, club marks,
                            // names and arrows stay sharp and the same size when zoomed in,
                            // with more arrows, as on the lake map.
                            SatelliteOverlay(
                                lakeID: lakeID, picture: picture, layers: layers.on, clubID: clubID,
                                cloudy: shot.lakeCloud >= 0.5, shot: shot, screen: (size, zoom.scale, zoom.offset))
                        }
                        .overlay { SatelliteColdBadge(lakeID: lakeID, picture: picture, clubID: clubID, screen: (size, zoom.scale, zoom.offset)) }
                    }
                }
                if let shot = picture.shot(kind) {
                    VStack(alignment: .leading, spacing: 8) {
                        SatelliteCaption(picture: picture, shot: shot, overLake: overLake)
                        SatelliteLayerChips(lakeID: lakeID, picture: picture, clubID: clubID, boatButton: true)
                    }
                    .padding(.horizontal)
                    .frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            .padding(.bottom, 8)
            .navigationTitle(tr("Satellite picture"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                CloseToolbarItem { dismiss() }
            }
        }
        // Opening the full view asks for the pictures, also when saving data.
        .onAppear { SatellitePictureStore.shared.allowDownloads(lakeID) }
        // Lakes up to about 37 km load all their tiles at once, so zooming in is
        // sharp straight away; the three biggest only the tiles in sight (SharpTiles).
        .task(id: kind) {
            guard let sharp = picture.sharp, let shot = picture.shot(kind), shot.overview == nil else { return }
            for row in 0..<sharp.rows {
                for column in 0..<sharp.columns {
                    if let url = SatellitePictureStore.shared.tileURL(lakeID, shot: shot, row: row, column: column) {
                        _ = await SatellitePictureStore.shared.tile(url)
                    }
                }
            }
        }
    }

    /// The most the picture zooms in when it opens filling the width.
    static let maxOpeningZoom: CGFloat = 1.5

    /// Big lakes with 10 m tiles zoom until a tile pixel is two screen pixels.
    private func maxZoom(fit: CGFloat) -> CGFloat {
        guard let sharp = picture.sharp, picture.shot(kind)?.tiles != nil, fit > 0 else { return 6 }
        return max(6, CGFloat(sharp.width) / (fit * displayScale) * 2)
    }

    /// Where the picture opens: the saved routes on this lake, all of them in
    /// view; without routes the page's club, with the picture filling the width.
    /// Filling the width is skipped when it would zoom in more than 1.5 times
    /// (a long lake on a wide iPad screen showed only its north tip): then the
    /// whole picture opens.
    private func focus(in size: CGSize, view: CGSize) -> ZoomFocus? {
        guard let box = picture.bbox, box.count == 4 else { return nil }
        func point(_ lon: Double, _ lat: Double) -> CGPoint {
            CGPoint(x: (lon - box[0]) / (box[2] - box[0]) * size.width, y: (box[3] - lat) / (box[3] - box[1]) * size.height)
        }
        let points = RouteStore.shared.routes(on: lakeID).flatMap(\.points).map { point($0.lon, $0.lat) }
        if let minX = points.map(\.x).min(), let maxX = points.map(\.x).max(),
            let minY = points.map(\.y).min(), let maxY = points.map(\.y).max()
        {
            return .whole(CGRect(x: minX, y: minY, width: maxX - minX, height: maxY - minY).insetBy(dx: -24, dy: -24))
        }
        guard size.width > 0, view.width / size.width <= Self.maxOpeningZoom else { return nil }
        let club = LakeViewStore.shared.views[lakeID, club: clubID]?.clubs.first { $0.id == clubID }
        return .fillWidth(around: club.map { point($0.launchPoint.lon, $0.launchPoint.lat) })
    }
}

/// The lake view's life-jacket badge in the picture's corner while the water is
/// cold, as on the lake map (owner's pick 2026-10-27), with the blue shore line.
struct SatelliteColdBadge: View {
    let lakeID: String
    let picture: SatellitePicture
    /// The page's club, whose boat sets the life-jacket limit.
    var clubID: String?
    /// The full view: the picture's size at zoom 1, how far it is zoomed and moved.
    var screen: (size: CGSize, zoom: CGFloat, offset: CGPoint)?

    var body: some View {
        // It explains the blue shore, so it shows only with the shore line.
        if SatelliteLayers.shared.on.contains(.shore), let view = LakeViewStore.shared.views[lakeID, club: clubID], let kit = view.coldWaterKit {
            GeometryReader { geo in
                let estimated = view.waterC == nil
                let text = kit.title
                let full = CGSize(width: Self.textWidth(text) + 50, height: 34)
                let place = BadgePlacement.choose(
                    shore: shore(view, in: geo.size), size: geo.size, badge: full,
                    compact: CGSize(width: 34, height: 34))
                Group {
                    if place.compact {
                        ColdWaterGlyph(kit: kit)
                            .font(.subheadline.weight(.semibold))
                            .frame(width: 34, height: 34)
                            .background(.regularMaterial, in: Circle())
                    } else {
                        ColdWaterBadge(kit: kit, estimated: estimated)
                            .background(.regularMaterial, in: Capsule())
                    }
                }
                .padding(BadgePlacement.inset)
                .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: place.alignment)
            }
            .allowsHitTesting(false)
        }
    }

    /// The shore in the badge's own points, as the overlay draws it.
    private func shore(_ view: LakeView, in size: CGSize) -> [[CGPoint]] {
        guard let box = picture.bbox, box.count == 4 else { return [] }
        let full = screen?.size ?? size, zoom = screen?.zoom ?? 1, offset = screen?.offset ?? .zero
        return view.outline.map { ring in
            ring.map { p in
                CGPoint(
                    x: (p[0] - box[0]) / (box[2] - box[0]) * full.width * zoom - offset.x,
                    y: (box[3] - p[1]) / (box[3] - box[1]) * full.height * zoom - offset.y)
            }
        }
    }

    private static func textWidth(_ text: String) -> CGFloat {
        let font = UIFont.systemFont(ofSize: UIFont.preferredFont(forTextStyle: .subheadline).pointSize, weight: .semibold)
        return ceil((text as NSString).size(withAttributes: [.font: font]).width)
    }
}

/// Where the life-jacket badge goes on a satellite picture: the first corner
/// (top left, top right, bottom left, bottom right) where it covers neither the
/// shore line nor the water; if none is free, just the symbol, in the corner
/// where it covers least.
enum BadgePlacement {
    static let inset: CGFloat = 8

    static func choose(shore: [[CGPoint]], size: CGSize, badge: CGSize, compact: CGSize) -> (alignment: Alignment, compact: Bool) {
        let corners: [Alignment] = [.topLeading, .topTrailing, .bottomLeading, .bottomTrailing]
        if let free = corners.first(where: { overlap(rect(for: $0, badge, in: size), shore) == 0 }) {
            return (free, false)
        }
        let best = corners.min { overlap(rect(for: $0, compact, in: size), shore) < overlap(rect(for: $1, compact, in: size), shore) }
        return (best ?? .topLeading, true)
    }

    static func rect(for corner: Alignment, _ badge: CGSize, in size: CGSize) -> CGRect {
        let x = corner.horizontal == .leading ? inset : size.width - inset - badge.width
        let y = corner.vertical == .top ? inset : size.height - inset - badge.height
        // A few points around it, so the shore line's width stays clear too.
        return CGRect(x: x, y: y, width: badge.width, height: badge.height).insetBy(dx: -3, dy: -3)
    }

    /// How much of the shore runs through the rectangle (points along it every
    /// 3 pt), or 1 when the rectangle sits on open water inside the shore.
    static func overlap(_ rect: CGRect, _ shore: [[CGPoint]]) -> Int {
        var hits = 0
        for ring in shore where ring.count > 1 {
            for (a, b) in zip(ring, ring.dropFirst() + [ring[0]]) {
                let steps = max(1, Int((hypot(b.x - a.x, b.y - a.y) / 3).rounded(.up)))
                for i in 0...steps {
                    let t = CGFloat(i) / CGFloat(steps)
                    if rect.contains(CGPoint(x: a.x + (b.x - a.x) * t, y: a.y + (b.y - a.y) * t)) { hits += 1 }
                }
            }
        }
        if hits == 0 && inside(CGPoint(x: rect.midX, y: rect.midY), shore) { return 1 }
        return hits
    }

    /// Even-odd test, so islands count as land.
    static func inside(_ point: CGPoint, _ shore: [[CGPoint]]) -> Bool {
        var inside = false
        for ring in shore where ring.count > 2 {
            var j = ring.count - 1
            for i in ring.indices {
                let a = ring[i], b = ring[j]
                if (a.y > point.y) != (b.y > point.y), point.x < (b.x - a.x) * (point.y - a.y) / (b.y - a.y) + a.x {
                    inside.toggle()
                }
                j = i
            }
        }
        return inside
    }
}

/// The 10 m tiles in sight, once the picture is zoomed in further than the one
/// below them (`below`, its width in pixels) is sharp.
struct SharpTiles: View {
    let lakeID: String
    let shot: SatellitePicture.Shot
    let sharp: SatellitePicture.Sharp
    let zoom: ZoomTracker
    let below: CGFloat
    @Environment(\.displayScale) private var displayScale

    var body: some View {
        GeometryReader { geo in
            let size = geo.size
            if size.width * zoom.scale * displayScale > below * 1.1 {
                // A little beyond the screen, so tiles are there before they come into sight.
                let visible = zoom.visible.insetBy(dx: -size.width * 0.05, dy: -size.height * 0.05)
                ForEach(cells(in: visible, size: size), id: \.self) { cell in
                    let rect = sharp.rect(row: cell[0], column: cell[1], in: size)
                    SharpTile(url: SatellitePictureStore.shared.tileURL(lakeID, shot: shot, row: cell[0], column: cell[1]))
                        .frame(width: rect.width, height: rect.height)
                        .position(x: rect.midX, y: rect.midY)
                }
            }
        }
    }

    private func cells(in visible: CGRect, size: CGSize) -> [[Int]] {
        var out: [[Int]] = []
        for row in 0..<sharp.rows {
            for column in 0..<sharp.columns where sharp.rect(row: row, column: column, in: size).intersects(visible) {
                out.append([row, column])
            }
        }
        return out
    }
}

/// One tile; clear until it has loaded, so the picture below shows meanwhile.
struct SharpTile: View {
    let url: URL?
    @State private var image: UIImage?

    var body: some View {
        Group {
            if let image {
                Image(uiImage: image).resizable()
            } else {
                Color.clear
            }
        }
        .task(id: url) {
            image = nil
            if let url { image = await SatellitePictureStore.shared.tile(url) }
        }
    }
}

/// How a zoomable picture first shows: one part of it whole, or filling the
/// width around a point (the middle when there is none).
enum ZoomFocus: Equatable {
    case whole(CGRect)
    case fillWidth(around: CGPoint?)
}

/// A scroll view that reports each layout pass.
final class LayoutScrollView: UIScrollView {
    var laidOut: ((UIScrollView) -> Void)?

    override func layoutSubviews() {
        super.layoutSubviews()
        laidOut?(self)
    }
}

/// SwiftUI content in a UIKit scroll view, which zooms and pans like Photos.
/// The content keeps its size; the scroll view scales it up to 6 times.
struct ZoomableView<Content: View>: UIViewRepresentable {
    let size: CGSize
    var focus: ZoomFocus?
    /// Told the zoom and position after every move, for layers drawn above.
    var tracker: ZoomTracker?
    /// How close the picture may be zoomed: 6 times, more for the 10 m tiles of big lakes.
    var maxZoom: CGFloat = 6
    @ViewBuilder let content: Content

    func makeUIView(context: Context) -> UIScrollView {
        let scroll = LayoutScrollView()
        // The scroll view only knows its size once laid out: centre and zoom then,
        // also after a new picture or a turn of the phone.
        let coordinator = context.coordinator
        scroll.laidOut = { [weak coordinator] scroll in coordinator?.laidOut(scroll) }
        scroll.delegate = context.coordinator
        scroll.minimumZoomScale = 1
        scroll.maximumZoomScale = 6
        scroll.bouncesZoom = true
        scroll.showsHorizontalScrollIndicator = false
        scroll.showsVerticalScrollIndicator = false
        scroll.contentInsetAdjustmentBehavior = .never
        let host = context.coordinator.host
        host.view.backgroundColor = .clear
        host.view.frame = CGRect(origin: .zero, size: size)
        scroll.addSubview(host.view)
        scroll.contentSize = size
        let doubleTap = UITapGestureRecognizer(target: context.coordinator, action: #selector(Coordinator.doubleTapped(_:)))
        doubleTap.numberOfTapsRequired = 2
        scroll.addGestureRecognizer(doubleTap)
        return scroll
    }

    func updateUIView(_ scroll: UIScrollView, context: Context) {
        context.coordinator.host.rootView = AnyView(content)
        context.coordinator.focus = focus
        context.coordinator.tracker = tracker
        if scroll.maximumZoomScale != maxZoom { scroll.maximumZoomScale = maxZoom }
        if context.coordinator.size != size {
            let old = context.coordinator.size, zoom = scroll.zoomScale
            // The part of the picture in the middle of the screen, as a share of it.
            let middle = CGPoint(
                x: (scroll.contentOffset.x + scroll.bounds.width / 2) / max(old.width * zoom, 1),
                y: (scroll.contentOffset.y + scroll.bounds.height / 2) / max(old.height * zoom, 1))
            context.coordinator.size = size
            scroll.zoomScale = 1
            context.coordinator.host.view.frame = CGRect(origin: .zero, size: size)
            scroll.contentSize = size
            if context.coordinator.touched {
                // Once the user has a view, a new fit (another caption, a turn) keeps it.
                scroll.zoomScale = zoom
                context.coordinator.centre(scroll)
                scroll.contentOffset = CGPoint(
                    x: middle.x * size.width * zoom - scroll.bounds.width / 2,
                    y: middle.y * size.height * zoom - scroll.bounds.height / 2)
            } else {
                context.coordinator.focused = false
            }
        }
        context.coordinator.centre(scroll)
        scroll.setNeedsLayout()
    }

    func makeCoordinator() -> Coordinator { Coordinator(content: AnyView(content), size: size) }

    final class Coordinator: NSObject, UIScrollViewDelegate {
        let host: UIHostingController<AnyView>
        var size: CGSize
        var focus: ZoomFocus?
        var tracker: ZoomTracker?
        /// Whether the first view (zoom and position) was set for this size.
        var focused = false
        /// Whether the user has moved or zoomed: then switching pictures or a
        /// new size keeps their view.
        var touched = false
        private var bounds = CGSize.zero

        init(content: AnyView, size: CGSize) {
            host = UIHostingController(rootView: content)
            // The picture sits in the scroll view, not at the screen's edges.
            host.safeAreaRegions = []
            self.size = size
        }

        func viewForZooming(in scrollView: UIScrollView) -> UIView? { host.view }

        func laidOut(_ scroll: UIScrollView) {
            guard scroll.bounds.width > 0, scroll.bounds.height > 0 else { return }
            report(scroll)
            if scroll.bounds.size != bounds {
                bounds = scroll.bounds.size
                // Until the user moves or zooms, a new size opens on the focus again.
                if !touched { focused = false }
            }
            centre(scroll)
            guard !focused else { return }
            focused = true
            applyFocus(scroll)
        }

        /// Zooms to the focus and puts it in the middle of the screen.
        private func applyFocus(_ scroll: UIScrollView) {
            guard let focus, size.width > 0, size.height > 0 else { return }
            let view = scroll.bounds.size
            let scale: CGFloat
            let middle: CGPoint
            switch focus {
            case let .whole(rect):
                scale = min(view.width / max(rect.width, 1), view.height / max(rect.height, 1))
                middle = CGPoint(x: rect.midX, y: rect.midY)
            case let .fillWidth(point):
                scale = view.width / size.width
                middle = point ?? CGPoint(x: size.width / 2, y: size.height / 2)
            }
            // Screenshots: -RWSatelliteZoom n opens n times closer.
            let extra = max(UserDefaults.standard.double(forKey: DefaultsKey.satelliteZoom), 1)
            scroll.zoomScale = min(max(scale * extra, scroll.minimumZoomScale), scroll.maximumZoomScale)
            centre(scroll)
            let z = scroll.zoomScale
            let inset = scroll.contentInset
            let x = min(max(middle.x * z - view.width / 2, -inset.left), scroll.contentSize.width + inset.right - view.width)
            let y = min(max(middle.y * z - view.height / 2, -inset.top), scroll.contentSize.height + inset.bottom - view.height)
            scroll.contentOffset = CGPoint(x: x, y: y)
        }

        func scrollViewDidZoom(_ scrollView: UIScrollView) {
            centre(scrollView)
            report(scrollView)
        }

        func scrollViewDidScroll(_ scrollView: UIScrollView) { report(scrollView) }

        func scrollViewWillBeginDragging(_ scrollView: UIScrollView) { touched = true }

        func scrollViewWillBeginZooming(_ scrollView: UIScrollView, with view: UIView?) { touched = true }

        /// Tells the tracker where the content now sits: its corner is the
        /// content offset above and left of the scroll view's corner.
        private func report(_ scroll: UIScrollView) {
            guard let tracker else { return }
            if tracker.scale != scroll.zoomScale { tracker.scale = scroll.zoomScale }
            if tracker.offset != scroll.contentOffset { tracker.offset = scroll.contentOffset }
            if tracker.viewSize != scroll.bounds.size { tracker.viewSize = scroll.bounds.size }
        }

        /// Keeps the picture in the middle while it is smaller than the screen.
        func centre(_ scroll: UIScrollView) {
            let content = host.view.frame.size
            let dx = max(0, (scroll.bounds.width - content.width) / 2)
            let dy = max(0, (scroll.bounds.height - content.height) / 2)
            let inset = UIEdgeInsets(top: dy, left: dx, bottom: dy, right: dx)
            if scroll.contentInset != inset { scroll.contentInset = inset }
        }

        @objc func doubleTapped(_ gesture: UITapGestureRecognizer) {
            guard let scroll = gesture.view as? UIScrollView else { return }
            touched = true
            if scroll.zoomScale > 1.01 {
                scroll.setZoomScale(1, animated: true)
            } else {
                let point = gesture.location(in: host.view)
                let zoomed = CGSize(width: scroll.bounds.width / 3, height: scroll.bounds.height / 3)
                scroll.zoom(
                    to: CGRect(
                        x: point.x - zoomed.width / 2, y: point.y - zoomed.height / 2,
                        width: zoomed.width, height: zoomed.height), animated: true)
            }
        }
    }
}

/// What the picture and the switched-on layers show. Layers that are off are
/// left out, with a line pointing to the switches.
struct SatelliteLegend: View {
    let lakeID: String
    let picture: SatellitePicture
    var clubID: String? = nil
    @MainActor private var layers: SatelliteLayers { .shared }
    @Environment(\.dismiss) private var dismiss
    /// Stripes on the water now, while the whole lake is red or amber.
    @MainActor private var stripes: Light? {
        guard let view = LakeViewStore.shared.views[lakeID, club: clubID], !view.hours.isEmpty else { return nil }
        return view.hours[view.hourIndex()].lakeWide.stripes
    }

    var body: some View {
        let on = layers.on, stripes = self.stripes
        NavigationStack {
            List {
                Section(tr("The picture")) {
                    row(Image(systemName: "photo"), tr("A true-colour photo from the Sentinel-2 satellites, as a camera would see it from space."))
                    row(Image(systemName: "cloud.fill").foregroundStyle(.white, .gray), tr("White and grey: clouds, haze, or snow and ice on the ground."))
                    row(Image(systemName: "drop.fill").foregroundStyle(Color(red: 0.1, green: 0.2, blue: 0.3)), tr("Dark blue to black: open water."))
                }
                if on.contains(.light) {
                    Section(tr("Rowing light")) {
                        LakeLegend(layer: .light, clubID: clubID).padding(.vertical, 4)
                        if stripes == .red {
                            row(
                                Image(systemName: "line.diagonal").foregroundStyle(.red),
                                tr("Grey with red stripes: the whole lake is red now (official warning or darkness)."))
                        } else if stripes == .amber {
                            row(
                                Image(systemName: "line.diagonal").foregroundStyle(.orange),
                                tr("Amber stripes: the whole lake is amber now (the last hour before sunset, official warning)."))
                        }
                        MapBoatNote(clubID: clubID)
                    }
                }
                if on.contains(.waves) {
                    Section(tr("Waves")) { LakeLegend(layer: .waves, clubID: clubID).padding(.vertical, 4) }
                }
                if on.contains(.wind) {
                    Section(tr("Wind")) {
                        row(
                            Image(systemName: "arrow.up.right").fontWeight(.bold),
                            tr(
                                "Points where the wind blows to in the current hour, estimated between the forecast points, with more arrows as you zoom in; longer arrows mean stronger wind. The number is the wind speed at a forecast point. On land the arrows show the weather map's wind forecast for each place."
                            ))
                    }
                }
                if on.contains(.ice), picture.ice != nil {
                    Section(tr("Ice map")) {
                        row(swatch(Color(red: 1, green: 1, blue: 1)), tr("Snow-covered ice"))
                        row(swatch(Color(red: 200 / 255, green: 235 / 255, blue: 1)), tr("Clear ice"))
                        row(swatch(Color(red: 0, green: 90 / 255, blue: 200 / 255).opacity(0.5)), tr("Open water"))
                    }
                }
                if !on.isDisjoint(with: [.shore, .clubs, .routes]) {
                    Section(tr("Lines and marks")) {
                        if on.contains(.shore) {
                            if let cold = LakeViewStore.shared.views[lakeID, club: clubID]?.coldShore {
                                row(
                                    line(cold.color),
                                    tr(
                                        "Blue shore: the water is cold. Bring a life jacket; light blue below %@, deeper blue below %@.",
                                        Format.temperature(AppSettings.shared.limits(at: clubID).value(.lifeJacket)),
                                        Format.temperature(RowingLimits.coldWaterC)))
                            } else {
                                row(line(.white), tr("Shore line: white on a clear picture, dark blue on a cloudy one"))
                            }
                        }
                        if on.contains(.routes) { row(line(.yellow), tr("Your saved routes on this lake")) }
                        if on.contains(.clubs) {
                            row(ClubMarkIcon(color: .blue, symbol: LocationStore.markSymbol(for: clubID)), ClubMarkIcon.pageClubText(clubID))
                            row(ClubMarkIcon(color: .gray), tr("Other clubs on the lake"))
                            row(
                                ClubMarkIcon(color: .blue, symbol: ClubMarks.launchSymbol),
                                tr("Zoomed in: the club's pin moves to the club's own place in the map app, and oars mark the launch point the forecast is for")
                            )
                        }
                    }
                }
                Section {
                    Text(tr("Switch layers on and off with the buttons under the picture."))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            .navigationTitle(tr("Legend"))
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                CloseToolbarItem { dismiss() }
            }
        }
        .presentationDetents([.medium, .large])
    }

    private func swatch(_ color: Color) -> some View {
        RoundedRectangle(cornerRadius: 3).fill(color).frame(width: 22, height: 14)
            .overlay(RoundedRectangle(cornerRadius: 3).stroke(.secondary.opacity(0.5), lineWidth: 0.5))
    }

    private func line(_ color: Color) -> some View {
        Capsule().fill(color).frame(width: 22, height: 3).shadow(color: .black.opacity(0.6), radius: 1)
    }

    private func row(_ symbol: some View, _ text: String) -> some View {
        HStack(alignment: .firstTextBaseline, spacing: 12) {
            symbol.frame(width: 28)
            Text(text).font(.subheadline)
        }
    }
}

extension EnvironmentValues {
    /// The club page's visible height, between the status bar and the page bar.
    var pageHeight: CGFloat? {
        get { self[SatellitePictureCard.PageHeightKey.self] }
        set { self[SatellitePictureCard.PageHeightKey.self] = newValue }
    }
}
