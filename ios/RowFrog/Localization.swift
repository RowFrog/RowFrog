import Foundation

/// The app's text in the language chosen in the settings. English text is the
/// key; German comes from the table below. A key without a German entry stays
/// English (scripts/check_translations.py finds them).
func tr(_ english: String) -> String {
    guard AppSettings.shared.resolvedLanguage == .german else { return Device.words(english) }
    return Device.words(German.table[english] ?? english)
}

/// A credit line from the API in the app's language: each " · " part on its own, and the
/// Commission's Copernicus notices with their years in BKG's German wording of the legal notice
/// ("Enthält veränderte Copernicus Sentinel-Daten 2026"; decision 0109). The website's credit()
/// (i18n.js) does the same.
func trCredit(_ credit: String) -> String {
    credit.components(separatedBy: " · ").map { part in
        let sentinel = "Contains modified Copernicus Sentinel data ", service = "Contains modified Copernicus Service information "
        if part.hasPrefix(sentinel) { return tr("Contains modified Copernicus Sentinel data %@", String(part.dropFirst(sentinel.count))) }
        if part.hasPrefix(service) { return tr("Contains modified Copernicus Service information %@", String(part.dropFirst(service.count))) }
        return tr(part)
    }.joined(separator: " · ")
}

/// As `tr`, for a short English word whose German differs by place (the
/// route's "Clear" is "Löschen", the sky's is "Klar"): German comes from `key`.
func tr(_ english: String, key: String) -> String {
    guard AppSettings.shared.resolvedLanguage == .german else { return Device.words(english) }
    return Device.words(German.table[key] ?? english)
}

/// The device the app runs on, for texts that name it. The texts are written
/// for the iPhone; on an iPad "iPhone" and "your phone" become "iPad" (the iPad's
/// update sheet said "dein iPhone lädt sie", detail check 14 Nov 2026).
enum Device {
    /// From the model name ("iPad14,3"), which the Simulator passes in its
    /// environment; read once, without the main actor UIDevice needs.
    static let isPad: Bool = {
        if let simulated = ProcessInfo.processInfo.environment["SIMULATOR_MODEL_IDENTIFIER"] {
            return simulated.hasPrefix("iPad")
        }
        var size = 0
        sysctlbyname("hw.machine", nil, &size, nil, 0)
        var machine = [CChar](repeating: 0, count: max(size, 1))
        sysctlbyname("hw.machine", &machine, &size, nil, 0)
        return String(cString: machine).hasPrefix("iPad")
    }()

    /// "iPhone" (not the plural, as in "most iPhones since the X") and the
    /// English "phone" become "iPad" on an iPad.
    static func words(_ text: String) -> String {
        guard isPad, text.contains("hone") else { return text }
        return text.replacingOccurrences(of: #"\biPhone\b(?!s)"#, with: "iPad", options: .regularExpression)
            .replacingOccurrences(of: #"\b([Yy]our|[Tt]his|the) phone\b"#, with: "$1 iPad", options: .regularExpression)
    }
}

/// As `tr`, with `%@` placeholders filled from already formatted values.
func tr(_ english: String, _ arguments: CVarArg...) -> String {
    String(format: tr(english), locale: AppSettings.shared.locale, arguments: arguments)
}

enum German {
    static let table: [String: String] = [
        "8-day outlook": "8-Tage-Ausblick",
        "A satellite ice map once a day in winter, and an estimate from the water and air temperatures.":
            "Im Winter einmal am Tag eine Satelliten-Eiskarte, dazu eine Schätzung aus Wasser- und Lufttemperaturen.",
        "Always current.": "Immer aktuell.",
        "DWD, GeoSphere Austria or MeteoSwiss, whenever they issue or change one.":
            "DWD, GeoSphere Austria oder MeteoSchweiz, sobald sie eine herausgeben oder ändern.",
        "DWD, every 5 minutes.": "DWD, alle 5 Minuten.",
        "Every 3 hours.": "Alle 3 Stunden.",
        "Every 3 hours; lakes nobody opened lately twice a day.": "Alle 3 Stunden; Seen, die zuletzt niemand geöffnet hat, zweimal am Tag.",
        "Every 30 minutes.": "Alle 30 Minuten.",
        "Fetched once the new run is ready, checked every 30 minutes. Clubs nobody opened lately: every 6 hours.":
            "Geholt, sobald der neue Lauf fertig ist, alle 30 Minuten geprüft. Vereine, die zuletzt niemand geöffnet hat: alle 6 Stunden.",
        "Gauges, every 15 minutes.": "Pegel, alle 15 Minuten.",
        "How often values are renewed": "Wie oft die Werte neu kommen",
        "Looked for once a day.": "Einmal am Tag gesucht.",
        "Measuring stations, every 15 to 60 minutes; without a station, satellites once a day or an estimate from the air temperatures.":
            "Messstationen, alle 15 bis 60 Minuten; ohne Station Satelliten einmal am Tag oder eine Schätzung aus den Lufttemperaturen.",
        "River current and lake level": "Strömung und Seepegel",
        "Sentinel-2 passes every few days; clouds can hide the water.": "Sentinel-2 überfliegt alle paar Tage; Wolken können das Wasser verdecken.",
        "How often data is updated": "Wie oft die Daten neu kommen",
        "The radar map loads live when you open it; the widget's rain line every 30 minutes.":
            "Die Radarkarte lädt live, wenn du sie öffnest; die Regenzeile im Widget alle 30 Minuten.",
        "The same model runs as the forecast, for points across the water.": "Dieselben Modellläufe wie die Vorhersage, für Punkte über das Wasser verteilt.",
        "The same model runs, longer models after 2 days.": "Dieselben Modellläufe, nach 2 Tagen längere Modelle.",
        "The server renews the clubs you use every 30 minutes; your phone loads them when you open or come back to the app, or pull down.":
            "Der Server erneuert deine Vereine alle 30 Minuten; dein iPhone lädt sie, wenn du die App öffnest, zu ihr zurückkehrst oder nach unten ziehst.",
        "This forecast was built at %@.": "Diese Vorhersage wurde um %@ erstellt.",
        "This forecast: %@.": "Diese Vorhersage: %@.",
        "Model run": "Modelllauf",
        "Ready": "Fertig",
        "%@–%@ h": "%@–%@ h",
        "%@–%@ days": "%@–%@ Tage",
        "Ready: when the run was published by its source (DWD or Open-Meteo).": "Fertig: wann die Quelle (DWD oder Open-Meteo) den Lauf veröffentlicht hat.",
        "Loaded on this device at %@.": "Auf dieses Gerät geladen um %@.",
        "Twice a day.": "Zweimal am Tag.",
        "Warnings, water and gauges checked at %@.": "Warnungen, Wasser und Pegel geprüft um %@.",
        "Water and gauges checked at %@.": "Wasser und Pegel geprüft um %@.",
        "Warnings checked at %@: the last check after that did not get through.": "Warnungen geprüft um %@: Die Prüfung danach kam nicht durch.",
        "Weather forecast": "Wettervorhersage",
        "Wind, gusts, temperature, rain, clouds and visibility: DWD's ICON-D2 model, a new run every 3 hours, ready about 1½ to 3 hours after it starts.":
            "Wind, Böen, Temperatur, Regen, Wolken und Sicht: das ICON-D2-Modell des DWD, alle 3 Stunden ein neuer Lauf, etwa 1½ bis 3 Stunden nach dem Start fertig.",
        "With every new forecast.": "Mit jeder neuen Vorhersage.",
        "Worked out from the date and the place.": "Aus Datum und Ort berechnet.",
        "Worked out from the forecast wind and the open water in front of the club.":
            "Aus dem vorhergesagten Wind und der freien Wasserfläche vor dem Verein berechnet.",
        // Rowing light and reasons
        "Good to row": "Gut zum Rudern",
        // Settings topics and search
        "Boats and limits…": "Boote und Grenzwerte …",
        "Boat: %@": "Boot: %@",
        "Picks another boat for the rowing light.": "Wählt ein anderes Boot für die Ruderampel.",
        "Rowing light for": "Ruderampel für",
        "The boat the rowing light is worked out for, on every club page and in the widgets. Routes holds the routes you saved on the lake maps.":
            "Das Boot, für das die Ruderampel berechnet wird, auf jeder Vereinsseite und in den Widgets. Unter Routen findest du die Routen, die du auf den Seekarten gesichert hast.",
        "%@ changed": "%@ geändert",
        "Saving data": "Spart Daten",
        "No settings found for “%@”.": "Keine Einstellungen für „%@“ gefunden.",
        "Boats and limits": "Boote und Grenzwerte",
        "Language and units": "Sprache und Einheiten",
        "Battery and data": "Akku und Daten",
        "Battery": "Akku",
        "About": "Über die App",
        "Search": "Suchen",
        "Widget background": "Widget-Hintergrund",
        // Data use
        "Save mobile data": "Mobile Daten sparen",
        "Data use": "Datenverbrauch",
        "Low Data Mode is on: the app is saving data now.": "Der Datensparmodus ist an: Die App spart gerade Daten.",
        "On mobile data: the app is saving data now.": "Mobile Daten: Die App spart gerade Daten.",
        "Tap to load the picture": "Tippen, um das Bild zu laden",
        "Saving data: satellite pictures load only when asked for.": "Daten sparen: Satellitenbilder laden nur auf Wunsch.",
        "Row with care": "Mit Vorsicht rudern",
        "Stay ashore": "An Land bleiben",
        "DWD lake warning": "DWD-Seewarnung",
        "Wind": "Wind",
        "Gusts": "Böen",
        "Waves": "Wellen",
        "Fog": "Nebel",
        "Thunderstorm risk": "Gewitterrisiko",
        "Ice": "Eis",
        "Sun down": "Sonne untergegangen",
        "Cold water": "Kaltes Wasser",
        "DWD storm warning": "DWD-Sturmwarnung",
        "DWD strong-wind warning": "DWD-Starkwindwarnung",
        "Single in cold water": "Einer im kalten Wasser",
        "Near-freezing water": "Fast eiskaltes Wasser",
        "In a single, row with a coach boat or a partner boat while the water is this cold.":
            "Im Einer bei so kaltem Wasser nur mit Trainerboot oder Partnerboot rudern.",
        "The water is below %@. You are strongly advised not to go out, at least not in a small boat.":
            "Das Wasser ist kälter als %@. Wir raten dringend davon ab hinauszufahren, zumindest im kleinen Boot.",
        "Cold water: the app lowers its wind and gust limits by %@ below %@. Your own limits stay as you set them, so take extra care.":
            "Kaltes Wasser: Die App senkt ihre Wind- und Böengrenzen um %@ unter %@. Deine eigenen Grenzen bleiben, wie du sie eingestellt hast, sei also besonders vorsichtig.",
        "What the shore warning lights mean": "Was die Sturmwarnleuchten bedeuten",
        "Storm lights off until 1 April": "Sturmwarnleuchten aus bis 1. April",
        "Storm lights back on from 1 April": "Sturmwarnleuchten ab 1. April wieder an",
        "From November to March nothing flashes on the shore, even in a storm. Check the warnings here and the forecast yourself.":
            "Von November bis März blinkt am Ufer nichts, auch bei Sturm. Prüfe die Warnungen hier und die Vorhersage selbst.",
        "The lights here run all year, for shorter hours in winter. Outside these times there is no light, so check the forecast yourself.":
            "Die Leuchten hier sind das ganze Jahr in Betrieb, im Winter kürzer. Außerhalb dieser Zeiten gibt es kein Licht, prüfe also selbst die Vorhersage.",
        "%@ flashes a minute: %@": "%@ Blitze pro Minute: %@",
        "Strong-wind warning": "Starkwindwarnung",
        "Storm warning": "Sturmwarnung",
        "Wind or gusts of Beaufort 6 to 7 (39 to 61 km/h) are expected. Boats on the water head for the shore; small boats stay ashore. The rowing light is red for small racing and training boats and amber for the others.":
            "Wind oder Böen der Stärke 6 bis 7 Beaufort (39 bis 61 km/h) werden erwartet. Boote auf dem Wasser fahren ans Ufer; kleine Boote bleiben an Land. Die Ruderampel ist rot für kleine Renn- und Trainingsboote und gelb für die anderen.",
        "Beaufort 8 or more (62 km/h and above). Go ashore at once and do not launch. The rowing light is red for every boat.":
            "Stärke 8 Beaufort oder mehr (ab 62 km/h). Sofort ans Ufer und nicht ablegen. Die Ruderampel ist für jedes Boot rot.",
        "The lights run from 1 April to 31 October, usually from 7:00 to 22:00; times may vary by lake. Outside these times there is no light, so check the forecast yourself.":
            "Die Leuchten sind vom 1. April bis 31. Oktober in Betrieb, meist von 7:00 bis 22:00 Uhr; die Zeiten können je nach See abweichen. Außerhalb dieser Zeiten gibt es kein Licht, prüfe also selbst die Vorhersage.",
        "An official weather warning is out for this place.": "Für diesen Ort gilt eine amtliche Wetterwarnung.",
        "Mean wind is above the limit.": "Der mittlere Wind liegt über dem Grenzwert.",
        "Gusts are above the limit.": "Die Böen liegen über dem Grenzwert.",
        "Mean wind and gusts are above the limits.": "Mittlerer Wind und Böen liegen über den Grenzwerten.",
        "Waves at the launch point are too high.": "Die Wellen am Steg sind zu hoch.",
        "Fog: visibility is poor.": "Nebel: Die Sicht ist schlecht.",
        "Thunderstorms are possible.": "Gewitter sind möglich.",
        "Row in daylight only.": "Nur bei Tageslicht rudern.",
        "The last hour before sunset: back ashore by sunset.": "Die letzte Stunde vor Sonnenuntergang: bis Sonnenuntergang zurück an Land.",
        "Sunset soon": "Bald Sonnenuntergang",
        "Be back ashore by sunset.": "Bis Sonnenuntergang zurück an Land sein.",
        "Sunrise at %@: good to row from then.": "Sonnenaufgang um %@: ab dann gut zum Rudern.",
        "Sunrise at %@: row with care from then.": "Sonnenaufgang um %@: ab dann vorsichtig rudern.",
        "Sunrise at %@, but stay ashore after it too.": "Sonnenaufgang um %@, aber auch danach an Land bleiben.",
        "Sunset at %@: stay ashore from then.": "Sonnenuntergang um %@: ab dann nicht rudern.",
        "Sunset at %@: row with care from %@.": "Sonnenuntergang um %@: ab %@ vorsichtig rudern.",
        "Sunset at %@: back ashore by then.": "Sonnenuntergang um %@: bis dahin zurück an Land.",
        "%@, then %@": "%@, dann %@",

        // Conditions and legend
        "Air temperature": "Lufttemperatur",
        "Wind and gusts": "Wind und Böen",
        "Water temperature": "Wassertemperatur",
        "Cloud cover": "Bewölkung",
        "Ice cover": "Eisdecke",
        "Daylight": "Tageslicht",
        "Feels like": "Gefühlt",
        "Colder than the air": "Kälter als die Luft",
        "About the air temperature": "Etwa wie die Lufttemperatur",
        "Air temperature at 2 m.": "Lufttemperatur in 2 m Höhe.",
        "Mean wind – strongest gust, in %@. The arrow points where the wind blows to, as do the arrows above the wind chart.":
            "Mittlerer Wind – stärkste Böe, in %@. Der Pfeil zeigt, wohin der Wind weht, ebenso die Pfeile über dem Wind-Diagramm.",
        "Estimated wave height at the launch point, from wind and open water upwind.":
            "Geschätzte Wellenhöhe am Steg, aus Wind und freier Wasserfläche in Windrichtung.",
        "Latest lake measurement. Below %@, extra care; below %@, cold water.": "Letzte Messung im See. Unter %@ besondere Vorsicht, unter %@ kaltes Wasser.",
        "What falls in the hour (rain, drizzle, snow, hail) and how much, in %@. Hail comes with thunderstorms.":
            "Was in der Stunde fällt (Regen, Niesel, Schnee, Hagel) und wie viel, in %@. Hagel kommt mit Gewittern.",
        "How far you can see. Fog below %@ is amber, below %@ red.": "Wie weit man sieht. Nebel unter %@ ist gelb, unter %@ rot.",
        "Share of the sky covered by cloud.": "Anteil des Himmels, der von Wolken bedeckt ist.",
        "Estimated from the forecast. Official thunderstorm warnings for the place appear under the warnings.":
            "Aus der Vorhersage geschätzt. Amtliche Gewitterwarnungen für den Ort stehen bei den Warnungen.",
        "Rowing is only advised while the sun is up. The last hour before sunset is amber, the dark red; an hour in which the light changes shows its dot half and half.":
            "Rudern wird nur zwischen Sonnenaufgang und Sonnenuntergang empfohlen. Die letzte Stunde vor Sonnenuntergang ist gelb, die Dunkelheit rot; wechselt die Ampel in einer Stunde, ist ihr Punkt halb und halb.",
        "Weather symbols": "Wettersymbole",
        "At night the sun becomes a moon and the row is dimmed.": "Nachts wird die Sonne zum Mond und die Zeile abgedunkelt.",
        "Legend": "Legende",

        // Forecast source
        "Forecast: %@": "Vorhersage: %@",
        "%@ km grid": "%@-km-Raster",
        "Shows which weather models the forecast comes from.": "Zeigt, von welchen Wettermodellen die Vorhersage stammt.",
        "Hours %@ to %@ · %@": "Stunden %@ bis %@ · %@",
        "Weather models are computer forecasts from national weather services. A finer grid shows more of the lake and the hills around it.":
            "Wettermodelle sind Computervorhersagen nationaler Wetterdienste. Ein feineres Raster zeigt mehr vom See und den Hügeln ringsum.",
        "The app picks the weather model that does best for this region.": "Die App wählt das Wettermodell, das für diese Region am besten passt.",
        "The choice is checked regularly against measured wind and temperature.":
            "Die Wahl wird regelmäßig mit gemessenem Wind und gemessener Temperatur überprüft.",
        "Data via Open-Meteo.": "Daten über Open-Meteo.",
        "Where the forecast comes from": "Woher die Vorhersage kommt",

        // Weather model picker (developer options)
        "(your choice)": "(deine Wahl)",
        "Automatic": "Automatisch",
        "Recommended. The model that does best here, checked against measurements.":
            "Empfohlen. Das Modell, das hier am besten passt, mit Messungen überprüft.",
        "%@ hours ahead": "%@ Stunden voraus",
        "Weather model (test)": "Wettermodell (Test)",
        "This model's forecast is not published yet, so the automatic one is shown.":
            "Für dieses Modell gibt es noch keine Vorhersage, deshalb wird die automatische gezeigt.",
        "A test in the developer options. Other models can be better or worse here; the automatic one is checked against measurements.":
            "Ein Test in den Entwickleroptionen. Andere Modelle können hier besser oder schlechter sein; das automatische wird mit Messungen überprüft.",
        "Not advised for rowing": "Zum Rudern nicht empfohlen",
        "The finest grid near the Alps. It reaches 33 hours ahead; the hours after that come from the automatic choice.":
            "Das feinste Raster nahe den Alpen. Es reicht 33 Stunden voraus; die Stunden danach kommen aus der automatischen Wahl.",
        "Good with wind in the Alpine foothills. A little coarser than ICON-D2.": "Gut beim Wind im Alpenvorland. Etwas gröber als ICON-D2.",
        "Very coarse grid: it does not see the lake or the hills, so the wind on the water is often wrong.":
            "Sehr grobes Raster: Es sieht weder den See noch die Hügel, deshalb stimmt der Wind auf dem Wasser oft nicht.",
        "Developer options": "Entwickleroptionen",
        "All clubs back to the automatic model": "Alle Vereine zurück zum automatischen Modell",
        "Developer": "Entwickler",
        "Test: on a confirmed club's page, tap the forecast line at the bottom to pick another weather model. Switched off, every club uses the automatic model again. Tap the version seven times to show this again.":
            "Test: Auf der Seite eines bestätigten Vereins die Vorhersage-Zeile unten antippen, um ein anderes Wettermodell zu wählen. Ausgeschaltet nutzt jeder Verein wieder das automatische Modell. Siebenmal auf die Version tippen, um dies wieder zu zeigen.",

        // Weather
        "Clear": "Klar",
        "Clear route": "Löschen",
        "Mostly clear": "Überwiegend klar",
        "Partly cloudy": "Teilweise bewölkt",
        "Cloudy": "Bewölkt",
        "Drizzle": "Niesel",
        "Rain": "Regen",
        "Showers": "Schauer",
        "Heavy rain": "Starkregen",
        "Freezing rain": "Eisregen",
        "Sleet": "Schneeregen",
        "Snow": "Schnee",
        "Thunderstorm": "Gewitter",
        "Thunderstorm with hail": "Gewitter mit Hagel",
        "Hail": "Hagel",

        // Location page
        "Home base": "Heimatverein",
        "Launch point not yet confirmed": "Steg noch nicht bestätigt",
        "No forecast": "Keine Vorhersage",
        "All conditions are within the limits.": "Alle Bedingungen liegen innerhalb der Grenzwerte.",
        "All within the limits.": "Alles innerhalb der Grenzwerte.",
        "Later": "Später",
        "Opens the warnings": "Öffnet die Warnungen",
        "%@ · info only": "%@ · nur Info",
        "Wind warning": "Windwarnung",
        "Thunderstorm warning": "Gewitterwarnung",
        "Rain warning": "Regenwarnung",
        "Snow warning": "Schneewarnung",
        "Fog warning": "Nebelwarnung",
        "An official wind warning is out for this place.": "Für diesen Ort gilt eine amtliche Windwarnung.",
        "An official thunderstorm warning is out for this place.": "Für diesen Ort gilt eine amtliche Gewitterwarnung.",
        "An official rain warning is out for this place.": "Für diesen Ort gilt eine amtliche Regenwarnung.",
        "An official snow warning is out for this place.": "Für diesen Ort gilt eine amtliche Schneewarnung.",
        "An official fog warning is out for this place.": "Für diesen Ort gilt eine amtliche Nebelwarnung.",
        "Not part of the rowing light. The jetty and boat area may be slippery.": "Zählt nicht für die Ruderampel. Steg und Bootsplatz können rutschig sein.",
        "Not part of the rowing light: it is not about the water.": "Zählt nicht für die Ruderampel, da sie nicht das Wasser betrifft.",
        "This lake has no storm warning lights on the shore. DWD's lake warning shows here in the app.":
            "An diesem See gibt es keine Sturmwarnleuchten am Ufer. Die DWD-Seewarnung zeigt dir die App hier an.",
        "DWD has issued a storm warning for the lake; where the lake has storm lights, they flash 90 times a minute.":
            "Der DWD hat eine Sturmwarnung für den See ausgegeben; wo der See Sturmwarnleuchten hat, blinken sie 90-mal pro Minute.",
        "DWD has issued a strong-wind warning for the lake; where the lake has storm lights, they flash 40 times a minute.":
            "Der DWD hat eine Starkwindwarnung für den See ausgegeben; wo der See Sturmwarnleuchten hat, blinken sie 40-mal pro Minute.",
        "Why: all conditions within the limits": "Warum: alle Bedingungen innerhalb der Grenzwerte",
        "Why: %@": "Warum: %@",
        "Visibility": "Sicht",
        "None": "Kein Niederschlag",
        "Warning: none": "Keine",
        "Official rain warning": "Amtliche Regenwarnung",
        "No data": "Keine Daten",
        "No data yet": "Noch keine Daten",
        "Air": "Luft",
        "Water": "Wasser",
        "Measurement": "Messung",
        "Sun is up. Rowing advised for %@ until sunset.": "Die Sonne ist aufgegangen. Rudern wird noch %@ bis Sonnenuntergang empfohlen.",
        "Sun is down. Rowing is advised again from sunrise at %@.": "Die Sonne ist untergegangen. Rudern wird wieder ab Sonnenaufgang um %@ empfohlen.",
        "Current conditions": "Aktuelle Bedingungen",
        "from %@": "aus %@",
        "High": "Hoch",
        "Possible": "Möglich",
        "Low": "Gering",
        "Gusts %@": "Böen %@",
        "Wind blows off the shore": "Ablandiger Wind",
        "%@ open water upwind": "%@ freie Wasserfläche in Windrichtung",
        "Dry": "Trocken",
        "Measured %@": "Gemessen %@",
        "No lake station": "Keine Messstation im See",
        "No station measures the water of this lake, and no satellite has seen it clearly in the last 32 days.":
            "Keine Messstelle misst das Wasser dieses Sees, und kein Satellit hat ihn in den letzten 32 Tagen klar gesehen.",
        "No fog": "Kein Nebel",
        "Next 48 hours": "Nächste 48 Stunden",
        "Show 24 more hours": "24 weitere Stunden zeigen",
        "Show fewer hours": "Weniger Stunden zeigen",
        "Club page columns": "Spalten der Vereinsseite",
        "Share diagnosis log": "Diagnoseprotokoll teilen",
        "If iOS closed Row Frog as you came back to it, share this log with the developers. It lists the last steps in and out of the app, with times, and iOS's own reports. It stays on the phone until you share it.":
            "Wenn iOS Row Frog beim Zurückkehren geschlossen hat, teile dieses Protokoll mit den Entwicklern. Es listet die letzten Schritte beim Verlassen und Öffnen der App mit Uhrzeit sowie die Berichte von iOS selbst. Es bleibt auf dem iPhone, bis du es teilst.",
        "Fold the 48 hours": "48 Stunden falten",
        "One line per night": "Eine Zeile pro Nacht",
        "Every night hour": "Jede Nachtstunde",
        "Night in the 48 hours": "Nacht in den 48 Stunden",
        "One line per night: the dark hours fold into one line with the night's lowest temperatures, strongest wind, highest waves, all its rain and its poorest visibility; a tap opens them. Every night hour: one row per hour, as before. Switching the developer options off goes back to one line per night.":
            "Eine Zeile pro Nacht: Die dunklen Stunden werden zu einer Zeile mit den niedrigsten Temperaturen, dem stärksten Wind, den höchsten Wellen, dem ganzen Regen und der schlechtesten Sicht der Nacht; ein Tippen öffnet sie. Jede Nachtstunde: eine Zeile pro Stunde, wie bisher. Mit ausgeschalteten Entwickleroptionen gilt wieder eine Zeile pro Nacht.",
        "Opened": "Geöffnet",
        "Folded": "Gefaltet",
        "Folds the night hours": "Faltet die Nachtstunden",
        "Shows the night hours": "Zeigt die Nachtstunden",
        "Night from %@ to %@": "Nacht von %@ bis %@",
        "from %@ coarser model: %@": "ab %@ gröberes Modell: %@",
        "coarser model": "gröberes Modell",
        "Other condition": "Andere Bedingung",
        "A condition this version of the app does not know yet. Updating the app shows what it is.":
            "Eine Bedingung, die diese Version der App noch nicht kennt. Nach einem Update der App steht hier, was es ist.",
        "lowest %@": "Tiefstwert %@",
        "frost": "Frost",
        "%@ rain": "%@ Regen",
        "fog, visibility down to %@": "Nebel, Sicht bis %@",
        "Night line: the hours between sunset and sunrise in one line, with the night's lowest temperature and feels-like, strongest wind and gusts, highest waves, all its rain and its poorest visibility. Tap it to see each hour.":
            "Nachtzeile: die Stunden zwischen Sonnenuntergang und Sonnenaufgang in einer Zeile, mit der niedrigsten Temperatur und gefühlten Temperatur, dem stärksten Wind und den stärksten Böen, den höchsten Wellen, dem ganzen Regen und der schlechtesten Sicht der Nacht. Tippe darauf, um jede Stunde zu sehen.",
        "Always 48 hours": "Immer 48 Stunden",
        "On wide screens, how the two columns of a club page end level. Fold the 48 hours: the table shows 24 hours until opened. Always 48 hours: the whole table, so columns may end further apart. Switching the developer options off goes back to the whole table.":
            "Auf breiten Bildschirmen: wie die zwei Spalten einer Vereinsseite gleich hoch enden. 48 Stunden falten: Die Tabelle zeigt 24 Stunden, bis sie geöffnet wird. Immer 48 Stunden: die ganze Tabelle, die Spalten enden dann eher unterschiedlich. Mit ausgeschalteten Entwickleroptionen gilt wieder die ganze Tabelle.",
        "Time": "Uhrzeit",
        "Rowing light": "Ruderampel",
        "Weather": "Wetter",
        "Today": "Heute",
        "Tomorrow": "Morgen",
        "Club data: Deutscher Ruderverband e.V. (rudern.de). Launch point geocoded with © OpenStreetMap contributors, ODbL":
            "Vereinsdaten: Deutscher Ruderverband e.V. (rudern.de). Steg geokodiert mit © OpenStreetMap-Mitwirkende, ODbL",
        "Launch point from © OpenStreetMap contributors, ODbL": "Steg aus © OpenStreetMap-Mitwirkende, ODbL",
        // Credits sent by the backend
        "Weather: Deutscher Wetterdienst (DWD) via Open-Meteo, CC BY 4.0": "Wetter: Deutscher Wetterdienst (DWD) über Open-Meteo, CC BY 4.0",
        "Weather: MeteoSwiss and Deutscher Wetterdienst (DWD) via Open-Meteo, CC BY 4.0":
            "Wetter: MeteoSchweiz und Deutscher Wetterdienst (DWD) über Open-Meteo, CC BY 4.0",
        "Weather: GeoSphere Austria and Deutscher Wetterdienst (DWD) via Open-Meteo, CC BY 4.0":
            "Wetter: GeoSphere Austria und Deutscher Wetterdienst (DWD) über Open-Meteo, CC BY 4.0",
        "Weather: ECMWF and Deutscher Wetterdienst (DWD) via Open-Meteo, CC BY 4.0":
            "Wetter: EZMW (ECMWF) und Deutscher Wetterdienst (DWD) über Open-Meteo, CC BY 4.0",
        "Warnings: Deutscher Wetterdienst (DWD), CC BY 4.0": "Warnungen: Deutscher Wetterdienst (DWD), CC BY 4.0",
        "Warnings: GeoSphere Austria, CC BY 4.0": "Warnungen: GeoSphere Austria, CC BY 4.0",
        "Warnings: MeteoSwiss, via MeteoAlarm (EUMETNET)": "Warnungen: MeteoSchweiz, über MeteoAlarm (EUMETNET)",
        "Lake outlines: © OpenStreetMap contributors, ODbL": "Seeumrisse: © OpenStreetMap-Mitwirkende, ODbL",
        "Water temperature: Gewässerkundlicher Dienst Bayern (LfU), CC BY 4.0": "Wassertemperatur: Gewässerkundlicher Dienst Bayern (LfU), CC BY 4.0",
        "Water temperature: PEGELONLINE, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV), DL-DE Zero 2.0":
            "Wassertemperatur: PEGELONLINE, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV), DL-DE Zero 2.0",
        "Water temperature: Bundesamt für Umwelt BAFU (Swiss Federal Office for the Environment), via api.existenz.ch":
            "Wassertemperatur: Bundesamt für Umwelt BAFU (Schweiz), über api.existenz.ch",
        "Weather: Deutscher Wetterdienst (DWD), CC BY 4.0": "Wetter: Deutscher Wetterdienst (DWD), CC BY 4.0",
        "Visibility: with ECMWF IFS via Open-Meteo, CC BY 4.0": "Sicht: mit EZMW (ECMWF) IFS über Open-Meteo, CC BY 4.0",
        "UV index: via Open-Meteo, CC BY 4.0": "UV-Index: über Open-Meteo, CC BY 4.0",
        "River outlines: © OpenStreetMap contributors, ODbL": "Flussumrisse: © OpenStreetMap-Mitwirkende, ODbL",
        "River level: WSV PEGELONLINE, DL-DE Zero 2.0": "Pegelstand: WSV PEGELONLINE, DL-DE Zero 2.0",
        "Lake level: Gewässerkundlicher Dienst Bayern, CC BY 4.0": "Wasserstand: Gewässerkundlicher Dienst Bayern, CC BY 4.0",

        // Warnings
        "Warnings could not be loaded. Check dwd.de or the shore lights before going out.":
            "Warnungen konnten nicht geladen werden. Vor dem Ablegen dwd.de oder die Sturmwarnleuchten prüfen.",
        "No warning right now": "Derzeit keine Warnung",
        "Checked %@.": "Geprüft %@.",
        "weather warnings for %@": "Wetterwarnungen für %@",
        "weather warnings for this place": "Wetterwarnungen für diesen Ort",
        "Covers the DWD lake warning for %@ and %@.": "Umfasst die DWD-Seewarnung für %@ und %@.",
        "Official warnings": "Amtliche Warnungen",
        "Covers the DWD lake warning for %@. Weather warnings for %@ are not checked yet.":
            "Umfasst die DWD-Seewarnung für %@. Wetterwarnungen für %@ werden noch nicht geprüft.",
        "Lake and weather warnings for %@ are not checked yet.": "See- und Wetterwarnungen für %@ werden noch nicht geprüft.",
        "this place": "diesen Ort",
        "the national weather service": "den nationalen Wetterdienst",
        "Row Frog cannot check the weather warnings for this place yet. Check %@ before going out.":
            "Row Frog kann die Wetterwarnungen für diesen Ort noch nicht prüfen. Schau vor dem Rausfahren bei %@ nach.",
        "Open the warnings of %@": "Warnungen von %@ öffnen",
        "Show on the %@ website": "Auf der %@-Website ansehen",
        "Show in the MeteoSwiss app or website": "In der MeteoSwiss-App oder Website ansehen",
        "DWD WarnWetter app in the App Store": "DWD-WarnWetter-App im App Store",
        "Not checked here": "Hier nicht geprüft",
        "Warnings could not be loaded. Check %@ or the shore lights before going out.":
            "Warnungen konnten nicht geladen werden. Schau vor dem Rausfahren bei %@ oder auf die Sturmwarnleuchten.",
        "Covers the DWD lake warning for %@ and the warnings of %@ for %@.": "Umfasst die DWD-Seewarnung für %@ und die Warnungen von %@ für %@.",
        "Covers the warnings of %@ for %@. Lake warnings for this water are not published for apps.":
            "Umfasst die Warnungen von %@ für %@. Seewarnungen für dieses Gewässer werden nicht für Apps veröffentlicht.",
        "The details of this warning are in German only; see the original below.":
            "Die Details dieser Warnung gibt es nur auf Deutsch; siehe das Original unten.",
        "Original from %@ (German)": "Original von %@ (Deutsch)",
        "%@ warning: %@": "%@-Warnung: %@",
        "Warnings": "Warnungen",
        "No warning": "Keine Warnung",
        "No official warning": "Keine amtliche Warnung",
        "Official warning": "Amtliche Warnung",
        "Official fog warning": "Amtliche Nebelwarnung",
        "No official thunderstorm warning": "Keine amtliche Gewitterwarnung",
        "Official thunderstorm warning": "Amtliche Gewitterwarnung",
        "Warnings not checked": "Warnungen nicht geprüft",
        "for %@": "für %@",
        "for this water": "für dieses Gewässer",
        "DWD has no lake warning service %@. Covers %@.": "Der DWD hat keinen Seewarndienst %@. Umfasst %@.",
        "Lake warning": "Seewarnung",
        "Weather warning": "Wetterwarnung",
        "SAMPLE": "BEISPIEL",
        "Sample warning for the preview, not an official warning": "Beispielwarnung für die Vorschau, keine amtliche Warnung",
        "%@ until %@": "%@ bis %@",
        "From %@": "Ab %@",
        "Until %@": "Bis %@",
        "DWD warning: %@": "DWD-Warnung: %@",

        // Launch point
        "Launch point": "Steg",
        "Map of the launch point of %@": "Karte mit dem Steg von %@",
        "%.5f° N, %.5f° E": "%.5f° N, %.5f° O",
        "Open in Maps": "In Karten öffnen",
        "Back to the launch point": "Zurück zum Steg",
        "Directions to the club": "Route zum Verein",
        "Launch point on the map": "Steg auf der Karte",

        // Location list and start
        "No connection": "Keine Verbindung",
        "Try again": "Erneut versuchen",
        "Could not load the rowing locations.": "Die Ruderreviere konnten nicht geladen werden.",
        "All locations": "Alle Orte",
        "Locations": "Orte",
        "Remove": "Entfernen",
        "Club, lake or town": "Verein, See oder Ort",
        "Done": "Fertig",
        "Edit list": "Liste bearbeiten",
        "More": "Mehr",
        "All within the limits": "Alle Werte im Rahmen",
        "Sunset %@": "Sonnenuntergang %@",
        "Sunrise %@": "Sonnenaufgang %@",
        "Water: %@": "Wasser: %@",
        "no data": "keine Daten",
        "Visibility: %@": "Sicht: %@",
        "Precipitation: %@": "Niederschlag: %@",
        "Ice: no data yet": "Eis: noch keine Daten",
        "Ice: %@": "Eis: %@",
        "Light rain": "Leichter Regen",
        "Rain radar": "Regenradar",
        "Estimated": "Geschätzt",
        "Estimated, not measured": "Geschätzt, nicht gemessen",
        "Estimated from the air temperatures of the last weeks, not measured": "Aus den Lufttemperaturen der letzten Wochen geschätzt, nicht gemessen",
        "Where it is measured": "Wo gemessen wird",
        "Lake station": "Messstation",
        "%@, %@ from the launch point": "%@, %@ vom Steg entfernt",
        "Station page": "Seite der Station",
        "Show the map": "Karte zeigen",
        "Show satellite pictures": "Satellitenbilder zeigen",
        "In Apple Maps as \u{201C}%@\u{201D}": "In Apple Karten als \u{201E}%@\u{201C}",
        "Shows the club's place card from Apple Maps": "Zeigt die Ortskarte des Vereins aus Apple Karten",
        "The club in Apple Maps": "Der Verein in Apple Karten",
        "Grey with red stripes: the whole lake is red now (official warning or darkness).":
            "Grau mit roten Streifen: Der ganze See ist gerade rot (amtliche Warnung oder Dunkelheit).",
        "Amber stripes: the whole lake is amber now (the last hour before sunset, official warning).":
            "Gelbe Streifen: Der ganze See ist gerade gelb (letzte Stunde vor Sonnenuntergang, amtliche Warnung).",
        "Grey squares with red stripes: the whole lake is red (official warning or darkness), see the panel.":
            "Graue Felder mit roten Streifen: Der ganze See ist rot (amtliche Warnung oder Dunkelheit), siehe unten.",
        "Amber stripes: the whole lake is amber (the last hour before sunset, official warning), see the panel. An official warning turns green squares amber; before sunset they keep their own colours.":
            "Gelbe Streifen: Der ganze See ist gelb (letzte Stunde vor Sonnenuntergang, amtliche Warnung), siehe unten. Eine amtliche Warnung macht grüne Felder gelb; vor Sonnenuntergang behalten sie ihre eigenen Farben.",
        "On the map": "Auf der Karte",
        "Other clubs on the lake": "Andere Vereine am See",
        "Wind: points where the wind blows to; longer arrows mean stronger wind. Between the forecast points the wind is estimated from the nearest ones. On land the arrows show the weather map's wind forecast for each place.":
            "Wind: zeigt, wohin der Wind weht; längere Pfeile bedeuten stärkeren Wind. Zwischen den Vorhersagepunkten wird der Wind aus den nächsten Punkten geschätzt. An Land zeigen die Pfeile die Windvorhersage der Wetterkarte für jeden Ort.",
        "The spot you tapped": "Die angetippte Stelle",
        "Route": "Route",
        "Start at your club": "Start an deinem Verein",
        "Turning point: tap to select, hold and drag to move": "Wendepunkt: antippen zum Auswählen, halten und ziehen zum Verschieben",
        "The route in the light the boat meets there; out and back run side by side":
            "Die Route in der Ampelfarbe, die das Boot dort antrifft; Hin- und Rückweg laufen nebeneinander",
        "Where the boat is at the time shown": "Wo das Boot zur gezeigten Zeit ist",
        "Back to now": "Zurück zu jetzt",
        "Measurements of the last days. Touch the chart to read a value.": "Messungen der letzten Tage. Diagramm berühren, um einen Wert abzulesen.",
        "%@ of %@ pictures could not be loaded.": "%@ von %@ Bildern konnten nicht geladen werden.",
        "Colours from light blue for light rain over green and yellow to red and purple for heavy rain":
            "Farben von Hellblau für leichten Regen über Grün und Gelb bis Rot und Lila für starken Regen",
        "Play 3 times": "3-mal abspielen",
        "Every 30 minutes": "Alle 30 Minuten",
        "Every hour": "Jede Stunde",
        "Every 2 hours": "Alle 2 Stunden",
        "Only after using the app": "Nur nach Nutzung der App",
        "Widget updates": "Widget-Aktualisierung",
        "Shows a map you can move": "Zeigt eine Karte zum Verschieben",
        "Loading the radar pictures": "Radarbilder werden geladen",
        "Loading the radar": "Radar wird geladen",
        "New route": "Neue Route",
        "Rain as measured by DWD's radar (past and latest picture) and as DWD expects it to move (forecast). Snow and hail show as rain. Radar: Deutscher Wetterdienst (DWD), CC BY 4.0":
            "Regen, wie ihn das Radar des DWD gemessen hat (vergangene und neueste Bilder) und wie er laut DWD weiterzieht (Vorhersage). Schnee und Hagel erscheinen als Regen. Radar: Deutscher Wetterdienst (DWD), CC BY 4.0",
        "What the colours mean": "Was die Farben bedeuten",
        "No rain in the next 2 hours": "Kein Regen in den nächsten 2 Stunden",
        "%@ now, dry from %@": "%@ jetzt, trocken ab %@",
        "%@ for the next 2 hours": "%@ in den nächsten 2 Stunden",
        "%@ from %@": "%@ ab %@",
        "%@ this hour": "%@ in dieser Stunde",
        "Radar: Deutscher Wetterdienst (DWD), CC BY 4.0": "Radar: Deutscher Wetterdienst (DWD), CC BY 4.0",
        "Radar not available right now": "Radar gerade nicht verfügbar",
        "No ice": "Kein Eis",
        "Shore ice possible": "Ufereis möglich",
        "Ice forming": "Eis bildet sich",
        "Ice cover likely": "Eisdecke wahrscheinlich",
        "Drift ice possible": "Treibeis möglich",
        "About %@ cm, estimated": "Etwa %@ cm, geschätzt",
        "No ice this time of year": "Kein Eis zu dieser Jahreszeit",
        "Off season": "Saisonpause",
        "Nov–Apr": "Nov.–Apr.",
        "Ice: off season": "Eis: Saisonpause",
        "Ice estimates run from November to April. There is no ice estimate at this time of year.":
            "Die Eisabschätzung läuft von November bis April. Zu dieser Jahreszeit gibt es keine Eisabschätzung.",
        "Water %@, too warm for ice": "Wasser %@, zu warm für Eis",
        "Bays and harbours first": "Zuerst in Buchten und Häfen",
        "Bays first": "Zuerst Buchten",
        "Offshore wind": "Ablandiger Wind",
        "%@ open water": "%@ Freiwasser",
        "Dry for 24 h": "24 h trocken",
        "Estimated from frost": "Aus dem Frost geschätzt",
        "Satellite": "Satellit",
        "Satellite picture": "Satellitenbild",
        "Satellite picture of the lake": "Satellitenbild des Sees",
        "Latest, %@": "Neuestes, %@",
        "Clearest, %@": "Klarstes, %@",
        "Mostly clear, %@": "Fast klar, %@",
        "Mostly clear (picture)": "Fast klar",
        "Latest": "Neuestes",
        "Clearest": "Klarstes",
        "%@ · lake free of cloud": "%@ · See wolkenfrei",
        "%@ · lake %@%% cloudy": "%@ · See zu %@ %% bewölkt",
        "Satellite ice map, %@": "Satelliten-Eiskarte, %@",
        // BKG's German translation of the Commission's Copernicus legal notice (sentinel_data_legal_notice_deu.pdf).
        "Contains modified Copernicus Sentinel data %@": "Enthält veränderte Copernicus Sentinel-Daten %@",
        "Contains modified Copernicus Service information %@": "Enthält veränderte Copernicus Diensteinformationen %@",
        "Ice: Copernicus Land Monitoring Service (Lake Ice Extent)": "Eis: Copernicus Land Monitoring Service (Seeeis-Ausdehnung)",
        "Water temperature estimate: Copernicus Land Monitoring Service (Lake Surface Water Temperature)":
            "Wassertemperatur-Schätzung: Copernicus Land Monitoring Service (Seeoberflächentemperatur)",
        "Water temperature estimate: Landsat courtesy of the U.S. Geological Survey":
            "Wassertemperatur-Schätzung: Landsat mit freundlicher Genehmigung des U.S. Geological Survey",
        "Shore": "Ufer",
        "Ice map": "Eiskarte",
        "Why only every few days?": "Warum nur alle paar Tage?",
        "Grey area": "Grauer Bereich",
        "On %@ the satellite photographed only part of this view: its strip of pictures ended here. The grey area is not in this picture, and the cloud share counts only the part it photographed.":
            "Am %@ hat der Satellit nur einen Teil dieses Ausschnitts aufgenommen: Sein Bildstreifen endete hier. Der graue Bereich fehlt in diesem Bild, und der Bewölkungsanteil zählt nur den aufgenommenen Teil.",
        "Sentinel-2 photographs each lake from about 800 km up, every 2 to 5 days in the late morning, as its two satellites circle the Earth. It takes pictures in daylight like a camera and cannot see through clouds, so the latest picture may be cloudy and the clearest one older.":
            "Sentinel-2 fotografiert jeden See aus etwa 800 km Höhe alle 2 bis 5 Tage am späten Vormittag, wenn seine zwei Satelliten die Erde umkreisen. Er macht Bilder bei Tageslicht wie eine Kamera und kann nicht durch Wolken sehen. Das neueste Bild kann deshalb bewölkt und das klarste älter sein.",
        "Clubs": "Vereine",
        "Satellite, %@: open water": "Satellit, %@: offenes Wasser",
        "Satellite, %@: %@ %% ice": "Satellit, %@: %@ %% Eis",
        "Check the lake yourself": "Den See selbst prüfen",
        "Ice on the lake is likely (estimate).": "Eis auf dem See ist wahrscheinlich (Schätzung).",
        "Thin ice at the shore or drift ice is possible (estimate).": "Dünnes Ufereis oder Treibeis ist möglich (Schätzung).",
        "Estimated from the last weeks' frost and the water temperature, and on larger lakes checked against the Copernicus satellite ice map when clouds allow. Likely ice turns the light red, possible ice at the shore or drift ice amber. Never go onto the ice because of this app.":
            "Geschätzt aus dem Frost der letzten Wochen und der Wassertemperatur, auf größeren Seen bei wolkenfreiem Himmel mit der Copernicus-Satelliten-Eiskarte abgeglichen. Wahrscheinliches Eis schaltet die Ampel auf Rot, mögliches Ufereis oder Treibeis auf Gelb. Betritt das Eis nie wegen dieser App.",
        "In your list": "In deiner Liste",
        "Add %@": "%@ hinzufügen",

        // Settings
        "Settings": "Einstellungen",
        "Appearance": "Erscheinungsbild",
        "Landscape": "Querformat",
        "Device": "Gerät",
        "Light": "Hell",
        "Dark": "Dunkel",
        "Language": "Sprache",
        "Device language": "Sprache des Geräts",
        "Units": "Einheiten",
        "Unit": "Einheit",
        "Air and water temperature": "Luft- und Wassertemperatur",
        "Visibility and distances": "Sicht und Entfernungen",
        "Cloud cover stays in percent.": "Die Bewölkung bleibt in Prozent.",
        "Date and time": "Datum und Uhrzeit",
        "Date": "Datum",
        "24-hour": "24 Stunden",
        "12-hour": "12 Stunden",
        "Long": "Lang",
        "Short": "Kurz",
        "Day.Month.Year": "Tag.Monat.Jahr",
        "Month/Day/Year": "Monat/Tag/Jahr",
        "Celsius": "Celsius",
        "Fahrenheit": "Fahrenheit",
        "Metres per second": "Meter pro Sekunde",
        "Kilometres per hour": "Kilometer pro Stunde",
        "Knots": "Knoten",
        "Miles per hour": "Meilen pro Stunde",
        "Beaufort": "Beaufort",
        "Metres": "Meter",
        "Centimetres": "Zentimeter",
        "Feet": "Fuß",
        "Millimetres": "Millimeter",
        "Inches": "Zoll",
        "Kilometres": "Kilometer",
        "Miles": "Meilen",
        "Nautical miles": "Seemeilen",
        "NM": "sm",
        "Background pictures": "Hintergrundbilder",
        "Open places in": "Orte öffnen in",
        "Apple Maps": "Apple Karten",
        "Google Maps": "Google Maps",
        "Close (map zoom)": "Nah",
        "Normal": "Normal",
        "Wide": "Weit",
        "All pages: %@": "Alle Seiten: %@",
        "%@ with their own": "%@ mit eigenem Bild",
        "Reset to factory settings": "Auf Werkseinstellungen zurücksetzen",
        "App icon": "App-Symbol",
        "%@ %@ in 3 h": "%@ %@ in 3 Std.",
        "Air pressure": "Luftdruck",
        "Air pressure at sea level and where it goes in the next 3 hours. Falling fast often means wind and rain ahead.":
            "Luftdruck auf Meereshöhe und wohin er sich in den nächsten 3 Stunden entwickelt. Fällt er schnell, kommen oft Wind und Regen.",
        "Colder from wind chill": "Kälter durch den Wind",
        "DWD publishes the details of this warning in German only; see the original below.":
            "Der DWD veröffentlicht die Einzelheiten dieser Warnung nur auf Deutsch; siehe das Original unten.",
        "Dew point %@": "Taupunkt %@",
        "Falling": "Fallend",
        "Feels like %@": "Gefühlt %@",
        "How warm or cold it feels on the water. Wind makes it feel colder (wind chill); humid air and sun make it feel warmer (heat index).":
            "Wie warm oder kalt es sich auf dem Wasser anfühlt. Wind kühlt zusätzlich aus (Windchill), feuchte Luft und Sonne machen es gefühlt wärmer (Hitzeindex).",
        "Humidity": "Luftfeuchtigkeit",
        "Original from DWD (German)": "Original vom DWD (Deutsch)",
        "Pressure %@ hectopascal, %@": "Luftdruck %@ Hektopascal, %@",
        "Relative humidity. The dew point is the temperature at which the air turns to mist or dew.":
            "Relative Luftfeuchtigkeit. Der Taupunkt ist die Temperatur, bei der sich Dunst oder Tau bildet.",
        "Rising": "Steigend",
        "Steady": "Gleichbleibend",
        "Steady next 3 h": "Gleichbleibend in den nächsten 3 h",
        "Data from %@ · Updated %@": "Daten von %@ · Aktualisiert %@",
        "Updated %@": "Aktualisiert %@",
        "Updating…": "Wird aktualisiert …",
        "Nobody opened this club lately, so it updates less often. From the next server update, within about 30 minutes, it updates every half hour.":
            "Diesen Verein hat in letzter Zeit niemand geöffnet, daher wird er seltener aktualisiert. Ab der nächsten Aktualisierung auf dem Server, in etwa 30 Minuten, kommt alle halbe Stunde eine neue Vorhersage.",
        "Warmer from humidity (heat index)": "Wärmer durch Luftfeuchtigkeit (Hitzeindex)",
        "Warmer in the sun": "Wärmer in der Sonne",
        "The icon could not be changed.": "Das Symbol konnte nicht geändert werden.",
        "Reset all settings?": "Alle Einstellungen zurücksetzen?",
        "Reset": "Zurücksetzen",
        "Cancel": "Abbrechen",
        // Settings switches and New boat sheet (4.11.2026)
        "Like the iPhone": "Wie das iPhone",
        "Standard": "Standard",
        "Custom": "Angepasst",
        "Card order": "Reihenfolge der Karten",
        "Dark uses less battery on most iPhones since the X.": "Dunkel braucht auf den meisten iPhones seit dem X weniger Akku.",
        "Every setting, the card order and the app icon go back to how the app came, your own pictures are deleted and every limit goes back to the app's. Your clubs and boats stay.":
            "Alle Einstellungen, die Reihenfolge der Karten und das App-Symbol werden wie bei der Installation, deine eigenen Bilder werden gelöscht und jeder Grenzwert geht auf den der App zurück. Deine Vereine und Boote bleiben.",
        "For all clubs. Each club can have its own from \"Arrange this page\".":
            "Für alle Vereine. Jeder Verein kann über „Seite anordnen“ seine eigene haben.",
        "In the iPhone's Settings for Row Frog": "In den Einstellungen des iPhone für Row Frog",
        "Less often saves battery and data, but a new warning reaches the widgets later.":
            "Seltener spart Akku und Daten, aber eine neue Warnung erreicht die Widgets später.",
        "Maps": "Karten",
        "No picture on any page. Your own pictures stay available to pick again.": "Auf keiner Seite ein Bild. Deine eigenen Bilder bleiben zur Auswahl.",
        "Off: the app stays upright.": "Aus: Die App bleibt im Hochformat.",
        "On mobile data, pictures and the radar load less often. In iOS Low Data Mode the app always saves data.":
            "Im Mobilfunk laden Bilder und Radar seltener. Im Datensparmodus von iOS spart die App immer Daten.",
        "Row Frog does nothing in the background. Only the [widgets](rowfrog-settings://widgets) load forecasts on their own.":
            "Row Frog tut im Hintergrund nichts. Nur die [Widgets](rowfrog-settings://widgets) laden von selbst Vorhersagen.",
        "Settings, pictures and limits go back to how the app came. Your clubs and boats stay.":
            "Einstellungen, Bilder und Grenzwerte werden wie bei der Installation. Deine Vereine und Boote bleiben.",
        "Solid tiles keep the full rowing-light shading and use less battery while scrolling.":
            "Deckende Kacheln behalten die volle Färbung der Ruderampel und brauchen beim Scrollen weniger Akku.",
        "Tap a boat to use it for the rowing light, ⓘ for its type and limits. Swipe to remove one.":
            "Tippe auf ein Boot, damit die Ruderampel für es gilt, auf ⓘ für Art und Grenzwerte. Wische, um eines zu entfernen.",
        "Tap the lake and town under the club's name for a map with the launch point.":
            "Tippe auf See und Ort unter dem Vereinsnamen für eine Karte mit dem Steg.",
        "The Launch point card is on the page.": "Die Karte Steg ist auf der Seite.",
        "The boat shows on these clubs' pages. Elsewhere it waits in the boat menu under “At other clubs”.":
            "Das Boot erscheint auf den Seiten dieser Vereine. Anderswo wartet es im Bootsmenü unter „Bei anderen Vereinen“.",
        "Turn off to set your own. Below %@ water the app lowers its wind and gust limits by %@.":
            "Schalte aus, um eigene festzulegen. Unter %@ Wassertemperatur senkt die App ihre Grenzwerte für Wind und Böen um %@.",
        "Warnings, thunderstorms, fog, hail and darkness always count. Below %@ water the light reminds you to take extra care.":
            "Warnungen, Gewitter, Nebel, Hagel und Dunkelheit zählen immer. Unter %@ Wassertemperatur erinnert dich die Ampel an besondere Vorsicht.",
        "Weather maps open %@ around the club, rain and lightning %@.": "Wetterkarten öffnen sich %@ um den Verein, Regen und Blitze %@.",
        "Weather maps start": "Start der Wetterkarten",
        "iOS asks you to confirm the change.": "iOS bittet dich, den Wechsel zu bestätigen.",
        "Like the iPad": "Wie das iPad",
        "Today and tomorrow are always written as words.": "Heute und morgen stehen immer als Wort da.",
        "Add": "Hinzufügen",
        "New boat": "Neues Boot",
        "Limits": "Grenzwerte",
        "The app's limits for this boat": "Grenzwerte der App für dieses Boot",
        "Use the app's limits again?": "Wieder die Grenzwerte der App nehmen?",
        "Use the app's limits": "Grenzwerte der App nehmen",
        "The limits you set for this boat are dropped.": "Die Grenzwerte, die du für dieses Boot eingestellt hast, werden verworfen.",
        "Version": "Version",

        // Background pictures
        "Club pages": "Vereinsseiten",
        "Location list": "Ortsliste",
        "Picture blurred": "Bild unscharf",
        "No picture": "Kein Bild",
        "Your picture": "Dein Bild",
        "Preview of the club pages with the picture for all pages.": "Vorschau der Vereinsseiten mit dem Bild für alle Seiten.",
        "Preview": "Vorschau",
        "All pages": "Alle Seiten",
        "Same as all pages": "Wie alle Seiten",
        "Same as club pages": "Wie Vereinsseiten",
        "Single pages": "Einzelne Seiten",
        "A picture set here replaces the one for all pages on that page.": "Ein hier gewähltes Bild ersetzt auf dieser Seite das Bild für alle Seiten.",
        "Single clubs": "Einzelne Vereine",
        "A club's own picture shows only on that club's page.": "Das eigene Bild eines Vereins erscheint nur auf dessen Seite.",
        "Look": "Darstellung",
        "In the tiles": "In den Kacheln",
        "Remove all background pictures": "Alle Hintergrundbilder entfernen",
        "Remove all background pictures?": "Alle Hintergrundbilder entfernen?",
        "Your own photo": "Eigenes Foto",
        "Delete picture": "Bild löschen",
        "Samples": "Beispiele",
        "Touch and hold one of your pictures to delete it.": "Halte eines deiner Bilder gedrückt, um es zu löschen.",
        "Could not use this photo": "Foto nicht verwendbar",
        "OK": "OK",
        "Club": "Verein",
        "The photo could not be loaded. Try another one.": "Das Foto konnte nicht geladen werden. Versuche ein anderes.",
        "Lake waves": "Seewellen",
        "Soft waves": "Sanfte Wellen",
        "Sunrise sculler": "Skuller im Sonnenaufgang",
        "Alpine lake": "Alpensee",
        "Cloud sculler": "Wolkenskuller",
        "Frog in the cloud shell": "Frosch im Wolkenboot",
        "Sunny day": "Sonniger Tag",
        "Morning mist": "Morgennebel",
        "Rain on the lake": "Regen auf dem See",
        "Winter ice": "Wintereis",
        "Night on the lake": "Nacht auf dem See",
        // Widget
        "Now": "Jetzt",
        "Open Row Frog to load the forecast.": "Öffne Row Frog, um die Vorhersage zu laden.",
        "The forecast could not be loaded.": "Die Vorhersage konnte nicht geladen werden.",
        "No green hours in the forecast.": "Keine grünen Stunden in der Vorhersage.",
        // Lake view
        "Lake view": "Seeansicht",
        "Opens the lake view": "Öffnet die Seeansicht",
        "About the lake view": "Über die Seeansicht",
        // River sections: the River view (Flussansicht) and Canal view (Kanalansicht)
        "Current": "Strömung",
        "Opens the water level and current": "Öffnet Wasserstand und Strömung",
        "Normal water": "Normaler Wasserstand",
        "Raised water": "Erhöhter Wasserstand",
        "High water": "Hochwasser",
        "Shipping stopped": "Schifffahrt eingestellt",
        "Groynes may be under water: keep well clear of the groyne fields.": "Buhnen können überspült sein: Abstand zu den Buhnenfeldern halten.",
        "Water level": "Wasserstand",
        "rising": "steigend",
        "falling": "fallend",
        "No gauge": "Kein Pegel",
        "No reading": "Kein Messwert",
        "Check the river yourself": "Fluss selbst prüfen",
        "Gauge %@": "Pegel %@",
        "No federal gauge measures this river near the club. Check the water level and current yourself, and ask your club when the river runs high.":
            "Kein Bundespegel misst diesen Fluss in der Nähe des Vereins. Prüfe Wasserstand und Strömung selbst und frag im Verein, wenn der Fluss hoch steht.",
        "The gauge has sent no recent reading. Check the water level and current yourself.":
            "Der Pegel hat zuletzt keinen Messwert geschickt. Prüfe Wasserstand und Strömung selbst.",
        "Flow speed measured at the gauge": "Fließgeschwindigkeit am Pegel gemessen",
        "Estimated mid-river; near the bank the water is slower": "Geschätzt für die Flussmitte; am Ufer fließt das Wasser langsamer",
        "Above the shipping mark: even motor ships stay in. Do not row.":
            "Über der Hochwassermarke für die Schifffahrt: Selbst Motorschiffe bleiben liegen. Nicht rudern.",
        "High water: strong current, flotsam and flooded banks. Only experienced crews, with care.":
            "Hochwasser: starke Strömung, Treibgut und überflutete Ufer. Nur erfahrene Mannschaften, mit Vorsicht.",
        "Water level, last two days": "Wasserstand der letzten zwei Tage",
        "Level": "Pegelstand",
        "Mean water": "Mittelwasser",
        "Shipping stops": "Schifffahrt eingestellt ab",
        "Your pace %@ /500 m on this current": "Dein Tempo %@ /500 m bei dieser Strömung",
        "Upstream": "Flussaufwärts",
        "Downstream": "Flussabwärts",
        "No headway": "Keine Fahrt",
        "Over ground. The route planner on the river view uses the same current.":
            "Über Grund. Die Routenplanung in der Flussansicht rechnet mit derselben Strömung.",
        "river km %@": "Fluss-km %@",
        "Gauge %@ (%@)": "Pegel %@ (%@)",
        "%@ km from the club": "%@ km vom Verein",
        "Reading %@": "Messwert %@",
        "Current amber from %@, red above %@. Shipping stopped is red, high water amber.":
            "Strömung gelb ab %@, rot über %@. Eingestellte Schifffahrt ist rot, Hochwasser gelb.",
        "Data: %@": "Daten: %@",
        // Lakes let down for the winter (Forggensee): Water level tile
        "Drained": "Abgelassen",
        "Lowered": "Abgesenkt",
        "Water level in winter": "Wasserstand im Winter",
        "Forggensee is let down every winter. While it is lowered, the Water level tile below takes the place of the ice estimate. Tap it for the last week's levels.":
            "Der Forggensee wird jeden Winter abgesenkt. Solange er abgesenkt ist, steht unten die Kachel „Wasserstand“ statt der Eisabschätzung. Tippe darauf für die Pegel der letzten Woche.",
        "Full": "Voll",
        "Lake lowered": "See abgesenkt",
        "Lake drained": "See abgelassen",
        "The lake is let down for the winter: shallows, and a long way to the water.":
            "Der See ist für den Winter abgesenkt: Untiefen und ein weiter Weg zum Wasser.",
        "The lake is let down for the winter: too little water at the club to row.":
            "Der See ist für den Winter abgelassen: zu wenig Wasser am Verein zum Rudern.",
        "%@ below full": "%@ unter Vollstau",
        "Opens the lake's water level": "Öffnet den Wasserstand des Sees",
        "The gauge has sent no recent reading. Ask your club whether there is enough water to row.":
            "Der Pegel hat keinen aktuellen Wert gesendet. Frag deinen Verein, ob genug Wasser zum Rudern da ist.",
        "The lake is let down every winter, for flood protection and power: from mid-November, lowest in February, full again by about the end of May.":
            "Der See wird jeden Winter für Hochwasserschutz und Stromerzeugung abgesenkt: ab Mitte November, am tiefsten im Februar, etwa Ende Mai wieder voll.",
        "Too little water at the club to row.": "Zu wenig Wasser am Verein zum Rudern.",
        "Lowered: shallows, sandbanks and a long way to the water. Check the landing stage first.":
            "Abgesenkt: Untiefen, Sandbänke und ein weiter Weg zum Wasser. Prüfe zuerst den Steg.",
        "Water level, last week": "Wasserstand der letzten Woche",
        "Amber below %@, red below %@.": "Gelb unter %@, rot unter %@.",
        "Strong current": "Starke Strömung",
        "The river is above the gauge's shipping mark: even motor ships stay in.":
            "Der Fluss steht über der Hochwassermarke des Pegels: Selbst Motorschiffe bleiben liegen.",
        "The river is at or above the shipping mark I or mean high water: strong current, flotsam and flooded banks.":
            "Der Fluss steht auf oder über der Hochwassermarke I oder dem mittleren Hochwasser: starke Strömung, Treibgut und überflutete Ufer.",
        "The current is strong (from the nearest gauge).": "Die Strömung ist stark (vom nächsten Pegel).",
        "River view": "Flussansicht",
        "Canal view": "Kanalansicht",
        "Opens the river view": "Öffnet die Flussansicht",
        "Opens the canal view": "Öffnet die Kanalansicht",
        "About the river view": "Über die Flussansicht",
        "About the canal view": "Über die Kanalansicht",
        "Whole stretch": "Ganze Strecke",
        "Good to row on the whole stretch": "Auf der ganzen Strecke gut zu rudern",
        "Row with care on the whole stretch": "Auf der ganzen Strecke mit Vorsicht rudern",
        "Stay ashore on the whole stretch": "Auf der ganzen Strecke nicht rudern",
        "Lock": "Schleuse",
        "Weir": "Wehr",
        "Dam": "Staudamm",
        "Waterfall": "Wasserfall",
        "%@ joins": "Mündung %@",
        "River mouth": "Mündung",
        "Harbour": "Hafen",
        "River km %@": "Fluss-km %@",
        "End of the stretch": "Ende der Strecke",
        "The view shows your club's stretch of the river: to the next weir or lock each way, or where a bigger river joins, else about 12 km upstream and 8 km downstream (10 km each way on canals). Markers show where it ends. It opens on the 10 km around your club.":
            "Die Ansicht zeigt die Strecke deines Vereins auf dem Fluss: bis zum nächsten Wehr oder zur nächsten Schleuse in jede Richtung oder bis zur Mündung eines größeren Flusses, sonst etwa 12 km flussaufwärts und 8 km flussabwärts (auf Kanälen 10 km in jede Richtung). Markierungen zeigen, wo sie endet. Sie öffnet sich auf den 10 km um deinen Verein.",
        "%@ · no cloud": "%@ · wolkenfrei",
        "%@ · %@%% cloudy": "%@ · zu %@ %% bewölkt",
        "Satellite picture of the water around the club": "Satellitenbild des Gewässers um den Verein",
        "Map of %@ coloured by the rowing light": "Karte von %@, gefärbt nach der Ruderampel",
        "Now, %@ to %@": "Jetzt, %@ bis %@",
        "Calmest %@, roughest %@": "Am ruhigsten %@, am rauesten %@",
        "%@ %@, good to row elsewhere": "%@ %@, sonst gut zum Rudern",
        "%@ %@, row with care elsewhere": "%@ %@, sonst mit Vorsicht rudern",
        "Good to row on the whole lake": "Auf dem ganzen See gut zum Rudern",
        "Row with care on the whole lake": "Auf dem ganzen See mit Vorsicht rudern",
        "Stay ashore on the whole lake": "Auf dem ganzen See nicht rudern",
        "Too much wind on the whole lake: stay ashore": "Zu viel Wind auf dem ganzen See: nicht rudern",
        "Too much wind on the whole stretch: stay ashore": "Zu viel Wind auf der ganzen Strecke: nicht rudern",
        "Waves too high on the whole lake: stay ashore": "Zu hohe Wellen auf dem ganzen See: nicht rudern",
        "Waves too high on the whole stretch: stay ashore": "Zu hohe Wellen auf der ganzen Strecke: nicht rudern",
        "Also official: %@ for the whole lake": "Zusätzlich amtlich: %@ für den ganzen See",
        "Also official: %@ for the whole stretch": "Zusätzlich amtlich: %@ für die ganze Strecke",
        "Waves up to %@": "Wellen bis %@",
        "%@ near the shore, open water clear": "%@ am Ufer, offenes Wasser frei",
        "%@ near the shore, open water: row with care": "%@ am Ufer, offenes Wasser: mit Vorsicht",
        "%@ on open water, near the shore clear": "%@ auf offenem Wasser, am Ufer frei",
        "%@ on open water, near the shore: row with care": "%@ auf offenem Wasser, am Ufer: mit Vorsicht",
        "%@ near the shore: stay ashore": "%@ am Ufer: an Land bleiben",
        "%@ near the shore: row with care": "%@ am Ufer: mit Vorsicht rudern",
        "%@ on open water: stay ashore": "%@ auf offenem Wasser: an Land bleiben",
        "%@ on open water: row with care": "%@ auf offenem Wasser: mit Vorsicht rudern",
        "gusts up to %@": "Böen bis %@",
        "wind %@": "Wind %@",
        "waves %@": "Wellen %@",
        "visibility %@": "Sicht %@",
        "Whole lake: %@": "Ganzer See: %@",
        "Whole stretch: %@": "Ganze Strecke: %@",
        "Current: row with care from": "Strömung: vorsichtig rudern ab",
        "Current: stay ashore above": "Strömung: an Land bleiben über",
        "Times count with the current of ≈ %@: faster downstream, slower upstream.":
            "Die Zeiten rechnen mit der Strömung von ≈ %@: flussab schneller, flussauf langsamer.",
        "Against this current your boat hardly makes headway on part of the route.":
            "Gegen diese Strömung kommt dein Boot auf einem Teil der Route kaum voran.",
        "Sample wind": "Beispielwind",
        "Colours coming…": "Farben folgen …",
        "Selected spot · %@": "Gewählte Stelle · %@",
        "Show": "Anzeigen",
        "Close": "Schließen",
        "From": "Aus",
        "Data": "Daten",
        "Tap the water to see the conditions there.": "Tippe aufs Wasser, um die Bedingungen dort zu sehen.",
        "The lake is divided into small squares. For each square and hour, the app takes the wind from the nearest forecast point and works out the waves from how much open water the wind has crossed to get there.":
            "Der See ist in kleine Quadrate eingeteilt. Für jedes Quadrat und jede Stunde nimmt die App den Wind vom nächsten Vorhersagepunkt und berechnet die Wellen daraus, wie viel offenes Wasser der Wind bis dorthin überquert hat.",
        "Each square gets the same rowing light as a club page, from wind, gusts, waves, fog and thunderstorm risk at that square. Official warnings, darkness and cold water apply to the whole lake and are shown in the panel below the map. While they make the whole lake red, the squares turn grey with red stripes; in the last hour before sunset and under an amber official warning, fainter amber stripes are drawn over the squares, and an amber official warning also turns every green square amber. Cold water draws the shore blue and adds the life-jacket badge to the panel.":
            "Jedes Quadrat bekommt dieselbe Ruderampel wie eine Vereinsseite, aus Wind, Böen, Wellen, Nebel und Gewitterrisiko an diesem Quadrat. Amtliche Warnungen, Dunkelheit und kaltes Wasser gelten für den ganzen See und stehen im Feld unter der Karte. Machen sie den ganzen See rot, werden die Quadrate grau mit roten Streifen; in der letzten Stunde vor Sonnenuntergang und bei einer gelben amtlichen Warnung liegen hellere gelbe Streifen über den Quadraten, und eine gelbe amtliche Warnung macht zudem jedes grüne Quadrat gelb. Bei kaltem Wasser wird das Ufer blau, und im Feld darunter erscheint das Rettungswesten-Zeichen.",
        "Waves are an estimate: there are no wave measurements on these lakes, and shelter from steep shores or currents is not taken into account.":
            "Die Wellen sind eine Schätzung: Auf diesen Seen gibt es keine Wellenmessungen, und Schutz durch steile Ufer oder Strömungen wird nicht berücksichtigt.",
        "North": "Norden",
        "Northeast": "Nordosten",
        "East": "Osten",
        "Southeast": "Südosten",
        "South": "Süden",
        "Southwest": "Südwesten",
        "West": "Westen",
        "Northwest": "Nordwesten",
        "Middle": "Mitte",
        "Whole lake": "Ganzer See",
        "in the north": "im Norden",
        "in the northeast": "im Nordosten",
        "in the east": "im Osten",
        "in the southeast": "im Südosten",
        "in the south": "im Süden",
        "in the southwest": "im Südwesten",
        "in the west": "im Westen",
        "in the northwest": "im Nordwesten",
        "in the middle": "in der Mitte",
        "on the whole lake": "auf dem ganzen See",
        // Route planning
        "Rowed %@, %@": "Gerudert %@, %@",
        "Import a row": "Ruderfahrt importieren",
        "Rowed it before? Bring in a row from Apple Health or a GPX, TCX or FIT file (CrewNerd, Garmin, Strava) in the Routes menu, and plan with your real route and pace.":
            "Schon mal gerudert? Hol dir im Menü „Routen“ eine Fahrt aus Apple Health oder einer GPX-, TCX- oder FIT-Datei (CrewNerd, Garmin, Strava) und plane mit deiner echten Strecke und deinem Tempo.",
        "Rows you import from Apple Health or a file are read on your phone only; Row Frog never writes to Health and sends nothing anywhere.":
            "Fahrten, die du aus Apple Health oder einer Datei importierst, werden nur auf deinem iPhone gelesen; Row Frog schreibt nie in Health und schickt nichts weiter.",
        "Rowing workouts with a GPS route, e.g. from Apple Watch or a rowing app that saves its rows to Health. Row Frog only reads them, on this iPhone.":
            "Rudertrainings mit GPS-Strecke, z. B. von der Apple Watch oder einer Ruder-App, die ihre Fahrten in Health sichert. Row Frog liest sie nur, auf diesem iPhone.",
        "Choose a file": "Datei auswählen",
        "File": "Datei",
        "GPX, TCX or FIT files from CrewNerd, Garmin Connect, Strava and other apps. You can also share a file to Row Frog straight from those apps.":
            "GPX-, TCX- oder FIT-Dateien aus CrewNerd, Garmin Connect, Strava und anderen Apps. Du kannst eine Datei auch direkt aus diesen Apps mit Row Frog teilen.",
        "Row Frog could not read a GPS track in this file.": "Row Frog konnte in dieser Datei keine GPS-Strecke lesen.",
        "Looking in Apple Health …": "Suche in Apple Health …",
        "Apple Health is not available on this device.": "Apple Health ist auf diesem Gerät nicht verfügbar.",
        "Apple Health could not be read.": "Apple Health konnte nicht gelesen werden.",
        "No rowing workouts with a route in Apple Health. If you said no to reading them, allow it in the Health app under Sharing › Apps › Row Frog.":
            "Keine Rudertrainings mit Strecke in Apple Health. Falls du das Lesen abgelehnt hast, erlaube es in der Health-App unter Teilen › Apps › Row Frog.",
        "Apple Health has no GPS points for this row.": "Apple Health hat keine GPS-Punkte für diese Fahrt.",
        "Row Frog knows no lake with rowing clubs where this row went.": "Row Frog kennt dort, wo diese Fahrt war, keinen See mit Rudervereinen.",
        "This row is too short to make a route of.": "Diese Fahrt ist zu kurz für eine Route.",
        "This row was not on %@.": "Diese Fahrt war nicht auf dem %@.",
        "Saved “%@” on %@. Open the lake view and pick it under Saved routes.":
            "„%@“ gesichert (%@). Öffne die Seeansicht und wähle sie unter „Gesicherte Routen“.",
        "Show rowed track": "Geruderte Strecke zeigen",
        "Dashed: the track as you rowed it (imported row)": "Gestrichelt: die Strecke, wie du sie gerudert bist (importierte Fahrt)",
        "%@ · %@ · finished at %@": "%@ · %@ · fertig um %@",
        "Better start: %@ · %@": "Besserer Start: %@ · %@",
        "Delete this route": "Diese Route löschen",
        "End route planning": "Routenplanung beenden",
        "Name": "Name",
        "Out and back": "Hin und zurück",
        "Weather on the map": "Wetter auf der Karte",
        "The map shows this weather around the lake. Press play to watch it move, or open it full screen with the arrows.":
            "Die Karte zeigt dieses Wetter rund um den See. Tippe auf Abspielen, um es ziehen zu sehen, oder öffne sie mit den Pfeilen im Vollbild.",
        "Add a point on the way": "Punkt unterwegs einfügen",
        "Tap a stretch of your route to add a turning point there, or pull the stretch to add one and move it at once.":
            "Tippe auf eine Strecke deiner Route, um dort einen Wendepunkt einzufügen, oder zieh an der Strecke, um ihn gleich zu verschieben.",
        "%@ · at the boat": "%@ · beim Boot",
        "Lake at the boat's time": "See zur Zeit des Boots",
        "Where the boat is": "Wo das Boot ist",
        "The boat at %@ after %@: %@, waves %@": "Das Boot um %@ nach %@: %@, Wellen %@",
        "Pace /500 m": "Tempo /500 m",
        "Standard pace /500 m": "Standard-Tempo /500 m",
        "Route times on the lake maps start from this pace; the map's own stepper changes it too.":
            "Die Zeiten der Routen auf den Seekarten gehen von diesem Tempo aus; der Regler auf der Karte ändert es ebenfalls.",
        "The club of this page": "Der Verein dieser Seite",
        "Your home base, the club of this page": "Dein Heimatverein, der Verein dieser Seite",
        "Back to %@": "Zurück zu %@",
        "Could not update": "Aktualisieren fehlgeschlagen",
        "Could not update: %@. Showing data from %@.": "Aktualisieren fehlgeschlagen: %@. Daten von %@.",
        "Loading the forecast failed on your phone for an unexpected reason (%@). Pull down to try again; if it keeps failing, please tell us.":
            "Das Laden der Vorhersage ist auf deinem iPhone aus unerwartetem Grund fehlgeschlagen (%@). Zum erneuten Versuch nach unten ziehen; wenn es weiter fehlschlägt, sag uns bitte Bescheid.",
        "The forecast arrived, but this version of the app could not read it. The server probably sends something newer than the app knows. Update the app; if that doesn't help, tell us.":
            "Die Vorhersage ist angekommen, aber diese App-Version kann sie nicht lesen. Wahrscheinlich schickt der Server etwas Neueres, als die App kennt. Aktualisiere die App; wenn das nicht hilft, sag uns Bescheid.",
        "The forecast server (api.rowfrog.com) answered with error %d. That is on our side, not your phone's, and usually fixes itself. Try again later.":
            "Der Vorhersage-Server (api.rowfrog.com) hat mit Fehler %d geantwortet. Das liegt bei uns, nicht an deinem iPhone, und behebt sich meist von selbst. Versuche es später noch einmal.",
        "The forecast server (api.rowfrog.com) did not answer in time. That is usually a slow connection or a short hiccup at the server. Pull down to try again in a minute.":
            "Der Vorhersage-Server (api.rowfrog.com) hat nicht rechtzeitig geantwortet. Meist ist die Verbindung langsam oder der Server hakt kurz. Zieh in einer Minute nach unten, um es erneut zu versuchen.",
        "The server has no forecast file for this club yet. Every club gets one with the server's run for all clubs, which comes every 6 hours. Nothing to fix on your phone.":
            "Der Server hat noch keine Vorhersage für diesen Verein. Jeder Verein bekommt eine mit dem Lauf des Servers für alle Vereine, der alle 6 Stunden kommt. An deinem iPhone ist nichts zu tun.",
        "The forecast server (api.rowfrog.com) refused to hand out the forecast (error %d). That is on our side, not your phone's. Trying again will not help until we have fixed it; until then, check the conditions yourself.":
            "Der Vorhersage-Server (api.rowfrog.com) hat die Vorhersage verweigert (Fehler %d). Das liegt bei uns, nicht an deinem iPhone. Erneutes Versuchen hilft erst, wenn wir es behoben haben; bis dahin prüfe die Bedingungen selbst.",
        "server refused the download (error %d)": "Server hat das Laden verweigert (Fehler %d)",
        "the server could not be reached": "Server nicht erreichbar",
        "The forecast server (api.rowfrog.com) could not be reached. Either your connection dropped, or the server did not answer properly, which is on our side. Pull down to try again in a minute.":
            "Der Vorhersage-Server (api.rowfrog.com) war nicht erreichbar. Entweder ist deine Verbindung abgebrochen, oder der Server hat nicht richtig geantwortet, was bei uns liegt. Zieh in einer Minute nach unten, um es erneut zu versuchen.",
        "Your own places get their forecast straight from Open-Meteo, which did not answer properly. That is on their side and usually passes quickly. Try again later.":
            "Eigene Orte bekommen ihre Vorhersage direkt von Open-Meteo, und Open-Meteo hat nicht richtig geantwortet. Das liegt dort und geht meist schnell vorbei. Versuche es später noch einmal.",
        "Your phone could not reach the internet, or the connection dropped during the download. Check Wi-Fi or mobile data, and in the iPhone settings whether Row Frog may use mobile data. Then pull down to refresh.":
            "Dein iPhone hat das Internet nicht erreicht, oder die Verbindung ist beim Laden abgebrochen. Prüfe WLAN oder mobile Daten und in den iPhone-Einstellungen, ob Row Frog mobile Daten nutzen darf. Dann zum Neuladen nach unten ziehen.",
        "no forecast for this club on the server": "keine Vorhersage für diesen Verein auf dem Server",
        "no internet connection": "keine Internetverbindung",
        "server error %d": "Serverfehler %d",
        "the forecast could not be read": "Vorhersage nicht lesbar",
        "the server did not answer in time": "Server hat nicht rechtzeitig geantwortet",
        "the weather service did not answer": "Wetterdienst hat nicht geantwortet",
        "unexpected error": "unerwarteter Fehler",
        "Water near %@": "Gewässer bei %@",
        "Estimated: %@": "Geschätzt: %@",
        "Show the tips again": "Tipps wieder zeigen",
        "Forecast %@": "Vorhersage %@",
        "Forecast": "Vorhersage",
        "Forecast for %@, from today's water and the forecast air temperatures":
            "Vorhersage für %@, aus dem heutigen Wasser und den vorhergesagten Lufttemperaturen",
        "Measurements of the last days; dashed, the forecast from the air temperatures. Touch the chart to read a value.":
            "Messungen der letzten Tage, gestrichelt die Vorhersage aus den Lufttemperaturen. Diagramm berühren, um einen Wert abzulesen.",
        "Loading the forecast…": "Vorhersage wird geladen …",
        "Tips come back next time you open the app": "Die Tipps kommen beim nächsten Öffnen der App wieder",
        "Below %@ a capsize can cause cold-water shock: we advise a life jacket and clothes that keep you warm when wet.":
            "Unter %@ kann ein Kentern einen Kälteschock auslösen: Wir empfehlen eine Rettungsweste und Kleidung, die auch nass warm hält.",
        "Below %@ water a blue life-jacket badge shows; the light stays about the weather. Below %@ the advice is stricter.":
            "Unter %@ Wasser erscheint ein blaues Westen-Zeichen; die Ampel zeigt weiter das Wetter. Unter %@ gilt mehr Vorsicht.",
        "Below %@ wear a life jacket, stay near the shore and row with a second boat or a safety boat nearby. Wear clothes that keep you warm when wet.":
            "Unter %@ trage eine Rettungsweste, bleib in Ufernähe und rudere mit einem zweiten Boot oder einem Begleitboot in der Nähe. Trage Kleidung, die auch nass warm hält.",
        "Below about %@ a fall into the water causes cold-water shock: a gasp and fast breathing in the first minute. A life jacket keeps your head above water through it, so the app advises one from %@ down. A rule of thumb says the minutes you can still help yourself in the water are about the water temperature in °C, so about 10 minutes at 10 °C. That is why the advice gets stricter below %@: stay near the shore and don't row alone. Your club's own rules come first.":
            "Unter etwa %@ löst ein Sturz ins Wasser einen Kälteschock aus: ein Schnappen nach Luft und schnelles Atmen in der ersten Minute. Eine Rettungsweste hält dabei den Kopf über Wasser, darum rät die App ab %@ abwärts zu einer. Als Faustregel kannst du dir im Wasser etwa so viele Minuten selbst helfen, wie das Wasser Grad hat, bei 10 °C also etwa 10 Minuten. Darum wird der Rat unter %@ strenger: Bleib in Ufernähe und rudere nicht allein. Die Regeln deines Vereins gehen vor.",
        "Cold-water shock possible": "Kälteschock möglich",
        "Cold-water shock: life jacket": "Kälteschock: Rettungsweste",
        "Life jacket on · with partner boat": "Weste tragen · nur mit Begleitboot",
        "Blue shore: the water is cold. Bring a life jacket; light blue below %@, deeper blue below %@.":
            "Blaues Ufer: Das Wasser ist kalt. Nimm eine Rettungsweste mit; hellblau unter %@, dunkler blau unter %@.",
        "Life jacket on · stay near shore": "Weste tragen · ufernah rudern",
        "Life jacket on": "Weste tragen",
        "Cold water: a capsize can cause cold-water shock. Wear a life jacket and clothes that keep you warm when wet.":
            "Kaltes Wasser: Ein Kentern kann einen Kälteschock auslösen. Trage eine Rettungsweste und Kleidung, die auch nass warm hält.",
        "Very cold water, below %@: wear a life jacket, stay near the shore and row a single only with a coach boat or a partner boat.":
            "Sehr kaltes Wasser, unter %@: Trage eine Rettungsweste, bleib in Ufernähe und rudere im Einer nur mit Motorboot oder Begleitboot.",
        "Cold water does not change the rowing light: the blue life-jacket badge under it shows what to bring. Below %@ the app's wind and gust limits are %@ lower, and below %@ small boats get an amber warning.":
            "Kaltes Wasser ändert die Ruderampel nicht: Das blaue Rettungswesten-Zeichen darunter zeigt, was du mitnehmen solltest. Unter %@ liegen die Wind- und Böengrenzen der App %@ niedriger, und unter %@ bekommen kleine Boote eine gelbe Warnung.",
        "Very cold": "Sehr kalt",
        "Very cold water": "Sehr kaltes Wasser",
        "Very cold water, below %@: wear a life jacket, stay near the shore and row with a second boat nearby.":
            "Sehr kaltes Wasser, unter %@: Trage eine Rettungsweste, bleib in Ufernähe und rudere mit einem zweiten Boot in der Nähe.",
        "Water is below %@: a capsize can cause cold-water shock. We advise a life jacket.":
            "Das Wasser ist kälter als %@: Ein Kentern kann einen Kälteschock auslösen. Wir empfehlen eine Rettungsweste.",
        "The picture": "Das Bild",
        "A true-colour photo from the Sentinel-2 satellites, as a camera would see it from space.":
            "Ein Foto in natürlichen Farben von den Sentinel-2-Satelliten, wie eine Kamera es aus dem All sieht.",
        "White and grey: clouds, haze, or snow and ice on the ground.": "Weiß und grau: Wolken, Dunst oder Schnee und Eis am Boden.",
        "Dark blue to black: open water.": "Dunkelblau bis schwarz: offenes Wasser.",
        "Points where the wind blows to in the current hour, estimated between the forecast points, with more arrows as you zoom in; longer arrows mean stronger wind. The number is the wind speed at a forecast point. On land the arrows show the weather map's wind forecast for each place.":
            "Zeigt, wohin der Wind in der aktuellen Stunde weht, zwischen den Vorhersagepunkten geschätzt, mit mehr Pfeilen beim Hineinzoomen; längere Pfeile bedeuten stärkeren Wind. Die Zahl ist die Windgeschwindigkeit an einem Vorhersagepunkt. An Land zeigen die Pfeile die Windvorhersage der Wetterkarte für jeden Ort.",
        "Snow-covered ice": "Eis mit Schnee",
        "Clear ice": "Klares Eis",
        "Open water": "Offenes Wasser",
        "Lines and marks": "Linien und Markierungen",
        "Shore line: white on a clear picture, dark blue on a cloudy one": "Uferlinie: weiß bei klarem Bild, dunkelblau bei bewölktem",
        "Your saved routes on this lake": "Deine gespeicherten Routen auf diesem See",
        "Switch layers on and off with the buttons under the picture.": "Ebenen schaltest du mit den Knöpfen unter dem Bild ein und aus.",
        "Start": "Start",
        "An hour earlier": "Eine Stunde früher",
        "An hour later": "Eine Stunde später",
        "%@ · %@ · back %@": "%@ · %@ · zurück %@",
        "Plan a route": "Route planen",
        "Roughest at %@": "Am rauesten um %@",
        "Route %@": "Route %@",
        "Routes": "Routen",
        "Save": "Sichern",
        "Save route": "Route sichern",
        "Save as new route": "Als neue Route sichern",
        "1 route": "1 Route",
        "%@ routes": "%@ Routen",
        "Every saved route, by water. Tap one to open it on its lake map.":
            "Alle gesicherten Routen, nach Gewässer. Tippe eine an, um sie auf ihrer Seekarte zu öffnen.",
        "Saved routes": "Gesicherte Routen",
        "Start time": "Startzeit",
        "Tap the water to add the turning points of your route. It starts at your club and goes one way; turn on Out and back to row the same way back. Tap or pull a stretch to add a point there. Tap a point to delete it, or drag it to move it. A point within 50 m of the start closes the loop.":
            "Tippe aufs Wasser, um die Wendepunkte deiner Route zu setzen. Sie beginnt an deinem Verein und führt in eine Richtung; schalte Hin und zurück ein, um denselben Weg zurückzurudern. Tippe oder zieh an einer Strecke, um dort einen Punkt einzufügen. Tippe auf einen Punkt, um ihn zu löschen, oder zieh ihn, um ihn zu verschieben. Ein Punkt bis 50 m vom Start schließt die Runde.",
        "Turning point %d": "Wendepunkt %d",
        "Delete point": "Punkt löschen",
        "Drag the point to move it. The magnifier shows where it lands.": "Zieh den Punkt, um ihn zu verschieben. Die Lupe zeigt, wo er landet.",
        "Way back": "Rückweg",
        "Way back one way": "Einfach",
        "Way back out and back": "Hin + zurück",
        "Show less": "Weniger zeigen",
        "Show more": "Mehr zeigen",
        "Tap the water to add the turning points of your route.": "Tippe aufs Wasser, um die Wendepunkte deiner Route zu setzen.",
        "The forecast ends before you are back.": "Die Vorhersage endet, bevor du zurück bist.",
        "Undo": "Rückgängig",
        "crosswind": "Seitenwind",
        "following sea": "Wellen von hinten",
        "head sea": "Wellen von vorn",
        "headwind": "Gegenwind",
        "tailwind": "Rückenwind",
        "waves from the side": "Wellen von der Seite",

        // Tour and tips
        "Welcome to Row Frog": "Willkommen bei Row Frog",
        "The rowing light": "Die Ruderampel",
        "Conditions at a glance": "Bedingungen auf einen Blick",
        "Your locations": "Deine Orte",
        "Weather and a rowing forecast for your club's launch point.": "Wetter und eine Ruder-Vorhersage für den Steg deines Vereins.",
        "Every page starts with the rowing light for the hour ahead.": "Jede Seite beginnt mit der Ruderampel für die kommende Stunde.",
        "Below the light you find what matters on the water.": "Unter der Ampel steht, was auf dem Wasser zählt.",
        "The tile with the light shows what matters on the water. Tap “All values” under it for the rest.":
            "Die Kachel mit der Ampel zeigt, was auf dem Wasser zählt. Tippe darunter auf „Alle Werte“ für den Rest.",
        "Official warnings come right under the rowing light.": "Amtliche Warnungen stehen direkt unter der Ruderampel.",
        "Keep all the places you row in one list.": "Alle Orte, an denen du ruderst, in einer Liste.",
        "Open the settings with the cog at the top of the location list.": "Die Einstellungen öffnest du mit dem Zahnrad oben in der Ortsliste.",
        "Your home base opens first when you start the app.": "Dein Heimatverein öffnet beim Start der App zuerst.",
        "Choose your home base": "Wähle deinen Heimatverein",
        "Add more clubs": "Weitere Vereine hinzufügen",
        "It opens first when you start the app. You can change it later.": "Er öffnet zuerst, wenn du die App startest. Du kannst ihn später ändern.",
        "Add the other places you row, or skip this and add clubs later in the list.":
            "Füge die anderen Orte hinzu, an denen du ruderst, oder überspringe das und füge Vereine später in der Liste hinzu.",
        "Suggestions": "Vorschläge",
        "Near you": "In deiner Nähe",
        "A Row Frog widget on your home or lock screen shows the rowing light and rain on the radar in the next two hours.":
            "Ein Row-Frog-Widget zeigt dir Ruderampel und Regen der nächsten zwei Stunden auf dem Home- oder Sperrbildschirm.",
        "Landscape and wide screens": "Querformat und breite Bildschirme",
        "Turn your iPhone sideways, or use a wide screen, to see more at once.":
            "Dreh dein iPhone quer oder nutze einen breiten Bildschirm, um mehr auf einmal zu sehen.",
        "The location list stays on the left, the club page on the right.": "Die Ortsliste bleibt links, die Vereinsseite steht rechts.",
        "The cards on the club page sit in two columns.": "Die Karten der Vereinsseite stehen in zwei Spalten.",
        "Prefer portrait only? Use Rotation Lock in Control Centre.": "Lieber nur Hochformat? Nutze die Ausrichtungssperre im Kontrollzentrum.",
        "More on the air": "Mehr zur Luft",
        "Feels like now covers wind chill and heat. Humidity shows the dew point underneath, and the gauge shows the air pressure and where it is heading.":
            "„Gefühlt“ berücksichtigt jetzt die Auskühlung durch Wind und die Hitze. Unter der Luftfeuchte steht der Taupunkt, und die Anzeige zeigt den Luftdruck und seine Tendenz.",
        "Lake view and routes": "Seeansicht und Routen",
        "Rivers and canals": "Flüsse und Kanäle",
        "Current on the river": "Strömung am Fluss",
        "The Current tile shows the nearest gauge's flow speed, water level and trend. Tap it for the level chart and your pace upstream and downstream.":
            "Die Kachel „Strömung“ zeigt Fließgeschwindigkeit, Wasserstand und Tendenz am nächsten Pegel. Tippe darauf für den Pegelverlauf und dein Tempo flussauf- und flussabwärts.",
        "A river or canal club gets its own two tiles.": "Ein Verein an Fluss oder Kanal bekommt zwei eigene Kacheln.",
        "The River view or Canal view shows your stretch between weirs or locks, with markers where it ends.":
            "Die Fluss- oder Kanalansicht zeigt deine Strecke zwischen Wehren oder Schleusen, mit Markierungen, wo sie endet.",
        "The Current tile shows the nearest gauge's flow speed, water level and trend. It is amber at high water or a fast current, red when shipping is stopped or the current is too strong.":
            "Die Kachel „Strömung“ zeigt Fließgeschwindigkeit, Wasserstand und Tendenz am nächsten Pegel. Sie ist gelb bei Hochwasser oder schneller Strömung, rot bei eingestellter Schifffahrt oder zu starker Strömung.",
        "High water starts at the gauge's shipping mark I, or at mean high water where the gauge has no mark.":
            "Hochwasser gilt ab Marke I des Pegels, ohne Marke ab mittlerem Hochwasser.",
        "Tap it for the level chart and your pace upstream and downstream.": "Tippe darauf für den Pegelverlauf und dein Tempo flussauf- und flussabwärts.",
        "Below the current conditions, the Lake view shows the whole lake.": "Unter den aktuellen Bedingungen zeigt die Seeansicht den ganzen See.",
        "The Lake view shows the light, waves and wind across the whole lake. Tap it for the full map.":
            "Die Seeansicht zeigt Ampel, Wellen und Wind auf dem ganzen See. Tippe darauf für die große Karte.",
        "On the map, move through the hours in the strip at the bottom and tap the water for one spot.":
            "Auf der Karte gehst du mit der Leiste unten durch die Stunden und tippst aufs Wasser für eine Stelle.",
        "Plan a route: tap your turning points to see the light along the way and the best time to start.":
            "Route planen: Tippe deine Wendepunkte an, um die Ampel entlang der Strecke und die beste Startzeit zu sehen.",
        "Save the routes you row often in the Routes menu. Settings › Routes shows them all. Share routes as a link for a browser or as a GPX file for other apps.":
            "Sichere Routen, die du oft ruderst, im Menü „Routen“. Unter Einstellungen › Routen findest du alle. Teile Routen als Link für den Browser oder als GPX-Datei für andere Apps.",
        "Look across the lake": "Blick über den See",
        "The rain tile shows DWD's radar for the next two hours, then the forecast.":
            "Die Regen-Kachel zeigt für die nächsten zwei Stunden das Radar des DWD, danach die Vorhersage.",
        "In winter, the app estimates ice on the water from frost and water temperature, checked against satellite pictures on larger lakes. Always look at the water yourself.":
            "Im Winter schätzt die App das Eis auf dem Wasser aus Frost und Wassertemperatur, auf größeren Seen mit Satellitenbildern abgeglichen. Schau dir das Wasser immer selbst an.",
        "Below it, the latest satellite picture of the lake, with a switch to the clearest one.":
            "Darunter das neueste Satellitenbild des Sees, mit einem Schalter zum klarsten Bild.",
        "Rain on the way?": "Kommt Regen?",
        "Got it": "Verstanden",
        "No more tips": "Keine Tipps mehr",
        "For the next two hours the rain tile reads the radar of the Deutscher Wetterdienst at the launch point, then the forecast. Open it for the radar map: tap the map to play it, or drag the slider from an hour ago to two hours ahead.":
            "Für die nächsten zwei Stunden liest die Regen-Kachel das Radar des Deutschen Wetterdienstes am Steg, danach die Vorhersage. Öffne sie für die Radarkarte: Tippe auf die Karte, um sie abzuspielen, oder zieh den Regler von vor einer Stunde bis zwei Stunden voraus.",
        "The way back": "Der Rückweg",
        "New routes go one way. Under the way back, pick Out and back to row the same way back, or Loop. Tapping within 50 m of your club also closes a loop.":
            "Neue Routen gehen in eine Richtung. Wähle beim Rückweg „Hin + zurück“, um denselben Weg zurückzurudern, oder „Runde“. Tippst du weniger als 50 m vor deinem Verein, schließt sich die Runde auch.",
        "Layout and marks": "Layout und Zeichen",
        "Touch and hold a widget on the home screen and choose Edit Widget: Layout picks fewer values or all six, Marks puts a check, ! or × in the light's dots.":
            "Halte ein Widget auf dem Home-Bildschirm gedrückt und wähle „Widget bearbeiten“: „Layout“ wählt weniger Werte oder alle sechs, „Marks“ setzt ein Häkchen, ! oder × in die Punkte der Ampel.",
        "The rowing light is worked out for one boat. Switch it with the boat button on the club page.":
            "Die Ruderampel gilt für ein Boot. Wechsle es mit dem Boot-Knopf auf der Vereinsseite.",
        "Search the list for a club and tap + to add it, or open ⋯ to browse by country or add a place of your own.":
            "Suche in der Liste nach einem Verein und tippe auf +, oder öffne ⋯, um Vereine nach Land zu durchsuchen oder einen eigenen Ort hinzuzufügen.",
        "Hide the list with the sidebar button for a wider page.": "Blende die Liste mit der Seitenleisten-Taste aus, dann wird die Seite breiter.",
        "The forecast comes from the weather model that does best for your lake. The line near the end of each page names it.":
            "Die Vorhersage stammt vom Wettermodell, das für deinen See am besten passt. Die Zeile am Ende jeder Seite nennt es.",
        "The app picks the weather model that does best for this lake. Tap the line to see which one.":
            "Die App wählt das Wettermodell, das für diesen See am besten passt. Tippe auf die Zeile, um es zu sehen.",
        "The latest picture from the Sentinel-2 satellites, which pass over every 2 to 5 days, so it can be a few days old and show clouds. Clearest shows the most recent picture with a clear view of the lake. Draw the shore, clubs, your routes, the wind, the waves, the rowing light or the ice map over it.":
            "Das neueste Bild der Sentinel-2-Satelliten. Sie kommen nur alle 2 bis 5 Tage vorbei, daher kann es ein paar Tage alt sein und Wolken zeigen. „Klarstes“ zeigt das neueste Bild mit freier Sicht auf den See. Blende Ufer, Vereine, deine Routen, den Wind, die Wellen, die Ruderampel oder die Eiskarte ein.",
        "Tap the map to see the rowing light, waves and wind for the whole lake, hour by hour. Tap the water for the details of one spot.":
            "Tippe auf die Karte, um Ruderampel, Wellen und Wind für den ganzen See Stunde für Stunde zu sehen. Tippe aufs Wasser für die Details einer Stelle.",
        "Tap here, then tap your turning points on the water. You see the light along the route and the best time to start.":
            "Tippe hier und dann auf deine Wendepunkte auf dem Wasser. Du siehst die Ampel entlang der Route und die beste Startzeit.",
        "More or less panel": "Feld größer oder kleiner",
        "Pull up for details, push down for more map.": "Zieh nach oben für Details, schieb nach unten für mehr Karte.",
        "Change a turning point": "Wendepunkt ändern",
        "Drag a point to move it, or delete just this one.": "Zieh einen Punkt, um ihn zu verschieben, oder lösche nur diesen einen.",
        "Move the boat along your route to see the lake at the time you get there.":
            "Schieb das Boot über deine Route und sieh den See zu der Zeit, zu der du dort ankommst.",
        // What's new
        "What's new": "Neu in Row Frog",
        "New since you last looked:": "Neu seit deinem letzten Blick:",
        "The boat button on the club page switches the boat for the rowing light right there.":
            "Der Boot-Knopf auf der Vereinsseite wechselt das Boot für die Ruderampel direkt dort.",
        "The light also looks at the water within 1 km of the launch point; the Why line says when it is rougher out there.":
            "Die Ampel schaut auch auf das Wasser bis 1 km vom Steg; die Zeile „Warum“ sagt, wenn es draußen rauer ist.",
        "In the Location sheet, the club's place card from Apple Maps, with photos and opening hours.":
            "Im Standort-Fenster die Ortskarte des Vereins aus Apple Karten, mit Fotos und Öffnungszeiten.",
        "No club near you? Add a place yourself with ⋯ in the list.": "Kein Verein in deiner Nähe? Füge mit ⋯ in der Liste selbst einen Ort hinzu.",
        "Settings › Routes shows all your saved routes.": "Einstellungen › Routen zeigt alle deine gesicherten Routen.",
        "Undo in the route editor takes back the last step.": "„Rückgängig“ im Routen-Editor nimmt den letzten Schritt zurück.",
        "On a value's page, tap its title to jump to another value.": "Tippe auf einer Werte-Seite auf den Titel, um zu einem anderen Wert zu springen.",
        "Widgets: pick a layout with fewer values or all six, and marks in the light's dots, under Edit Widget.":
            "Widgets: Unter „Widget bearbeiten“ wählst du ein Layout mit weniger Werten oder allen sechs und Zeichen in den Punkten der Ampel.",
        "Continue": "Weiter",
        "Tap a value": "Tippe auf einen Wert",
        "Tap a value in the tile above to open its chart; swiping there goes through all values. \"All values\" under the tile opens the rest.":
            "Tippe auf einen Wert in der Kachel darüber, um seine Grafik zu öffnen; Wischen geht dort durch alle Werte. „Alle Werte“ unter der Kachel öffnet den Rest.",
        "Tap a value in the tile above to open its chart. Swiping there goes through only this tile's values.":
            "Tippe auf einen Wert in der Kachel darüber, um seine Grafik zu öffnen. Wischen geht dort nur durch die Werte dieser Kachel.",
        "All": "Alle",
        "Mid": "Mittel",
        "Cloud line: All": "Alle",
        "Cloud line: High": "Hoch",
        "Cloud line: Mid": "Mittel",
        "Cloud line: Low": "Tief",
        "Read any hour": "Jede Stunde ablesen",
        "Water temperature from space": "Wassertemperatur aus dem All",
        "No station measures the water here, so the app takes the last satellite reading of the lake and carries it forward with the air temperatures since. Tap the water tile for the satellite and its date.":
            "Hier misst keine Station das Wasser, darum nimmt die App die letzte Satellitenmessung des Sees und schreibt sie mit den Lufttemperaturen seitdem fort. Tippe auf die Kachel Wassertemperatur für Satellit und Datum.",
        "Drag the chart back to yesterday or up to 7 days ahead. Hold it, then slide along to read the value at each hour.":
            "Ziehe die Grafik zurück bis gestern oder bis zu 7 Tage vor. Halte sie gedrückt und fahre entlang, um den Wert zu jeder Stunde abzulesen.",
        "One hour in full": "Eine Stunde im Detail",
        "Tap an hour to see all its conditions and the lake map at that time.":
            "Tippe auf eine Stunde, um alle Bedingungen und die Seekarte zu dieser Zeit zu sehen.",
        "The light and the warnings always stay on top. Arrange this page, at the end of each page, sorts or hides the other cards.":
            "Ampel und Warnungen bleiben immer oben. Mit „Seite anordnen“ am Ende jeder Seite sortierst oder verbirgst du die anderen Karten.",
        "Search by club, lake or town to find any club in Germany, Austria or Switzerland.":
            "Suche nach Verein, See oder Ort, um jeden Verein in Deutschland, Österreich oder der Schweiz zu finden.",
        "Clubs nobody has opened for a while update less often at first. After you add one, it is up to date within about 30 minutes.":
            "Vereine, die länger niemand geöffnet hat, werden anfangs seltener aktualisiert. Nach dem Hinzufügen sind sie in etwa 30 Minuten aktuell.",
        "No clubs yet": "Noch keine Vereine",
        "Choose your home base and the other places you row.": "Wähle deinen Heimatverein und die anderen Orte, an denen du ruderst.",
        "Add a club": "Verein hinzufügen",
        // Home Screen menu (QuickActions)
        "Search for a rowing club or lake": "Ruderverein oder See suchen",
        "Around %@": "Rund um %@",
        "Last opened": "Zuletzt geöffnet",
        "The lake view could not load. Try again later.": "Die Seeansicht konnte nicht laden. Versuche es später noch einmal.",
        "To change it, open the list, swipe a club to the right and tap Home base.":
            "Zum Ändern die Liste öffnen, einen Verein nach rechts wischen und auf Heimatverein tippen.",
        "The \"Why\" line names what sets the light.": "Die Zeile „Warum“ nennt, was die Ampel bestimmt.",
        "Rowing is only advised while the sun is up.": "Rudern wird nur zwischen Sonnenaufgang und Sonnenuntergang empfohlen.",
        "Each of the next 48 hours has its own light. Tap a night's line to see its hours.":
            "Jede der nächsten 48 Stunden hat ihre eigene Ampel. Tippe auf eine Nacht für ihre Stunden.",
        "Tap ⓘ on a card to see what its icons and colours mean. Settings › Help has the full legend.":
            "Tippe auf ⓘ an einer Karte, um zu sehen, was ihre Symbole und Farben bedeuten. Einstellungen › Hilfe zeigt die ganze Legende.",
        "Storm warnings for the lake and weather warnings for the town.": "Sturmwarnungen für den See und Wetterwarnungen für den Ort.",
        "A warning also appears in the Why line and on the location list.": "Eine Warnung erscheint auch in der Zeile „Warum“ und in der Ortsliste.",
        "On the lake, also watch the storm warning lights on the shore. The warnings card explains what they mean.":
            "Achte auf dem See auch auf die Sturmwarnleuchten am Ufer. Die Warnkarte erklärt, was sie bedeuten.",
        "Your boats and limits": "Deine Boote und Grenzwerte",
        "Small boats are picked at first. Tap Big boats if you row a four or an eight.":
            "Zu Beginn sind kleine Boote gewählt. Tippe auf große Boote, wenn du Vierer oder Achter ruderst.",
        "Add your own boats under My boats. When it is too rough for yours, the app names one that would be fine.":
            "Füge unter „Meine Boote“ eigene Boote hinzu. Ist es für deines zu rau, nennt die App eines, das passt.",
        "ⓘ next to a boat opens its limits.": "ⓘ neben einem Boot öffnet seine Grenzwerte.",
        "Pick the boat that colours the lake map.": "Wähle das Boot, nach dem die Seekarte eingefärbt wird.",
        "Which boat do you row?": "Welches Boot ruderst du?",
        "Tap the boat the rowing light is for. ⓘ opens its limits, and below you can add your own boats.":
            "Tippe auf das Boot, für das die Ruderampel gilt. ⓘ öffnet seine Grenzwerte, und darunter kannst du eigene Boote hinzufügen.",
        "A capsize in water below %@ gets dangerous within minutes. The app then lowers its own wind and gust limits by %@. Limits you set stay as they are, with a reminder on the rowing light.":
            "Kentern in Wasser unter %@ wird innerhalb von Minuten gefährlich. Die App senkt dann ihre eigenen Grenzwerte für Wind und Böen um %@. Deine eigenen Grenzwerte bleiben, mit einem Hinweis an der Ruderampel.",
        "Swipe left and right to move between your clubs. The house marks your home base.":
            "Wische nach links und rechts, um zwischen deinen Vereinen zu wechseln. Das Haus markiert deinen Heimatverein.",
        "Touch and hold a club, then drag to reorder.": "Halte einen Verein gedrückt und ziehe ihn, um die Reihenfolge zu ändern.",
        "Swipe a club in the list to the left to remove it.": "Wische einen Verein in der Liste nach links, um ihn zu entfernen.",
        "Pull a page or the list down to refresh.": "Ziehe eine Seite oder die Liste nach unten, um sie zu aktualisieren.",
        "English or German, as the iPhone's Settings set it for Row Frog.":
            "Englisch oder Deutsch, wie es die Einstellungen des iPhone für Row Frog festlegen.",
        "Units for temperature, wind, waves, rain, distances and air pressure.": "Einheiten für Temperatur, Wind, Wellen, Regen, Entfernungen und Luftdruck.",
        "Appearance: background pictures, also your own photos, and the app icon.":
            "Erscheinungsbild: Hintergrundbilder, auch deine eigenen Fotos, und das App-Symbol.",
        "Settings › Help shows this tour again.": "Einstellungen › Hilfe zeigt diese Tour noch einmal.",
        "Skip": "Überspringen",
        "Tour": "Tour",
        "Page %@ of %@": "Seite %@ von %@",
        "Next": "Weiter",
        "Let's row": "Los geht's",
        "Help": "Hilfe",
        "Show the tour again": "Tour noch einmal zeigen",
        "Plan your outing": "Plane deine Ausfahrt",
        "Each hour has its own rowing light. The icons on top name the columns, and rows after dark are dimmed.":
            "Jede Stunde hat ihre eigene Ruderampel. Die Symbole oben benennen die Spalten, Zeilen nach Einbruch der Dunkelheit sind abgedunkelt.",
        "Where the forecast is for": "Wofür die Vorhersage gilt",
        "Know the launch point?": "Kennst du den Steg?",
        "Know where this club's boats go on the water? Suggest the launch point.":
            "Weißt du, wo die Boote dieses Vereins ins Wasser gehen? Schlag den Steg vor.",
        "Wind, waves and warnings are worked out for this launch point. Tap Open in Maps for directions.":
            "Wind, Wellen und Warnungen werden für diesen Steg berechnet. Tippe auf „In Karten öffnen“ für den Weg dorthin.",
        "One picture or many": "Ein Bild oder viele",
        "Pick a picture for all pages, a different one for single pages, or give a club its own. Under Look, choose whether the tiles show the picture or stay solid.":
            "Wähle ein Bild für alle Seiten, ein anderes für einzelne Seiten oder gib einem Verein sein eigenes. Unter „Darstellung“ legst du fest, ob die Kacheln das Bild zeigen oder deckend bleiben.",
        // Club search across countries and own places
        "%@ clubs": "%@ Vereine",
        "Add a place": "Ort hinzufügen",
        "Add a place yourself": "Selbst einen Ort hinzufügen",
        "When you save, the name, kind, position, water and website are sent to us. Nothing about you is sent. We check the place and add it to the list for everyone.":
            "Beim Sichern werden Name, Art, Position, Gewässer und Website an uns gesendet. Nichts über dich wird gesendet. Wir prüfen den Ort und nehmen ihn in die Liste für alle auf.",
        "All countries": "Alle Länder",
        "Boathouse": "Bootshaus",
        "Browse clubs by country": "Vereine nach Land durchsuchen",
        "Club data: Swiss Rowing (swissrowing.ch). Launch point geocoded with © OpenStreetMap contributors, ODbL":
            "Vereinsdaten: Swiss Rowing (swissrowing.ch). Steg geokodiert mit © OpenStreetMap-Mitwirkende, ODbL",
        "Club data: Österreichischer Ruderverband (rudern.at). Launch point geocoded with © OpenStreetMap contributors, ODbL":
            "Vereinsdaten: Österreichischer Ruderverband (rudern.at). Steg geokodiert mit © OpenStreetMap-Mitwirkende, ODbL",
        "Countries": "Länder",
        "Lake, river, club or town": "See, Fluss, Verein oder Ort",
        "Water not yet known": "Gewässer noch nicht zugeordnet",
        "List by": "Liste nach",
        "By water": "Nach Gewässer",
        "By town": "Nach Ort",
        "Move the map until the pin sits where you launch": "Verschiebe die Karte, bis die Nadel an deinem Steg sitzt",
        "Near %@.": "In der Nähe: %@.",
        "Not in the list? Add a place": "Nicht in der Liste? Ort hinzufügen",
        "Other": "Andere",
        "Place on the water": "Stelle am Wasser",
        "Put your club, boathouse or spot on the map yourself.": "Setze deinen Verein, dein Bootshaus oder deine Stelle selbst auf die Karte.",
        "Suggest it for everyone's list": "Für die Liste aller vorschlagen",
        "The forecast for your own place is worked out on this iPhone: wind, gusts, rain, fog, thunderstorms and daylight. Waves, water temperature and warnings are not available for it.":
            "Die Vorhersage für deinen eigenen Ort wird auf diesem iPhone berechnet: Wind, Böen, Regen, Nebel, Gewitter und Tageslicht. Wellen, Wassertemperatur und Warnungen gibt es dafür nicht.",
        "The place stays on this iPhone and nobody else sees it.": "Der Ort bleibt auf diesem iPhone, niemand sonst sieht ihn.",
        "Website (optional)": "Website (optional)",
        "What it is": "Was es ist",
        "Your own place": "Dein eigener Ort",
        "Your own place, kept on this iPhone. No waves, water temperature or warnings here.":
            "Dein eigener Ort, nur auf diesem iPhone gespeichert. Hier gibt es keine Wellen, Wassertemperatur oder Warnungen.",
        // App icons
        "Cloud and crossed oars": "Wolke und gekreuzte Ruder",
        "Blade and wind": "Ruderblatt und Wind",
        "Rowing-light gauge": "Ruderampel als Anzeige",
        "Blade rowing light": "Ruderblatt als Ampel",
        "Single from above": "Einer von oben",
        "Coxed double": "Gesteuerter Doppelzweier",
        "Coxed pair": "Gesteuerter Zweier",
        "Frog and rowing light": "Frosch und Ruderampel",
        // Safety notice, advice reminders and out-of-date forecasts
        "Forecast out of date": "Vorhersage veraltet",
        "Forecast out of date: from %@. Pull down to refresh, and check the conditions yourself.":
            "Vorhersage veraltet: Stand %@. Zum Aktualisieren nach unten ziehen und die Bedingungen selbst prüfen.",
        "The forecast is more than 3 hours old. Check the conditions yourself before you go out.":
            "Die Vorhersage ist älter als 3 Stunden. Prüf die Bedingungen selbst, bevor du ablegst.",
        "Forecast out of date: more than 3 hours old. Amber and red still show.":
            "Vorhersage veraltet: älter als 3 Stunden. Gelb und Rot werden weiter angezeigt.",
        "Advice only. You decide whether to go out. When in doubt, ask experienced rowers or stay ashore.":
            "Die App gibt nur Hinweise, keine Freigabe. Ob du ablegst, entscheidest du. Im Zweifel frag erfahrene Ruderinnen und Ruderer oder bleib an Land.",
        "As of %@": "Stand %@",
        "Forecast out of date. Open Row Frog to update.": "Vorhersage veraltet. Öffne Row Frog zum Aktualisieren.",
        "Forecast out of date: from %@. Check the conditions yourself.": "Vorhersage veraltet: Stand %@. Prüf die Bedingungen selbst.",
        "Grey instead of green: the forecast is over 3 hours old. Pull down to refresh.":
            "Grau statt Grün: Die Vorhersage ist über 3 Stunden alt. Zum Aktualisieren nach unten ziehen.",
        "The light is advice. You decide, and when in doubt you stay ashore.":
            "Die Ampel ist eine Empfehlung. Du entscheidest, und im Zweifel bleibst du an Land.",
        "Before you row": "Bevor du ablegst",
        "Row Frog gives information and advice, not decisions.": "Row Frog gibt Informationen und Empfehlungen, keine Entscheidungen.",
        "Forecasts, rowing lights, limits and maps are calculated from weather models and measurements by third parties. They can be wrong, late or missing, and conditions on the water can change faster than any forecast.":
            "Vorhersagen, Ruderampeln, Grenzwerte und Karten werden aus Wettermodellen und Messdaten Dritter berechnet. Sie können falsch, veraltet oder lückenhaft sein, und auf dem Wasser kann das Wetter schneller umschlagen als jede Vorhersage.",
        "Green does not mean safe, and red does not cover every danger.": "Grün heißt nicht sicher, und Rot deckt nicht jede Gefahr ab.",
        "The app does not know your skills, your fitness, your boat and equipment, or what you see on the water.":
            "Die App kennt weder dein Können und deine Fitness noch dein Boot und deine Ausrüstung oder das, was du auf dem Wasser siehst.",
        "You decide.": "Du entscheidest.",
        "Whether you go out and when you turn back is always your own decision, and that of your crew, cox or coach, whatever the app shows.":
            "Ob du ablegst und wann du umkehrst, entscheidest immer du selbst bzw. deine Mannschaft, Steuerleute oder Trainer, unabhängig davon, was die App anzeigt.",
        "When in doubt, ask or stay ashore.": "Im Zweifel fragen oder an Land bleiben.",
        "Ask experienced rowers, your coach or your club's boat warden, or stay ashore.":
            "Frag erfahrene Ruderinnen und Ruderer, deinen Trainer oder den Bootswart deines Vereins, oder bleib an Land.",
        "Under 18?": "Unter 18?",
        "Decide together with your coach or your parents, and follow your club's rules for young rowers.":
            "Entscheide gemeinsam mit deinem Trainer oder deinen Eltern, und halte dich an die Regeln deines Vereins für junge Ruderinnen und Ruderer.",
        "Always follow the rules.": "Halte dich immer an die Regeln.",
        "Your club's rowing rules, local regulations, official warnings such as storm warning lights, and instructions from authorities and the water police come first.":
            "Die Ruderordnung deines Vereins, örtliche Vorschriften, amtliche Warnungen wie Sturmwarnleuchten und Anweisungen von Behörden und Wasserschutzpolizei gehen immer vor.",
        "Use at your own risk.": "Nutzung auf eigene Verantwortung.",
        "To the extent permitted by law, we accept no liability for decisions made on the basis of the app's data and advice.":
            "Soweit gesetzlich zulässig, übernehmen wir keine Haftung für Entscheidungen, die auf Grundlage der Daten und Empfehlungen der App getroffen werden.",
        "I have read this and understand that Row Frog only gives advice. I alone decide whether and when I go on the water.":
            "Ich habe das gelesen und verstanden: Row Frog gibt nur Empfehlungen. Ob und wann ich aufs Wasser gehe, entscheide ich allein.",
        "This notice has changed. Please read it again.": "Dieser Hinweis wurde geändert. Bitte lies ihn noch einmal.",
        "Scroll to the end to continue.": "Scroll bis zum Ende, um fortzufahren.",
        "Agree and continue": "Zustimmen und weiter",
        "You accepted this notice on %@.": "Du hast diesem Hinweis am %@ zugestimmt.",
        "Safety notice": "Sicherheitshinweis",
        "Contact": "Kontakt",
        "Forecasts come from api.rowfrog.com (Cloudflare and GitHub). We only count per day how often each club and lake is loaded, never who loaded it.":
            "Die Vorhersagen kommen von api.rowfrog.com (Cloudflare und GitHub). Wir zählen nur pro Tag, wie oft jeder Verein und See geladen wird, nie wer ihn geladen hat.",
        "Full privacy policy": "Vollständige Datenschutzerklärung",
        "Legal": "Rechtliches",
        "Legal notice": "Impressum",
        "No account, no ads, no tracking or analytics.": "Kein Konto, keine Werbung, kein Tracking und keine Analyse.",
        "Privacy": "Datenschutz",
        "Responsible: %@, %@.": "Verantwortlich: %@, %@.",
        "The rain radar loads map pictures directly from the Deutscher Wetterdienst; maps come from Apple.":
            "Das Regenradar lädt Kartenbilder direkt vom Deutschen Wetterdienst; die Karten kommen von Apple.",
        "Your location is only used on your phone, to suggest clubs near you and to centre a map on you, and is never sent anywhere.":
            "Dein Standort wird nur auf deinem Handy genutzt, um Vereine in deiner Nähe vorzuschlagen und eine Karte auf dich zu zentrieren, und nie irgendwohin gesendet.",
        "Only a suggestion you send yourself (a place for everyone's list, or a club's launch point) reaches us: its name and the point you chose, nothing about you. It becomes a public issue on GitHub.":
            "Nur ein Vorschlag, den du selbst sendest (ein Ort für die Liste aller oder der Steg eines Vereins), erreicht uns: sein Name und der Punkt, den du gewählt hast, nichts über dich. Er wird ein öffentliches Issue auf GitHub.",
        "Your settings, clubs, boats, photos and your acceptance of the safety notice stay on your phone.":
            "Deine Einstellungen, Vereine, Boote, Fotos und deine Zustimmung zum Sicherheitshinweis bleiben auf deinem Handy.",
        // Launch point suggestions
        "Thank you: your suggestion is with us.": "Danke: Dein Vorschlag ist bei uns angekommen.",
        "Suggest a better launch point": "Besseren Steg vorschlagen",
        "Suggest the launch point": "Steg vorschlagen",
        "Where I am": "Wo ich bin",
        "Move the map until the oars sit where the club's boats go on the water":
            "Verschiebe die Karte, bis das Ruder dort sitzt, wo die Boote des Vereins ins Wasser gehen",
        "The white dot is where the forecast is worked out today.": "Für den weißen Punkt wird die Vorhersage heute berechnet.",
        "%@ from where the forecast is worked out today (white dot).": "%@ von dem Punkt, für den die Vorhersage heute berechnet wird (weißer Punkt).",
        "Only the club and this point are sent to us, never where you are. The suggestion becomes a public issue on GitHub; we check it on the satellite view before the forecast uses it.":
            "Nur der Verein und dieser Punkt werden an uns gesendet, nie dein Standort. Der Vorschlag wird ein öffentliches Issue auf GitHub; wir prüfen ihn auf dem Satellitenbild, bevor die Vorhersage ihn nutzt.",
        "It could not be sent. You can send it from GitHub instead.": "Er konnte nicht gesendet werden. Du kannst ihn stattdessen über GitHub senden.",
        "Open GitHub": "GitHub öffnen",
        "Send": "Senden",
        // Club page order, top tile, hourly table, radar map
        "All clubs": "Alle Vereine",
        "Apply to": "Gilt für",
        "Arrange page": "Seite anordnen",
        "Arrange this page": "Seite anordnen",
        "Drag the handles to change the order": "Zum Ändern der Reihenfolge an den Griffen ziehen",
        "Every club page uses this order, except %@ with their own.": "Alle Vereinsseiten nutzen diese Reihenfolge, außer %@ mit einer eigenen.",
        "Every club page uses this order.": "Alle Vereinsseiten nutzen diese Reihenfolge.",
        "Hours after sunset are dimmed. Tap an hour to see all its values.":
            "Stunden nach Sonnenuntergang sind abgedunkelt. Tippe auf eine Stunde, um alle ihre Werte zu sehen.",
        "Lake map at %@": "Seekarte um %@",
        "Legend: what the symbols mean": "Legende: was die Symbole bedeuten",
        "Map": "Karte",
        "Only %@": "Nur %@",
        "Only this club's page changes. Changes for all clubs no longer reach it until you reset it.":
            "Nur die Seite dieses Vereins ändert sich. Änderungen für alle Vereine erreichen sie nicht mehr, bis du sie zurücksetzt.",
        "Opens sunrise, sunset and daylight": "Öffnet Sonnenaufgang, Sonnenuntergang und Tageslicht",
        "Opens the rain radar map": "Öffnet die Regenradar-Karte",
        "Opens this hour with all its values": "Öffnet diese Stunde mit allen Werten",
        "Location in the club header": "Standort im Kopf der Vereinsseite",
        "in the club header": "im Kopf der Vereinsseite",
        "Shows the launch point on a map, with directions": "Zeigt den Steg auf einer Karte, mit Route",
        "Shows the club's location on a map, with directions": "Zeigt den Standort des Vereins auf einer Karte, mit Route",
        "Location": "Standort",
        "Zoomed in: the club's pin moves to the club's own place in the map app, and oars mark the launch point the forecast is for":
            "Hineingezoomt: Der Verein steht an seinem Ort aus der Karten-App, das Ruder markiert den Steg, für den die Vorhersage gilt",
        "The forecast, waves and warnings are for the launch point (oars), not the clubhouse.":
            "Vorhersage, Wellen und Warnungen gelten für den Steg (Ruder), nicht für das Bootshaus.",
        "The forecast, waves and warnings are for the club's launch point.": "Vorhersage, Wellen und Warnungen gelten für den Steg des Vereins.",
        "No launch point set yet: the forecast, waves and warnings are for the club's address.":
            "Noch kein Steg festgelegt: Vorhersage, Wellen und Warnungen gelten für die Adresse des Vereins.",
        "No launch point set yet: the forecast, waves and warnings are for the club's place on OpenStreetMap.":
            "Noch kein Steg festgelegt: Vorhersage, Wellen und Warnungen gelten für den Ort des Vereins auf OpenStreetMap.",
        "Smaller map": "Kleinere Karte",
        "Map full screen": "Karte im Vollbild",
        "Current conditions in the top tile": "Aktuelle Bedingungen in der oberen Kachel",
        "The top tile opens into all values: tap \"All values\" under it. Values it hides show as a line while they matter for the rowing light.":
            "Die obere Kachel öffnet sich zu allen Werten: unten auf „Alle Werte“ tippen. Versteckte Werte stehen als eine Zeile darin, solange sie für die Ruderampel zählen.",
        "Current conditions is a card of its own under the top tile, as before.":
            "Aktuelle Bedingungen ist eine eigene Karte unter der oberen Kachel, wie bisher.",
        "in the top tile": "in der oberen Kachel",
        "Sets the light: %@": "Stellt die Ampel: %@",
        "All values": "Alle Werte",
        "All values in the top tile": "Alle Werte in der oberen Kachel",
        "Tap \"All values\" under the tile to see every value there. Tap \"Fewer values\" to close it.":
            "Tippe unter der Kachel auf „Alle Werte“, um dort jeden Wert zu sehen. „Weniger Werte“ schließt sie wieder.",
        "Fewer values": "Weniger Werte",
        // Widget (redesign, 11 Nov 2026)
        "Out of date": "Veraltet",
        "Good": "Gut",
        "Caution": "Vorsicht",
        "Better from %@": "Besser ab %@",
        "Good until %@": "Gut bis %@",
        "Not known yet": "Noch offen",
        "Night until %@": "Nacht bis %@",
        "Not good": "Nicht gut",
        "Stay ashore (short)": "An Land",
        "Shows the short top tile again": "Zeigt wieder die kurze obere Kachel",
        "Opens all values in the top tile": "Öffnet alle Werte in der oberen Kachel",
        "Pause": "Pause",
        "Play": "Abspielen",
        "Reset to the standard order": "Auf die Standard-Reihenfolge zurücksetzen",
        "Rowing light for your boat in that hour.": "Ruderampel für dein Boot in dieser Stunde.",
        "Shows what was checked and what the shore warning lights mean": "Zeigt, was geprüft wurde und was die Sturmwarnleuchten bedeuten",
        "Rowing until": "Rudern bis",
        "%@ left": "noch %@",
        "Rowing again from": "Rudern wieder ab",
        "Rowing until sunset at %@, %@ left": "Rudern bis Sonnenuntergang um %@, noch %@",
        "Rowing again from sunrise at %@": "Rudern wieder ab Sonnenaufgang um %@",
        "Switched-off cards are left out of the page. The forecast source and credits stay at the end.":
            "Ausgeschaltete Karten fehlen auf der Seite. Vorhersagequelle und Quellenangaben bleiben am Ende.",
        "The rain radar card starts switched off: the rain tile in Current conditions shows the radar.":
            "Die Regenradar-Karte ist zu Beginn ausgeschaltet: Die Regen-Kachel unter Aktuelle Bedingungen zeigt das Radar.",
        "Dry from %@": "Trocken ab %@",
        "Heavier from %@": "Stärker ab %@",
        "Until about %@": "Bis etwa %@",
        "No end in sight": "Kein Ende in Sicht",
        "Radar: %@ · %@": "Radar: %@ · %@",
        "Radar: %@": "Radar: %@",
        "Radar, next 2 h": "Radar, nächste 2 h",
        "Radar": "Radar",
        "Radar %@": "Radar %@",
        "The columns": "Die Spalten",
        "Time; the hour starts here.": "Uhrzeit; die Stunde beginnt hier.",
        "Use the order for all clubs": "Reihenfolge für alle Vereine verwenden",
        "Weather symbol; it also shows how cloudy it is.": "Wettersymbol; es zeigt auch, wie bewölkt es ist.",
        "What the symbols mean": "Was die Symbole bedeuten",
        "always first": "immer zuerst",
        "checked": "geprüft",
        "forecast": "Vorhersage",
        "latest radar picture": "neuestes Radarbild",
        "radar": "Radar",
        "right under it, while one is issued": "direkt darunter, solange eine gilt",
        // Current conditions card and its larger views
        "%@ (%@) · %@": "%@ (%@) · %@",
        "%@ J/kg · %@": "%@ J/kg · %@",
        "%@ · %@": "%@ · %@",
        "falls to %@ by %@": "fällt auf %@ bis %@",
        "falls to %@ by %@, then rises": "fällt auf %@ bis %@, steigt dann",
        "rises to %@ by %@": "steigt auf %@ bis %@",
        "rises to %@ by %@, then falls": "steigt auf %@ bis %@, fällt dann",
        "high pressure, but falling: the weather is changing": "Hochdruck, aber fallend: das Wetter ändert sich",
        "low pressure and falling: unsettled": "Tiefdruck und fallend: unbeständig",
        "high pressure and rising: settled": "Hochdruck und steigend: beständig",
        "low pressure, but rising: improving": "Tiefdruck, aber steigend: wird besser",
        "Hidden": "Ausgeblendet",
        "Shown": "Eingeblendet",
        "Shows or hides this line in the chart": "Blendet diese Linie im Diagramm ein oder aus",
        "Go to": "Gehe zu",
        "%@ in total": "%@ insgesamt",
        "%@ min longer": "%@ min länger",
        "%@ min shorter": "%@ min kürzer",
        "%@ per hour is a common line for heavy rain (the UK Met Office uses it; DWD only warns from 15 mm per hour). From there you are soaked within minutes, visibility drops and a long outing takes on water: amber. Hail always counts as red. Official warnings for heavy rain or hail always make the light red or amber as well.":
            "%@ pro Stunde ist eine gängige Grenze für Starkregen (das britische Met Office nutzt sie; der DWD warnt erst ab 15 mm pro Stunde). Ab da bist du in Minuten durchnässt, die Sicht sinkt und bei einer langen Ausfahrt läuft Wasser ins Boot: gelb. Hagel zählt immer als rot. Amtliche Warnungen vor Starkregen oder Hagel schalten die Ampel ebenfalls auf rot oder gelb.",
        "%@ · feels like %@": "%@ · gefühlt %@",
        "%@° %@": "%@° %@",
        "%@° (mist forms near 0–1°)": "%@° (Dunst bildet sich bei etwa 0–1°)",
        "%@° since %@": "%@° seit %@",
        "About the limits": "Zu den Grenzwerten",
        "Air minus dew point": "Luft minus Taupunkt",
        "Air pressure at sea level, DWD via Open-Meteo.": "Luftdruck auf Meereshöhe, DWD über Open-Meteo.",
        "Amber from %@ (Beaufort 4, the first whitecaps) and red from %@ (Beaufort 5, many whitecaps): in a single or double the boat gets hard to steer and water comes over the side. Gusts have their own limits: amber from %@ and red from %@ (46 km/h), the level at which DWD issues a strong-wind warning and the lake's warning lights start flashing. These are the app's starting values for small boats.":
            "Gelb ab %@ (Beaufort 4, erste Schaumkronen) und rot ab %@ (Beaufort 5, viele Schaumkronen): Im Einer oder Zweier wird das Boot schwer zu steuern und Wasser schwappt über die Bordwand. Böen haben eigene Grenzen: gelb ab %@ und rot ab %@ (46 km/h), ab da gibt der DWD eine Starkwindwarnung heraus und die Warnleuchten am See blinken. Das sind die Startwerte der App für kleine Boote.",
        "Amber from %@ and red from %@ wave height. A racing single sits only about 10–15 cm above the water at its side, so from about 15 cm waves start to wash in; from about 30 cm the boat fills and capsizing becomes likely. The waves are calculated from the wind and the open water upwind, not measured.":
            "Gelb ab %@ und rot ab %@ Wellenhöhe. Ein Renneiner liegt an der Bordwand nur etwa 10–15 cm über dem Wasser, ab etwa 15 cm schwappen Wellen hinein; ab etwa 30 cm läuft das Boot voll und Kentern wird wahrscheinlich. Die Wellen werden aus dem Wind und der freien Wasserfläche in Windrichtung berechnet, nicht gemessen.",
        "An ice estimate from water temperature and frost is being built; until then check the lake yourself in winter.":
            "Eine Eis-Schätzung aus Wassertemperatur und Frost ist in Arbeit; bis dahin prüfe den See im Winter selbst.",
        "Apparent temperature from air temperature, wind, humidity and sun (DWD via Open-Meteo).":
            "Gefühlte Temperatur aus Lufttemperatur, Wind, Luftfeuchte und Sonne (DWD über Open-Meteo).",
        "At the launch point": "Am Steg",
        "Basis": "Grundlage",
        "Below %@ wear clothes that keep you warm when wet. Below %@ we advise a life jacket.":
            "Unter %@ trage Kleidung, die auch nass warm hält. Unter %@ empfehlen wir eine Rettungsweste.",
        "CAPE is the energy the air has for rising, in J/kg. From 500 J/kg thunderstorms are possible if something sets them off (amber); from 1000 J/kg together with rain they are likely (red). This is the app's own estimate; an official thunderstorm warning always makes the light red.":
            "CAPE ist die Energie, die die Luft zum Aufsteigen hat, in J/kg. Ab 500 J/kg sind Gewitter möglich, wenn etwas sie auslöst (gelb); ab 1000 J/kg zusammen mit Regen sind sie wahrscheinlich (rot). Das ist eine eigene Schätzung der App; eine amtliche Gewitterwarnung schaltet die Ampel immer auf rot.",
        "Calculated by the app from the launch point's position.": "Von der App aus der Lage des Stegs berechnet.",
        "Calculated by the app from wind and the lake's shape (fetch), not measured.":
            "Von der App aus Wind und Form des Sees (Streichlänge) berechnet, nicht gemessen.",
        "Calm enough for the next 24 hours.": "Ruhig genug für die nächsten 24 Stunden.",
        "Calm enough now; the wind reaches the limit from %@.": "Jetzt ruhig genug; ab %@ erreicht der Wind die Grenze.",
        "Clear now; fog from %@.": "Jetzt klar; Nebel ab %@.",
        "Cloud cover, DWD via Open-Meteo.": "Bewölkung, DWD über Open-Meteo.",
        "Compared with the air": "Verglichen mit der Luft",
        "Deutscher Wetterdienst (DWD) via Open-Meteo, 2 m above ground.": "Deutscher Wetterdienst (DWD) über Open-Meteo, 2 m über dem Boden.",
        "Dew point": "Taupunkt",
        "Dress in layers you can take off.": "Zieh dich im Zwiebellook an, damit du Schichten ablegen kannst.",
        "Dry next 24 h": "Trocken in den nächsten 24 h",
        "Energy for storms (CAPE)": "Gewitterenergie (CAPE)",
        "Estimated from the forecast (CAPE); official warnings appear under the warnings.":
            "Geschätzt aus der Vorhersage (CAPE); amtliche Warnungen stehen bei den Warnungen.",
        "Expected from %@": "Erwartet ab %@",
        "Expected this hour": "Erwartet in dieser Stunde",
        "Falling %@ or more in 3 hours often means wind soon.": "Fällt er um %@ oder mehr in 3 Stunden, kommt oft bald Wind.",
        "Falling fast: wind is likely soon.": "Fällt schnell: bald ist Wind wahrscheinlich.",
        "Falling: wind and rain more likely in the next day or two.": "Fällt: Wind und Regen werden in den nächsten ein bis zwei Tagen wahrscheinlicher.",
        "Feels %@ or more": "Gefühlt %@ oder mehr",
        "Feels %@ or more: drink before and during the outing and protect yourself from the sun.":
            "Gefühlt %@ oder mehr: Trink vor und während der Ausfahrt und schütze dich vor der Sonne.",
        "Feels colder than %@: dress in layers, wear gloves or pogies and a hat, and keep a dry set in the boathouse.":
            "Gefühlt kälter als %@: Zieh mehrere Schichten an, trage Handschuhe oder Pogies und eine Mütze, und lass trockene Kleidung im Bootshaus.",
        "Flat enough for the next 24 hours.": "Ruhig genug für die nächsten 24 Stunden.",
        "Flat enough now; the waves reach the limit from %@.": "Jetzt ruhig genug; ab %@ erreichen die Wellen die Grenze.",
        "Fog expected %@": "Nebel erwartet %@",
        "Fog from %@": "Nebel ab %@",
        "Fog means visibility under %@ (the WMO definition): amber. Under %@ you see another boat or a passenger ship only about 2 minutes ahead at rowing speed, and you lose sight of the shore: red. Mist (up to %@) has no limit, but the app mentions it because it often thickens into fog. The scale is stretched at the bottom so short distances are easy to read.":
            "Nebel heißt Sicht unter %@ (Definition der WMO): gelb. Unter %@ siehst du ein anderes Boot oder ein Fahrgastschiff bei Rudertempo nur etwa 2 Minuten vorher und verlierst das Ufer aus dem Blick: rot. Dunst (bis %@) hat keine Grenze, die App nennt ihn aber, weil er oft zu Nebel wird. Die Skala ist unten gestreckt, damit kurze Entfernungen gut lesbar sind.",
        "Fog now": "Jetzt Nebel",
        "Fog now: row with care, close to the shore, and carry a light.": "Jetzt Nebel: Rudere vorsichtig, nah am Ufer und mit Licht.",
        "Fog: row with care": "Nebel: vorsichtig rudern",
        "From UV 3: sunscreen SPF 30 or more, also on neck, ears and the backs of the knees, a cap and sunglasses. When it feels %@ or more, drink before and during the outing.":
            "Ab UV 3: Sonnencreme ab LSF 30, auch auf Nacken, Ohren und Kniekehlen, eine Kappe und eine Sonnenbrille. Wenn es sich nach %@ oder mehr anfühlt, trink vor und während der Ausfahrt.",
        "%@, the nearest station on this water.": "%@, die nächste Messstelle an diesem Gewässer.",
        "Gewässerkundlicher Dienst Bayern (LfU)": "Gewässerkundlicher Dienst Bayern (LfU)",
        "PEGELONLINE, the federal waterways and shipping administration (WSV)": "PEGELONLINE, Wasserstraßen- und Schifffahrtsverwaltung des Bundes (WSV)",
        "Swiss Federal Office for the Environment (BAFU)": "Schweizer Bundesamt für Umwelt (BAFU)",
        "%@, %@: %@": "%@, %@: %@",
        "Satellite estimate": "Satellitenschätzung",
        "Copernicus (Sentinel-3)": "Copernicus (Sentinel-3)",
        "Estimated from %@ (%@) and the air temperatures since, not measured": "Geschätzt aus %@ (%@) und den Lufttemperaturen seitdem, nicht gemessen",
        "Calculated by the app from the air temperatures of the last weeks, not measured.":
            "Von der App aus den Lufttemperaturen der letzten Wochen berechnet, nicht gemessen.",
        "Landsat surface temperature (U.S. Geological Survey, via Microsoft Planetary Computer), carried forward to today with the air temperatures.":
            "Landsat-Oberflächentemperatur (U.S. Geological Survey, über Microsoft Planetary Computer), mit den Lufttemperaturen bis heute fortgeschrieben.",
        "Copernicus Land Monitoring Service, Lake Surface Water Temperature (Sentinel-3), carried forward to today with the air temperatures.":
            "Copernicus Land Monitoring Service, Seeoberflächentemperatur (Sentinel-3), mit den Lufttemperaturen bis heute fortgeschrieben.",
        "H": "H",
        "Hail is forecast with a thunderstorm.": "Mit einem Gewitter wird Hagel vorhergesagt.",
        "Hail is forecast: stay ashore.": "Hagel vorhergesagt: an Land bleiben.",
        "Heaviest": "Am stärksten",
        "Heavy rain now: you are soaked quickly and see less; keep the outing short.":
            "Jetzt Starkregen: Du bist schnell durchnässt und siehst weniger; halte die Ausfahrt kurz.",
        "Heavy rain of %@ or more in the hour.": "Starkregen von %@ oder mehr in der Stunde.",
        "Wind nearby: %@": "Wind in der Nähe: %@",
        "Gusts nearby: %@": "Böen in der Nähe: %@",
        "Waves nearby: %@": "Wellen in der Nähe: %@",
        "Fog nearby: %@": "Nebel in der Nähe: %@",
        "Heavy rain nearby: %@": "Starkregen in der Nähe: %@",
        "Hail nearby": "Hagel in der Nähe",
        "Thunderstorm risk nearby": "Gewittergefahr in der Nähe",
        "Rougher water nearby": "Raueres Wasser in der Nähe",
        "Nearby": "In der Nähe",
        "Wind within 1 km of the launch point reaches %@.": "Der Wind im Umkreis von 1 km um den Steg erreicht %@.",
        "Gusts within 1 km of the launch point reach %@.": "Böen im Umkreis von 1 km um den Steg erreichen %@.",
        "Waves within 1 km of the launch point reach %@.": "Wellen im Umkreis von 1 km um den Steg erreichen %@.",
        "Fog within 1 km of the launch point: visibility %@.": "Nebel im Umkreis von 1 km um den Steg: Sicht %@.",
        "Heavy rain within 1 km of the launch point: %@ in the hour.": "Starkregen im Umkreis von 1 km um den Steg: %@ in der Stunde.",
        "Thunderstorms are possible within 1 km of the launch point.": "Im Umkreis von 1 km um den Steg sind Gewitter möglich.",
        "Hail is forecast within 1 km of the launch point.": "Im Umkreis von 1 km um den Steg ist Hagel vorhergesagt.",
        "Fog: visibility %@ at the launch point, only %@ within 1 km.": "Nebel: Sicht am Steg %@, im Umkreis von 1 km nur %@.",
        "Wind %@ at the launch point, up to %@ within 1 km.": "Wind am Steg %@, im Umkreis von 1 km bis %@.",
        "Gusts %@ at the launch point, up to %@ within 1 km.": "Böen am Steg %@, im Umkreis von 1 km bis %@.",
        "Waves %@ at the launch point, up to %@ within 1 km.": "Wellen am Steg %@, im Umkreis von 1 km bis %@.",
        "Heavy rain: %@ in the hour at the launch point, up to %@ within 1 km.": "Starkregen am Steg %@ in der Stunde, im Umkreis von 1 km bis %@.",
        "Thunderstorms are possible at the launch point and within 1 km of it.": "Am Steg und im Umkreis von 1 km sind Gewitter möglich.",
        "Hail is forecast at the launch point and within 1 km of it.": "Am Steg und im Umkreis von 1 km ist Hagel vorhergesagt.",
        "Water nearby": "Wasser in der Nähe",
        "The light also looks at the water within 1 km of the launch point. If it is rougher or foggier out there, the Why line says so.":
            "Die Ampel schaut auch auf das Wasser bis 1 km um den Steg. Ist es dort rauer oder nebliger, steht es in der Warum-Zeile.",
        "Within 1 km of the launch point the water is worse than at the launch point itself, so the light counts it too.":
            "Im Umkreis von 1 km um den Steg ist das Wasser schlechter als am Steg selbst, deshalb zählt die Ampel es mit.",
        "Heavy rain or hail from %@: plan to be back before then.": "Starkregen oder Hagel ab %@: Plane, vorher zurück zu sein.",
        "High %@ · low %@": "Max. %@ · min. %@",
        "High cloud": "Hohe Wolken",
        "Highest next 24 h": "Höchstwert nächste 24 h",
        "How strong the sun's UV light is (WHO scale). From 3, protect your skin and eyes; the water reflects extra UV.":
            "Wie stark das UV-Licht der Sonne ist (WHO-Skala). Ab 3 Haut und Augen schützen; das Wasser wirft zusätzlich UV zurück.",
        "If you hear thunder, head for the shore at once: lightning can strike 10 km ahead of a storm.":
            "Hörst du Donner, fahr sofort ans Ufer: Blitze können 10 km vor einem Gewitter einschlagen.",
        "Kind": "Art",
        "L": "T",
        "Last 24 h": "Letzte 24 h",
        "Life jacket": "Rettungsweste",
        "Likely": "Wahrscheinlich",
        "Low cloud": "Tiefe Wolken",
        "Low cloud %@ %%": "Tiefe Wolken %@ %%",
        "Low sun, glare": "Tiefe Sonne, Blendung",
        "Lowest next 24 h": "Tiefstwert nächste 24 h",
        "Lowest next 7 days": "Tiefstwert nächste 7 Tage",
        "M": "M",
        "Max %@ · %@": "Max. %@ · %@",
        "Middle cloud": "Mittelhohe Wolken",
        "Mist": "Dunst",
        "Mist likely": "Dunst wahrscheinlich",
        "Moderate: protect": "Mäßig: schützen",
        "Most energy next 24 h": "Meiste Energie nächste 24 h",
        "Never go onto the ice because of this app. Never row between ice floes; thin ice cuts hulls.":
            "Betritt das Eis nie wegen dieser App. Rudere nie zwischen Eisschollen; dünnes Eis schneidet Bootsrümpfe auf.",
        "Next 24 h": "Nächste 24 h",
        "No UV forecast": "Keine UV-Vorhersage",
        "No effect on the rowing light; low cloud often comes with poor visibility.":
            "Kein Einfluss auf die Ruderampel; tiefe Wolken gehen oft mit schlechter Sicht einher.",
        "No fog in the next 24 h": "Kein Nebel in den nächsten 24 h",
        "No fog in the next 24 hours.": "Kein Nebel in den nächsten 24 Stunden.",
        "No heavy rain or hail in the next 24 hours.": "Kein Starkregen und kein Hagel in den nächsten 24 Stunden.",
        "No lake station: check the water yourself. Below %@ we advise a life jacket.":
            "Keine Messstelle am See: Prüfe das Wasser selbst. Unter %@ empfehlen wir eine Rettungsweste.",
        "No mist expected from the humidity in the next 24 hours.": "Nach der Luftfeuchte ist in den nächsten 24 Stunden kein Dunst zu erwarten.",
        "No sun protection needed for UV in the next 24 hours; sunglasses still help against glare.":
            "In den nächsten 24 Stunden ist kein UV-Schutz nötig; eine Sonnenbrille hilft trotzdem gegen Blendung.",
        "On the water": "Auf dem Wasser",
        "Open water upwind": "Freie Wasserfläche in Windrichtung",
        "Opens a chart and more about this value": "Öffnet ein Diagramm und mehr zu diesem Wert",
        "Precipitation": "Niederschlag",
        "Under %@": "Unter %@",
        "Barely measurable": "Kaum messbar",
        "Precipitation per hour and weather code, DWD via Open-Meteo. Official warnings appear under the warnings.":
            "Niederschlag pro Stunde und Wettercode, DWD über Open-Meteo. Amtliche Warnungen stehen bei den Warnungen.",
        "Protection needed": "Schutz nötig",
        "Relative humidity and dew point, DWD via Open-Meteo.": "Relative Luftfeuchte und Taupunkt, DWD über Open-Meteo.",
        "Rising: the weather is settling.": "Steigt: Das Wetter beruhigt sich.",
        "Rowing is advised from sunrise to sunset; in twilight carry lights.":
            "Rudern wird von Sonnenaufgang bis Sonnenuntergang empfohlen; in der Dämmerung mit Licht fahren.",
        "Rowing light now": "Ruderampel jetzt",
        "Rowing possible": "Rudern möglich",
        "Steady: no change in the weather expected from the pressure.": "Gleichbleibend: Nach dem Luftdruck ist keine Wetteränderung zu erwarten.",
        "Strongest gust next 24 h": "Stärkste Böe nächste 24 h",
        "Sun": "Sonne",
        "Sunny spells": "Sonnige Abschnitte",
        "Sunrise": "Sonnenaufgang",
        "Sunset": "Sonnenuntergang",
        "These are the WHO UV bands: 0–2 low, 3–5 moderate, 6–7 high, 8–10 very high, 11 and more extreme. From 3 the WHO advises sun protection. On the water the surface reflects extra UV and outings are long, so the app gives its advice from 3. UV does not change the rowing light.":
            "Das sind die UV-Stufen der WHO: 0–2 niedrig, 3–5 mäßig, 6–7 hoch, 8–10 sehr hoch, ab 11 extrem. Ab 3 empfiehlt die WHO Sonnenschutz. Auf dem Wasser wirft die Oberfläche zusätzlich UV zurück und Ausfahrten sind lang, deshalb gibt die App ab 3 Hinweise. UV ändert die Ruderampel nicht.",
        "Thick fog now: stay ashore.": "Jetzt dichter Nebel: an Land bleiben.",
        "Tomorrow sunrise": "Sonnenaufgang morgen",
        "Tomorrow sunset": "Sonnenuntergang morgen",
        "Too windy now: stay ashore.": "Jetzt zu windig: an Land bleiben.",
        "Trend": "Trend",
        "UV": "UV",
        "UV index": "UV-Index",
        "UV index forecast via Open-Meteo; bands from the WHO. Glare times calculated by the app from sunrise and sunset.":
            "UV-Index-Vorhersage über Open-Meteo; Stufen von der WHO. Blendzeiten von der App aus Sonnenauf- und -untergang berechnet.",
        "Very high": "Sehr hoch",
        "Visibility, DWD via Open-Meteo.": "Sichtweite, DWD über Open-Meteo.",
        "Warm enough that a capsize is not a cold-water danger.": "Warm genug, dass ein Kentern keine Kältegefahr ist.",
        "Water too warm": "Wasser zu warm",
        "Waves are too high now: stay ashore.": "Die Wellen sind jetzt zu hoch: an Land bleiben.",
        "Waves now: row with care; small boats take on water.": "Jetzt Wellen: vorsichtig rudern; kleine Boote nehmen Wasser.",
        "When air and dew point meet, mist forms over the water: check visibility before going out early.":
            "Wenn Luft und Taupunkt sich treffen, bildet sich Dunst über dem Wasser: Prüfe die Sicht, bevor du früh hinausfährst.",
        "Wind at 10 m and gusts, DWD ICON via Open-Meteo.": "Wind in 10 m Höhe und Böen, DWD ICON über Open-Meteo.",
        "Wind: row with care": "Wind: vorsichtig rudern",
        "Wind: stay ashore": "Wind: an Land bleiben",
        "Windy now: row with care and stay near the shore.": "Jetzt windig: vorsichtig rudern und in Ufernähe bleiben.",
        "advised below %@": "empfohlen unter %@",
        "amber: heavy rain": "gelb: Starkregen",
        "colder": "kälter",
        "down": "untergegangen",
        "dry": "trocken",
        "extreme": "extrem",
        "fog shows as a banner over the whole lake": "Nebel erscheint als Banner über dem ganzen See",
        "from about %@ by visibility": "nach der Sicht ab etwa %@",
        "green: under %@ per hour": "grün: unter %@ pro Stunde",
        "high": "hoch",
        "high pressure: mostly settled": "Hochdruck: meist beständig",
        "highest %@": "höchstens %@",
        "low": "niedrig",
        "low pressure: changeable": "Tiefdruck: wechselhaft",
        "measured water temperature": "gemessene Wassertemperatur",
        "moderate": "mäßig",
        "none, the wind blows off the shore": "keine, ablandiger Wind",
        "not in the forecast": "nicht in der Vorhersage",
        "not in the next 24 h": "nicht in den nächsten 24 h",
        "not this week": "nicht diese Woche",
        "red: hail": "rot: Hagel",
        "steady": "gleichbleibend",
        "the boat's speed adds wind chill": "die Fahrt des Boots kühlt zusätzlich",
        "thickest %@": "am dichtesten %@",
        "up": "aufgegangen",
        "very high": "sehr hoch",
        "warmer": "wärmer",
        // Rowing limits
        "%@ (your limit)": "%@ (dein Grenzwert)",
        "%@: above the app's usual limit for %@, within yours. Take extra care.":
            "%@: über dem üblichen Grenzwert der App für %@, innerhalb deines eigenen. Sei besonders vorsichtig.",
        "Big boats": "Große Boote",
        "Fine-tune the limits": "Grenzwerte feinjustieren",
        "Gusts: row with care from": "Böen: vorsichtig rudern ab",
        "Gusts: stay ashore above": "Böen: an Land bleiben über",
        "In use for %@: %@. You can change them under Settings, Boats and limits.":
            "In Verwendung für %@: %@. Du kannst sie unter Einstellungen, Boote und Grenzwerte ändern.",
        "Life jacket below": "Rettungsweste unter",
        "Singles, doubles and pairs (1x, 2x, 2-)": "Einer, Doppelzweier und Zweier (1x, 2x, 2-)",
        "Small boats": "Kleine Boote",
        "The app's limit": "Grenzwert der App",
        "Waves: row with care from": "Wellen: vorsichtig rudern ab",
        "Waves: stay ashore above": "Wellen: an Land bleiben über",
        "Wind: row with care from": "Wind: vorsichtig rudern ab",
        "Wind: stay ashore above": "Wind: an Land bleiben über",
        "Within your own limit, but above the app's usual limit for %@: take extra care.":
            "Innerhalb deines eigenen Grenzwerts, aber über dem üblichen der App für %@: sei besonders vorsichtig.",
        "You set this limit yourself.": "Diesen Grenzwert hast du selbst gesetzt.",
        "Your boat": "Dein Boot",
        "Your limit · the app's: %@": "Dein Grenzwert · der App: %@",
        "%@ · your limits": "%@ · deine Grenzwerte",
        "A steadier boat helps: %@ would be green now.": "Für dein stabileres Boot „%@“ stünde die Ampel auf Grün.",
        "A steadier boat helps: %@ would only need care now.": "Für dein stabileres Boot „%@“ stünde die Ampel auf Gelb.",
        "Add a boat": "Boot hinzufügen",
        "At %@ · tap to take it here": "Liegt bei %@ · tippen, um es hierher mitzunehmen",
        "At other clubs": "Bei anderen Vereinen",
        "Tap the place to see on a map the spot the forecast is for, with directions.":
            "Tippe auf den Ort, um auf der Karte zu sehen, für welchen Punkt die Vorhersage gilt, mit Wegbeschreibung.",
        "Your boats at other clubs": "Boote bei anderen Vereinen",
        "Your boats show at the clubs where they are kept. At a regatta, tap a boat under “At other clubs” to take it along.":
            "Deine Boote erscheinen dort, wo sie liegen. Auf einer Regatta nimmst du eins unter „Bei anderen Vereinen“ mit.",
        "Kept at": "Liegt bei",
        "Clear the search": "Suche löschen",
        "Show the club list": "Liste einblenden",
        "Hide the club list": "Liste ausblenden",
        "Your boats here": "Deine Boote hier",
        "Boat": "Boot",
        "Coastal boat": "Coastal-Boot",
        "Coastal boats that drain themselves": "Coastal-Boote, die sich selbst lenzen",
        "Coloured for %@": "Eingefärbt für %@",
        "For %@": "Für %@",
        "Gig and touring boats, higher sides": "Gig- und Wanderboote mit höherer Bordwand",
        "Gig boat": "Gigboot",
        "Limits for %@": "Grenzwerte für %@",
        "My boats": "Meine Boote",
        "Name, e.g. the boat's name": "Name, z. B. der Name des Boots",
        "Remove this boat": "Dieses Boot entfernen",
        "Type": "Typ",
        "big boats": "große Boote",
        "small boats": "kleine Boote",
        "Single (1x)": "Einer (1x)",
        "Double (2x)": "Doppelzweier (2x)",
        "Pair (2-)": "Zweier ohne (2-)",
        "Coxed pair (2+)": "Zweier mit (2+)",
        "Quad (4x)": "Doppelvierer (4x)",
        "Coxed quad (4x+)": "Doppelvierer mit (4x+)",
        "Four (4-)": "Vierer ohne (4-)",
        "Coxed four (4+)": "Vierer mit (4+)",
        "Octuple (8x)": "Doppelachter (8x)",
        "Coxed octuple (8x+)": "Doppelachter mit (8x+)",
        "Eight (8+)": "Achter (8+)",
        "Racing boat": "Rennboot",
        "Training boat": "Trainingsboot",
        "Size and rigging": "Größe und Bootsklasse",
        "Wider and steadier than a racing boat": "Breiter und stabiler als ein Rennboot",
        "Narrow and low, with the least side above the water": "Schmal und niedrig, mit der geringsten Bordwand über dem Wasser",
        "Fours and eights (4x, 4-, 4+, 8x, 8+)": "Vierer und Achter (4x, 4-, 4+, 8x, 8+)",
        "%@ amber from %@, red above %@": "%@ gelb ab %@, rot über %@",
        // Widget backgrounds
        "Widgets": "Widgets",
        "Updates": "Aktualisierung",
        "All widgets": "Alle Widgets",
        "Small": "Klein",
        "Medium": "Mittel",
        "Medium: good rowing times": "Mittel: gute Ruderzeiten",
        "Large": "Groß",
        "Lock screen": "Sperrbildschirm",
        "Weather sky": "Wetterhimmel",
        "Rowing light colour": "Farbe der Ruderampel",
        "Club page picture": "Bild der Vereinsseite",
        "Plain, light or dark": "Schlicht, hell oder dunkel",
        "Another picture": "Anderes Bild",
        "Blur the picture": "Bild weichzeichnen",
        "Same as all widgets": "Wie alle Widgets",
        "Air temperature %@": "Lufttemperatur %@",
        "The weather sky changes with the weather and the time of day. Pictures are darkened at the bottom so the text stays readable.":
            "Der Wetterhimmel ändert sich mit dem Wetter und der Tageszeit. Bilder werden unten abgedunkelt, damit der Text lesbar bleibt.",
        "For the club page picture, your own pictures and the satellite picture.": "Für das Bild der Vereinsseite, eigene Bilder und das Satellitenbild.",
        "A club's own background shows on all its widgets. To give one widget its own, touch and hold it on the home screen and choose Edit Widget.":
            "Der Hintergrund eines Vereins gilt für alle seine Widgets. Für ein einzelnes Widget halte es auf dem Home-Bildschirm gedrückt und wähle „Widget bearbeiten“.",
        // Manage routes
        "Manage routes": "Routen verwalten",
        "Manage routes…": "Routen verwalten …",
        "Rename route": "Route umbenennen",
        "Rename": "Umbenennen",
        "Duplicate": "Duplizieren",
        "Share link": "Link teilen",
        "Share all routes": "Alle Routen teilen",
        "Export GPX": "Als GPX exportieren",
        "Delete": "Löschen",
        "%@ (copy)": "%@ (Kopie)",
        "Loop": "Runde",
        "One way": "Einfache Strecke",
        "Open": "Geöffnet",
        "No saved routes": "Keine gespeicherten Routen",
        "Plan a route on the map and save it from the bookmark menu.": "Plane eine Route auf der Karte und sichere sie im Lesezeichen-Menü.",
        // Pressure units
        "Hectopascals": "Hektopascal",
        "Millibars": "Millibar",
        "Bars": "Bar",
        "Inches of mercury": "Zoll Quecksilbersäule",
        "Millimetres of mercury": "Millimeter Quecksilbersäule",
        "rowed %@": "gerudert %@",
        "rowed": "gerudert",
        // Weather maps
        "Rain forecast": "Regenvorhersage",
        "/h": "/h",
        "Rain an hour from the weather model; after the first day, the average of every 3 hours.":
            "Regen pro Stunde aus dem Wettermodell; nach dem ersten Tag der Mittelwert über je 3 Stunden.",
        "At the club: %@": "Am Verein: %@",
        "Choose what the map shows": "Wählen, was die Karte zeigt",
        "Colours from %@ to %@": "Farben von %@ bis %@",
        "Deutscher Wetterdienst (DWD), CC BY 4.0": "Deutscher Wetterdienst (DWD), CC BY 4.0",
        "Deutscher Wetterdienst (DWD), ICON-D2, CC BY 4.0": "Deutscher Wetterdienst (DWD), ICON-D2, CC BY 4.0",
        "Fog and low cloud": "Nebel und tiefe Wolken",
        "Fog and low cloud from the satellite, for the past 3 hours.": "Nebel und tiefe Wolken vom Satelliten, für die letzten 3 Stunden.",
        "Grey where fog or low cloud brings the visibility down.": "Grau, wo Nebel oder tiefe Wolken die Sicht verringern.",
        "Lightning": "Blitze",
        "Lightning in the last 5 minutes, for the past hour.": "Blitze der letzten 5 Minuten, für die vergangene Stunde.",
        "Loading the map": "Karte wird geladen",
        "No map for this place yet.": "Für diesen Ort gibt es noch keine Karte.",
        "Satellite: EUMETSAT, Meteosat": "Satellit: EUMETSAT, Meteosat",
        "The day's highest UV index under the expected clouds.": "Der höchste UV-Index des Tages bei den erwarteten Wolken.",
        "The map could not be loaded.": "Die Karte konnte nicht geladen werden.",
        // Map card in the detail views
        "Live": "Live",
        "Linked": "Verknüpft",
        "Own time": "Eigene Zeit",
        "Map follows the chart": "Karte folgt dem Diagramm",
        "Opens the map full screen": "Öffnet die Karte im Vollbild",
        "The maps end %@; the chart goes on.": "Die Karten enden %@, das Diagramm geht weiter.",
        "The maps start %@.": "Die Karten beginnen %@.",
        "Chart and map together": "Diagramm und Karte gemeinsam",
        "The map shows the hour of the chart's blue line. Tap the chain to give the map its own time, and again to link them.":
            "Die Karte zeigt die Stunde der blauen Linie im Diagramm. Tippe auf die Kette, um der Karte eine eigene Zeit zu geben, und erneut, um beide zu verknüpfen.",
    ]
}
