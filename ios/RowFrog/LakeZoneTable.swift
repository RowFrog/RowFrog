import SwiftUI

/// The parts of the lake in the lake tile as a small table, styled like the
/// 48-hour table: a map symbol over the parts, wind with its direction under
/// one wind symbol (arrow under a compass, speed under the unit), waves and
/// visibility (that order everywhere, owner 13 Nov 2026), one line under the header (owner's H1, 12 Nov 2026). Values
/// that set amber or red show in that colour. A thunderstorm, hail or heavy
/// rain and the "near the shore" note follow a part on their own line. When
/// the table is too wide (narrow phones, larger text) each part falls back to
/// its name over its values.
struct LakeZoneTable: View {
    let view: LakeView
    let hour: LakeHour
    /// Each value column's icon and unit share this width and stand at its right
    /// end, so the unit centres under its icon, as in the 48-hour table.
    @ScaledMetric(relativeTo: .subheadline) private var iconWidth: CGFloat = 20

    private struct Row: Identifiable {
        let id: Int
        let name: String
        let light: Light
        let reading: LakeZoneReading
        /// The part's shore towns have an official warning of their own (decision 0130).
        let warned: Bool
        let note: String?
        /// A note may come once the notes are worked out (a part that is not green).
        let notePending: Bool
    }

    /// The notes, worked out off the main thread once per lake view, hour and boat
    /// (they held the club page for 146 ms in a Debug build, Time Profiler 4 Dec 2026).
    /// Until they are there, a grey line holds the place of a note, so the page
    /// never waits for them.
    @State private var worked: (key: NSString, notes: [LakeZoneNote])?
    @MainActor private static var kept: [NSString: [LakeZoneNote]] = [:]
    /// The grey lines show only when the notes take longer than this, so a fast phone shows no flicker.
    @State private var slow = false

    private var notesKey: NSString {
        "\(view.lakeId)|\(view.generatedAt.timeIntervalSince1970)|\(hour.hashValue)|\(view.limits.hashValue)" as NSString
    }

    private var rows: [Row] {
        let key = notesKey
        let notes = worked?.key == key ? worked?.notes : Self.kept[key]
        return view.zones.indices.compactMap { i in
            guard i < hour.zones.count, let reading = view.zoneReading(i, hour: hour) else { return nil }
            let light = hour.zones[i].light
            let warning = hour.warning(ofZone: i)
            let warningNote = warning.flatMap { $0.light == light ? $0.reasons.map(\.label).joined(separator: ", ") : nil }
            let note = warningNote ?? notes.flatMap { i < $0.count && $0[i].light == light ? $0[i].text : nil }
            return Row(
                id: i, name: LakeZoneName.title(view.zones[i], water: view.water), light: light, reading: reading,
                warned: warning != nil, note: note, notePending: slow && note == nil && notes == nil && light > .green)
        }
    }

    var body: some View {
        let rows = self.rows
        ViewThatFits(in: .horizontal) {
            table(rows)
            stacked(rows)
        }
        .task(id: notesKey) { await workOutNotes() }
    }

    private func workOutNotes() async {
        let key = notesKey
        if let notes = Self.kept[key] {
            worked = (key, notes)
            return
        }
        let view = self.view, hour = self.hour, limits = view.limits
        let waiting = Task { @MainActor in
            try? await Task.sleep(for: .milliseconds(300))
            if !Task.isCancelled { slow = true }
        }
        let notes = await Task.detached(priority: .userInitiated) { view.zoneNotes(for: hour, limits: limits) }.value
        waiting.cancel()
        slow = false
        guard !Task.isCancelled else { return }
        if Self.kept.count > 40 { Self.kept.removeAll() }
        Self.kept[key] = notes
        withAnimation(.easeIn(duration: 0.2)) { worked = (key, notes) }
    }

    /// Where a note may come: a short grey line, as in the mock-ups (owner, 4 Dec 2026).
    private var notePlaceholder: some View {
        RoundedRectangle(cornerRadius: 3)
            .fill(.secondary.opacity(0.25))
            .frame(width: 120, height: 7)
            .padding(.vertical, 3)
            .accessibilityHidden(true)
    }

    // MARK: Table

    private func table(_ rows: [Row]) -> some View {
        Grid(alignment: .trailing, horizontalSpacing: 9, verticalSpacing: 5) {
            header
            Divider()
            ForEach(rows) { row in
                GridRow {
                    HStack(spacing: 6) {
                        TrafficLightDot(light: row.light, size: 10, stale: view.isStale)
                        Text(row.name)
                            .font(.subheadline.weight(.semibold))
                            .lineLimit(1)
                            .fixedSize()
                        warningMark(row)
                    }
                    // Takes the room left over, so the numbers end at the tile's edge.
                    .frame(maxWidth: .infinity, alignment: .leading)
                    .gridColumnAlignment(.leading)
                    .accessibilityElement(children: .ignore)
                    .accessibilityLabel(label(row))
                    // Wind, waves, visibility, as everywhere in the app (owner, 13 Nov 2026).
                    arrow(row.reading)
                    number(
                        row.reading.speedMs.map { "\(Format.windNumber($0))–\(Format.windNumber(row.reading.gustMs))" } ?? "–",
                        row.reading.windLight)
                    number(Format.wavesNumber(row.reading.waveM), row.reading.waveLight)
                    number(Format.distanceNumber(row.reading.visM), row.reading.visLight)
                }
                if row.reading.extra != nil || row.note != nil || row.notePending {
                    GridRow {
                        extraLines(row)
                            .padding(.leading, 16)
                            .gridCellColumns(5)
                            .gridCellAnchor(.leading)
                    }
                }
            }
        }
        .font(.footnote)
    }

    /// Icon over unit for each column, as in the 48-hour table; the wind symbol
    /// stands over both its columns, a compass over the arrows and the unit over the speed.
    @ViewBuilder private var header: some View {
        GridRow {
            Color.clear.gridCellUnsizedAxes([.horizontal, .vertical])
            ConditionIcon(condition: .wind).gridCellColumns(2).gridCellAnchor(.center)
            ConditionIcon(condition: .waves).frame(width: iconWidth)
            ConditionIcon(condition: .visibility).frame(width: iconWidth)
        }
        .font(.subheadline)
        .foregroundStyle(.secondary)
        .accessibilityHidden(true)
        GridRow {
            // The map symbol stands for the parts' names, level with the units' row
            // and the icons' row together, as the clock does over the 48-hour table.
            Image(systemName: "map")
                .font(.subheadline)
                .gridColumnAlignment(.leading)
                .alignmentGuide(VerticalAlignment.center) { $0[VerticalAlignment.bottom] + $0.height * 0.2 }
            // Level with the units by the row's centre line, and centred over the arrows by
            // the column's alignment. A cell anchor put it at the middle of the whole row,
            // which the map symbol makes taller, so it sat higher than the units (owner,
            // 13 Nov 2026). Not a flexible frame: that made the table ask for any width,
            // so the page grew wider than the screen (4ee242a05).
            Image(systemName: "safari").imageScale(.small)
                .gridColumnAlignment(.center)
            unit(Condition.wind.unit)
            unit(Condition.waves.unit)
            unit(Condition.visibility.unit)
        }
        .font(.caption2)
        .foregroundStyle(.secondary)
        .accessibilityHidden(true)
    }

    /// Centred under its column's icon; a long unit ("mph") reaches past it rather than wrapping.
    private func unit(_ text: String) -> some View {
        Text(text).fixedSize().frame(width: iconWidth)
    }

    private func number(_ text: String, _ light: Light) -> some View {
        Text(text)
            .monospacedDigit()
            .fontWeight(light > .green ? .semibold : .regular)
            .foregroundStyle(light > .green ? AnyShapeStyle(light.color) : AnyShapeStyle(.primary))
            .lineLimit(1)
            .accessibilityHidden(true)
    }

    @ViewBuilder private func arrow(_ r: LakeZoneReading) -> some View {
        if let from = r.fromDeg {
            Image(systemName: "arrow.up")
                .font(.caption.weight(.semibold))
                .rotationEffect(.degrees(from + 180))
                .foregroundStyle(r.windLight > .green ? AnyShapeStyle(r.windLight.color) : AnyShapeStyle(.secondary))
                .gridCellAnchor(.center)
                .accessibilityHidden(true)
        } else {
            Color.clear.frame(width: 1, height: 1).accessibilityHidden(true)
        }
    }

    /// The strongest other reason and the "near the shore" note under a part.
    @ViewBuilder private func extraLines(_ row: Row) -> some View {
        VStack(alignment: .leading, spacing: 2) {
            if let extra = row.reading.extra { LakeProbeItemView(item: extra) }
            if let note = row.note {
                Text(note)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
            } else if row.notePending {
                notePlaceholder
            }
        }
        .font(.caption)
        // Wraps to whatever width the table has, and never makes the table wider.
        .frame(minWidth: 0, idealWidth: 0, maxWidth: .infinity, alignment: .leading)
    }

    // MARK: Fallback

    /// Each part's name over its values, which wrap as needed: for narrow
    /// columns and larger text, where the table would not fit.
    /// A small warning sign after a part with an official warning of its own.
    @ViewBuilder private func warningMark(_ row: Row) -> some View {
        if row.warned {
            Image(systemName: "exclamationmark.triangle.fill")
                .imageScale(.small)
                .foregroundStyle(row.light.color)
        }
    }

    private func stacked(_ rows: [Row]) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            ForEach(rows) { row in
                VStack(alignment: .leading, spacing: 1) {
                    HStack(spacing: 6) {
                        TrafficLightDot(light: row.light, size: 10, stale: view.isStale)
                        Text(row.name).font(.subheadline.weight(.semibold))
                        warningMark(row)
                    }
                    LakeProbeValues(items: items(row.reading))
                        .font(.caption)
                        .padding(.leading, 16)
                    if let note = row.note {
                        Text(note)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                            .padding(.leading, 16)
                    } else if row.notePending {
                        notePlaceholder.padding(.leading, 16)
                    }
                }
                .accessibilityElement(children: .ignore)
                .accessibilityLabel(label(row))
            }
        }
    }

    /// The part's values for the lines; `spoken` names the wind's direction
    /// ("from NE") for VoiceOver, the lines show the table's arrow as a
    /// character, short enough not to be cut at the largest text sizes.
    private func items(_ r: LakeZoneReading, spoken: Bool = false) -> [LakeProbeItem] {
        let from = r.fromDeg.map { " " + (spoken ? tr("from %@", Format.compass($0)) : Self.arrowGlyph(towardDeg: $0 + 180)) } ?? ""
        var items = [
            LakeProbeItem(symbol: Condition.wind.symbol, name: tr("Wind"), text: Format.windRange(r.speedMs, r.gustMs) + from, light: r.windLight),
            LakeProbeItem(symbol: Condition.waves.symbol, name: tr("Waves"), text: Format.waves(r.waveM), light: r.waveLight),
        ]
        if r.visM != nil {
            items.append(LakeProbeItem(symbol: Condition.visibility.symbol, name: tr("Visibility"), text: Format.distance(r.visM), light: r.visLight))
        }
        if let extra = r.extra { items.append(extra) }
        return items
    }

    /// The arrow nearest to where the wind blows: ↑ ↗ → ↘ ↓ ↙ ← ↖.
    static func arrowGlyph(towardDeg: Double) -> String {
        let arrows = ["↑", "↗", "→", "↘", "↓", "↙", "←", "↖"]
        let i = Int((towardDeg.truncatingRemainder(dividingBy: 360) + 360 + 22.5) / 45) % 8
        return arrows[i]
    }

    /// "North: wind 2–4 m/s from NE, waves 0.06 m, visibility 17 km", then the light's word,
    /// another reason and the note, for VoiceOver.
    private func label(_ row: Row) -> String {
        var parts = [row.name + ": " + row.light.title(stale: view.isStale)]
        parts += items(row.reading, spoken: true).map { "\($0.name) \($0.text)" }
        if let note = row.note { parts.append(note) }
        return parts.joined(separator: ", ")
    }
}
