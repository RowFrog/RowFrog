import MapKit
import SwiftUI

/// Sentinel-2 pictures of a lake, published by the backend
/// (backend/rowfrog/sources/sentinel2.py, scripts/publish_static.py) next to
/// the lake view: lakes/<id>/satellite describes them, the pictures lie beside it.
struct SatellitePicture: Decodable, Hashable {
    /// One picture: the day of the pass and how much of the lake was under cloud.
    struct Shot: Decodable, Hashable {
        /// Calendar day, "yyyy-MM-dd".
        let date: String
        /// Share of the lake under cloud, 0...1.
        let lakeCloud: Double
        /// File name beside the description, e.g. "satellite-latest.jpg".
        let image: String
        /// The latest picture: share under cloud over about 2 x 2 km around each club in use, by club id.
        var clubCloud: [String: Double]?
        /// Big lakes in use: the folder of this pass's 10 m tiles ("<row>-<col>.jpg").
        var tiles: String?
        /// The three biggest lakes: a 2500 px picture for the full view, before the tiles.
        var overview: String?
        /// Share of the picture the pass did not photograph (the edge of its strip), drawn
        /// grey by the backend; missing when it saw the whole frame (decision 0056).
        var gap: Double?

        /// A short mark of the picture file's content: it changes when the same day's
        /// pass is drawn again, so a copy kept under the day's address is not shown
        /// beside the new caption (7 Dec 2026, a grey strip the "i" did not explain).
        var v: String?

        /// Whether part of the picture is the grey "not photographed" area.
        var hasGap: Bool { (gap ?? 0) > 0 }

        /// The day for the picture's address, with its content mark where there is one.
        var addressDay: String { v.map { "\(date)-\($0)" } ?? date }

        var day: Date? { SatellitePicture.parser.date(from: date) }
    }

    /// Winter only: the satellite ice map of the lake, drawn over the picture.
    struct IceMap: Decodable, Hashable {
        let date: String
        let seenShare: Double
        let iceShare: Double
        /// West, south, east, north.
        let bbox: [Double]
        let image: String
        /// A short mark of ice.png's content (always that name), as Shot.v.
        var v: String?
        /// "Ice: Copernicus Land Monitoring Service (Lake Ice Extent) · Contains modified Copernicus
        /// Service information 2026", shown after the picture's credit while the map is on (decision 0109).
        var attribution: String?

        /// The day for the map's address, with its content mark where there is one.
        var addressDay: String { v.map { "\(date)-\($0)" } ?? date }
    }

    /// Big lakes in use: the picture at Sentinel-2's own 10 m, as tiles over
    /// the same box, `tile` pixels square (smaller along the right and bottom).
    struct Sharp: Decodable, Hashable {
        let width: Int
        let height: Int
        let tile: Int
        let rows: Int
        let columns: Int

        /// Where tile (row, column) lies in a picture of `size`.
        func rect(row: Int, column: Int, in size: CGSize) -> CGRect {
            let x0 = CGFloat(column * tile) / CGFloat(width), x1 = CGFloat(min(width, (column + 1) * tile)) / CGFloat(width)
            let y0 = CGFloat(row * tile) / CGFloat(height), y1 = CGFloat(min(height, (row + 1) * tile)) / CGFloat(height)
            return CGRect(x: x0 * size.width, y: y0 * size.height, width: (x1 - x0) * size.width, height: (y1 - y0) * size.height)
        }
    }

    /// The area both pictures show: west, south, east, north.
    var bbox: [Double]?
    var width: Int?
    var height: Int?
    /// The newest pass, however cloudy.
    var latest: Shot?
    /// In cloudy weeks: a newer pass than the clearest with most of the lake free of cloud.
    var mostlyClear: Shot?
    /// The newest pass with the lake (nearly) free of cloud.
    var clearest: Shot?
    var ice: IceMap?
    var attribution: String?
    var sharp: Sharp?

    /// The picture's frame, short: it changes when the frame does (a small water
    /// shown wider, a corrected outline), so a copy kept for the same day but the
    /// old frame is never shown under the new frame's shore line.
    var frameKey: String? {
        guard let bbox, let width, let height else { return nil }
        let text = bbox.map { String(format: "%.5f", $0) }.joined(separator: ",") + "|\(width)x\(height)"
        // FNV-1a: the same on every run, unlike hashValue.
        var hash: UInt32 = 2_166_136_261
        for byte in text.utf8 { hash = (hash ^ UInt32(byte)) &* 16_777_619 }
        return String(format: "%08x", hash)
    }

    var aspectRatio: CGFloat {
        guard let width, let height, width > 0, height > 0 else { return 1.6 }
        return CGFloat(width) / CGFloat(height)
    }

    /// The pictures to choose from, each a different pass.
    var kinds: [Kind] {
        var dates: Set<String> = []
        return Kind.allCases.filter { kind in
            guard let shot = shot(kind, fallback: false) else { return false }
            return dates.insert(shot.date).inserted
        }
    }

    var hasChoice: Bool { kinds.count > 1 }

    /// From this share of cloud over the club and around it, the card opens on the clearest picture.
    static let coveredFrom = 0.9

    /// The picture a card opens on: the clearest when the latest is covered over the club's
    /// 2 x 2 km (else over the whole lake) and the clearest is another pass, otherwise the
    /// first to pick. The latest stays one tap away (owner 12 Nov 2026, docs/decisions/0024;
    /// the website's startKind in web/public/app/satellite.js does the same).
    func startKind(clubID: String?) -> Kind {
        let first = kinds.first ?? .latest
        guard let latest, let clearest, clearest.date != latest.date, kinds.contains(.clearest) else { return first }
        let cloud = clubID.flatMap { latest.clubCloud?[$0] } ?? latest.lakeCloud
        return cloud >= Self.coveredFrom ? .clearest : first
    }

    func shot(_ kind: Kind, fallback: Bool = true) -> Shot? {
        let own: Shot? =
            switch kind {
            case .latest: latest
            case .mostlyClear: mostlyClear
            case .clearest: clearest
            }
        return fallback ? own ?? latest ?? clearest : own
    }

    enum Kind: String, CaseIterable, Identifiable {
        case latest, mostlyClear, clearest
        var id: String { rawValue }
    }

    /// "yyyy-MM-dd" days; the card and full screen (other files) read them too.
    static let parser: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()
}

/// Satellite pictures change every few days at most, so one load per lake and app start is enough.
@MainActor
@Observable
final class SatellitePictureStore {
    static let shared = SatellitePictureStore(api: .published())

    /// Each lake's load: its list of passes, whether a load is running and
    /// whether the last one failed, one state at a time (Loadable).
    private(set) var states: [String: Loadable<SatellitePicture, RefreshFailure>] = [:]
    /// The lakes' lists of passes, as loaded.
    var pictures: [String: SatellitePicture] { states.compactMapValues(\.value) }

    /// The lake has no pictures (or they could not be read): not asked again
    /// until a pull to refresh.
    func missing(_ lakeID: String) -> Bool { states[lakeID].map { $0.value == nil && $0.hasFailed } ?? false }
    let api: APIClient

    nonisolated init(api: APIClient) { self.api = api }

    func load(_ lakeID: String) async {
        // A list kept from the last run (primeKept) is shown, but still asked for again.
        let primed = self.primed.remove(lakeID) != nil
        guard primed || states[lakeID]?.value == nil, !missing(lakeID) else { return }
        await fetch(lakeID)
    }

    /// Lakes whose kept list a cold start put up; their first `load` still asks the server.
    @ObservationIgnored private var primed: Set<String> = []

    /// Cold start (ColdStart.prime, decision 0046): the lake's list of passes
    /// kept from the last run, and the picture the card opens with from the
    /// cache folder, so the card is filled in the first frame.
    func primeKept(_ lakeID: String, clubID: String?) {
        guard states[lakeID] == nil, let picture: SatellitePicture = api.keptNow("lakes/\(lakeID)/satellite"),
            picture.latest != nil || picture.clearest != nil
        else { return }
        states[lakeID] = .loaded(picture)
        primed.insert(lakeID)
        // The card's picture, and the one a satellite background shows (backgroundImage), which
        // otherwise would wait for a read now that the list is there.
        let shots = [picture.shot(picture.startKind(clubID: clubID)), picture.clearest ?? picture.mostlyClear ?? picture.latest]
        for case let shot? in shots {
            guard let url = url(lakeID, file: shot.image, date: shot.addressDay), images[url] == nil,
                let data = try? Data(contentsOf: Self.cacheFile(for: url)), let image = UIImage(data: data)
            else { continue }
            images[url] = image
        }
    }

    /// Pull to refresh: asks again for the lake's list of passes. Only the pictures
    /// of a new pass download; one already here keeps its address (its day) and so
    /// comes from memory or the cache folder.
    func refresh(_ lakeID: String) async {
        if missing(lakeID) { states[lakeID] = nil }
        await fetch(lakeID)
    }

    /// When each lake's list last came from the server (refreshOnReturn).
    @ObservationIgnored private var fetchedAt: [String: Date] = [:]
    /// A list older than this is asked for again when the app comes back.
    static let refreshAfter: TimeInterval = 30 * 60

    /// Back in the app: lists older than `refreshAfter` are asked for again, so a new
    /// pass (or a picture drawn again) shows without a pull to refresh. Before 7 Dec 2026
    /// a list loaded once per app process (stale copies audit, finding 5).
    func refreshOnReturn(now: Date = .now) async {
        for lakeID in lakesToRefresh(now: now) { await fetch(lakeID) }
    }

    /// The loaded lakes whose list is older than `refreshAfter`.
    func lakesToRefresh(now: Date = .now) -> [String] {
        Self.due(loaded: states.keys.filter { states[$0]?.value != nil }, fetchedAt: fetchedAt, now: now)
    }

    /// Of the loaded lakes, those last fetched `refreshAfter` or longer ago (or never: a kept copy only).
    static func due(loaded: [String], fetchedAt: [String: Date], now: Date) -> [String] {
        loaded.filter { now.timeIntervalSince(fetchedAt[$0] ?? .distantPast) >= refreshAfter }.sorted()
    }

    private func fetch(_ lakeID: String) async {
        fetchedAt[lakeID] = .now
        states[lakeID] = .started(from: states[lakeID])
        do {
            let picture = try await api.satellitePicture(lakeID: lakeID)
            if picture.latest != nil || picture.clearest != nil {
                states[lakeID] = .loaded(picture)
                // Fetch all of them now, so switching between them never waits;
                // when saving data, only the one asked for (see `mayDownload`).
                for kind in picture.kinds where !DataSaver.shared.saving {
                    if let shot = picture.shot(kind), let url = url(lakeID, file: shot.image, date: shot.addressDay) {
                        Task { await image(url) }
                    }
                }
            } else if states[lakeID]?.value == nil {
                states[lakeID] = .failed(.notFound)
            } else {
                // No passes in the new list: the pictures already shown stay.
                states[lakeID] = states[lakeID]?.calledOff()
            }
        } catch let error as URLError where error.code != .badServerResponse {
            // Offline or a timeout: try again the next time the page opens. A lake
            // without pictures answers 404 (badServerResponse) and stays missing.
            states[lakeID] = states[lakeID]?.calledOff()
        } catch {
            // A refresh that fails keeps the pictures already shown.
            states[lakeID] = .started(from: states[lakeID]).failing(with: RefreshFailure(error))
        }
    }

    /// A file's address; the day it shows and the picture's frame keep caches
    /// from showing an older one.
    func url(_ lakeID: String, file: String, date: String) -> URL? {
        var components = URLComponents(url: api.url("lakes/\(lakeID)/\(file)"), resolvingAgainstBaseURL: false)
        components?.queryItems = [.init(name: "d", value: date)]
        if let frame = pictures[lakeID]?.frameKey { components?.queryItems?.append(.init(name: "f", value: frame)) }
        return components?.url
    }

    /// Pictures already shown in this run of the app, by address.
    private(set) var images: [URL: UIImage] = [:]
    private var loading: Set<URL> = []
    /// Lakes whose pictures the user asked for while the app saves data.
    private(set) var allowedLakes: Set<String> = []

    /// How bright each part of a shown picture is, for marks that must stand out from it.
    @ObservationIgnored private var brightnessMaps: [URL: PictureBrightness] = [:]

    /// The brightness of a picture already in memory; nil until it has loaded.
    func brightness(_ url: URL) -> PictureBrightness? {
        if let map = brightnessMaps[url] { return map }
        guard let image = images[url], let map = PictureBrightness(image) else { return nil }
        brightnessMaps[url] = map
        return map
    }

    /// Decoded tiles, which take 4 MB each: only as many as the cache holds,
    /// so panning around Bodensee doesn't fill the memory.
    private let tiles: NSCache<NSURL, UIImage> = {
        let cache = NSCache<NSURL, UIImage>()
        cache.totalCostLimit = 96 << 20
        return cache
    }()
    private var tileLoads: [URL: Task<UIImage?, Never>] = [:]

    /// A tile's address.
    func tileURL(_ lakeID: String, shot: SatellitePicture.Shot, row: Int, column: Int) -> URL? {
        guard let folder = shot.tiles else { return nil }
        return url(lakeID, file: "\(folder)/\(row)-\(column).jpg", date: shot.addressDay)
    }

    /// A 10 m tile, from memory, the cache folder or the server, decoded for drawing.
    func tile(_ url: URL) async -> UIImage? {
        if let image = tiles.object(forKey: url as NSURL) { return image }
        if let load = tileLoads[url] { return await load.value }
        let file = Self.cacheFile(for: url)
        let load = Task<UIImage?, Never> {
            var data = try? Data(contentsOf: file)
            if data == nil, let (fetched, response) = try? await URLSession.shared.data(from: url),
                (response as? HTTPURLResponse)?.statusCode == 200
            {
                Self.store(fetched, at: file)
                data = fetched
            }
            guard let data, let image = UIImage(data: data) else { return nil }
            return await image.byPreparingForDisplay() ?? image
        }
        tileLoads[url] = load
        let image = await load.value
        tileLoads[url] = nil
        if let image {
            tiles.setObject(image, forKey: url as NSURL, cost: Int(image.size.width * image.size.height * image.scale * image.scale * 4))
        }
        return image
    }

    /// Whether a picture may come from the server: always, unless the app saves
    /// data (DataSaver) and the user has not tapped to load this lake's pictures.
    func mayDownload(_ lakeID: String) -> Bool {
        !DataSaver.shared.saving || allowedLakes.contains(lakeID)
    }

    func allowDownloads(_ lakeID: String) { allowedLakes.insert(lakeID) }

    /// Whether the picture is here without a download: in memory or in the cache folder.
    func isKept(_ url: URL) -> Bool {
        images[url] != nil || FileManager.default.fileExists(atPath: Self.cacheFile(for: url).path)
    }

    /// A picture from memory, from the phone's cache folder or, the first time
    /// for that day's pass, from the server. A file's address names its day, so a
    /// kept copy never goes stale: a new pass has a new address.
    /// With `download` false only memory and the cache folder are looked at.
    @discardableResult
    func image(_ url: URL, download: Bool = true) async -> UIImage? {
        if let image = images[url] { return image }
        guard loading.insert(url).inserted else { return nil }
        defer { loading.remove(url) }
        let file = Self.cacheFile(for: url)
        if let data = try? Data(contentsOf: file), let image = UIImage(data: data) {
            images[url] = image
            return image
        }
        guard download else { return nil }
        guard let (data, response) = try? await URLSession.shared.data(from: url),
            (response as? HTTPURLResponse)?.statusCode == 200,
            let image = UIImage(data: data)
        else { return nil }
        images[url] = image
        Self.store(data, at: file)
        return image
    }

    /// The address of the picture a background shows (`backgroundImage`): the clearest
    /// pass, else the mostly clear or latest one; nil until the lake's list has loaded.
    /// It names the drawing (day and content mark), so the widget knows when to remake its copy.
    func backgroundURL(_ lakeID: String) -> URL? {
        guard let picture = pictures[lakeID], let shot = picture.clearest ?? picture.mostlyClear ?? picture.latest else { return nil }
        return url(lakeID, file: shot.image, date: shot.addressDay)
    }

    /// The picture for a background: the clearest pass (else the mostly clear
    /// or latest one). Until the lake's list has loaded, the copy kept from an
    /// earlier run, so a background shows at once. Starts the loading when
    /// needed; views that call this redraw once the picture is in.
    func backgroundImage(_ lakeID: String) -> UIImage? {
        if pictures[lakeID] != nil {
            guard let url = backgroundURL(lakeID) else { return nil }
            if let image = images[url] { return image }
            Task { await image(url) }
            return nil
        }
        if !missing(lakeID) { Task { await load(lakeID) } }
        return Self.keptImage(lakeID)
    }

    /// The newest kept copy of a lake's clearest picture, from an earlier run.
    private static func keptImage(_ lakeID: String) -> UIImage? {
        let folder = URL.cachesDirectory.appending(path: "Satellite", directoryHint: .isDirectory)
        for file in ["satellite-clearest.jpg", "satellite-mostly-clear.jpg", "satellite-latest.jpg"] {
            let prefix = "\(lakeID)-\(file)-"
            let names = (try? FileManager.default.contentsOfDirectory(atPath: folder.path))?.filter { $0.hasPrefix(prefix) } ?? []
            if let newest = names.max(), let image = UIImage(contentsOfFile: folder.appending(path: newest).path) { return image }
        }
        return nil
    }

    /// Caches/Satellite/<lake>-<file>-<day>-<frame>, a tile's as
    /// <lake>-<folder>-<row>-<col>.jpg-<day>-<frame>; the system may clear it when space runs low.
    static func cacheFile(for url: URL) -> URL {
        let folder = URL.cachesDirectory.appending(path: "Satellite", directoryHint: .isDirectory)
        let path = url.pathComponents
        let parts = path[((path.lastIndex(of: "lakes") ?? path.count - 3) + 1)...].joined(separator: "-")
        let version = (URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems ?? []).compactMap(\.value)
        return folder.appending(path: "\(parts)-\(version.joined(separator: "-"))")
    }

    /// Saves a picture and drops older passes of the same lake and file.
    private static func store(_ data: Data, at file: URL) {
        let folder = file.deletingLastPathComponent()
        let manager = FileManager.default
        FileErrors.attempt("making the satellite folder") {
            try manager.createDirectory(at: folder, withIntermediateDirectories: true)
        }
        // "<lake>-<file>-" without the day and frame, which have no dot: up to the
        // first "-" after the file's extension.
        let name = file.lastPathComponent
        if let dot = name.lastIndex(of: "."), let dash = name[dot...].firstIndex(of: "-") {
            let prefix = String(name[...dash])
            for old in (try? manager.contentsOfDirectory(atPath: folder.path)) ?? [] where old.hasPrefix(prefix) {
                FileErrors.remove(folder.appending(path: old), "removing an older satellite picture")
            }
        }
        FileErrors.attempt("saving a satellite picture") { try data.write(to: file, options: .atomic) }
    }
}

/// A satellite picture shrunk to a small grey grid, to tell white cloud (and snow)
/// from dark water and land under each mark drawn on it.
struct PictureBrightness {
    let width: Int
    let height: Int
    /// 0 (black) to 255 (white), row by row from the top.
    let values: [UInt8]

    init?(_ image: UIImage, longSide: Int = 128) {
        guard let cg = image.cgImage, cg.width > 0, cg.height > 0 else { return nil }
        let scale = Double(longSide) / Double(max(cg.width, cg.height))
        let w = max(1, Int((Double(cg.width) * scale).rounded())), h = max(1, Int((Double(cg.height) * scale).rounded()))
        var values = [UInt8](repeating: 0, count: w * h)
        let drawn = values.withUnsafeMutableBytes { buffer -> Bool in
            guard
                let context = CGContext(
                    data: buffer.baseAddress, width: w, height: h, bitsPerComponent: 8, bytesPerRow: w,
                    space: CGColorSpaceCreateDeviceGray(), bitmapInfo: CGImageAlphaInfo.none.rawValue)
            else { return false }
            context.interpolationQuality = .medium
            context.draw(cg, in: CGRect(x: 0, y: 0, width: w, height: h))
            return true
        }
        guard drawn else { return nil }
        width = w
        height = h
        self.values = values
    }

    /// Mean brightness, 0...1, over `rect` in the picture's unit square (0...1, y down).
    func mean(in rect: CGRect) -> Double {
        let x0 = min(max(Int(rect.minX * CGFloat(width)), 0), width - 1)
        let x1 = min(max(Int(rect.maxX * CGFloat(width)), x0), width - 1)
        let y0 = min(max(Int(rect.minY * CGFloat(height)), 0), height - 1)
        let y1 = min(max(Int(rect.maxY * CGFloat(height)), y0), height - 1)
        var sum = 0, count = 0
        for y in y0...y1 {
            for x in x0...x1 {
                sum += Int(values[y * width + x])
                count += 1
            }
        }
        return Double(sum) / Double(count * 255)
    }

    /// Whether the picture is mostly white (cloud, snow) around `point`, in the unit square.
    func isBright(around point: CGPoint, radius: CGFloat) -> Bool {
        mean(in: CGRect(x: point.x - radius, y: point.y - radius, width: radius * 2, height: radius * 2)) > 0.5
    }
}
