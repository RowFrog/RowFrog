// The page's text in English or German. As in the app, the English text is
// the key; German comes from de.json, which scripts/build_web.py makes from
// the app's table (ios/RowFrog/Localization.swift) plus web/strings-de.json
// for the texts only the website has. A test checks that every text passed to t has German.

let german = {};
let language = "en";

const STORE = "rf.language";

export function savedLanguage() {
  try {
    return localStorage.getItem(STORE) || "auto";
  } catch {
    return "auto";
  }
}

/**
 * The language choice in use: the page speaks the browser's language, as the app the iPhone's
 * (owner's pick, 5 Nov 2026, after Apple's guidelines); the website's own choice counts only
 * with the developer options (AppSettings.activeLanguage).
 */
export function activeLanguage() {
  let developer = false;
  try {
    developer = JSON.parse(localStorage.getItem("rf.developerOptions") ?? "false") === true;
  } catch {
    // Storage blocked or the value broken: then the developer options are off.
  }
  return developer ? savedLanguage() : "auto";
}

export function resolve(choice = activeLanguage()) {
  if (choice === "en" || choice === "de") return choice;
  return (navigator.language || "en").toLowerCase().startsWith("de") ? "de" : "en";
}

export async function setLanguage(choice) {
  try {
    localStorage.setItem(STORE, choice);
  } catch (error) {
    console.warn("RowFrog: saving the language failed", error);
  }
  language = resolve();
  if (language === "de" && !Object.keys(german).length) {
    try {
      german = await (await fetch(new URL("de.json", import.meta.url))).json();
    } catch {
      german = {};
    }
  }
  document.documentElement.lang = language;
  // The installed website's Home Screen menu (manifest shortcuts, quickopen.js) in the page's language.
  document.querySelector('link[rel="manifest"]')?.setAttribute("href", language === "de" ? "manifest.de.webmanifest" : "manifest.webmanifest");
}

export function lang() {
  return language;
}

export function locale() {
  return language === "de" ? "de-DE" : "en-GB";
}

/** The text in the chosen language, with each %@ replaced by the next argument in turn and %% by %. */
export function t(english, ...args) {
  const text = language === "de" ? german[english] ?? english : english;
  let i = 0;
  return text.replace(/%@|%%/g, (m) => (m === "%%" ? "%" : String(args[i++] ?? "")));
}

/**
 * A credit line from the API in the page's language, as the app's trCredit: each " · " part on its own,
 * and the Commission's Copernicus notices with their years in BKG's German wording of the legal notice
 * ("Enthält veränderte Copernicus Sentinel-Daten 2026"; decision 0109).
 */
export function credit(text) {
  const sentinel = "Contains modified Copernicus Sentinel data ", service = "Contains modified Copernicus Service information ";
  return String(text ?? "").split(" · ").map((part) => {
    if (part.startsWith(sentinel)) return t("Contains modified Copernicus Sentinel data %@", part.slice(sentinel.length));
    if (part.startsWith(service)) return t("Contains modified Copernicus Service information %@", part.slice(service.length));
    return part ? t(part) : part;
  }).join(" · ");
}

/** As t, for a short English word whose German differs by place: German comes from `key` (the app's tr(_:key:)). */
export function tk(english, key) {
  return language === "de" ? german[key] ?? english : english;
}

const formatters = new Map();

/**
 * One Intl formatter per kind, language and options, made once and kept: making one is slow, and a club
 * page formats thousands of numbers and times (profile, 29 Nov 2026). `new Kind(tag, options)` otherwise.
 */
export function intl(Kind, tag, options) {
  const key = `${Kind.name}|${tag}|${JSON.stringify(options)}`;
  let formatter = formatters.get(key);
  if (!formatter) formatters.set(key, (formatter = new Kind(tag, options)));
  return formatter;
}

/** A number in the page's language: 12.7 or 12,7. */
export function num(value, digits = 0) {
  if (value == null || Number.isNaN(value)) return "–";
  // Rounded to the digits first, so -0.3 shows as 0, not -0.
  const rounded = Number(value.toFixed(digits)) || 0;
  return intl(Intl.NumberFormat, locale(), { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(rounded);
}
