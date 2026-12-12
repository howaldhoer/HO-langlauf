// Langlauf Allgäu – Kartenkarte für Home Assistant (v0.2)
// Ein Punkt je Loipe (Startpunkt), Loipenverläufe aus OpenStreetMap, Status je Loipe,
// Filter, Favoriten (Gebiete und Loipen) und Detailansichten.

const LEAFLET_JS = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js";
const LEAFLET_CSS = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css";
const ML_JS = "https://cdn.jsdelivr.net/npm/maplibre-gl@5/dist/maplibre-gl.js";
const ML_CSS = "https://cdn.jsdelivr.net/npm/maplibre-gl@5/dist/maplibre-gl.css";
const ML_STIL = "https://tiles.openfreemap.org/styles/liberty";
const ML_DEM = "https://elevation-tiles-prod.s3.amazonaws.com/terrarium/{z}/{x}/{y}.png";
let mlLaden = null;
function ladeMaplibre() {
  if (window.maplibregl) return Promise.resolve(window.maplibregl);
  if (mlLaden) return mlLaden;
  mlLaden = new Promise((ok, fehler) => {
    const s = document.createElement("script");
    s.src = ML_JS;
    s.onload = () => ok(window.maplibregl);
    s.onerror = () => fehler(new Error("3D-Karte konnte nicht geladen werden"));
    document.head.appendChild(s);
  });
  return mlLaden;
}
// Liberty-Stil winterlich umfärben: Schneeflächen, bereifter Wald, Eis-Wasser
function winterStil(stil) {
  const schnee = "#f4f7fa", wald = "#cbd5d2", wasser = "#cde0ec", siedlung = "#e9edf1";
  for (const l of stil.layers || []) {
    const id = l.id || "";
    l.paint = l.paint || {};
    if (l.type === "background") l.paint["background-color"] = schnee;
    if (l.type !== "fill") continue;
    const setze = (farbe, deckkraft) => {
      delete l.paint["fill-pattern"];
      l.paint["fill-color"] = farbe;
      if (deckkraft != null) l.paint["fill-opacity"] = deckkraft;
    };
    if (/water/.test(id)) setze(wasser);
    else if (/wood|forest/.test(id)) setze(wald, 0.85);
    else if (/residential|building|industrial|commercial/.test(id)) setze(siedlung);
    else if (/landcover|landuse|park|grass|farm|meadow|scrub|wetland|glacier|ice|sand|cemetery|pitch|golf|aeroway/.test(id)) setze(schnee);
  }
  return stil;
}

const FARBE = {
  skating_gespurt: "#2e9d4f",
  nur_klassisch: "#2a6fdb",
  nicht_gespurt: "#d64545",
  unbekannt: "#8a8f98",
  keine_meldung: "#8a8f98",
};
const RANG = { skating_gespurt: 0, nur_klassisch: 1, nicht_gespurt: 2, unbekannt: 3, keine_meldung: 4 };
const STATUS_FILTER = [
  ["skating_gespurt", "Skating gespurt"],
  ["nur_klassisch", "Nur klassisch"],
  ["nicht_gespurt", "Nicht gespurt"],
  ["unbekannt", "Unbekannt / keine Meldung"],
];
const GENAU_SYMBOL = { recherchiert: "📍", startpunkt: "📍", ortsteil: "◎", strecke: "〰️", ortsmitte: "≈" };
const SPEICHER = "langlauf_karte_filter_v2";

let leafletLaden = null;
function ladeLeaflet() {
  if (window.L) return Promise.resolve(window.L);
  if (leafletLaden) return leafletLaden;
  leafletLaden = new Promise((ok, fehler) => {
    const s = document.createElement("script");
    s.src = LEAFLET_JS;
    s.onload = () => ok(window.L);
    s.onerror = () => fehler(new Error("Leaflet konnte nicht geladen werden"));
    document.head.appendChild(s);
  });
  return leafletLaden;
}

const esc = (t) =>
  String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const km = (v) => (v === null || v === undefined ? "–" : `${Number(v).toLocaleString("de-DE", { maximumFractionDigits: 1 })} km`);
const gruppe = (st) => (st === "keine_meldung" ? "unbekannt" : st);

const kmL = (v) => (v === null || v === undefined ? "Länge offen" : km(v));
function loipenLinks(l, g) {
  const liste = [...(l.links || [])];
  if (g?.loipen_info) liste.push({ text: "Loipenplan des Orts", url: g.loipen_info });
  else if (g?.tourist_info) liste.push({ text: "Tourist-Info", url: g.tourist_info });
  return liste;
}
function hatKl(l) {
  return !!(l.klassisch_km || l.hat_klassisch);
}
function hatSk(l) {
  return !!(l.skating_km || l.hat_skating);
}
function alterText(h) {
  if (h === null || h === undefined) return "keine Meldung";
  if (h < 1) return "vor weniger als 1 h";
  if (h < 48) return `vor ${Math.round(h)} h`;
  return `vor ${Math.round(h / 24)} Tagen`;
}
function datumText(iso) {
  if (!iso) return "–";
  return new Date(iso).toLocaleString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
// Bei veralteter/fehlender Gebietsmeldung sind Einzelangaben nicht belastbar -> ❔
const prozent = (v) => (v == null ? "–" : `${Math.round(v * 100)} %`);
const tWert = (v) => (v === "gespurt" ? "✅ gespurt" : v === "nicht" ? "❌ nicht" : "❔");
const HERKUNFT = {
  loipen_allgaeu: "Stammdaten: loipen-allgaeu.de",
  loipenportal: "Nur im Loipenportal geführt (offizieller Verlauf)",
  intermaps: "Nur im Hörnerdörfer-Bericht geführt (Lage ungefähr)",
  allgaeu_de: "Nur im Schneebericht von allgaeu.de geführt",
  eigene: "Eigene Loipe",
};
const STUFE_FARBE = { top: "#2e7d32", gut: "#7cb342", moeglich: "#f9a825", eher_nicht: "#9e9e9e" };
const QUELLE_LINIE = { eigene: "Eigene Spur", loipenportal: "Loipenportal", allgaeu_de: "allgaeu.de", outdooractive: "Outdooractive", outdooractive_community: "Outdooractive-Community" };
const gespurtSymbol = (v, frische) =>
  frische === "veraltet" || frische === "keine" ? "❔" : v === true ? "✅" : v === false ? "❌" : "❔";

// ---------------------------------------------------------------- Grundkarten
const LEER = "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7";
function kachelMitte(c) {
  const n = 2 ** c.z;
  return [(Math.atan(Math.sinh(Math.PI * (1 - (2 * (c.y + 0.5)) / n))) * 180) / Math.PI, ((c.x + 0.5) / n) * 360 - 180];
}
function grundkarten(L) {
  const osm = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    referrerPolicy: "strict-origin-when-cross-origin",
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a>-Mitwirkende',
  });
  const topo = L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png", {
    maxZoom: 17,
    subdomains: "abc",
    attribution: 'Karte: &copy; <a href="https://opentopomap.org" target="_blank">OpenTopoMap</a> (CC-BY-SA), Daten &copy; OpenStreetMap-Mitwirkende, SRTM',
  });
  // Luftbild: Sentinel-2 als Grundlage, darüber Österreich (basemap.at), Baden-Württemberg (LGL DOP20) und Bayern (LDBV DOP20)
  const sentinel = L.tileLayer("https://tiles.maps.eox.at/wmts/1.0.0/s2cloudless-2024_3857/default/g/{z}/{y}/{x}.jpg", {
    maxZoom: 19,
    maxNativeZoom: 15,
    attribution: '<a href="https://s2maps.eu" target="_blank">Sentinel-2 cloudless</a> (EOX, Copernicus 2024)',
  });
  // basemap.at liefert außerhalb Österreichs rein weiße Kacheln (JPEG ohne Transparenz).
  // Deshalb jede Kachel über ein Canvas laden und reines Weiß durchsichtig machen –
  // so scheint dort das Satellitenbild bzw. das bayerische Luftbild durch.
  const OrthoAT = L.TileLayer.extend({
    createTile(c, fertig) {
      const leinwand = document.createElement("canvas");
      leinwand.width = leinwand.height = 256;
      const bild = new Image();
      bild.crossOrigin = "anonymous";
      bild.onload = () => {
        try {
          const g = leinwand.getContext("2d", { willReadFrequently: true });
          g.drawImage(bild, 0, 0, 256, 256);
          const d = g.getImageData(0, 0, 256, 256);
          const px = d.data;
          let weiss = 0;
          for (let i = 0; i < px.length; i += 4) {
            const r = px[i], gr = px[i + 1], b = px[i + 2];
            // Weiß inkl. JPEG-Saum an der Grenze (hell und farblos)
            if (r >= 236 && gr >= 236 && b >= 236 && Math.max(r, gr, b) - Math.min(r, gr, b) < 14) {
              px[i + 3] = 0;
              weiss++;
            }
          }
          if (weiss) g.putImageData(d, 0, 0);
        } catch (e) {
          /* ohne CORS: Kachel unverändert lassen */
        }
        fertig(null, leinwand);
      };
      bild.onerror = (e) => fertig(e, leinwand);
      const [lat, lon] = kachelMitte(c);
      if (lat > 47.6 && lon < 10.25) {
        setTimeout(() => fertig(null, leinwand), 0); // Baden-Württemberg: nichts von basemap.at
      } else bild.src = this.getTileUrl(c);
      return leinwand;
    },
  });
  const oesterreich = new OrthoAT("https://mapsneu.wien.gv.at/basemap/bmaporthofoto30cm/normal/google3857/{z}/{y}/{x}.jpeg", {
    maxZoom: 19,
    minZoom: 10,
    bounds: [[46.3, 9.5], [49.1, 17.2]],
    attribution: '<a href="https://basemap.at" target="_blank">basemap.at</a>',
  });
  const bayern = L.tileLayer.wms("https://geoservices.bayern.de/od/wms/dop/v1/dop20", {
    layers: "by_dop20c",
    format: "image/png",
    transparent: true,
    minZoom: 12,
    maxZoom: 19,
    attribution: '<a href="https://www.geodaten.bayern.de" target="_blank">Bayer. Vermessungsverw.</a> (CC BY 4.0)',
  });
  const bw = L.tileLayer.wms("https://owsproxy.lgl-bw.de/owsproxy/ows/WMS_LGL-BW_ATKIS_DOP_20_C", {
    layers: "IMAGES_DOP_20_RGB",
    format: "image/png",
    transparent: true,
    minZoom: 12,
    maxZoom: 19,
    bounds: [[47.4, 7.2], [50.0, 10.7]],
    attribution: 'LGL-BW (2026) <a href="https://www.govdata.de/dl-de/by-2-0" target="_blank">dl-de/by-2-0</a>, <a href="https://www.lgl-bw.de" target="_blank">www.lgl-bw.de</a>',
  });
  const luftbild = L.layerGroup([sentinel, oesterreich, bw, bayern]);
  return { Luftbild: luftbild, Karte: osm, "Topo-Karte": topo };
}
function pistenEbene(L) {
  return L.tileLayer("https://tiles.opensnowmap.org/pistes/{z}/{x}/{y}.png", {
    maxZoom: 18,
    attribution: 'Pisten: <a href="https://www.opensnowmap.org" target="_blank">OpenSnowMap</a> (CC-BY-SA)',
  });
}
function suchText(s) {
  return String(s || "")
    .toLowerCase()
    .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
    .replace(/[^a-z0-9]+/g, " ");
}

const PROFIL = { flach: ["🟢", "flach"], wellig: ["🟡", "wellig"], "hügelig": ["🟠", "hügelig"], anspruchsvoll: ["🔴", "anspruchsvoll"] };
const PROFIL_RANG = { flach: 1, wellig: 2, "hügelig": 3, anspruchsvoll: 4 };
const SONNE = { sonnig: "☀️", "teils sonnig": "⛅", schattig: "🌑" };
const SONNE_RANG = { schattig: 1, "teils sonnig": 2, sonnig: 3 };
function sonneText(so, lang) {
  if (!so?.stufe) return lang ? "noch nicht berechnet" : "";
  if (!lang) return `${SONNE[so.stufe] || ""} ${so.stufe}`;
  return `${SONNE[so.stufe] || ""} ${so.stufe} · ca. ${String(so.stunden).replace(".", ",")} von ${String(so.moeglich).replace(".", ",")} h direkte Sonne<div class="klein">Berg- und Talschatten aus dem Geländemodell; Wald ist nicht berücksichtigt.</div>`;
}
// Fahrzeit; ohne Routing grob aus der Luftlinie geschätzt (Landstraße im Allgäu)
function fahrMin(x) {
  if (x?.fahrzeit_min != null) return x.fahrzeit_min;
  return x?.entfernung_km != null ? Math.round(x.entfernung_km * 1.6 + 5) : null;
}
function fahrText(l) {
  if (l.fahrzeit_min != null) return `🚗 ${l.fahrzeit_min} min`;
  return l.entfernung_km != null ? `${Math.round(l.entfernung_km)} km Luftlinie` : "";
}
function gebuehrPflichtig(g) {
  const p = g?.praktisch;
  if (!p) return false;
  if (p.kostenlos === false) return true;
  if (p.kostenlos === true) return false;
  return !!p.gebuehr && /€|euro|gebühr|gebuehr|ticket/i.test(p.gebuehr) && !/kostenlos|kostenfrei|gratis|freiwillig/i.test(p.gebuehr);
}
function eig(l, ...felder) {
  return felder.some((f) => (l.eigene_felder || []).includes(f)) ? ` <span class="klein" title="Aus deinen eigenen Angaben bzw. deiner GPX-Spur">· eigene Daten</span>` : "";
}
function profilText(h, lang) {
  if (!h?.stufe) return lang ? "noch unbekannt (kein Verlauf)" : "";
  const [sym, t] = PROFIL[h.stufe] || ["", h.stufe];
  if (!lang) return `${sym} ${t}`;
  const km = String(h.km).replace(".", ",");
  return `${sym} ${t} · ${h.auf} Hm auf ${km} km (${String(h.auf_pro_km).replace(".", ",")} Hm/km) · steilstes Stück ${String(h.steil).replace(".", ",")} % · ${h.min}–${h.max} m`;
}

class LanglaufKarteCard extends HTMLElement {
  setConfig(config) {
    this._config = { hoehe: "calc(100vh - 120px)", laeufer: ["Luca", "Lisa"], zurueck: "/dashboard-tablet/0", ...config };
  }
  getCardSize() {
    return 12;
  }
  set hass(hass) {
    this._hass = hass;
    if (!this._gestartet) {
      this._gestartet = true;
      this._aufbauen();
    }
  }
  connectedCallback() {
    if (this._karte) setTimeout(() => this._karte.invalidateSize(), 50);
    if (this._gestartet && !this._timer) this._timer = setInterval(() => this._ladeDaten(), 5 * 60 * 1000);
  }
  disconnectedCallback() {
    clearInterval(this._timer);
    this._timer = null;
  }

  _filterLaden() {
    const standard = { status: STATUS_FILTER.map(([k]) => k), fav: false, maxFahrt: 0, nurSkating: false, pruefen: false, maxProfil: 0, sonne: 0 };
    try {
      return { ...standard, ...(JSON.parse(localStorage.getItem(SPEICHER)) || {}) };
    } catch (e) {
      return standard;
    }
  }
  _filterSpeichern() {
    try {
      localStorage.setItem(SPEICHER, JSON.stringify(this._filter));
    } catch (e) {
      /* nicht kritisch */
    }
  }

  async _aufbauen() {
    this._filter = this._filterLaden();
    this._ansicht = { art: "liste" };
    this._offen = new Set();
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `
      <link rel="stylesheet" href="${LEAFLET_CSS}">
      <link rel="stylesheet" href="${ML_CSS}">
      <style>
        :host { display:block; }
        ha-card { overflow:hidden; display:flex; flex-direction:column; height:${this._config.hoehe}; min-height:480px; }
        .leaflet-control-attribution { font-size:9px; line-height:1.3; max-width:70%; }
        .kopf { display:flex; flex-wrap:wrap; gap:6px; align-items:center; padding:8px 10px; border-bottom:1px solid var(--divider-color); }
        .titel { font-weight:600; font-size:1.05em; margin-right:8px; }
        .stand { font-size:.8em; color:var(--secondary-text-color); margin-right:auto; }
        .chip { border:1px solid var(--divider-color); border-radius:14px; padding:3px 10px; font-size:.82em; cursor:pointer; user-select:none; background:var(--card-background-color); color:var(--primary-text-color); display:inline-flex; align-items:center; gap:5px; }
        .chip.an { background:var(--primary-color); color:var(--text-primary-color, #fff); border-color:var(--primary-color); }
        .punkt { width:9px; height:9px; border-radius:50%; display:inline-block; }
        select, button.knopf { font:inherit; font-size:.82em; border:1px solid var(--divider-color); border-radius:14px; padding:3px 8px; background:var(--card-background-color); color:var(--primary-text-color); cursor:pointer; }
        .inhalt { flex:1; display:flex; min-height:0; }
        #karte { flex:1; min-width:0; }
        #karte3d { flex:1; min-width:0; display:none; position:relative; }
        .drei #karte { display:none; }
        .drei #karte3d { display:block; }
        .knopf3d { background:#fff; color:#222; padding:0 8px; height:30px; line-height:30px; font-size:13px; font-weight:600; cursor:pointer; border-radius:4px; box-shadow:0 1px 4px rgba(0,0,0,.35); }
        .seite { width:380px; overflow:auto; border-left:1px solid var(--divider-color); }
        @media (max-width: 800px) { .inhalt { flex-direction:column; } #karte, #karte3d { flex:none; height:55%; } .seite { width:auto; border-left:none; border-top:1px solid var(--divider-color); flex:1; } }
        .gebiet { padding:7px 10px; background:var(--secondary-background-color); border-bottom:1px solid var(--divider-color); display:flex; gap:8px; align-items:center; cursor:pointer; position:sticky; top:0; z-index:1; }
        .gebiet .name { font-weight:600; flex:1; }
        .zeile { padding:6px 10px 6px 24px; border-bottom:1px solid var(--divider-color); cursor:pointer; display:flex; gap:8px; align-items:flex-start; }
        .zeile:hover { background:var(--secondary-background-color); }
        .zeile .name { font-weight:500; }
        .klein { font-size:.8em; color:var(--secondary-text-color); }
        .badge { display:inline-block; font-size:.72em; padding:1px 7px; border-radius:9px; color:#fff; white-space:nowrap; }
        .stern { cursor:pointer; font-size:1.15em; line-height:1; color:var(--secondary-text-color); }
        .stern.an { color:#f4b400; }
        .pfeil { font-size:.8em; color:var(--secondary-text-color); width:12px; }
        .detail { padding:10px 12px; }
        .detail h2 { margin:6px 0; font-size:1.15em; display:flex; gap:8px; align-items:center; }
        .raster { display:grid; grid-template-columns: auto 1fr; gap:3px 10px; font-size:.88em; margin:8px 0; }
        .raster b { font-weight:500; color:var(--secondary-text-color); }
        table { width:100%; border-collapse:collapse; font-size:.8em; margin-top:6px; }
        th, td { text-align:left; padding:4px 3px; border-bottom:1px solid var(--divider-color); vertical-align:top; }
        tr.klick { cursor:pointer; }
        tr.klick:hover { background:var(--secondary-background-color); }
        .hinweis { font-size:.75em; color:var(--secondary-text-color); margin-top:10px; line-height:1.4; }
        a { color:var(--primary-color); }
        .legende { background:rgba(255,255,255,.92); color:#222; padding:6px 8px; border-radius:6px; font-size:12px; line-height:1.5; box-shadow:0 1px 4px rgba(0,0,0,.3); }
        .legende i { display:inline-block; width:18px; height:0; border-top:4px solid; vertical-align:middle; margin-right:5px; }
        .legende s { display:inline-block; width:10px; height:10px; border-radius:50%; vertical-align:middle; margin:0 8px 0 4px; text-decoration:none; }
        .fehler { padding:16px; color:var(--error-color); }
        .warn { margin:8px 0; padding:6px 8px; border-radius:6px; background:rgba(244,180,0,.18); font-size:.85em; }
        .leer { padding:16px; color:var(--secondary-text-color); }
        #bedien.zu { display:none; }
        #kartenknopf { display:none; }
        @media (max-width: 800px) {
          #kartenknopf { display:inline-block; }
          ha-card.kartezu #karte, ha-card.kartezu #karte3d { display:none !important; }
          ha-card.kartezu .seite { border-top:none; }
        }
        .legende.zu .inhalt-l { display:none; }
        .legende .lknopf { cursor:pointer; font-weight:500; user-select:none; }
        .vollknopf { background:#fff; color:#222; width:30px; height:30px; line-height:30px; text-align:center; font-size:18px; cursor:pointer; border-radius:4px; box-shadow:0 1px 4px rgba(0,0,0,.35); }
        ha-card.vollbild { position:fixed; inset:0; z-index:9999; height:100vh; height:100dvh; min-height:0; border-radius:0; margin:0; }
        ha-card.vollbild > .kopf, ha-card.vollbild #bedien, ha-card.vollbild .seite { display:none; }
        ha-card.vollbild #karte, ha-card.vollbild #karte3d { flex:1; height:auto; }
        .tippinfo { cursor:pointer; font-size:13px; line-height:1.35; }
        .tippinfo b { font-size:14px; }
        .tippinfo .mehr { display:inline-block; margin-top:6px; padding:3px 10px; border-radius:12px; background:#2a6fdb; color:#fff; font-weight:600; }
        .maplibregl-popup-content { padding:10px 12px; border-radius:8px; color:#222; }
      </style>
      <ha-card>
        <div class="kopf">
          ${this._config.zurueck ? `<button class="knopf" id="heim" title="Zurück zum HomeHub">⬅ HomeHub</button>` : ""}
          <span class="titel">⛷️ Langlauf Allgäu</span>
          <span class="stand" id="stand">lädt …</span>
          <button class="knopf" id="klappe" title="Suche und Filter ein-/ausblenden">🔍 Suche & Filter ▾</button>
          <button class="knopf" id="kartenknopf" title="Karte ein-/ausklappen">🗺 Karte ▾</button>
          <button class="knopf" id="tagebuchknopf" title="Langlauf-Tagebuch und Statistik">📒 Tagebuch</button>
          <button class="knopf" id="qualknopf" title="Datenqualität: wo die Daten gut sind und wo Lücken sind">📊 Daten</button>
          <button class="knopf" id="aktualisieren" title="Loipenstatus jetzt abrufen">⟳ Abrufen</button>
        </div>
        <div id="bedien">
          <div class="kopf" style="border-bottom:none;padding-bottom:0">
            <input type="search" id="suche" placeholder="🔍 Suche: Loipe, Ort, Gebiet …" style="flex:1;min-width:160px;padding:5px 8px;border:1px solid var(--divider-color);border-radius:14px;background:var(--card-background-color);color:var(--primary-text-color)">
          </div>
          <div class="kopf" id="filter"></div>
        </div>
        <div class="inhalt">
          <div id="karte"></div>
          <div id="karte3d"></div>
          <div class="seite" id="seite"><div class="leer">Lade Daten …</div></div>
        </div>
      </ha-card>`;
    this._root = root;
    root.getElementById("aktualisieren").addEventListener("click", () => this._abrufen());
    root.getElementById("kartenknopf").addEventListener("click", () => this._karteKlappen(!root.querySelector("ha-card").classList.contains("kartezu")));
    try {
      if (localStorage.getItem("langlauf_karte_zu") === "1") setTimeout(() => this._karteKlappen(true), 0);
    } catch (e) {
      /* egal */
    }
    root.getElementById("heim")?.addEventListener("click", () => {
      history.pushState(null, "", this._config.zurueck);
      window.dispatchEvent(new CustomEvent("location-changed"));
    });
    root.getElementById("tagebuchknopf").addEventListener("click", () => this._zeigeTagebuch());
    const tbAusLink = () => {
      if (location.hash === "#tagebuch" && this._daten) {
        history.replaceState(null, "", location.pathname);
        this._zeigeTagebuch();
      }
    };
    window.addEventListener("location-changed", () => setTimeout(tbAusLink, 300));
    this._tbAusLink = tbAusLink;
    root.getElementById("qualknopf").addEventListener("click", () => this._zeigeQualitaet());
    this._suche = "";
    this._ortSuche = "";
    const schmal = () => (this.getBoundingClientRect().width || window.innerWidth) < 800;
    let zu = schmal();
    try {
      const gespeichert = localStorage.getItem("langlauf_bedien_zu");
      if (gespeichert !== null) zu = gespeichert === "1";
    } catch (e) {
      /* egal */
    }
    const klappeSetzen = (z) => {
      root.getElementById("bedien").classList.toggle("zu", z);
      const aktiv = this._suche || this._filterAktiv?.();
      root.getElementById("klappe").textContent = z ? `🔍 Suche & Filter ▸${aktiv ? " •" : ""}` : "🔍 Suche & Filter ▾";
      if (this._karte) setTimeout(() => this._karte.invalidateSize(), 60);
    };
    this._klappeSetzen = () => klappeSetzen(root.getElementById("bedien").classList.contains("zu"));
    klappeSetzen(zu);
    root.getElementById("klappe").addEventListener("click", () => {
      const z = !root.getElementById("bedien").classList.contains("zu");
      klappeSetzen(z);
      try {
        localStorage.setItem("langlauf_bedien_zu", z ? "1" : "0");
      } catch (e) {
        /* egal */
      }
    });
    root.getElementById("suche").addEventListener("input", (e) => {
      const text = e.target.value; // sofort lesen: nach dem Ereignis zeigt e.target auf die Karte selbst
      clearTimeout(this._sucheTimer);
      this._sucheTimer = setTimeout(() => this._sucheGeaendert(text), 180);
    });
    this._filterZeichnen();
    try {
      this._L = await ladeLeaflet();
      this._karteAnlegen();
      await this._ladeDaten();
      this._ladeGeometrie();
      this._timer = setInterval(() => this._ladeDaten(), 5 * 60 * 1000);
    } catch (e) {
      root.getElementById("seite").innerHTML = `<div class="fehler">Fehler: ${esc(e.message || e)}</div>`;
    }
  }

  _karteAnlegen() {
    const L = this._L;
    const el = this._root.getElementById("karte");
    this._karte = L.map(el, { zoomControl: true }).setView([47.65, 10.35], 9);
    // Linien auf Canvas (schnell), Punkte als SVG in einer eigenen Ebene darüber (klickbar)
    this._karte.createPane("loipenpunkte").style.zIndex = 650;
    this._linienRenderer = L.canvas({ padding: 0.3, tolerance: 4 });
    this._punktRenderer = L.svg({ pane: "loipenpunkte" });
    this._grundkarten = grundkarten(L);
    let basis = "Luftbild";
    try {
      basis = localStorage.getItem("langlauf_karte_basis") || basis;
    } catch (e) {
      /* egal */
    }
    (this._grundkarten[basis] || this._grundkarten.Luftbild).addTo(this._karte);
    this._karte.attributionControl.setPrefix(false);
    this._karte.attributionControl.addAttribution("Loipendaten: siehe Status-Seite");
    L.control.layers(this._grundkarten, { "Pisten & Loipen (OpenSnowMap)": pistenEbene(L) }, { position: "topright", collapsed: true }).addTo(this._karte);
    this._karte.on("baselayerchange", (e) => {
      try {
        localStorage.setItem("langlauf_karte_basis", e.name);
      } catch (err) {
        /* egal */
      }
    });
    this._wegeEbene = L.layerGroup().addTo(this._karte);
    this._punktEbene = L.layerGroup().addTo(this._karte);
    this._hervorEbene = L.layerGroup().addTo(this._karte);
    const legende = L.control({ position: "bottomleft" });
    legende.onAdd = () => {
      const d = L.DomUtil.create("div", "legende");
      L.DomEvent.disableClickPropagation(d);
      let lzu = (this.getBoundingClientRect().width || window.innerWidth) < 800;
      try {
        const g = localStorage.getItem("langlauf_legende_zu");
        if (g !== null) lzu = g === "1";
      } catch (e) {
        /* egal */
      }
      d.classList.toggle("zu", lzu);
      d.innerHTML = `<div class="lknopf">ℹ️ Legende</div><div class="inhalt-l">
        <div><i style="border-color:${FARBE.skating_gespurt}"></i>Skating gespurt</div>
        <div><i style="border-color:${FARBE.nur_klassisch}"></i>Nur klassisch gespurt</div>
        <div><i style="border-color:${FARBE.nicht_gespurt}"></i>Nicht gespurt</div>
        <div><i style="border-color:${FARBE.unbekannt}"></i>Unbekannt / veraltet</div>
        <div><i style="border-color:#555;border-top-style:dashed"></i>Strecke nur klassisch</div>
        <div><i style="border-color:#555;border-top-width:6px"></i>offizieller Verlauf (Betreiber)</div>
        <div><s style="background:#555;border:2px solid #fff;box-shadow:0 0 0 1px #555"></s>Startpunkt bekannt</div>
        <div><s style="background:#555;border:2px dashed #fff;box-shadow:0 0 0 1px #555"></s>Start ungefähr (Ortsteil)</div>
        <div><s style="background:#fff;border:2px dashed #555"></s>Start ungefähr (Ortsmitte)</div></div>`;
      d.querySelector(".lknopf").addEventListener("click", () => {
        d.classList.toggle("zu");
        try {
          localStorage.setItem("langlauf_legende_zu", d.classList.contains("zu") ? "1" : "0");
        } catch (e) {
          /* egal */
        }
      });
      return d;
    };
    legende.addTo(this._karte);
    // Vollbild: Karte füllt den ganzen Bildschirm, gleicher Knopf zurück
    const voll = L.control({ position: "topleft" });
    voll.onAdd = () => {
      const b = L.DomUtil.create("div", "vollknopf");
      b.title = "Karte im Vollbild";
      b.textContent = "⛶";
      L.DomEvent.disableClickPropagation(b);
      b.addEventListener("click", () => this._vollbild(b));
      return b;
    };
    voll.addTo(this._karte);
    const drei = L.control({ position: "topright" });
    drei.onAdd = () => {
      const b = L.DomUtil.create("div", "knopf3d");
      b.title = "3D-Winterkarte mit Relief";
      b.textContent = "🏔 3D";
      L.DomEvent.disableClickPropagation(b);
      b.addEventListener("click", () => this._dreiD(true));
      return b;
    };
    drei.addTo(this._karte);
    try {
      if (localStorage.getItem("langlauf_3d") === "1" && localStorage.getItem("langlauf_3d_geht_nicht") !== "1") setTimeout(() => this._dreiD(true), 500);
    } catch (e) {
      /* egal */
    }
    this._escHandler = (e) => {
      if (e.key === "Escape" && this._root.querySelector("ha-card.vollbild")) this._vollbild(null, false);
    };
    window.addEventListener("keydown", this._escHandler);
    new ResizeObserver(() => this._karte && this._karte.invalidateSize()).observe(el);
    new ResizeObserver(() => this._3d?.map?.resize()).observe(this._root.getElementById("karte3d"));
  }

  async _ladeDaten() {
    try {
      this._daten = await this._hass.callApi("GET", "langlauf_allgaeu/daten");
      this._loipen = {};
      for (const l of this._daten.loipen || []) this._loipen[l.id] = l;
      this._standZeigen();
      this._filterZeichnen();
      this._zeichnen();
      this._tbAusLink?.();
      if (this._daten.laeuft && !this._nachlade) {
        this._nachlade = setTimeout(() => {
          this._nachlade = null;
          this._ladeDaten();
        }, 20000);
      }
    } catch (e) {
      this._root.getElementById("seite").innerHTML = `<div class="fehler">Daten nicht abrufbar: ${esc(e.message || e.body?.message || e)}</div>`;
    }
  }

  async _ladeGeometrie() {
    try {
      this._geometrie = await this._hass.callApi("GET", "langlauf_allgaeu/geometrie");
      this._zeichneWege();
      this._standZeigen();
      this._filterZeichnen();
      if (this._filter.pruefen) this._zeichnen();
    } catch (e) {
      /* Geometrie ist optional */
    }
  }

  async _abrufen() {
    await this._hass.callService("langlauf_allgaeu", "aktualisieren", {});
    this._root.getElementById("stand").textContent = "Abruf gestartet – dauert ca. 2–3 Minuten …";
    setTimeout(() => this._ladeDaten(), 4000);
  }

  _standZeigen() {
    const d = this._daten;
    if (!d) return;
    const q = d.quellen?.loipen_allgaeu || {};
    const meldungen = Object.values(d.gebiete).map((g) => g.meldung?.gemeldet_am).filter(Boolean).sort();
    const teile = [
      d.laeuft ? "⏳ Abruf läuft …" : `Abruf: ${datumText(q.letzter_erfolg)}`,
      `neueste Meldung: ${meldungen.length ? datumText(meldungen[meldungen.length - 1]) : "–"}`,
    ];
    const ungefaehr = (d.loipen || []).filter((l) => l.genau === "ortsmitte").length;
    if (ungefaehr) teile.push(`${ungefaehr} Startpunkte noch ungefähr`);
    if (q.fehler) teile.push(`⚠️ ${q.fehler}`);
    for (const [k, name] of [["loipenportal", "Loipenportal"], ["allgaeu_de", "allgaeu.de"], ["intermaps", "Hörnerdörfer"]]) {
      if (d.quellen?.[k]?.fehler) teile.push(`⚠️ ${name}: nicht erreichbar`);
    }
    if (!this._geometrie?.wege?.length) teile.push("Streckenverläufe werden geladen …");
    const stand = this._root.getElementById("stand");
    stand.textContent = teile.join(" · ");
    const offen = this._vorschlagsListe().length;
    if (offen) {
      const a = document.createElement("a");
      a.href = "#";
      a.style.marginLeft = "6px";
      a.textContent = `· 🧭 ${offen} Verlauf-Vorschläge prüfen`;
      a.addEventListener("click", (e) => {
        e.preventDefault();
        this._naechsterVorschlag(null);
      });
      stand.appendChild(a);
    }
  }

  _hatVerlauf(l) {
    return !!(l.osm_abschnitte || (this._geometrie?.wege || []).some((w) => w.lp === l.id));
  }

  // Loipen mit offenem Vorschlag, nächstgelegene zu Hause zuerst
  _vorschlagsListe() {
    const h = this._daten?.heim;
    const d = (l) => (h && l.lat != null ? Math.hypot((l.lat - h.lat) * 111, (l.lon - h.lon) * 75) : 999);
    return (this._daten?.loipen || []).filter((l) => l.verlauf_vorschlag && !this._hatVerlauf(l)).sort((a, b) => d(a) - d(b));
  }

  _naechsterVorschlag(nachLid) {
    const liste = this._vorschlagsListe();
    if (!liste.length) {
      this._zeigeListe();
      return;
    }
    const i = nachLid ? liste.findIndex((l) => l.id === nachLid) : -1;
    const naechste = liste[(i + 1) % liste.length];
    this._vorschlagModus = true;
    this._zeigeLoipe(naechste.id, true);
  }

  // ------------------------------------------------------------ Datenqualität
  _zeigeQualitaet(liste) {
    this._spurEdit?.();
    this._ansicht = { art: "qualitaet", liste };
    this._hervorheben(null);
    const L = this._daten.loipen || [];
    const wege = this._geometrie?.wege || [];
    const quelleJe = {};
    for (const w of wege) if (w.lp) (quelleJe[w.lp] = quelleJe[w.lp] || new Set()).add(w.q || "osm");
    const verlaufArt = (l) => {
      const q = quelleJe[l.id];
      if (!q) return "keiner";
      if (q.has("eigene")) return "eigene Spur";
      if (q.has("loipenportal") || q.has("allgaeu_de") || q.has("outdooractive") || q.has("eberl")) return "offiziell";
      if (q.has("outdooractive_community")) return "Community";
      return "OpenStreetMap";
    };
    const frisch = (l) => (l.meldungen || []).some((m) => m.alter_h != null && m.alter_h <= 7 * 24);
    const zaehle = (f) => L.filter(f).length;
    const pz = (n) => `${Math.round((n / Math.max(1, L.length)) * 100)} %`;
    const zeile = (titel, n, art) => `<tr class="${art ? "klick" : ""}" ${art ? `data-qliste="${art}"` : ""}><td>${titel}</td><td style="text-align:right">${n}</td><td style="text-align:right">${pz(n)}</td><td>${art ? "▸" : ""}</td></tr>`;
    const va = {};
    for (const l of L) va[verlaufArt(l)] = (va[verlaufArt(l)] || 0) + 1;
    const LISTEN = {
      ohne_verlauf: ["Loipen ohne Verlauf", (l) => verlaufArt(l) === "keiner"],
      start_ungefaehr: ["Start nur ungefähr", (l) => ["ortsmitte", "ortsteil"].includes(l.genau)],
      ohne_text: ["Ohne Beschreibung", (l) => !l.info_quelle && !l.beschreibung && !l.eigene_notiz],
      ohne_meldung: ["Ohne Meldung der letzten 7 Tage", (l) => !frisch(l)],
      vorschlag: ["Verlauf-Vorschlag zu prüfen", (l) => this._zuPruefen(l)],
    };
    const gebiete = Object.entries(this._daten.gebiete).map(([k, g]) => {
      const gl = L.filter((l) => l.gebiet === k);
      return { k, g, n: gl.length, verlauf: gl.filter((l) => verlaufArt(l) !== "keiner").length, start: gl.filter((l) => !["ortsmitte", "ortsteil"].includes(l.genau)).length };
    }).filter((x) => x.n).sort((a, b) => a.verlauf / a.n - b.verlauf / b.n || b.n - a.n);
    const el = this._root.getElementById("seite");
    const aus = liste && LISTEN[liste];
    el.innerHTML = `<div class="detail">
      <h2><a href="#" id="zurueck" style="text-decoration:none">◀</a> 📊 Datenqualität</h2>
      ${aus ? `<h3 style="font-size:.95em;margin:8px 0 4px"><a href="#" id="qzurueck">◀ Übersicht</a> · ${esc(aus[0])} (${zaehle(aus[1])})</h3>
        <table>${L.filter(aus[1]).sort((a, b) => (fahrMin(a) ?? 999) - (fahrMin(b) ?? 999)).map((l) => `<tr class="klick" data-loipe="${esc(l.id)}"><td>${esc(l.titel)}<div class="klein">${fahrText(l)}</div></td></tr>`).join("")}</table>` : `
      <div class="klein">${L.length} Loipen in ${gebiete.length} Gebieten. Antippen öffnet die Liste.</div>
      <table style="margin-top:6px">
        <tr><th>Verlauf</th><th style="text-align:right">Loipen</th><th style="text-align:right">Anteil</th><th></th></tr>
        ${["eigene Spur", "offiziell", "Community", "OpenStreetMap"].map((k) => zeile(k, va[k] || 0)).join("")}
        ${zeile("kein Verlauf", va.keiner || 0, "ohne_verlauf")}
        <tr><th colspan="4">Weitere Angaben</th></tr>
        ${zeile("Startpunkt genau", zaehle((l) => !["ortsmitte", "ortsteil"].includes(l.genau)))}
        ${zeile("Start nur ungefähr", zaehle(LISTEN.start_ungefaehr[1]), "start_ungefaehr")}
        ${zeile("mit Beschreibung", zaehle((l) => l.info_quelle || l.beschreibung || l.eigene_notiz))}
        ${zeile("ohne Beschreibung", zaehle(LISTEN.ohne_text[1]), "ohne_text")}
        ${zeile("mit Geländeprofil", zaehle((l) => l.hoehe?.stufe))}
        ${zeile("mit Sonne/Schatten", zaehle((l) => l.sonne?.stufe))}
        ${zeile("mit Fahrzeit", zaehle((l) => l.fahrzeit_min != null))}
        ${zeile("Meldung der letzten 7 Tage", zaehle(frisch))}
        ${zeile("ohne aktuelle Meldung", zaehle(LISTEN.ohne_meldung[1]), "ohne_meldung")}
        ${zeile("Verlauf-Vorschlag offen", zaehle(LISTEN.vorschlag[1]), "vorschlag")}
      </table>
      <h3 style="font-size:.95em;margin:12px 0 4px">Je Gebiet (Lücken zuerst)</h3>
      <table><tr><th>Gebiet</th><th>Verlauf</th><th>Start genau</th><th>📷</th><th>💶</th></tr>
        ${gebiete.map((x) => `<tr class="klick" data-qgebiet="${esc(x.k)}"><td>${esc(x.g.name)}</td><td>${x.verlauf}/${x.n}</td><td>${x.start}/${x.n}</td><td>${(x.g.webcams || []).length ? "✓" : "–"}</td><td>${x.g.praktisch?.gebuehr ? "✓" : "–"}</td></tr>`).join("")}</table>
      <div class="hinweis">📷 = Webcam verlinkt · 💶 = Angabe zur Loipengebühr vorhanden. „Offiziell“ = Verlauf von Betreiber, Gemeinde oder Tourismus (Loipenportal, allgaeu.de, Outdooractive).</div>`}
    </div>`;
    el.querySelector("#zurueck").addEventListener("click", (ev) => {
      ev.preventDefault();
      this._zeigeListe();
    });
    el.querySelector("#qzurueck")?.addEventListener("click", (ev) => {
      ev.preventDefault();
      this._zeigeQualitaet();
    });
    el.querySelectorAll("[data-qliste]").forEach((z) => z.addEventListener("click", () => this._zeigeQualitaet(z.dataset.qliste)));
    el.querySelectorAll("[data-qgebiet]").forEach((z) => z.addEventListener("click", () => this._zeigeGebiet(z.dataset.qgebiet, true)));
    el.querySelectorAll("[data-loipe]").forEach((z) => z.addEventListener("click", () => this._zeigeLoipe(z.dataset.loipe, true)));
  }

  // ------------------------------------------------------------ Tagebuch
  async _zeigeTagebuch(saison) {
    this._spurEdit?.();
    this._ansicht = { art: "tagebuch" };
    this._hervorheben(null);
    const el = this._root.getElementById("seite");
    el.innerHTML = `<div class="leer">Lade Tagebuch …</div>`;
    let tb;
    try {
      tb = await this._hass.callApi("GET", "langlauf_allgaeu/tagebuch");
    } catch (e) {
      el.innerHTML = `<div class="fehler">${esc(e?.body?.message || e.message || e)}</div>`;
      return;
    }
    this._tb = tb;
    const saisons = Object.keys(tb.statistik).sort().reverse();
    const s = saison && tb.statistik[saison] ? saison : saisons[0];
    const st = s ? tb.statistik[s] : {};
    const std = (m) => `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")} h`;
    const kmT = (v) => (v == null ? "–" : `${Number(v).toLocaleString("de-DE", { maximumFractionDigits: 1 })} km`);
    const datum = (d) => (d ? d.slice(0, 10).split("-").reverse().join(".") : "ohne Datum");
    const SICHER = { "eigene Spur": "📍", sicher: "✅", vermutlich: "❔", "von Hand": "✋", unbekannt: "·" };
    const eintraege = tb.eintraege.filter((e) => !s || (e.saison || "ohne Datum") === s);
    const loipenOpt = Object.values(this._loipen).sort((a, b) => a.titel.localeCompare(b.titel, "de"));
    el.innerHTML = `<div class="detail">
      <h2><a href="#" id="zurueck" style="text-decoration:none">◀</a> 📒 Langlauf-Tagebuch</h2>
      ${saisons.length ? `<div>Saison <select id="saison">${saisons.map((x) => `<option ${x === s ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div>` : ""}
      <div style="display:flex;gap:8px;flex-wrap:wrap;margin:8px 0">${Object.entries(st).map(([p, z]) => `
        <div style="flex:1;min-width:140px;padding:8px;border-radius:8px;background:var(--secondary-background-color)">
          <b>${esc(p)}</b>
          <div style="font-size:1.4em;font-weight:600">${kmT(z.km)}</div>
          <div class="klein">${z.anzahl} Einheiten · ${std(z.minuten)} · ${z.hm} Hm<br>${z.verschiedene_loipen} verschiedene Loipen${z.top?.length ? `<br>Am häufigsten: ${esc(this._loipen[z.top[0][0]]?.titel || z.top[0][0])} (${z.top[0][1]}×)` : ""}</div>
        </div>`).join("") || `<div class="klein">Noch keine Einträge. Lade unten eure GPX-Aufzeichnungen hoch.</div>`}</div>
      <div style="padding:8px;margin-bottom:8px;border:1px solid var(--divider-color);border-radius:8px">
        <b>⌚ Uhren</b>
        ${tb.konten?.length
          ? `<div class="klein">Verbunden über intervals.icu: ${esc(tb.konten.join(", "))} · nur Langlauf-Aktivitäten, stündlich${tb.sync?.letzter_versuch ? ` · letzter Abgleich ${esc(datumText(tb.sync.letzter_versuch))}` : ""}${tb.sync?.fehler ? `<br>⚠️ ${esc(tb.sync.fehler)}` : ""}</div>
             <button id="tbsync" style="margin-top:4px">⟳ Jetzt abgleichen</button>`
          : `<div class="klein">Noch keine Uhr verbunden. Einrichten unter Einstellungen → Geräte & Dienste → Langlauf Allgäu → Konfigurieren → „Konto hinzufügen“ (kostenloses intervals.icu-Konto mit verbundener Suunto- bzw. Garmin-Uhr).</div>`}
      </div>
      ${tb.pruefen?.length ? `<div style="padding:8px;margin-bottom:8px;border:1px solid #ff6d00;border-radius:8px">
        <b>⌚ Zu prüfen: War das Langlauf?</b>
        ${tb.pruefen.map((p) => `<div style="display:flex;gap:6px;align-items:center;margin-top:6px">
          <div style="flex:1">${esc(p.datum ? p.datum.split("-").reverse().join(".") : "")} · ${esc(p.konto)} · ${String(p.km).replace(".", ",")} km<div class="klein">„${esc(p.name || "")}“ – Typ ${esc(p.typ || "?")}</div></div>
          <button data-pja="${esc(p.schluessel)}">Ja</button><button data-pnein="${esc(p.schluessel)}">Nein</button></div>`).join("")}
      </div>` : ""}
      <div style="padding:8px;border:1px solid var(--divider-color);border-radius:8px">
        <b>➕ Aktivität eintragen</b>
        <div class="klein">GPX aus Garmin Connect oder der Suunto-App; mehrere Dateien auf einmal gehen auch. Ändert keine Loipe – zählt nur fürs Tagebuch.</div>
        <div style="margin:6px 0">Wer war laufen? ${(this._config.laeufer || []).map((n) => `<label style="margin-left:8px"><input type="checkbox" class="tbl" value="${esc(n)}"> ${esc(n)}</label>`).join("")}</div>
        <button id="tbwahl">📤 GPX-Datei(en) wählen</button>
        <input type="file" id="tbdatei" multiple accept=".gpx,application/gpx+xml,application/xml,text/xml" style="display:none">
        <div id="tbvorschau"></div>
      </div>
      <h3 style="font-size:.95em;margin:12px 0 4px">Einträge${s ? ` ${esc(s)}` : ""} (${eintraege.length})</h3>
      <table>${eintraege.map((e) => `<tr class="klick" data-eintrag="${esc(e.id)}">
          <td>${datum(e.datum)}<div class="klein">${esc((e.laeufer || []).join(" & ") || "ohne Namen")}</div></td>
          <td>${kmT(e.km)}<div class="klein">${e.dauer_min != null ? std(e.dauer_min) : ""}${e.hm_auf != null ? ` · ${e.hm_auf} Hm` : ""}</div></td>
          <td>${SICHER[e.sicherheit] || ""} ${e.loipe_titel ? esc(e.loipe_titel) : `<span class="klein">Loipe unbekannt</span>`}<div class="klein">${esc(e.sicherheit || "")}${e.quelle === "spur" ? " · aus Spur-Upload" : e.quelle === "uhr" ? " · ⌚ automatisch" : ""}</div></td>
          <td style="white-space:nowrap">${e.loipe && e.quelle !== "spur" ? `<button data-tbspur="${esc(e.id)}" title="${e.als_spur ? "Schon als Loipenspur übernommen – erneut übernehmen" : "Als Spur dieser Loipe übernehmen"}">${e.als_spur ? "📍✓" : "📍"}</button>` : ""}<button data-tbedit="${esc(e.id)}" title="Loipe ändern">✏️</button><button data-tbweg="${esc(e.id)}" title="Eintrag löschen">🗑</button></td></tr>
          <tr id="edit-${esc(e.id)}" style="display:none"><td colspan="4"><select data-tbloipe="${esc(e.id)}" style="max-width:100%"><option value="">– keine / unbekannt –</option>${loipenOpt.map((l) => `<option value="${esc(l.id)}" ${l.id === e.loipe ? "selected" : ""}>${esc(l.titel)}</option>`).join("")}</select></td></tr>`).join("")}</table>
      <div class="hinweis">📍 eigene Spur · ✅ sicher erkannt (Großteil der Strecke auf der Loipe) · ❔ vermutlich · ✋ von Hand · Für Kilometer und Stunden zählt jede Aktivität, egal ob eine Loipe erkannt wurde.</div>
    </div>`;
    el.querySelector("#zurueck").addEventListener("click", (ev) => {
      ev.preventDefault();
      this._zeigeListe();
    });
    el.querySelector("#saison")?.addEventListener("change", (ev) => this._zeigeTagebuch(ev.target.value));
    el.querySelector("#tbwahl").addEventListener("click", () => el.querySelector("#tbdatei").click());
    const pruefen = async (schluessel, ja) => {
      await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", { aktion: "pruefen", schluessel, ja });
      this._zeigeTagebuch(s);
    };
    el.querySelectorAll("[data-pja]").forEach((b) => b.addEventListener("click", () => pruefen(b.dataset.pja, true)));
    el.querySelectorAll("[data-pnein]").forEach((b) => b.addEventListener("click", () => pruefen(b.dataset.pnein, false)));
    el.querySelector("#tbsync")?.addEventListener("click", async (ev) => {
      ev.target.disabled = true;
      ev.target.textContent = "Gleiche ab …";
      try {
        const r = await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", { aktion: "sync" });
        alert(r.fehler?.length ? `Fehler: ${r.fehler.join("; ")}` : `${r.neu} neue Langlauf-Aktivität(en) übernommen.`);
      } finally {
        this._zeigeTagebuch(s);
      }
    });
    el.querySelector("#tbdatei").addEventListener("change", (ev) => this._tbDateien([...ev.target.files]));
    el.querySelectorAll("[data-eintrag]").forEach((z) => z.addEventListener("click", (ev) => {
      if (ev.target.closest("button")) return;
      this._tbZeigen(z.dataset.eintrag);
    }));
    el.querySelectorAll("[data-tbedit]").forEach((b) => b.addEventListener("click", () => {
      const r = el.querySelector(`#edit-${CSS.escape(b.dataset.tbedit)}`);
      r.style.display = r.style.display === "none" ? "" : "none";
    }));
    el.querySelectorAll("[data-tbloipe]").forEach((sel) => sel.addEventListener("change", async () => {
      await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", { aktion: "aendern", id: sel.dataset.tbloipe, loipe: sel.value || null });
      this._zeigeTagebuch(s);
    }));
    el.querySelectorAll("[data-tbspur]").forEach((b) => b.addEventListener("click", async () => {
      const eid = b.dataset.tbspur;
      const e = eintraege.find((x) => x.id === eid);
      b.disabled = true;
      b.textContent = "…";
      const box = el.querySelector("#tbvorschau");
      try {
        const v = await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", { aktion: "als_spur", id: eid, vorschau: true });
        this._spurEditor(eid, v, e, box, s);
      } catch (err) {
        box.innerHTML = `<div class="warn">${esc(err?.body?.message || err.message || err)}</div>`;
      }
      b.disabled = false;
      b.textContent = e?.als_spur ? "📍✓" : "📍";
    }));
    el.querySelectorAll("[data-tbweg]").forEach((b) => b.addEventListener("click", async () => {
      if (!confirm("Diesen Tagebuch-Eintrag löschen?")) return;
      await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", { aktion: "loeschen", id: b.dataset.tbweg });
      this._zeigeTagebuch(s);
    }));
  }

  async _tbZeigen(eid) {
    const r = await this._hass.callApi("GET", `langlauf_allgaeu/tagebuch?spur=${encodeURIComponent(eid)}`);
    this._hervorEbene.clearLayers();
    if (!r.c?.length) return;
    const poly = this._L.polyline(r.c, { renderer: this._linienRenderer, color: "#8e24aa", weight: 5, opacity: 0.9, interactive: false }).addTo(this._hervorEbene);
    this._karte.fitBounds(poly.getBounds(), { maxZoom: 15, padding: [30, 30] });
  }

  // ------------------------------------------------ Spur-Editor (Vorschlag aus Tagebuch-Eintrag)
  _spurEditor(eid, v, eintrag, box, saison) {
    const L = this._L, karte = this._karte;
    const m = (a, b) => {
      const k = Math.cos((a[0] * Math.PI) / 180);
      return Math.hypot((a[0] - b[0]) * 111320, (a[1] - b[1]) * 111320 * k);
    };
    const naechst = (linie, p) => {
      let bi = 0, bd = Infinity;
      linie.forEach((q, i) => {
        const d = m(q, p);
        if (d < bd) (bd = d), (bi = i);
      });
      return [bi, bd];
    };
    const laenge = (linie) => linie.reduce((s_, p, i) => (i ? s_ + m(linie[i - 1], p) : 0), 0);
    const geschlossen = (r) => r.length > 3 && m(r[0], r[r.length - 1]) < 60;
    const drehen = (r, i) => (geschlossen(r) ? [...r.slice(i, -1), ...r.slice(0, i), r[i]] : r);
    // auf ~5 m verdichten, damit Tipps genau dort greifen, wo getippt wurde
    const dicht = (linie) => {
      const erg = [];
      for (let i = 0; i < linie.length; i++) {
        if (i) {
          const a = linie[i - 1], b = linie[i], n = Math.floor(m(a, b) / 5);
          for (let k = 1; k < n; k++) erg.push([a[0] + ((b[0] - a[0]) * k) / n, a[1] + ((b[1] - a[1]) * k) / n]);
        }
        erg.push([linie[i][0], linie[i][1]]);
      }
      return erg;
    };
    const aufz = dicht((v.gesamt_c || []).map((p) => [p[0], p[1]]));
    const aufzKum = aufz.map(() => 0);
    for (let i = 1; i < aufz.length; i++) aufzKum[i] = aufzKum[i - 1] + m(aufz[i - 1], aufz[i]);
    // alle Stellen der Aufzeichnung nahe einem Tipp – aus allen übereinanderliegenden Durchgängen
    const nahe = (p, radius = 30) => {
      const erg = [];
      aufz.forEach((q, i) => {
        if (m(q, p) <= radius) erg.push(i);
      });
      if (!erg.length) erg.push(naechst(aufz, p)[0]);
      return erg;
    };
    // kürzestes Stück der Aufzeichnung, das beide Tipp-Stellen verbindet
    const kuerzestesStueck = (pA, pB) => {
      const A = nahe(pA), B = nahe(pB);
      const luft = m(pA, pB);
      let best = null;
      for (const i of A) for (const j of B) {
        const d = Math.abs(aufzKum[j] - aufzKum[i]);
        if (d < Math.max(10, luft * 0.8)) continue; // derselbe Punkt bzw. zu kurz
        if (!best || d < best.d) best = { i, j, d };
      }
      return best;
    };
    let route = dicht(v.c.map((p) => [p[0], p[1]]));
    const verlauf = [];
    let modus = null, ersterKlick = null, geaendert = false;
    const ebene = this._hervorEbene;

    const zeichnen = () => {
      ebene.clearLayers();
      if (aufz.length) L.polyline(aufz, { renderer: this._linienRenderer, color: "#8e24aa", weight: modus === "plus" ? 5 : 3, opacity: modus === "plus" ? 0.8 : 0.45, dashArray: "4 6", interactive: false }).addTo(ebene);
      L.polyline(route, { renderer: this._linienRenderer, color: "#3e2723", weight: 9, opacity: 0.85, interactive: false }).addTo(ebene);
      L.polyline(route, { renderer: this._linienRenderer, color: modus === "minus" ? "#ff8f00" : "#ffd600", weight: 5, opacity: 1, interactive: false }).addTo(ebene);
      if (ersterKlick) L.circleMarker(ersterKlick.p, { radius: 7, color: "#3e2723", weight: 2, fillColor: "#ffffff", fillOpacity: 1 }).addTo(ebene);
      const start = L.marker(route[0], {
        draggable: true,
        icon: L.divIcon({ className: "", html: `<div style="width:20px;height:20px;border-radius:50%;background:#ffd600;border:3px solid #3e2723;box-shadow:0 1px 4px rgba(0,0,0,.5)"></div>`, iconSize: [26, 26], iconAnchor: [13, 13] }),
      }).bindTooltip("Startpunkt – zum Verschieben ziehen").addTo(ebene);
      start.on("dragend", () => {
        const ll = start.getLatLng();
        const [i] = naechst(route, [ll.lat, ll.lng]);
        verlauf.push(route);
        route = geschlossen(route) ? drehen(route, i) : route.slice(i);
        geaendert = true;
        zeichnen();
        info();
      });
    };
    const info = (meldung) => {
      const km = (laenge(route) / 1000).toFixed(2).replace(".", ",");
      box.querySelector("#spinfo").innerHTML = `${km} km${geschlossen(route) ? " · Runde" : " · Strecke"}${geaendert ? " · <b>von Hand bearbeitet</b>" : v.runden > 1 ? ` · aus ${v.runden} Runden` : ""}`;
      box.querySelector("#spmeld").innerHTML = meldung ? esc(meldung) : modus === "plus"
        ? (ersterKlick ? "Jetzt das Ende des Stücks auf der lila Aufzeichnung antippen." : "Anfang des Stücks auf der lila Aufzeichnung antippen.")
        : modus === "minus" ? (ersterKlick ? "Jetzt das Ende des zu entfernenden Stücks auf der Route antippen." : "Anfang des zu entfernenden Stücks auf der goldenen Route antippen.") : "";
      box.querySelector("#spzurueck").disabled = !verlauf.length;
      box.querySelectorAll("[data-spmodus]").forEach((k) => k.classList.toggle("aktiv", k.dataset.spmodus === modus));
    };
    // kürzeren Bogen zwischen i und j (Indizes in route) liefern: [von, bis] in einer gedrehten Kopie
    const bogen = (r, i, j) => {
      if (!geschlossen(r)) return { r, a: Math.min(i, j), b: Math.max(i, j) };
      const g = drehen(r, i);
      const n = r.length - 1;
      const jj = (j - i + n) % n;
      const vorne = laenge(g.slice(0, jj + 1)), hinten = laenge(g) - vorne;
      return vorne <= hinten ? { r: g, a: 0, b: jj } : { r: drehen(r, j), a: 0, b: (i - j + n) % n };
    };
    const klick = (ev) => {
      const p = [ev.latlng.lat, ev.latlng.lng];
      if (modus === "plus") {
        const [ia, da] = naechst(aufz, p);
        if (da > 40) return info("Bitte direkt auf die lila Aufzeichnung tippen.");
        if (!ersterKlick) {
          ersterKlick = { i: ia, p: aufz[ia], tipp: p };
          zeichnen();
          return info();
        }
        const paar = kuerzestesStueck(ersterKlick.tipp, p);
        ersterKlick = null;
        if (!paar) return (zeichnen(), info("Das Stück ist zu kurz."));
        const i0 = paar.i, i1 = paar.j;
        let stueck = aufz.slice(Math.min(i0, i1), Math.max(i0, i1) + 1);
        if (i1 < i0) stueck = stueck.reverse(); // in Tipp-Richtung
        const [ra, dA] = naechst(route, stueck[0]);
        const [rb, dB] = naechst(route, stueck[stueck.length - 1]);
        const NAH = 50; // Durchgänge streuen um die Route, Tipps dürfen daneben liegen
        verlauf.push(route);
        if (dA <= NAH && dB <= NAH) {
          if (ra === rb || m(route[ra], route[rb]) < 25) {
            // Schleife: an der Stelle einfügen
            route = [...route.slice(0, ra + 1), ...stueck, ...route.slice(ra + 1)];
          } else {
            // Verbindung zwischen zwei Stellen der Route: nachfragen, wie sie gemeint ist
            verlauf.pop();
            const vorher = route;
            const vorschau = L.polyline(stueck, { renderer: this._linienRenderer, color: "#00b0ff", weight: 6, opacity: 0.95, interactive: false }).addTo(ebene);
            const meld = box.querySelector("#spmeld");
            meld.innerHTML = `Blau = gewähltes Stück (${Math.round(laenge(stueck))} m). Wie ist es gemeint?<br>
              <button id="spersetz">Statt des kürzeren Bogens</button> <button id="spabst">Zusätzlich (hin und zurück)</button> <button id="spweg">Verwerfen</button>`;
            const fertig = () => {
              vorschau.remove();
              zeichnen();
              info();
            };
            meld.querySelector("#spersetz").addEventListener("click", () => {
              verlauf.push(vorher);
              const { r, a, b } = bogen(vorher, ra, rb);
              const s2 = m(stueck[0], r[a]) <= m(stueck[0], r[b]) ? stueck : [...stueck].reverse();
              route = [...r.slice(0, a + 1), ...s2, ...r.slice(b)];
              geaendert = true;
              fertig();
            });
            meld.querySelector("#spabst").addEventListener("click", () => {
              verlauf.push(vorher);
              const s2 = m(stueck[0], vorher[ra]) <= m(stueck[stueck.length - 1], vorher[ra]) ? stueck : [...stueck].reverse();
              route = [...vorher.slice(0, ra + 1), ...s2, ...[...s2].reverse(), ...vorher.slice(ra + 1)];
              geaendert = true;
              fertig();
            });
            meld.querySelector("#spweg").addEventListener("click", fertig);
            return;
          }
        } else if (dA <= NAH || dB <= NAH) {
          // Zustieg: Stück endet auf der Route, Start rückt an das freie Ende
          const s2 = dB <= NAH ? stueck : [...stueck].reverse();
          const [rj] = naechst(route, s2[s2.length - 1]);
          const basis = geschlossen(route) ? drehen(route, rj) : route.slice(rj);
          route = [...s2, ...basis];
        } else {
          verlauf.pop();
          zeichnen();
          return info("Mindestens ein Ende des Stücks muss an der goldenen Route liegen.");
        }
        geaendert = true;
      } else if (modus === "minus") {
        const [ir, dr] = naechst(route, p);
        if (dr > 40) return info("Bitte direkt auf die goldene Route tippen.");
        if (!ersterKlick) {
          ersterKlick = { i: ir, p: route[ir] };
          zeichnen();
          return info();
        }
        const i0 = ersterKlick.i;
        ersterKlick = null;
        if (Math.abs(ir - i0) < 1) return (zeichnen(), info());
        verlauf.push(route);
        const { r, a, b } = bogen(route, i0, ir);
        route = [...r.slice(0, a + 1), ...r.slice(b)];
        geaendert = true;
      } else return;
      zeichnen();
      info();
    };
    const aufraeumen = () => {
      karte.off("click", klick);
      this._spurEdit = null;
    };
    this._spurEdit?.();
    this._spurEdit = aufraeumen;
    karte.on("click", klick);

    this._karteAuf?.();
    zeichnen();
    karte.fitBounds(L.polyline(aufz.length ? aufz : route).getBounds(), { maxZoom: 17, padding: [30, 30] });
    box.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
    box.innerHTML = `<div style="margin-top:8px;padding:8px;border:2px solid #ffd600;border-radius:8px">
      <b>📍 Vorschlag für „${esc(v.loipe_titel || eintrag?.loipe_titel || "die Loipe")}“</b>
      <div id="spinfo"></div>
      <div class="klein">Gold = Route mit Startpunkt (Punkt ziehen zum Verschieben) · lila gestrichelt = ganze Aufzeichnung.</div>
      ${(v.hinweise || []).map((h) => `<div class="klein">• ${esc(h)}</div>`).join("")}
      <div style="margin-top:6px;display:flex;flex-wrap:wrap;gap:4px">
        <button data-spmodus="plus" title="Stück aus der Aufzeichnung zur Route hinzufügen">✏️ Stück hinzufügen</button>
        <button data-spmodus="minus" title="Stück aus der Route entfernen">🧽 Stück entfernen</button>
        <button id="spzurueck" title="Letzten Schritt rückgängig">↶ Zurück</button>
      </div>
      <div id="spmeld" class="klein" style="color:#ff8f00;min-height:1.2em;margin-top:4px"></div>
      <div style="margin-top:6px"><button id="spja">Als Spur übernehmen</button> <button id="spnein">Abbrechen</button></div>
      <style>[data-spmodus].aktiv { background:#ffd600; color:#222; border-color:#3e2723; }</style></div>`;
    box.querySelectorAll("[data-spmodus]").forEach((k) => k.addEventListener("click", () => {
      modus = modus === k.dataset.spmodus ? null : k.dataset.spmodus;
      ersterKlick = null;
      zeichnen();
      info();
    }));
    box.querySelector("#spzurueck").addEventListener("click", () => {
      if (!verlauf.length) return;
      route = verlauf.pop();
      ersterKlick = null;
      geaendert = verlauf.length > 0;
      zeichnen();
      info();
    });
    box.querySelector("#spnein").addEventListener("click", () => {
      aufraeumen();
      this._zeigeTagebuch(saison);
    });
    box.querySelector("#spja").addEventListener("click", async (ev) => {
      ev.target.disabled = true;
      ev.target.textContent = "Übernehme …";
      try {
        await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", geaendert ? { aktion: "als_spur", id: eid, c: route } : { aktion: "als_spur", id: eid });
        aufraeumen();
        await this._ladeDaten?.();
        box.innerHTML = `<div class="klein" style="margin-top:8px">✅ Übernommen – die Route gilt jetzt als Verlauf der Loipe.</div>`;
      } catch (err) {
        ev.target.disabled = false;
        ev.target.textContent = "Als Spur übernehmen";
        info(err?.body?.message || err.message || err);
      }
    });
    info();
  }

  async _tbDateien(dateien) {
    const box = this._root.getElementById("tbvorschau");
    const laeufer = [...this._root.querySelectorAll(".tbl:checked")].map((c) => c.value);
    if (!dateien.length) return;
    if (dateien.length > 1) {
      let ok = 0, dopp = 0, fehl = [];
      for (const [i, d] of dateien.entries()) {
        box.innerHTML = `<div class="klein">Trage ${i + 1} von ${dateien.length} ein …</div>`;
        try {
          const r = await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", { aktion: "speichern", gpx: await d.text(), laeufer, datei: d.name });
          r.doppelt ? dopp++ : ok++;
        } catch (e) {
          fehl.push(`${d.name}: ${e?.body?.message || e.message || e}`);
        }
      }
      alert(`${ok} eingetragen${dopp ? `, ${dopp} waren schon im Tagebuch` : ""}${fehl.length ? `\n\nNicht lesbar:\n${fehl.join("\n")}` : ""}`);
      this._zeigeTagebuch();
      return;
    }
    const d = dateien[0];
    box.innerHTML = `<div class="klein">Werte ${esc(d.name)} aus …</div>`;
    try {
      const text = await d.text();
      const v = await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", { aktion: "vorschau", gpx: text, laeufer });
      this._hervorEbene.clearLayers();
      const poly = this._L.polyline(v.c, { renderer: this._linienRenderer, color: "#8e24aa", weight: 5, opacity: 0.9, interactive: false }).addTo(this._hervorEbene);
      this._karte.fitBounds(poly.getBounds(), { maxZoom: 15, padding: [30, 30] });
      const kand = [...(v.kandidaten || [])];
      if (v.loipe && !kand.some((k) => k.id === v.loipe)) kand.unshift({ id: v.loipe, titel: v.loipe_titel || v.loipe, km_entfernt: 0 });
      const opts = kand.map((k) => `<option value="${esc(k.id)}" ${k.id === v.loipe ? "selected" : ""}>${esc(k.titel)} (${String(k.km_entfernt).replace(".", ",")} km)</option>`).join("");
      box.innerHTML = `<div style="margin-top:8px"><b>${v.datum ? v.datum.split("-").reverse().join(".") : "ohne Datum"}</b> · ${String(v.km).replace(".", ",")} km${v.dauer_min != null ? ` · ${v.dauer_min} min` : ""}${v.hm_auf != null ? ` · ${v.hm_auf} Hm` : ""}
        <div class="klein">${v.loipe ? `Erkannt: ${esc(v.loipe_titel)} (${esc(v.sicherheit)}${v.anteil ? `, ${Math.round(v.anteil * 100)} % der Strecke auf der Loipe` : ", nach Startpunkt"})` : "Keine Loipe erkannt"}</div>
        ${v.doppelt ? `<div class="warn">Diese Aktivität ist schon im Tagebuch.</div>` : ""}
        <div style="margin:6px 0">Loipe: <select id="tbloipe"><option value="">– keine / unbekannt –</option>${opts}</select></div>
        <button id="tbja" ${v.doppelt ? "disabled" : ""}>Ins Tagebuch</button> <button id="tbnein">Abbrechen</button></div>`;
      box.querySelector("#tbnein").addEventListener("click", () => this._zeigeTagebuch());
      box.querySelector("#tbja").addEventListener("click", async () => {
        const gewaehlt = box.querySelector("#tbloipe").value;
        const daten = { aktion: "speichern", gpx: text, laeufer, datei: d.name };
        if (gewaehlt !== (v.loipe || "")) daten.loipe = gewaehlt || null; // nur bei Änderung als „von Hand“
        await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", daten);
        this._zeigeTagebuch();
      });
    } catch (e) {
      box.innerHTML = `<div class="warn">${esc(e?.body?.message || e.message || e)}</div>`;
    }
  }

  // ------------------------------------------------------------ eigene Spur
  _praktischBlock(l, g) {
    const p = g?.praktisch || {};
    const q = l?.info_quelle;
    const kostet = gebuehrPflichtig(g);
    const park = [];
    if (l?.parkgebuehr === true) park.push("gebührenpflichtig (laut allgaeu.de)");
    if (l?.parkgebuehr === false) park.push("kostenlos (laut allgaeu.de)");
    if (q?.parken) park.push(q.parken);
    if (p.parken) park.push(p.parken);
    return `<div style="margin:10px 0">
      <h3 style="font-size:.95em;margin:0 0 4px">Praktisches</h3>
      <div class="raster" style="margin:0">
        <b>💶 Loipengebühr</b><span>${p.gebuehr ? `${kostet ? "⚠️ " : ""}${esc(p.gebuehr)}${p.gebuehr_quelle ? `<div class="klein">Quelle: ${p.gebuehr_url ? `<a href="${esc(p.gebuehr_url)}" target="_blank" rel="noopener noreferrer">${esc(p.gebuehr_quelle)}</a>` : esc(p.gebuehr_quelle)}</div>` : ""}` : `keine Gebühr bekannt <span class="klein">(die meisten Allgäuer Loipen sind frei)</span>`}</span>
        <b>🅿️ Parken</b><span>${park.length ? esc([...new Set(park)].join(" · ")) : "–"}</span>
        <b>🏷️ Wellpass</b><span>${p.wellpass === true ? `✅ gilt hier als Loipenticket${p.wellpass_hinweis ? `<div class="klein">${esc(p.wellpass_hinweis)}${p.wellpass_url ? ` · <a href="${esc(p.wellpass_url)}" target="_blank" rel="noopener noreferrer">Studiosuche</a>` : ""}</div>` : ""}` : `nicht als Partner bekannt`}</span>
      </div>
    </div>`;
  }

  _infoBlock(l) {
    const q = l.info_quelle;
    const namen = [l.titel, l.name, l.kurzname, q?.tour].map((x) => suchText(x).trim());
    const sinnvoll = (t) => t && !namen.includes(suchText(t).trim()) && (t.length >= 30 || /[.!]/.test(t));
    const texte = [sinnvoll(q?.beschreibung) ? q.beschreibung : null, sinnvoll(l.beschreibung) ? l.beschreibung : null].filter(Boolean);
    const text = texte.length ? [...new Set(texte)].join("\n\n") : null;
    return `<div class="info" style="margin:10px 0">
      <h3 style="font-size:.95em;margin:0 0 4px">Über die Loipe</h3>
      <div id="notizanzeige">${l.eigene_notiz
        ? `<div style="white-space:pre-wrap;padding:6px 8px;border-left:3px solid var(--primary-color);background:var(--secondary-background-color);border-radius:0 6px 6px 0">${esc(l.eigene_notiz)}</div>
           <div class="klein" style="margin-top:2px">Eigene Infos · <a href="#" id="notizbearbeiten">bearbeiten</a></div>`
        : `<a href="#" id="notizbearbeiten" class="klein">✏️ Eigene Infos hinzufügen (Parken, Einkehr, Tipps …)</a>`}</div>
      ${text ? `<div style="margin-top:6px;white-space:pre-wrap">${esc(text)}</div>` : ""}
      ${q?.anfahrt || q?.parken ? `<div class="raster" style="margin-top:4px">${q.anfahrt ? `<b>Anfahrt</b><span>${esc(q.anfahrt)}</span>` : ""}${q.parken ? `<b>Parken</b><span>${esc(q.parken)}</span>` : ""}</div>` : ""}
      ${text || q?.anfahrt || q?.parken ? `<div class="klein">Quelle: ${[sinnvoll(q?.beschreibung) || q?.anfahrt || q?.parken ? `<a href="${esc(q.url)}" target="_blank" rel="noopener noreferrer">${esc(q.quelle || "allgaeu.de")}${q.tour ? ` – ${esc(q.tour)}` : ""}</a>${q.autor ? ` (${esc(q.autor)})` : ""}` : null, sinnvoll(l.beschreibung) ? "loipen-allgaeu.de" : null].filter(Boolean).join(", ")}</div>` : ""}
      ${!text && !l.eigene_notiz ? `<div class="klein" style="margin-top:4px">Keine Beschreibung in den Quellen gefunden.</div>` : ""}
    </div>`;
  }

  _notizBearbeiten(l) {
    const box = this._root.getElementById("notizanzeige");
    box.innerHTML = `<textarea id="notiztext" rows="5" maxlength="2000" style="width:100%;box-sizing:border-box;font:inherit;padding:6px;border:1px solid var(--divider-color);border-radius:6px;background:var(--card-background-color);color:var(--primary-text-color)" placeholder="z. B. Parken am Sportplatz kostenlos, Einstieg hinter dem Bauhof, Flutlicht bis 21 Uhr …">${esc(l.eigene_notiz || "")}</textarea>
      <button id="notizja">Speichern</button> <button id="notiznein">Abbrechen</button>`;
    box.querySelector("#notiztext").focus();
    box.querySelector("#notiznein").addEventListener("click", () => this._zeigeLoipe(l.id, false));
    box.querySelector("#notizja").addEventListener("click", async () => {
      await this._hass.callApi("POST", "langlauf_allgaeu/spur", { loipe: l.id, aktion: "notiz", text: box.querySelector("#notiztext").value });
      await this._neuLaden();
      this._zeigeLoipe(l.id, false);
    });
  }

  _spurBlock(l) {
    const e = l.eigene_spur;
    const t = l.technik_eigen;
    const datum = (d) => (d ? d.slice(0, 10).split("-").reverse().join(".") : "–");
    const kmT = (v) => String(v).replace(".", ",");
    const verlauf = e?.verlauf || [];
    return `<div class="spur" style="margin:10px 0;padding:8px 10px;border:1px solid var(--divider-color);border-radius:8px">
      ${e ? `<div><b>✅ Eigene Spur</b> – gilt als Loipe, andere Verläufe sind ausgeblendet</div>
        <div class="klein">${kmT(e.km)} km · aufgezeichnet ${datum(e.aufgezeichnet)}${e.dauer_min ? ` (${e.dauer_min} min)` : ""} · hochgeladen ${datum(e.hochgeladen)}${e.runden > 1 ? ` · ${e.runden} Runden, eine übernommen` : ""}${e.laeufer?.length ? ` · gelaufen von ${esc(e.laeufer.join(" & "))}` : ""}</div>` :
        `<div class="klein">Ihr kennt den echten Verlauf? Lade eine GPX-Datei hoch (Strava: Aktivität → ⋯ → GPX exportieren, Garmin Connect: Zahnrad → In GPX exportieren). Sie gilt dann als die Loipe.</div>`}
      <div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">
        <button id="spurwahl">📤 ${e ? "Neue Spur hochladen" : "Eigene Spur hochladen (GPX)"}</button>
        <input type="file" id="spurdatei" accept=".gpx,application/gpx+xml,application/xml,text/xml" style="display:none">
      </div>
      <div id="spurvorschau"></div>
      <div style="margin-top:8px"><b>Gespurt wird</b> <span class="klein">(deine Angabe, gilt vor allen Quellen)</span></div>
      <div style="display:flex;gap:14px;flex-wrap:wrap;align-items:center;margin-top:2px">
        <label><input type="checkbox" id="tsk" ${(t ? t.skating : hatSk(l)) ? "checked" : ""}> Skating</label>
        <label><input type="checkbox" id="tkl" ${(t ? t.klassisch : hatKl(l)) ? "checked" : ""}> Klassisch</label>
        ${t ? `<a href="#" id="tzurueck" class="klein">Angabe löschen (wieder laut Quellen)</a>` : `<span class="klein">derzeit laut Quellen</span>`}
      </div>
      ${verlauf.length ? `<details style="margin-top:8px"><summary class="klein">Hochgeladene Spuren (${verlauf.length} von max. 10, die neueste gilt)</summary>
        <table style="margin-top:4px">${verlauf.map((v, i) => `<tr><td>${i === 0 ? "✅" : ""}</td><td>${datum(v.aufgezeichnet)}${v.laeufer?.length ? `<div class="klein">${esc(v.laeufer.join(" & "))}</div>` : ""}</td><td>${kmT(v.km)} km</td>
          <td class="klein">hochgeladen ${datum(v.hochgeladen)}${v.datei ? `<br>${esc(v.datei)}` : ""}</td>
          <td><button data-spurloeschen="${esc(v.hochgeladen)}" title="Diese Spur löschen">🗑</button></td></tr>`).join("")}</table>
        <div class="klein">Löschst du die aktuelle Spur, gilt die nächstjüngere. Ohne Spur gelten wieder die offiziellen Daten.</div></details>` : ""}
    </div>`;
  }

  async _technik(l, zuruecksetzen) {
    const box = this._root;
    const daten = zuruecksetzen
      ? { loipe: l.id, aktion: "technik", skating: null, klassisch: null }
      : { loipe: l.id, aktion: "technik", skating: box.getElementById("tsk").checked, klassisch: box.getElementById("tkl").checked };
    await this._hass.callApi("POST", "langlauf_allgaeu/spur", daten);
    await this._neuLaden();
    this._zeigeLoipe(l.id, false);
  }

  async _spurDatei(l, datei) {
    const box = this._root.getElementById("spurvorschau");
    if (!datei || !box) return;
    box.innerHTML = `<div class="klein">Werte ${esc(datei.name)} aus …</div>`;
    let text;
    try {
      text = await datei.text();
      const v = await this._hass.callApi("POST", "langlauf_allgaeu/spur", { loipe: l.id, aktion: "vorschau", gpx: text });
      const L = this._L;
      this._hervorEbene.clearLayers();
      const poly = L.polyline(v.c, { renderer: this._linienRenderer, color: "#d81b60", weight: 5, opacity: 0.95, interactive: false }).addTo(this._hervorEbene);
      this._karte.fitBounds(poly.getBounds(), { maxZoom: 16, padding: [30, 30] });
      box.innerHTML = `<div style="margin-top:8px"><b>Vorschau</b> (pink auf der Karte)
        <div class="klein">${String(v.km).replace(".", ",")} km${v.gesamt_km !== v.km ? ` von ${String(v.gesamt_km).replace(".", ",")} km aufgezeichnet` : ""} · ${v.geschlossen ? "geschlossene Runde" : "Start und Ziel liegen auseinander"}${v.hoehe ? ` · ${profilText(v.hoehe)} (${v.hoehe.auf} Hm, gemessen)` : ""}</div>
        <ul class="klein" style="margin:4px 0 6px 18px;padding:0">${v.hinweise.map((h) => `<li>${esc(h)}</li>`).join("")}</ul>
        <div style="margin:4px 0 8px"><span class="klein">Wer war laufen?</span>
          ${(this._config.laeufer || []).map((n) => `<label style="margin-left:10px"><input type="checkbox" class="laeufer" value="${esc(n)}"> ${esc(n)}</label>`).join("")}</div>
        <button id="spurja">Als Loipe übernehmen</button> <button id="spurnein">Abbrechen</button></div>`;
      box.querySelector("#spurnein").addEventListener("click", () => this._zeigeLoipe(l.id, false));
      box.querySelector("#spurja").addEventListener("click", async () => {
        box.querySelectorAll("button").forEach((b) => (b.disabled = true));
        try {
          const laeufer = [...box.querySelectorAll(".laeufer:checked")].map((c) => c.value);
          await this._hass.callApi("POST", "langlauf_allgaeu/spur", { loipe: l.id, aktion: "speichern", gpx: text, datei: datei.name, laeufer });
          await this._neuLaden();
          this._zeigeLoipe(l.id, true);
        } catch (err) {
          box.insertAdjacentHTML("beforeend", `<div class="warn">Speichern fehlgeschlagen: ${esc(err?.body?.message || err?.message || err)}</div>`);
        }
      });
    } catch (err) {
      box.innerHTML = `<div class="warn">${esc(err?.body?.message || err?.message || String(err))}</div>`;
    }
  }

  async _spurLoeschen(l, hochgeladen) {
    if (!confirm("Diese Spur wirklich löschen?")) return;
    await this._hass.callApi("POST", "langlauf_allgaeu/spur", { loipe: l.id, aktion: "loeschen", hochgeladen });
    await this._neuLaden();
    this._zeigeLoipe(l.id, true);
  }

  async _neuLaden() {
    this._daten = await this._hass.callApi("GET", "langlauf_allgaeu/daten");
    this._loipen = {};
    for (const x of this._daten.loipen || []) this._loipen[x.id] = x;
    this._geometrie = await this._hass.callApi("GET", "langlauf_allgaeu/geometrie");
    this._filterZeichnen();
    this._zeichnen();
    this._standZeigen();
  }

  async _vorschlagBeantworten(l, antwort) {
    const v = l.verlauf_vorschlag;
    const knoepfe = this._root.querySelectorAll(".vorschlag button");
    knoepfe.forEach((k) => (k.disabled = true));
    try {
      await this._hass.callService("langlauf_allgaeu", "verlauf_bestaetigen", { loipe: l.id, antwort, wege: v.wege });
      this._daten = await this._hass.callApi("GET", "langlauf_allgaeu/daten");
      this._loipen = {};
      for (const x of this._daten.loipen || []) this._loipen[x.id] = x;
      this._geometrie = await this._hass.callApi("GET", "langlauf_allgaeu/geometrie");
      this._zeichneWege();
      this._filterZeichnen();
      this._zeichnen();
      this._standZeigen();
      if (antwort) this._naechsterVorschlag(l.id);
      else this._zeigeLoipe(l.id, true); // ggf. nächster Vorschlag für dieselbe Loipe
    } catch (e) {
      knoepfe.forEach((k) => (k.disabled = false));
      const box = this._root.querySelector(".vorschlag");
      if (box) box.insertAdjacentHTML("beforeend", `<div class="fehler">Speichern fehlgeschlagen: ${esc(e.message || e)}</div>`);
    }
  }

  // ------------------------------------------------------------------ Filter
  // ------------------------------------------------------------ 3D-Winterkarte
  async _dreiD(an) {
    const karte = this._root.querySelector("ha-card");
    try {
      localStorage.setItem("langlauf_3d", an ? "1" : "0");
    } catch (e) {
      /* egal */
    }
    if (!an) {
      if (this._3d?.map) {
        const c = this._3d.map.getCenter();
        this._karte.setView([c.lat, c.lng], Math.round(this._3d.map.getZoom() + 1));
      }
      karte.classList.remove("drei");
      this._3d = { ...(this._3d || {}), an: false };
      setTimeout(() => this._karte.invalidateSize(), 60);
      return;
    }
    // Schwache Geräte (z. B. Fire-Tablets) können kein WebGL2 bzw. schaffen das Relief nicht:
    // dann 2D behalten und das Gerät merken, damit 3D dort nicht automatisch startet.
    const kannWebgl2 = (() => {
      try {
        return !!document.createElement("canvas").getContext("webgl2");
      } catch (e) {
        return false;
      }
    })();
    const aufgeben = (grund) => {
      try {
        localStorage.setItem("langlauf_3d", "0");
        localStorage.setItem("langlauf_3d_geht_nicht", "1");
      } catch (e) {
        /* egal */
      }
      if (this._3d?.map) {
        try {
          this._3d.map.remove();
        } catch (e) {
          /* egal */
        }
      }
      this._3d = { an: false };
      karte.classList.remove("drei");
      this._root.getElementById("karte3d").innerHTML = "";
      setTimeout(() => this._karte.invalidateSize(), 60);
      alert(`3D-Karte geht auf diesem Gerät leider nicht (${grund}). Die 2D-Karte bleibt aktiv.`);
    };
    if (!kannWebgl2) return aufgeben("kein WebGL 2");
    const lb = this._karte.getBounds(); // vor dem Ausblenden merken – versteckt hat Leaflet keine Größe
    karte.classList.add("drei");
    this._3d = { ...(this._3d || {}), an: true, grenzen: [[lb.getWest(), lb.getSouth()], [lb.getEast(), lb.getNorth()]] };
    const ml = await ladeMaplibre().catch(() => null);
    if (!ml) return aufgeben("nicht ladbar");
    const c = this._karte.getCenter();
    if (!this._3d.map) {
      const stil = winterStil(await (await fetch(ML_STIL)).json());
      let map;
      try {
        map = new ml.Map({
        container: this._root.getElementById("karte3d"),
        style: stil,
        center: [c.lng, c.lat],
        zoom: Math.max(1, this._karte.getZoom() - 1),
        pitch: 42,
        bearing: -10,
        maxPitch: 80,
        attributionControl: false,
        });
      } catch (e) {
        return aufgeben("Grafik nicht verfügbar");
      }
      this._3d.map = map;
      map.once("load", () => setTimeout(() => this._dreiDAusschnitt(), 50));
      const wache = setTimeout(() => {
        if (this._3d?.map === map && !this._3d.bereit) aufgeben("lädt zu langsam");
      }, 25000);
      map.once("load", () => clearTimeout(wache));
      map.on("webglcontextlost", () => aufgeben("Grafik abgestürzt"));
      map.addControl(new ml.NavigationControl({ visualizePitch: true }), "top-left");
      map.addControl(new ml.AttributionControl({ compact: true, customAttribution: "Relief: Terrain Tiles (Mapzen/AWS) · Karte: OpenFreeMap, © OpenMapTiles, © OpenStreetMap-Mitwirkende" }), "bottom-right");
      const zurueck = document.createElement("div");
      zurueck.className = "knopf3d";
      zurueck.textContent = "2D";
      zurueck.title = "Zurück zur 2D-Karte";
      zurueck.style.cssText = "position:absolute;top:10px;right:10px;z-index:5";
      zurueck.addEventListener("click", () => this._dreiD(false));
      this._root.getElementById("karte3d").appendChild(zurueck);
      const voll3 = document.createElement("div");
      voll3.className = "knopf3d vollknopf3d";
      voll3.textContent = this._root.querySelector("ha-card.vollbild") ? "✕" : "⛶";
      voll3.title = "Karte im Vollbild";
      voll3.style.cssText = "position:absolute;top:48px;right:10px;z-index:5;font-size:16px";
      voll3.addEventListener("click", () => this._vollbild());
      this._root.getElementById("karte3d").appendChild(voll3);
      map.on("load", () => {
        const dem = { type: "raster-dem", tiles: [ML_DEM], tileSize: 256, encoding: "terrarium", maxzoom: 14 };
        map.addSource("dem", dem);
        map.addSource("dem3d", dem);
        const vor = map.getStyle().layers.find((l) => l.type === "line" || l.type === "symbol")?.id;
        map.addLayer({ id: "relief", type: "hillshade", source: "dem", paint: {
          "hillshade-shadow-color": "#5f7186", "hillshade-highlight-color": "#ffffff", "hillshade-accent-color": "#8fa3b8", "hillshade-exaggeration": 0.75 } }, vor);
        map.setTerrain({ source: "dem3d", exaggeration: 1.4 });
        if (map.setSky) map.setSky({ "sky-color": "#bcd7ee", "horizon-color": "#ffffff", "fog-color": "#ffffff", "sky-horizon-blend": 0.6, "horizon-fog-blend": 0.7, "fog-ground-blend": 0.5 });
        const leer = { type: "FeatureCollection", features: [] };
        for (const q of ["hervor", "loipen", "punkte"]) map.addSource(q, { type: "geojson", data: leer });
        map.addLayer({ id: "hervor", type: "line", source: "hervor", paint: { "line-color": "#f4b400", "line-width": 11, "line-opacity": 0.55 }, layout: { "line-cap": "round", "line-join": "round" } });
        map.addLayer({ id: "loipen-rand", type: "line", source: "loipen", paint: { "line-color": "#ffffff", "line-width": ["interpolate", ["linear"], ["zoom"], 9, 3, 14, 8] }, layout: { "line-cap": "round", "line-join": "round" } });
        map.addLayer({ id: "loipen", type: "line", source: "loipen", filter: ["!", ["get", "kl"]], paint: { "line-color": ["get", "farbe"], "line-width": ["interpolate", ["linear"], ["zoom"], 9, 2, 14, 5] }, layout: { "line-cap": "round", "line-join": "round" } });
        map.addLayer({ id: "loipen-kl", type: "line", source: "loipen", filter: ["get", "kl"], paint: { "line-color": ["get", "farbe"], "line-width": ["interpolate", ["linear"], ["zoom"], 9, 2, 14, 5], "line-dasharray": [2, 1.5] } });
        map.addLayer({ id: "punkte", type: "circle", source: "punkte", paint: { "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, 3.5, 14, 7], "circle-color": ["get", "farbe"], "circle-stroke-color": "#ffffff", "circle-stroke-width": 1.5 } });
        for (const ebene of ["loipen", "loipen-kl", "punkte"]) {
          map.on("click", ebene, (e) => {
            const lp = e.features?.[0]?.properties?.lp;
            if (lp) this._antippen(lp, false, [e.lngLat.lat, e.lngLat.lng]);
          });
          map.on("mouseenter", ebene, () => (map.getCanvas().style.cursor = "pointer"));
          map.on("mouseleave", ebene, () => (map.getCanvas().style.cursor = ""));
        }
        this._root.querySelectorAll("#karte3d .maplibregl-compact-show").forEach((e) => e.classList.remove("maplibregl-compact-show"));
        this._3d.bereit = true;
        this._dreiDDaten();
        if (this._ansicht?.art === "loipe") this._dreiDHervor(this._ansicht.id, false);
      });
    } else {
      setTimeout(() => {
        this._3d.map.resize();
        this._dreiDAusschnitt();
      }, 60);
      this._dreiDDaten();
    }
  }

  // 3D-Ausschnitt = was die 2D-Karte gerade zeigt
  _dreiDAusschnitt() {
    const map = this._3d?.map;
    if (!map || !this._karte) return;
    const g = this._3d.grenzen;
    if (!g || g[0][0] === g[1][0]) return;
    map.fitBounds(g, { padding: 10, pitch: 42, bearing: -10, duration: 0, maxZoom: 15 });
  }

  // Antippen auf der Karte: normal direkt Details; im Vollbild erst ein kleines Info-Fenster,
  // dessen Klick das Vollbild beendet und die Details unten zeigt
  _antippen(lid, zoomen, latlng) {
    if (this._spurEdit) return; // Spur-Editor offen: Klicks gehören dem Editor (Kartenklick wird dort verarbeitet)
    const l = this._loipen[lid];
    if (!l) return;
    if (!this._root.querySelector("ha-card.vollbild")) return this._zeigeLoipe(lid, zoomen);
    const box = document.createElement("div");
    box.className = "tippinfo";
    box.innerHTML = `<b>${esc(l.titel)}</b><br><span style="color:${FARBE[l.status]};font-weight:600">● ${esc(l.status_text)}</span>${
      hatSk(l) ? ` · Skating ${kmL(l.skating_km)}` : " · nur klassisch"}<br><span class="mehr">Details anzeigen ›</span>`;
    box.addEventListener("click", () => {
      this._tipp?.remove?.();
      this._vollbild(null, false);
      this._zeigeLoipe(lid, true);
      setTimeout(() => this._root.getElementById("seite")?.scrollIntoView({ behavior: "smooth", block: "start" }), 150);
    });
    this._tipp?.remove?.();
    if (this._3d?.an && this._3d.map) {
      const map = this._3d.map;
      map.easeTo({ center: [latlng[1], latlng[0]], duration: 400 });
      map.once("moveend", () => {
        this._tipp = new window.maplibregl.Popup({ closeButton: true, maxWidth: "240px", offset: 10 }).setLngLat([latlng[1], latlng[0]]).setDOMContent(box).addTo(map);
      });
    } else {
      this._tipp = this._L.popup({ maxWidth: 240, offset: [0, -4], autoPan: true, autoPanPadding: [20, 20] }).setLatLng(latlng).setContent(box).openOn(this._karte);
    }
    this._hervorheben(lid);
  }

  _dreiDDaten() {
    const map = this._3d?.map;
    if (!map || !this._3d.bereit || !this._daten) return;
    const linien = [];
    for (const w of this._geometrie?.wege || []) {
      const l = w.lp && this._loipen[w.lp];
      if (!l || !this._wegSichtbar(w)) continue;
      linien.push({ type: "Feature", properties: { lp: w.lp, farbe: FARBE[l.status] || "#8a8f98", kl: w.g === "classic" },
        geometry: { type: "LineString", coordinates: w.c.map(([la, lo]) => [lo, la]) } });
    }
    const punkte = (this._daten.loipen || []).filter((l) => l.lat != null && this._loipeSichtbar(l)).map((l) => ({
      type: "Feature", properties: { lp: l.id, farbe: FARBE[l.status] || "#8a8f98" }, geometry: { type: "Point", coordinates: [l.lon, l.lat] } }));
    map.getSource("loipen")?.setData({ type: "FeatureCollection", features: linien });
    map.getSource("punkte")?.setData({ type: "FeatureCollection", features: punkte });
  }

  _dreiDHervor(lid, zoomen) {
    const map = this._3d?.map;
    if (!map || !this._3d.bereit) return;
    const wege = lid ? (this._geometrie?.wege || []).filter((w) => w.lp === lid) : [];
    map.getSource("hervor")?.setData({ type: "FeatureCollection", features: wege.map((w) => ({ type: "Feature", properties: {}, geometry: { type: "LineString", coordinates: w.c.map(([la, lo]) => [lo, la]) } })) });
    if (zoomen && lid) {
      const l = this._loipen[lid];
      const pkte = wege.flatMap((w) => w.c).concat(l?.lat != null ? [[l.lat, l.lon]] : []);
      this._passend(pkte, 15);
    }
  }

  // Ausschnitt auf Punkte [[lat, lon], …] setzen – auf der gerade aktiven Karte
  _passend(pkte, maxZoom = 14) {
    if (!pkte.length) return;
    if (this._3d?.an && this._3d.map) {
      const lats = pkte.map((p) => p[0]), lons = pkte.map((p) => p[1]);
      this._3d.map.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]], { padding: 50, maxZoom: maxZoom - 1, pitch: 42, duration: 900 });
    } else if (pkte.length > 1) this._karte.fitBounds(pkte, { maxZoom, padding: [30, 30] });
    else this._karte.setView(pkte[0], maxZoom);
  }

  // Handy: Karte ein-/ausklappen, damit die Liste Platz hat
  _karteKlappen(zu) {
    const karte = this._root.querySelector("ha-card");
    const war = karte.classList.contains("kartezu");
    karte.classList.toggle("kartezu", zu);
    const k = this._root.getElementById("kartenknopf");
    if (k) k.textContent = zu ? "🗺 Karte ▸" : "🗺 Karte ▾";
    try {
      localStorage.setItem("langlauf_karte_zu", zu ? "1" : "0");
    } catch (e) {
      /* egal */
    }
    if (war && !zu) {
      this._karte?.invalidateSize();
      this._3d?.map?.resize();
    }
  }
  // vor dem Zeigen einer Loipe: eingeklappte Karte wieder öffnen
  _karteAuf() {
    if (this._root.querySelector("ha-card.kartezu")) this._karteKlappen(false);
  }

  _vollbild(_knopf, an) {
    const karte = this._root.querySelector("ha-card");
    if (an == null) an = !karte.classList.contains("vollbild");
    karte.classList.toggle("vollbild", an);
    this._root.querySelectorAll(".vollknopf, .vollknopf3d").forEach((k) => {
      k.textContent = an ? "✕" : "⛶";
      k.title = an ? "Vollbild beenden" : "Karte im Vollbild";
    });
    setTimeout(() => {
      this._karte.invalidateSize();
      this._3d?.map?.resize();
    }, 80);
  }
  _filterAktiv() {
    const f = this._filter || {};
    return !!(f.fav || f.nurSkating || f.maxFahrt || f.maxProfil || f.sonne || f.pruefen || (f.status && f.status.length !== STATUS_FILTER.length));
  }
  _sucheGeaendert(text) {
    this._suche = suchText(text).trim();
    this._klappeSetzen?.();
    if (!this._daten || !this._karte) return;
    if (this._suche) this._ansicht = { art: "liste" };
    this._zeichnen();
    if (this._suche.length >= 3) {
      const pkte = (this._daten.loipen || []).filter((l) => this._loipeSichtbar(l) && l.lat != null).map((l) => [l.lat, l.lon]);
      if (pkte.length) this._passend(pkte, 13);
    }
  }
  _passtSuche(l) {
    if (!this._suche) return true;
    const g = this._daten.gebiete[l.gebiet];
    const text = suchText([l.titel, l.name, l.kurzname, l.ort, l.startpunkt, g?.name].join(" "));
    return this._suche.split(" ").every((w) => text.includes(w));
  }
  _zuPruefen(l) {
    return !!(l.verlauf_vorschlag && !this._hatVerlauf(l));
  }
  _loipeSichtbar(l) {
    const f = this._filter;
    // „Zu prüfen“: nur Loipen mit offenem Verlauf-Vorschlag, alle übrigen Filter ruhen
    if (f.pruefen) return this._zuPruefen(l) && this._passtSuche(l);
    if (!this._passtSuche(l)) return false;
    const g = this._daten.gebiete[l.gebiet];
    if (!f.status.includes(gruppe(l.status))) return false;
    if (f.fav && !l.favorit && !g?.favorit) return false;
    if (f.nurSkating && !hatSk(l)) return false;
    if (f.maxFahrt && !(fahrMin(l) <= f.maxFahrt)) return false;
    if (f.maxProfil && !(PROFIL_RANG[l.hoehe?.stufe] <= f.maxProfil)) return false;
    if (f.sonne && !(SONNE_RANG[l.sonne?.stufe] >= f.sonne)) return false;
    return true;
  }
  _wegSichtbar(w) {
    const f = this._filter;
    if (f.pruefen) return false;
    if (f.nurSkating && !(w.g || "").includes("skating")) return false;
    if (w.lp && this._loipen[w.lp]) return this._loipeSichtbar(this._loipen[w.lp]);
    if (this._suche) return false;
    const g = w.gb ? this._daten.gebiete[w.gb] : null;
    if (!g) return !f.fav && !f.maxFahrt && f.status.includes("unbekannt");
    if (!f.status.includes(gruppe(g.status))) return false;
    if (f.fav && !g.favorit) return false;
    if (f.maxFahrt && !(fahrMin(g) <= f.maxFahrt)) return false;
    return true;
  }

  _filterZeichnen() {
    const el = this._root.getElementById("filter");
    const f = this._filter;
    const offen = this._daten ? (this._daten.loipen || []).filter((l) => this._zuPruefen(l)).length : 0;
    if (!offen && f.pruefen) {
      f.pruefen = false; // nichts mehr zu prüfen: Filter automatisch aus
      this._filterSpeichern();
    }
    el.innerHTML =
      (offen
        ? `<span class="chip ${f.pruefen ? "an" : ""}" data-pruefen="1" title="Loipen mit Verlauf-Vorschlag, der noch bestätigt werden muss" style="${f.pruefen ? "" : "border-color:#ff6d00"}">🧭 Zu prüfen (${offen})</span>`
        : "") +
      STATUS_FILTER.map(
        ([k, t]) => `<span class="chip ${f.status.includes(k) ? "an" : ""}" data-status="${k}"><span class="punkt" style="background:${FARBE[k]}"></span>${t}</span>`
      ).join("") +
      `<span class="chip ${f.fav ? "an" : ""}" data-fav="1">★ Favoriten</span>
       <span class="chip ${f.nurSkating ? "an" : ""}" data-skating="1">Nur Skating</span>
       <select id="maxkm" title="Luftlinie ab Zuhause">
         ${[0, 20, 30, 45, 60, 90].map((v) => `<option value="${v}" ${(f.maxFahrt || 0) === v ? "selected" : ""}>${v ? `🚗 ≤ ${v} min` : "Alle Entfernungen"}</option>`).join("")}
       </select>
       <select id="maxprofil" title="Geländeprofil aus Höhendaten (nur Loipen mit bekanntem Verlauf)">
         ${[[0, "Alle Profile"], [1, "⛰ nur flach"], [2, "⛰ bis wellig"], [3, "⛰ bis hügelig"]].map(([v, t]) => `<option value="${v}" ${(f.maxProfil || 0) === v ? "selected" : ""}>${t}</option>`).join("")}
       </select>
       <select id="sonne" title="Direkte Sonne Mitte Januar laut Geländemodell (Wald nicht berücksichtigt)">
         ${[[0, "Sonne egal"], [2, "☀️ mind. teils sonnig"], [3, "☀️ nur sonnig"]].map(([v, t]) => `<option value="${v}" ${(f.sonne || 0) === v ? "selected" : ""}>${t}</option>`).join("")}
       </select>`;
    el.querySelectorAll("[data-status]").forEach((c) =>
      c.addEventListener("click", () => {
        const k = c.dataset.status;
        f.status = f.status.includes(k) ? f.status.filter((x) => x !== k) : [...f.status, k];
        this._filterGeaendert();
      })
    );
    el.querySelector("[data-pruefen]")?.addEventListener("click", () => {
      f.pruefen = !f.pruefen;
      this._filterGeaendert();
    });
    el.querySelector("[data-fav]").addEventListener("click", () => {
      f.fav = !f.fav;
      this._filterGeaendert();
    });
    el.querySelector("[data-skating]").addEventListener("click", () => {
      f.nurSkating = !f.nurSkating;
      this._filterGeaendert();
    });
    el.querySelector("#maxkm").addEventListener("change", (e) => {
      f.maxFahrt = Number(e.target.value);
      this._filterGeaendert();
    });
    el.querySelector("#sonne").addEventListener("change", (e) => {
      f.sonne = Number(e.target.value);
      this._filterGeaendert();
    });
    el.querySelector("#maxprofil").addEventListener("change", (e) => {
      f.maxProfil = Number(e.target.value);
      this._filterGeaendert();
    });
  }
  _filterGeaendert() {
    this._filterSpeichern();
    this._klappeSetzen?.();
    this._filterZeichnen();
    this._zeichnen();
  }

  // ------------------------------------------------------------------ Karte
  _zeichnen() {
    if (!this._daten || !this._karte) return;
    this._zeichnePunkte();
    this._zeichneWege();
    this._dreiDDaten();
    this._seiteZeichnen();
  }

  _zeichnePunkte() {
    const L = this._L;
    this._punktEbene.clearLayers();
    // Gleiche Koordinaten leicht auffächern, damit jeder Punkt klickbar bleibt
    const gruppen = {};
    for (const l of this._daten.loipen || []) {
      if (l.lat == null || !this._loipeSichtbar(l)) continue;
      const k = `${l.lat.toFixed(4)},${l.lon.toFixed(4)}`;
      (gruppen[k] = gruppen[k] || []).push(l);
    }
    for (const liste of Object.values(gruppen)) {
      liste.forEach((l, i) => {
        let lat = l.lat,
          lon = l.lon;
        if (liste.length > 1) {
          const w = (2 * Math.PI * i) / liste.length;
          lat += 0.0012 * Math.sin(w);
          lon += 0.0018 * Math.cos(w);
        }
        const ungefaehr = l.genau === "ortsmitte";
        const ortsteil = l.genau === "ortsteil";
        const fav = l.favorit || this._daten.gebiete[l.gebiet]?.favorit;
        const m = L.circleMarker([lat, lon], {
          renderer: this._punktRenderer,
          pane: "loipenpunkte",
          radius: fav ? 8 : 6.5,
          color: fav ? "#f4b400" : ungefaehr ? FARBE[l.status] : "#fff",
          weight: fav ? 3 : 2,
          dashArray: ungefaehr || ortsteil ? "3 3" : null,
          fillColor: ungefaehr ? "#fff" : FARBE[l.status],
          fillOpacity: 1,
        });
        m.bindTooltip(
          `<b>${esc(l.titel)}</b><br>${l.widerspruch?.length ? "⚠️ " : ""}${esc(l.status_text)}${l.vertrauen ? ` (${prozent(l.vertrauen)})` : ""}${hatSk(l) ? ` · Skating ${kmL(l.skating_km)}` : " · nur klassisch"}${
            ungefaehr ? "<br><i>Startpunkt ungefähr (Ortsmitte)</i>" : ortsteil ? "<br><i>Startpunkt ungefähr (Ortsteil)</i>" : ""
          }`,
          { direction: "top", offset: [0, -6] }
        );
        m.on("click", (e) => this._antippen(l.id, true, [e.latlng.lat, e.latlng.lng]));
        m.addTo(this._punktEbene);
      });
    }
  }

  _zeichneWege() {
    if (!this._geometrie?.wege || !this._karte || !this._daten) return;
    const L = this._L;
    this._wegeEbene.clearLayers();
    for (const w of this._geometrie.wege) {
      if (!this._wegSichtbar(w)) continue;
      const loipe = w.lp ? this._loipen[w.lp] : null;
      const g = w.gb ? this._daten.gebiete[w.gb] : null;
      // Ohne Loipe gibt es keine eigene Meldung – nie die Gebietsfarbe übernehmen (sonst „grün“ ohne Grund)
      const status = loipe ? loipe.status : "unbekannt";
      const frisch = (loipe ? this._daten.gebiete[loipe.gebiet] : g)?.frische === "aktuell";
      const skatingStrecke = (w.g || "").includes("skating");
      const linie = L.polyline(w.c, {
        renderer: this._linienRenderer,
        color: FARBE[status],
        weight: loipe ? (skatingStrecke ? 4.5 : 3.5) : skatingStrecke ? 3.5 : 2.5,
        opacity: frisch ? 0.9 : loipe ? 0.7 : 0.45,
        dashArray: w.g === "classic" ? "6 6" : w.g ? null : "2 6",
      });
      const technik = w.g ? w.g.replace("classic", "klassisch").replace("+", " + ") : "Technik unbekannt";
      const titel = loipe ? loipe.titel : w.n || "Loipenabschnitt";
      if (QUELLE_LINIE[w.q]) linie.setStyle({ weight: 5, opacity: frisch ? 0.95 : 0.75 });
      linie.bindTooltip(
        `<b>${esc(titel)}</b><br>${esc(technik)}${w.l ? " · beleuchtet" : ""}${loipe ? ` · ${esc(loipe.status_text)}` : ` · keiner Loipe zugeordnet, kein Status${g ? ` (nahe ${esc(g.name)})` : ""}`}${
          loipe && w.n && w.n !== loipe.kurzname ? `<br><span style="opacity:.7">${QUELLE_LINIE[w.q] || "OSM"}: ${esc(w.n)}</span>` : QUELLE_LINIE[w.q] ? `<br><span style="opacity:.7">offizieller Verlauf (${QUELLE_LINIE[w.q]})</span>` : ""
        }`,
        { sticky: true }
      );
      if (loipe) linie.on("click", (e) => this._antippen(loipe.id, false, [e.latlng.lat, e.latlng.lng]));
      linie.addTo(this._wegeEbene);
    }
  }

  _hervorheben(lid) {
    const L = this._L;
    this._hervorEbene.clearLayers();
    this._dreiDHervor(lid, false);
    if (!lid || !this._geometrie?.wege) return null;
    const linien = this._geometrie.wege.filter((w) => w.lp === lid).map((w) => w.c);
    const v = this._loipen[lid]?.verlauf_vorschlag;
    if (!linien.length && v) {
      const ids = new Set(v.wege.map(String));
      const vl = this._geometrie.wege.filter((w) => ids.has(String(w.id))).map((w) => w.c);
      if (!vl.length) return null;
      const poly = L.polyline(vl, { renderer: this._linienRenderer, color: "#ff6d00", weight: 6, opacity: 0.9, dashArray: "8 8", interactive: false });
      poly.addTo(this._hervorEbene);
      return poly.getBounds();
    }
    if (!linien.length) return null;
    const poly = L.polyline(linien, { renderer: this._linienRenderer, color: "#f4b400", weight: 9, opacity: 0.45, interactive: false });
    poly.addTo(this._hervorEbene);
    return poly.getBounds();
  }

  // ------------------------------------------------------------------ Seitenleiste
  _seiteZeichnen() {
    const a = this._ansicht;
    if (a.art === "loipe" && this._loipen[a.id]) this._zeigeLoipe(a.id, false);
    else if (a.art === "gebiet" && this._daten.gebiete[a.id]) this._zeigeGebiet(a.id, false);
    else if (a.art === "tagebuch") return; // Tagebuch nicht bei jedem Datenabruf neu zeichnen
    else if (a.art === "qualitaet") this._zeigeQualitaet(a.liste);
    else this._zeigeListe();
  }

  _zeigeListe() {
    this._spurEdit?.();
    this._ansicht = { art: "liste" };
    this._hervorheben(null);
    const nachGebiet = {};
    for (const l of this._daten.loipen || []) {
      if (!this._loipeSichtbar(l)) continue;
      (nachGebiet[l.gebiet] = nachGebiet[l.gebiet] || []).push(l);
    }
    const sortL = (a, b) => RANG[a.status] - RANG[b.status] || (fahrMin(a) ?? 999) - (fahrMin(b) ?? 999);
    const gebiete = Object.entries(nachGebiet)
      .map(([k, liste]) => [k, liste.sort(sortL)])
      .sort(([ka, a], [kb, b]) => {
        const fa = this._daten.gebiete[ka]?.favorit ? 0 : 1,
          fb = this._daten.gebiete[kb]?.favorit ? 0 : 1;
        return fa - fb || sortL(a[0], b[0]);
      });
    const el = this._root.getElementById("seite");
    const ortFeld = `<input type="search" id="ortsuche" value="${esc(this._ortSuche)}" placeholder="Orte filtern …" style="width:100%;box-sizing:border-box;margin:2px 0 8px;padding:5px 8px;border:1px solid var(--divider-color);border-radius:14px;background:var(--card-background-color);color:var(--primary-text-color)">`;
    const ortFilter = suchText(this._ortSuche).trim();
    const gefiltert = ortFilter ? gebiete.filter(([gk]) => suchText(this._daten.gebiete[gk]?.name).includes(ortFilter)) : gebiete;
    const ortVerdrahten = () => {
      const f = el.querySelector("#ortsuche");
      f.addEventListener("input", () => {
        this._ortSuche = f.value;
        this._zeigeListe();
        const neu = this._root.getElementById("ortsuche");
        neu.focus();
        neu.setSelectionRange(neu.value.length, neu.value.length);
      });
    };
    if (!gefiltert.length) {
      el.innerHTML = ortFeld + `<div class="leer">${gebiete.length ? "Kein Ort passt zur Ortssuche." : "Keine Loipen für diese Filter."}</div>`;
      ortVerdrahten();
      return;
    }
    // „Heute empfohlen“: beste Loipen (nur mit Punktzahl ≥ 30), unabhängig vom Gebiet
    const top = (this._daten.loipen || [])
      .filter((l) => (l.empfehlung?.punkte || 0) >= 30 && !this._filter.pruefen)
      .sort((a, b) => b.empfehlung.punkte - a.empfehlung.punkte)
      .slice(0, 5);
    const heute = `<div class="heute" style="margin:6px 0 10px;padding:8px;border-radius:8px;background:var(--secondary-background-color)">
        <b>⛷️ Heute empfohlen</b>
        ${top.length
          ? top.map((l) => `<div class="zeile" data-loipe="${esc(l.id)}" style="padding:4px 0">
                <span class="badge" style="background:${STUFE_FARBE[l.empfehlung.stufe]};min-width:34px;text-align:center">${l.empfehlung.punkte}</span>
                <div style="flex:1"><div class="name">${esc(l.titel)}</div>
                <div class="klein">${esc(l.empfehlung.gruende.slice(0, 3).join(" · "))}</div></div></div>`).join("")
          : `<div class="klein" style="margin-top:4px">Gerade keine Loipe mit aktueller Skating-Meldung und guten Bedingungen. Sobald gespurt gemeldet wird, steht sie hier.</div>`}
      </div>`;
    el.innerHTML = (this._suche || ortFilter ? "" : heute) + ortFeld + gefiltert
      .map(([gk, liste]) => {
        const g = this._daten.gebiete[gk];
        const offen = this._offen.has(gk) || !!this._suche; // bei Suche alle Treffer aufgeklappt
        const skating = liste.filter((l) => l.status === "skating_gespurt").length;
        return `<div class="gebiet" data-gebiet="${esc(gk)}">
            <span class="pfeil">${offen ? "▼" : "▶"}</span>
            <span class="stern ${g.favorit ? "an" : ""}" data-stern="${esc(gk)}" title="Gebiet als Favorit">${g.favorit ? "★" : "☆"}</span>
            <span class="name">${esc(g.name)} <span class="klein">(${liste.length} Loipen${skating ? `, ${skating} Skating gespurt` : ""})</span>${g.wetter ? ` <span class="klein" title="Wetter laut Open-Meteo, Schnee als Modellwert">${g.wetter.temperatur != null ? `${Math.round(g.wetter.temperatur)} °C` : ""}${g.wetter.schneehoehe_cm != null ? ` · ❄️ ${g.wetter.schneehoehe_cm} cm` : ""}${(g.wetter.neuschnee_24h_cm || 0) >= 1 ? ` · +${Math.round(g.wetter.neuschnee_24h_cm)} cm neu` : ""}</span>` : ""}</span>
            <span class="badge" style="background:${FARBE[g.status]};opacity:${g.frische === "aktuell" ? 1 : 0.65}">${esc(g.status_text)}</span>
          </div>` +
          (offen
            ? liste
                .map(
                  (l) => `<div class="zeile" data-loipe="${esc(l.id)}">
              <span class="stern ${l.favorit ? "an" : ""}" data-stern="${esc(l.id)}" title="Loipe als Favorit">${l.favorit ? "★" : "☆"}</span>
              <div style="flex:1">
                <div class="name">${esc(l.titel)}</div>
                <div class="klein">${hatSk(l) ? `Skating ${kmL(l.skating_km)}` : "nur klassisch"}${hatKl(l) ? ` · Klassisch ${kmL(l.klassisch_km)}` : ""}${l.schwierigkeit ? ` · ${esc(l.schwierigkeit)}` : ""}${l.hoehe?.stufe ? ` · ${profilText(l.hoehe)}` : ""}${l.sonne?.stufe ? ` · ${sonneText(l.sonne)}` : ""}</div>
                ${l.gelaufen_von?.length ? `<div class="klein">👣 gelaufen: ${esc(l.gelaufen_von.join(", "))}</div>` : ""}
                ${gebuehrPflichtig(this._daten.gebiete[l.gebiet]) ? `<div class="klein">💶 Loipengebühr${this._daten.gebiete[l.gebiet]?.praktisch?.wellpass ? " · 🏷️ mit Wellpass frei" : ""}</div>` : ""}
                <div class="klein">${fahrText(l)}${fahrText(l) ? " · " : ""}<span title="${esc(l.genau_text)}">${GENAU_SYMBOL[l.genau] || ""} ${l.genau === "ortsmitte" ? "Start ungefähr (Ortsmitte)" : l.genau === "ortsteil" ? "Start ungefähr (Ortsteil)" : "Start bekannt"}</span></div>
              </div>
              <span class="badge" style="background:${FARBE[l.status]};opacity:${l.vertrauen >= 0.7 ? 1 : 0.7}" title="Vertrauen ${prozent(l.vertrauen)}">${l.widerspruch?.length ? "⚠️ " : ""}${esc(l.status_text)}</span>
            </div>`
                )
                .join("")
            : "");
      })
      .join("");
    ortVerdrahten();
    el.querySelectorAll(".gebiet").forEach((z) =>
      z.addEventListener("click", () => {
        const k = z.dataset.gebiet;
        const auf = !this._offen.has(k);
        auf ? this._offen.add(k) : this._offen.delete(k);
        this._zeigeListe();
        if (auf) this._zoomGebiet(k);
      })
    );
    el.querySelectorAll(".zeile").forEach((z) => z.addEventListener("click", () => this._zeigeLoipe(z.dataset.loipe, true)));
    el.querySelectorAll("[data-stern]").forEach((s) =>
      s.addEventListener("click", (e) => {
        e.stopPropagation();
        this._favorit(s.dataset.stern);
      })
    );
  }

  _zoomGebiet(gk) {
    const ids = new Set((this._daten.loipen || []).filter((l) => l.gebiet === gk && this._loipeSichtbar(l)).map((l) => l.id));
    const pkte = [];
    for (const id of ids) {
      const l = this._loipen[id];
      if (l.lat != null) pkte.push([l.lat, l.lon]);
    }
    for (const w of this._geometrie?.wege || []) if (w.lp && ids.has(w.lp)) for (const p of w.c) pkte.push(p);
    const g = this._daten.gebiete[gk];
    if (pkte.length) this._passend(pkte, 14);
    else if (g?.lat != null) this._passend([[g.lat, g.lon]], 12);
  }

  async _favorit(key) {
    const ziel = this._loipen[key] || this._daten.gebiete[key];
    if (!ziel) return;
    await this._hass.callService("langlauf_allgaeu", "favorit_setzen", { gebiet: key, favorit: !ziel.favorit });
    ziel.favorit = !ziel.favorit;
    this._zeichnen();
  }

  _wachsBlock(g) {
    const x = g.wachs;
    if (!x) return "";
    const grad = Number(x.temperatur).toLocaleString("de-DE", { maximumFractionDigits: 0 });
    return `<div style="margin:8px 0;padding:8px 10px;border-radius:8px;background:rgba(42,111,219,.08);border-left:3px solid #2a6fdb">
      <b>🧴 Wachstipp heute: ${esc(x.titel)}</b> <span class="klein">(Laufzeit ca. ${grad} °C${x.schnee && x.schnee !== "normal" ? `, ${esc(x.schnee)}` : ""})</span>
      <div class="raster" style="margin-top:4px">
        <b>Skating</b><span>${esc(x.skating)}</span>
        <b>Klassisch</b><span>${esc(x.klassisch)}</span>
      </div>
      ${(x.hinweise || []).length ? `<div class="klein" style="margin-top:2px">${x.hinweise.map((h) => `• ${esc(h)}`).join("<br>")}</div>` : ""}
      <div class="klein" style="opacity:.65;margin-top:2px">Aus dem Wetter geschätzt; Farben je Hersteller verschieden – auf die °C-Angabe der Packung achten.</div>
    </div>`;
  }

  _wetterBlock(g) {
    const w = g.wetter;
    if (!w) return "";
    const grad = (v) => (v == null ? "–" : `${Number(v).toLocaleString("de-DE", { maximumFractionDigits: 1 })} °C`);
    const cm = (v) => (v == null ? "–" : `${Math.round(v)} cm`);
    const prog = (w.prognose || [])
      .map((p) => `<td><b>${esc(p.tag)}</b><br>${grad(p.tmin).replace(" °C", "")}/${grad(p.tmax)}<br>${p.schnee_cm >= 0.5 ? `❄️ ${cm(p.schnee_cm)}` : p.regen_mm >= 1 ? `🌧 ${Math.round(p.regen_mm)} mm` : "–"}</td>`)
      .join("");
    return `<h3 style="font-size:.95em;margin:12px 0 0">Wetter und Schnee${w.hoehe_m ? ` (auf ${Math.round(w.hoehe_m)} m)` : ""}</h3>
      <div class="raster">
        <b>Jetzt</b><span>${grad(w.temperatur)}${w.wetter ? `, ${esc(w.wetter)}` : ""}</span>
        <b>Schneehöhe</b><span>${cm(w.schneehoehe_cm)} <span class="klein">(Modellwert, keine Messung)</span></span>
        <b>Neuschnee</b><span>24 h: ${cm(w.neuschnee_24h_cm)} · 3 Tage: ${cm(w.neuschnee_72h_cm)}</span>
        <b>Letzte 24 h</b><span>${grad(w.tmin_24h)} bis ${grad(w.tmax_24h)}${w.regen_48h_mm >= 1 ? ` · Regen 48 h: ${Math.round(w.regen_48h_mm)} mm` : ""}</span>
      </div>
      ${(w.hinweise || []).length ? `<div class="hinweis" style="margin:4px 0">${w.hinweise.map((h) => `• ${esc(h)}`).join("<br>")}</div>` : ""}
      ${prog ? `<table style="text-align:center"><tr>${prog}</tr></table>` : ""}
      <div class="klein" style="opacity:.7">${esc(this._daten?.wetter_namensnennung || "Open-Meteo.com")} · ${esc(this._daten?.hoehen_namensnennung || "")}</div>
      ${this._wachsBlock(g)}
      ${(g.webcams || []).length ? `<div style="margin-top:6px">📷 <b>Webcams:</b> ${g.webcams.map((c) => `<a href="${esc(c.url)}" target="_blank" rel="noopener noreferrer">${esc(c.name)}</a>`).join(" · ")}</div>` : ""}`;
  }

  _gebietBlock(g) {
    const m = g.meldung || {};
    return `<div class="raster">
        <b>Meldung vom</b><span>${esc(datumText(m.gemeldet_am))} (${esc(alterText(m.gemeldet_am ? (Date.now() - new Date(m.gemeldet_am).getTime()) / 3600000 : null))})</span>
        <b>Gebiet gespurt</b><span>Skating ${km(m.km_skating_gespurt)} / Klassisch ${km(m.km_klassisch_gespurt)}</span>
        <b>Schneehöhe</b><span>${m.schneehoehe_cm != null ? `${m.schneehoehe_cm} cm` : "–"}</span>
        <b>Quelle</b><span>${g.quelle ? `<a href="${esc(g.url || g.quelle.url)}" target="_blank">${esc(g.quelle.name)}</a> (offiziell)` : "–"}</span>
        <b>Abgerufen</b><span>${esc(datumText(m.abgerufen_am))}</span>
      </div>`;
  }

  _zeigeLoipe(lid, zoomen) {
    this._spurEdit?.();
    const l = this._loipen[lid];
    if (!l) return;
    if (zoomen) this._karteAuf();
    this._ansicht = { art: "loipe", id: lid };
    const g = this._daten.gebiete[l.gebiet];
    const el = this._root.getElementById("seite");
    el.innerHTML = `<div class="detail">
      <button class="knopf" id="zurueck">← Liste</button>
      <button class="knopf" id="gebiet">Gebiet ${esc(g.name)}</button>
      <h2><span class="stern ${l.favorit ? "an" : ""}" id="stern">${l.favorit ? "★" : "☆"}</span>${esc(l.titel)}</h2>
      <span class="badge" style="background:${FARBE[l.status]}">${esc(l.status_text)}</span>
      ${l.verlauf_vorschlag && !this._hatVerlauf(l) ? `<div class="vorschlag" style="border:2px dashed #ff6d00;border-radius:8px;padding:8px;margin:8px 0">
        <b>🧭 Ist das die Loipe?</b><br>
        <span class="klein">Vorschlag aus OpenStreetMap (als Loipe eingetragen), auf der Karte orange gestrichelt:
        ca. ${String(l.verlauf_vorschlag.laenge_km).replace(".", ",")} km${l.skating_km || l.klassisch_km ? ` (Loipe laut Quelle: ${String(l.skating_km || l.klassisch_km).replace(".", ",")} km)` : ""},
        ${l.verlauf_vorschlag.abstand_km < 0.05 ? "direkt am Start" : `${Math.round(l.verlauf_vorschlag.abstand_km * 1000)} m vom ${l.genau === "ortsmitte" ? "Ortskern" : "Start"}`}${(l.verlauf_vorschlag.namen || []).length ? `, in OSM: „${esc(l.verlauf_vorschlag.namen.join("“, „"))}“` : ""}.</span><br>
        <button class="knopf" id="vja">✔ Ja, das ist sie</button>
        <button class="knopf" id="vnein">✘ Nein</button>
        <button class="knopf" id="vweiter">Überspringen →</button>
      </div>` : ""}
      ${l.empfehlung ? `<div style="margin:6px 0"><span class="badge" style="background:${STUFE_FARBE[l.empfehlung.stufe]}">Empfehlung ${l.empfehlung.punkte}/100 · ${esc(l.empfehlung.stufe_text)}</span>
        <div class="klein" style="margin-top:3px">${esc(l.empfehlung.gruende.join(" · "))}</div></div>` : ""}
      <div class="raster">
        <b>Skating</b><span>${hatSk(l) ? `${gespurtSymbol(l.skating_gespurt, l.frische)} ${kmL(l.skating_km)}` : "keine Skating-Spur"}${eig(l, "laenge", "technik")}</span>
        <b>Klassisch</b><span>${hatKl(l) ? `${gespurtSymbol(l.klassisch_gespurt, l.frische)} ${kmL(l.klassisch_km)}` : "–"}${eig(l, "laenge", "technik")}</span>
        <b>Schwierigkeit</b><span>${esc(l.schwierigkeit || "–")}${eig(l, "schwierigkeit")}</span>
        <b>Geländeprofil</b><span>${profilText(l.hoehe, true)}${l.max_hoehendiff_m != null ? `<div class="klein">${(l.eigene_felder || []).includes("hoehe") ? "Eigene Spur" : "Betreiber"}: max. ${l.max_hoehendiff_m} m Höhenunterschied</div>` : ""}</span>
        <b>Sonne (Mitte Jan.)</b><span>${sonneText(l.sonne, true)}</span>
        <b>Starthöhe</b><span>${l.starthoehe_m != null ? `${l.starthoehe_m} m` : "–"}${eig(l, "starthoehe")}</span>
        <b>Startpunkt</b><span>${esc(l.startpunkt || "–")}${eig(l, "startpunkt")}</span>
        <b>Verortung</b><span>${GENAU_SYMBOL[l.genau] || ""} ${esc(l.genau_text)}${l.verortung_quelle ? `<div class="klein">${esc(l.verortung_quelle)}</div>` : ""}</span>
        <b>Anfahrt ab Zuhause</b><span>${l.fahrzeit_min != null ? `🚗 ${l.fahrzeit_min} min · ${String(l.fahr_km).replace(".", ",")} km` : "–"}${l.entfernung_km != null ? `<div class="klein">${Math.round(l.entfernung_km)} km Luftlinie</div>` : ""}</span>
        <b>Strecke</b><span>${l.eigene_spur ? `✅ Eigene Spur, gilt als Loipe (${String(l.eigene_spur.km).replace(".", ",")} km)` : l.osm_abschnitte || (this._geometrie?.wege || []).some((w) => w.lp === l.id) ? `Verlauf auf der Karte gelb markiert${l.verlauf_bestaetigt ? " (OpenStreetMap-Loipe, von dir bestätigt)" : l.osm_ueber_lage ? " (OpenStreetMap-Loipe, über die Lage am Startpunkt zugeordnet)" : ""}` : "noch kein Verlauf zugeordnet"}</span>
        <b>Vertrauen</b><span>${prozent(l.vertrauen)}${l.entscheidende_quelle ? ` · entscheidend: ${esc(this._daten.quellen_namen?.[l.entscheidende_quelle] || l.entscheidende_quelle)}` : ""}</span>
        ${l.zuletzt_gespurt ? `<b>Zuletzt gespurt</b><span>${esc(datumText(l.zuletzt_gespurt).split(",")[0])} (laut Betreiber)</span>` : ""}
        <b>Herkunft</b><span>${esc(HERKUNFT[l.herkunft] || l.herkunft)}</span>
        ${loipenLinks(l, this._daten?.gebiete?.[l.gebiet]).length ? `<b>Links</b><span>${loipenLinks(l, this._daten?.gebiete?.[l.gebiet]).map((x) => `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer">${esc(x.text)}</a>`).join(" · ")}</span>` : ""}
      </div>
      ${this._infoBlock(l)}
      ${this._praktischBlock(l, g)}
      ${this._spurBlock(l)}
      ${l.widerspruch?.length ? `<div class="warn">⚠️ Widersprüchliche Meldungen (${esc(l.widerspruch.map((q) => this._daten.quellen_namen?.[q] || q).join(", "))}) – Angaben unsicher.</div>` : ""}
      ${(l.meldungen || []).length ? `<h3 style="font-size:.95em;margin:12px 0 0">Meldungen aller Quellen</h3>
      <table><tr><th>Quelle</th><th>Skating</th><th>Klassisch</th><th>Gemeldet</th></tr>
      ${l.meldungen
        .map(
          (m) => `<tr><td>${esc(this._daten.quellen_namen?.[m.quelle] || m.quelle)}${m.quelle === l.entscheidende_quelle ? " ⭐" : ""}
            <div class="klein">${esc(m.ebene || "")}${m.quell_name ? ` · „${esc(m.quell_name)}“` : ""}</div>${m.text ? `<div class="klein">${esc(m.text)}</div>` : ""}</td>
            <td>${tWert(m.skating)}</td><td>${tWert(m.klassisch)}</td>
            <td>${esc(datumText(m.gemeldet_am))}<div class="klein">${esc(alterText(m.alter_h))}</div></td></tr>`
        )
        .join("")}</table>` : `<div class="klein" style="margin-top:8px">Keine Meldung aus einer Quelle.</div>`}
      ${this._wetterBlock(g)}
      <h3 style="font-size:.95em;margin:12px 0 0">Gebiet ${esc(g.name)} (loipen-allgaeu.de)</h3>
      ${this._gebietBlock(g)}
      <div class="hinweis">⭐ = entscheidende Meldung: die frischeste, wobei weniger verlässliche Quellen einen Zeitabzug bekommen (loipen-allgaeu.de 6 h, Hörnerdörfer 12 h). Meldungen älter als 7 Tage zählen als unbekannt.<br>
      Originalname in der Quelle: „${esc(l.name)}“.</div>
    </div>`;
    el.querySelector("#zurueck").addEventListener("click", () => this._zeigeListe());
    el.querySelector("#gebiet").addEventListener("click", () => this._zeigeGebiet(l.gebiet, true));
    el.querySelector("#stern").addEventListener("click", () => this._favorit(lid));
    el.querySelector("#vja")?.addEventListener("click", () => this._vorschlagBeantworten(l, true));
    el.querySelector("#vnein")?.addEventListener("click", () => this._vorschlagBeantworten(l, false));
    el.querySelector("#vweiter")?.addEventListener("click", () => this._naechsterVorschlag(lid));
    el.querySelector("#spurwahl")?.addEventListener("click", () => el.querySelector("#spurdatei").click());
    el.querySelector("#spurdatei")?.addEventListener("change", (e) => this._spurDatei(l, e.target.files?.[0]));
    el.querySelectorAll("[data-spurloeschen]").forEach((b) => b.addEventListener("click", () => this._spurLoeschen(l, b.dataset.spurloeschen)));
    el.querySelector("#notizbearbeiten")?.addEventListener("click", (ev) => {
      ev.preventDefault();
      this._notizBearbeiten(l);
    });
    el.querySelector("#tsk")?.addEventListener("change", () => this._technik(l, false));
    el.querySelector("#tkl")?.addEventListener("change", () => this._technik(l, false));
    el.querySelector("#tzurueck")?.addEventListener("click", (ev) => {
      ev.preventDefault();
      this._technik(l, true);
    });
    const grenzen = this._hervorheben(lid);
    if (zoomen) {
      if (this._3d?.an) this._dreiDHervor(lid, true);
      else if (grenzen && l.lat != null) this._karte.fitBounds(grenzen.extend([l.lat, l.lon]), { maxZoom: 15, padding: [30, 30] });
      else if (l.lat != null) this._karte.setView([l.lat, l.lon], Math.max(this._karte.getZoom(), 14));
    }
  }

  _zeigeGebiet(gk, zoomen) {
    this._spurEdit?.();
    if (zoomen) this._karteAuf();
    const g = this._daten.gebiete[gk];
    if (!g) return;
    this._ansicht = { art: "gebiet", id: gk };
    this._hervorheben(null);
    const liste = (this._daten.loipen || []).filter((l) => l.gebiet === gk);
    const links = [
      g.url && `<a href="${esc(g.url)}" target="_blank">loipen-allgaeu.de</a>`,
      g.loipen_info && `<a href="${esc(g.loipen_info)}" target="_blank">Loipen-Info des Orts</a>`,
      g.tourist_info && `<a href="${esc(g.tourist_info)}" target="_blank">Tourist-Info</a>`,
    ].filter(Boolean);
    const el = this._root.getElementById("seite");
    el.innerHTML = `<div class="detail">
      <button class="knopf" id="zurueck">← Liste</button>
      <h2><span class="stern ${g.favorit ? "an" : ""}" id="stern">${g.favorit ? "★" : "☆"}</span>${esc(g.name)}</h2>
      <span class="badge" style="background:${FARBE[g.status]}">${esc(g.status_text)}</span>
      ${this._gebietBlock(g)}
      ${this._praktischBlock(null, g)}
      ${this._wetterBlock(g)}
      ${g.beschreibung ? `<div class="klein" style="margin:6px 0">${esc(g.beschreibung)}</div>` : ""}
      <table><tr><th>Loipe</th><th>Skating</th><th>Klassisch</th><th>Start</th></tr>
      ${liste
        .map(
          (l) => `<tr class="klick" data-loipe="${esc(l.id)}">
            <td><b>${esc(l.titel)}</b><div class="klein">${esc(l.schwierigkeit || "")}</div></td>
            <td>${hatSk(l) ? `${gespurtSymbol(l.skating_gespurt, l.frische)} ${kmL(l.skating_km)}` : "–"}</td>
            <td>${hatKl(l) ? `${gespurtSymbol(l.klassisch_gespurt, l.frische)} ${kmL(l.klassisch_km)}` : "–"}</td>
            <td title="${esc(l.genau_text)}">${GENAU_SYMBOL[l.genau] || ""}</td></tr>`
        )
        .join("")}</table>
      <div style="margin-top:8px; display:flex; gap:10px; flex-wrap:wrap">${links.join("")}</div>
      <div class="hinweis">📍 Startpunkt bekannt · 〰️ aus Streckenverlauf · ◎ ungefähr (Ortsteil) · ≈ ungefähr (Ortsmitte)</div>
    </div>`;
    el.querySelector("#zurueck").addEventListener("click", () => this._zeigeListe());
    el.querySelector("#stern").addEventListener("click", () => this._favorit(gk));
    el.querySelectorAll("tr.klick").forEach((z) => z.addEventListener("click", () => this._zeigeLoipe(z.dataset.loipe, true)));
    if (zoomen) {
      const pts = liste.filter((l) => l.lat != null).map((l) => [l.lat, l.lon]);
      if (pts.length > 1) this._karte.fitBounds(pts, { maxZoom: 14, padding: [40, 40] });
      else if (g.lat != null) this._karte.setView([g.lat, g.lon], 12);
    }
  }
}

if (!customElements.get("langlauf-karte-card")) {
  customElements.define("langlauf-karte-card", LanglaufKarteCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "langlauf-karte-card",
    name: "Langlauf Allgäu – Karte",
    description: "Loipen mit Startpunkten, Verläufen, Status, Filtern und Favoriten",
  });
}

// ============================================================ Tagebuch-Seite (eigener Tab)
// Saison-Duell der Läufer, Verlauf, Monate, Bestleistungen, Lieblingsloipen, letzte Einheiten.
// Liest nur – Hochladen und Spuransicht bleiben in der Kartenkarte (Knopf springt dorthin).
class LanglaufTagebuchCard extends HTMLElement {
  setConfig(config) {
    this._config = {
      laeufer: ["Luca", "Lisa"],
      farben: { Luca: "#2196f3", Lisa: "#4caf50" },
      personen: {},
      karte_pfad: "karte",
      zurueck: "/dashboard-tablet/0",
      ...config,
    };
  }
  getCardSize() {
    return 14;
  }
  set hass(hass) {
    this._hass = hass;
    if (!this._root) {
      this._root = this.attachShadow({ mode: "open" });
      this._laden();
      this._timer = setInterval(() => this._laden(true), 10 * 60 * 1000);
    }
  }
  disconnectedCallback() {
    clearInterval(this._timer);
    this._timer = null;
  }
  connectedCallback() {
    if (this._root && !this._timer) this._timer = setInterval(() => this._laden(true), 10 * 60 * 1000);
  }

  _farbe(p, i) {
    return this._config.farben?.[p] || ["#2196f3", "#4caf50", "#e0457b", "#f4b400"][i % 4];
  }
  _bild(p) {
    const id = this._config.personen?.[p] || `person.${String(p).toLowerCase()}`;
    return this._hass?.states?.[id]?.attributes?.entity_picture || null;
  }
  _avatar(p, f) {
    const b = this._bild(p);
    return b ? `<img class="kreis" src="${esc(b)}" alt="" style="border:2px solid ${f}">` : `<span class="kreis">${esc(p[0] || "?")}</span>`;
  }

  async _laden(still) {
    if (!still) this._root.innerHTML = `<ha-card><div style="padding:16px">Lade Tagebuch …</div></ha-card>`;
    try {
      this._tb = await this._hass.callApi("GET", "langlauf_allgaeu/tagebuch");
    } catch (e) {
      this._root.innerHTML = `<ha-card><div style="padding:16px;color:var(--error-color)">${esc(e?.body?.message || e.message || e)}</div></ha-card>`;
      return;
    }
    this._zeichnen();
  }

  _zeichnen() {
    const tb = this._tb;
    const alle = tb.eintraege || [];
    const saisons = [...new Set(alle.map((e) => e.saison).filter(Boolean))].sort().reverse();
    const jetzt = new Date();
    const aktuell = jetzt.getMonth() >= 6 ? `${jetzt.getFullYear()}/${String((jetzt.getFullYear() + 1) % 100).padStart(2, "0")}` : `${jetzt.getFullYear() - 1}/${String(jetzt.getFullYear() % 100).padStart(2, "0")}`;
    if (!saisons.includes(aktuell)) saisons.unshift(aktuell);
    const s = this._saison && saisons.includes(this._saison) ? this._saison : saisons[0];
    this._saison = s;
    const liste = alle.filter((e) => e.saison === s);
    const personen = [...new Set([...(this._config.laeufer || []), ...liste.flatMap((e) => e.laeufer || [])])];
    const zwei = personen.slice(0, 2);

    // Kennzahlen je Person
    const kz = {};
    personen.forEach((p) => (kz[p] = { km: 0, n: 0, min: 0, hm: 0, laengste: null, meisteHm: null, schnellste: null, loipen: {}, tage: new Set(), monate: {} }));
    for (const e of liste) {
      for (const p of e.laeufer || []) {
        const z = kz[p];
        if (!z) continue;
        z.km += e.km || 0;
        z.n += 1;
        z.min += e.dauer_min || 0;
        z.hm += e.hm_auf || 0;
        if (e.datum) {
          z.tage.add(e.datum);
          const m = e.datum.slice(0, 7);
          z.monate[m] = (z.monate[m] || 0) + (e.km || 0);
        }
        if (!z.laengste || (e.km || 0) > z.laengste.km) z.laengste = e;
        if (e.hm_auf != null && (!z.meisteHm || e.hm_auf > z.meisteHm.hm_auf)) z.meisteHm = e;
        const tempo = e.km >= 5 && e.dauer_min ? e.km / (e.dauer_min / 60) : null;
        if (tempo && (!z.schnellste || tempo > z.schnellste.tempo)) z.schnellste = { ...e, tempo };
        if (e.loipe) z.loipen[e.loipe] = (z.loipen[e.loipe] || 0) + 1;
      }
    }

    // gemeinsame Läufe: eine Aktivität mit beiden, oder zwei Uhren-Aufzeichnungen fast gleichzeitig
    let gemeinsam = 0, gemeinsamKm = 0;
    if (zwei.length === 2) {
      const [a, b] = zwei;
      const benutzt = new Set();
      for (const e of liste) {
        const l = e.laeufer || [];
        if (l.includes(a) && l.includes(b)) {
          gemeinsam++;
          gemeinsamKm += e.km || 0;
        }
      }
      const nurA = liste.filter((e) => (e.laeufer || []).includes(a) && !(e.laeufer || []).includes(b) && e.start);
      const nurB = liste.filter((e) => (e.laeufer || []).includes(b) && !(e.laeufer || []).includes(a) && e.start);
      for (const x of nurA) {
        const y = nurB.find((y) => !benutzt.has(y.id) && Math.abs(new Date(y.start) - new Date(x.start)) < 20 * 60000 && Math.abs((y.km || 0) - (x.km || 0)) <= Math.max(1.5, (x.km || 0) * 0.25));
        if (y) {
          benutzt.add(y.id);
          gemeinsam++;
          gemeinsamKm += ((x.km || 0) + (y.km || 0)) / 2;
        }
      }
    }

    const zahl = (v, st = 1) => Number(v).toLocaleString("de-DE", { maximumFractionDigits: st });
    const std = (m) => `${Math.floor(m / 60)}:${String(Math.round(m % 60)).padStart(2, "0")} h`;
    const datum = (d) => (d ? d.slice(0, 10).split("-").reverse().join(".") : "–");
    const loipeName = (id, e) => e?.loipe_titel || (this._loipenNamen || {})[id] || id;
    const namen = {};
    liste.forEach((e) => e.loipe && (namen[e.loipe] = e.loipe_titel || e.loipe));
    this._loipenNamen = namen;

    // Duell-Zeilen
    const zeilen = [
      ["Kilometer", (z) => z.km, (v) => `${zahl(v)} km`],
      ["Einheiten", (z) => z.n, (v) => zahl(v, 0)],
      ["Zeit auf Ski", (z) => z.min, (v) => std(v)],
      ["Höhenmeter", (z) => z.hm, (v) => `${zahl(v, 0)} Hm`],
      ["Langlauftage", (z) => z.tage.size, (v) => zahl(v, 0)],
      ["Ø Tempo", (z) => (z.min ? z.km / (z.min / 60) : 0), (v) => (v ? `${zahl(v)} km/h` : "–")],
      ["Längste Tour", (z) => z.laengste?.km || 0, (v) => (v ? `${zahl(v)} km` : "–")],
      ["Verschiedene Loipen", (z) => Object.keys(z.loipen).length, (v) => zahl(v, 0)],
    ];
    const duell = zwei.length === 2 ? (() => {
      const [a, b] = zwei, fa = this._farbe(a, 0), fb = this._farbe(b, 1);
      const fuehrt = kz[a].km === kz[b].km ? null : kz[a].km > kz[b].km ? a : b;
      const vorsprung = Math.abs(kz[a].km - kz[b].km);
      return `<div class="block">
        <div class="duellkopf">
          <div class="pers" style="--f:${fa}">${this._avatar(a, fa)}${esc(a)}</div>
          <div class="vs">vs.</div>
          <div class="pers rechts" style="--f:${fb}">${esc(b)}${this._avatar(b, fb)}</div>
        </div>
        <div class="fuehrung">${fuehrt ? `🏆 <b style="color:${this._farbe(fuehrt, zwei.indexOf(fuehrt))}">${esc(fuehrt)}</b> führt mit ${zahl(vorsprung)} km Vorsprung` : liste.length ? "🤝 Gleichstand" : "Die Saison wartet noch auf den ersten Schnee ❄️"}</div>
        ${zeilen.map(([titel, wert, fmt]) => {
          const va = wert(kz[a]), vb = wert(kz[b]), max = Math.max(va, vb);
          const wa = max ? (va / max) * 100 : 0, wb = max ? (vb / max) * 100 : 0;
          return `<div class="zeile">
            <div class="wert ${va > vb ? "sieg" : ""}" style="--f:${fa}">${fmt(va)}</div>
            <div class="mitte"><div class="ztitel">${titel}</div>
              <div class="balken"><div class="halb links"><div style="width:${wa}%;background:${fa}"></div></div><div class="halb"><div style="width:${wb}%;background:${fb}"></div></div></div></div>
            <div class="wert rechts ${vb > va ? "sieg" : ""}" style="--f:${fb}">${fmt(vb)}</div>
          </div>`;
        }).join("")}
        <div class="gemeinsam">👫 Gemeinsam unterwegs: <b>${gemeinsam}×</b>${gemeinsam ? ` · ${zahl(gemeinsamKm)} km` : ""}</div>
      </div>`;
    })() : "";

    // Saisonverlauf (kumulierte km)
    const verlauf = (() => {
      const [j] = s.split("/").map(Number);
      const start = new Date(`${j}-11-01T00:00:00`);
      const tage = liste.map((e) => e.datum).filter(Boolean).sort();
      const von = tage.length && new Date(tage[0]) < start ? new Date(tage[0]) : start;
      const saisonEnde = new Date(`${j + 1}-04-30T00:00:00`);
      const bis = new Date(Math.min(saisonEnde, Math.max(new Date(), tage.length ? new Date(tage[tage.length - 1]) : 0)));
      const B = 640, H = 200, L = 40, R = 12, O = 12, U = 26;
      const x = (d) => L + ((d - von) / Math.max(1, bis - von)) * (B - L - R);
      let maxKm = 10;
      const linien = personen.map((p, i) => {
        let sum = 0;
        const pk = [[von, 0]];
        liste.filter((e) => (e.laeufer || []).includes(p) && e.datum).sort((a, b) => (a.start || a.datum).localeCompare(b.start || b.datum)).forEach((e) => {
          sum += e.km || 0;
          pk.push([new Date(e.datum), sum]);
        });
        pk.push([bis, sum]);
        maxKm = Math.max(maxKm, sum);
        return { p, f: this._farbe(p, i), pk, sum };
      });
      const stufe = maxKm > 400 ? 100 : maxKm > 150 ? 50 : maxKm > 60 ? 20 : 10;
      maxKm = Math.ceil(maxKm / stufe) * stufe;
      const y = (v) => H - U - (v / maxKm) * (H - U - O);
      const gitter = [];
      for (let v = 0; v <= maxKm; v += stufe) gitter.push(`<line x1="${L}" x2="${B - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--divider-color)" /><text x="${L - 6}" y="${y(v) + 4}" text-anchor="end">${v}</text>`);
      const monate = [];
      for (let d = new Date(von.getFullYear(), von.getMonth() + 1, 1); d <= bis; d = new Date(d.getFullYear(), d.getMonth() + 1, 1)) {
        monate.push(`<line x1="${x(d)}" x2="${x(d)}" y1="${O}" y2="${H - U}" stroke="var(--divider-color)" stroke-dasharray="2 4"/><text x="${x(d) + 3}" y="${H - 8}">${d.toLocaleString("de-DE", { month: "short" })}</text>`);
      }
      const pfade = linien.map((l) => `<polyline fill="none" stroke="${l.f}" stroke-width="2.5" stroke-linejoin="round" points="${l.pk.map(([d, v], k) => {
        const prev = k ? l.pk[k - 1][1] : 0;
        return `${x(d)},${y(prev)} ${x(d)},${y(v)}`;
      }).join(" ")}"/><circle cx="${x(bis)}" cy="${y(l.sum)}" r="4" fill="${l.f}"/>`).join("");
      return `<div class="block"><h3>📈 Saisonverlauf <span class="klein">(Kilometer aufsummiert)</span></h3>
        <svg viewBox="0 0 ${B} ${H}" class="diagramm">${gitter.join("")}${monate.join("")}${pfade}</svg>
        <div class="legende">${linien.map((l) => `<span><i style="background:${l.f}"></i>${esc(l.p)} ${zahl(l.sum)} km</span>`).join("")}</div></div>`;
    })();

    // km je Monat
    const monatsBlock = (() => {
      const [j] = s.split("/").map(Number);
      const ms = [];
      for (let m = 10; m <= 15; m++) ms.push(`${j + Math.floor(m / 12)}-${String((m % 12) + 1).padStart(2, "0")}`);
      const extra = [...new Set(liste.map((e) => e.datum?.slice(0, 7)).filter((m) => m && !ms.includes(m)))].sort();
      const alleM = [...extra.filter((m) => m < ms[0]), ...ms, ...extra.filter((m) => m > ms[ms.length - 1])];
      const max = Math.max(1, ...alleM.flatMap((m) => personen.map((p) => kz[p].monate[m] || 0)));
      return `<div class="block"><h3>🗓 Kilometer je Monat</h3><div class="monate">${alleM.map((m) => `<div class="monat">
          <div class="saeulen">${personen.map((p, i) => {
            const v = kz[p].monate[m] || 0;
            return `<div class="saeule" title="${esc(p)}: ${zahl(v)} km" style="height:${Math.max(v ? 4 : 0, (v / max) * 100)}%;background:${this._farbe(p, i)}">${v >= max * 0.25 ? `<span>${zahl(v, 0)}</span>` : ""}</div>`;
          }).join("")}</div>
          <div class="mname">${new Date(`${m}-01T00:00:00`).toLocaleString("de-DE", { month: "short" })}</div></div>`).join("")}</div></div>`;
    })();

    // Bestleistungen
    const best = `<div class="block"><h3>🥇 Bestleistungen</h3><div class="bestraster">${personen.map((p, i) => {
      const z = kz[p], f = this._farbe(p, i);
      const zeile = (sym, titel, e, wert) => `<div class="best"><span>${sym}</span><div><div class="klein">${titel}</div>${e ? `<b>${wert}</b><div class="klein">${datum(e.datum)}${e.loipe ? ` · ${esc(loipeName(e.loipe, e))}` : ""}</div>` : `<span class="klein">noch offen</span>`}</div></div>`;
      const bild = this._bild(p);
      return `<div class="bestkarte" style="border-top:4px solid ${f}"><b style="color:${f};display:flex;align-items:center;gap:6px">${bild ? `<img src="${esc(bild)}" alt="" style="width:24px;height:24px;border-radius:50%;object-fit:cover">` : ""}${esc(p)}</b>
        ${zeile("📏", "Längste Tour", z.laengste, z.laengste ? `${zahl(z.laengste.km)} km` : "")}
        ${zeile("⛰️", "Meiste Höhenmeter", z.meisteHm, z.meisteHm ? `${zahl(z.meisteHm.hm_auf, 0)} Hm` : "")}
        ${zeile("⚡", "Schnellste Einheit (ab 5 km)", z.schnellste, z.schnellste ? `${zahl(z.schnellste.tempo)} km/h` : "")}</div>`;
    }).join("")}</div></div>`;

    // Lieblingsloipen
    const zaehl = {};
    personen.forEach((p) => Object.entries(kz[p].loipen).forEach(([id, n]) => ((zaehl[id] = zaehl[id] || {})[p] = n)));
    const top = Object.entries(zaehl).map(([id, z]) => [id, z, Object.values(z).reduce((a, b) => a + b, 0)]).sort((a, b) => b[2] - a[2]).slice(0, 6);
    const lieblinge = `<div class="block"><h3>❤️ Lieblingsloipen</h3>${top.length ? top.map(([id, z, n]) => `<div class="lieb"><div class="lname">${esc(loipeName(id))}</div>
        <div class="lpunkte">${personen.map((p, i) => (z[p] ? `<span class="chip" style="background:${this._farbe(p, i)}">${esc(p)} ${z[p]}×</span>` : "")).join("")}</div></div>`).join("") : `<div class="klein">Sobald ihr unterwegs wart, stehen hier eure meistgelaufenen Loipen.</div>`}</div>`;

    // letzte Einheiten
    const letzte = liste.slice(0, 12);
    const einheiten = `<div class="block"><h3>🎿 Letzte Einheiten</h3>${letzte.length ? `<table>${letzte.map((e) => `<tr>
        <td>${datum(e.datum)}</td>
        <td>${(e.laeufer || []).map((p) => `<span class="punkt" style="background:${this._farbe(p, personen.indexOf(p))}" title="${esc(p)}"></span>`).join("")} ${esc((e.laeufer || []).join(" & ") || "–")}</td>
        <td class="zahl">${zahl(e.km || 0)} km</td>
        <td class="zahl">${e.dauer_min != null ? std(e.dauer_min) : ""}</td>
        <td>${e.loipe ? esc(loipeName(e.loipe, e)) : `<span class="klein">Loipe unbekannt</span>`}${e.quelle === "uhr" ? ` <span class="klein">⌚</span>` : ""}</td></tr>`).join("")}</table>` : `<div class="klein">Noch keine Einheit in dieser Saison. Mit verbundener Uhr kommen eure Langlauf-Aktivitäten automatisch hierher.</div>`}</div>`;

    const sync = tb.sync || {};
    const kopf = `<div class="kopf">
      ${this._config.zurueck ? `<button id="heim" title="Zurück zum HomeHub">⬅ HomeHub</button>` : ""}
      <div class="titel">📒 Langlauf-Tagebuch</div>
      <select id="saison">${saisons.map((x) => `<option ${x === s ? "selected" : ""}>Saison ${esc(x)}</option>`).join("")}</select>
      <div class="uhren">${(tb.konten || []).length ? `⌚ ${tb.konten.map((k) => esc(k)).join(" · ")} verbunden${sync.letzter_versuch ? ` · Abgleich ${esc(datumText(sync.letzter_versuch))}` : ""}${sync.fehler ? ` · ⚠️ ${esc(sync.fehler)}` : ""}` : "⌚ keine Uhr verbunden"}</div>
      <button id="sync">⟳ Abgleichen</button>
      <button id="zurkarte">📤 Hochladen & Spuren</button>
    </div>
    ${tb.pruefen?.length ? `<div class="block warnung">⌚ ${tb.pruefen.length} Aktivität(en) warten auf „War das Langlauf?“ – im Karten-Tab unter 📒 Tagebuch bestätigen.</div>` : ""}`;

    this._root.innerHTML = `<style>
      :host { display:block; }
      ha-card { padding:12px; }
      .kopf { display:flex; flex-wrap:wrap; align-items:center; gap:8px; margin-bottom:10px; }
      .titel { font-size:1.3em; font-weight:600; margin-right:auto; }
      .uhren { font-size:.8em; color:var(--secondary-text-color); flex-basis:100%; order:5; }
      select, button { font:inherit; font-size:.85em; padding:4px 10px; border-radius:14px; border:1px solid var(--divider-color); background:var(--card-background-color); color:var(--primary-text-color); cursor:pointer; }
      .raster { display:grid; grid-template-columns: minmax(0,1.1fr) minmax(0,1fr); gap:12px; }
      @media (max-width: 900px) { .raster { grid-template-columns: minmax(0,1fr); } }
      .spalte { display:flex; flex-direction:column; gap:12px; min-width:0; }
      .block { background:var(--secondary-background-color); border-radius:12px; padding:12px 14px; }
      .block h3 { margin:0 0 8px; font-size:1em; }
      .warnung { background:rgba(255,109,0,.15); margin-bottom:10px; font-size:.9em; }
      .klein { font-size:.8em; color:var(--secondary-text-color); }
      .duellkopf { display:flex; align-items:center; justify-content:space-between; font-size:1.25em; font-weight:700; }
      .pers { display:flex; align-items:center; gap:8px; color:var(--f); }
      .kreis { width:44px; height:44px; border-radius:50%; background:var(--f); color:#fff; display:inline-flex; align-items:center; justify-content:center; font-size:.9em; object-fit:cover; box-sizing:border-box; }
      .vs { color:var(--secondary-text-color); font-size:.8em; font-weight:500; }
      .fuehrung { text-align:center; margin:8px 0 10px; font-size:.95em; }
      .zeile { display:grid; grid-template-columns: 90px 1fr 90px; align-items:center; gap:8px; margin:7px 0; }
      .wert { font-size:.95em; font-variant-numeric:tabular-nums; }
      .wert.rechts { text-align:right; }
      .wert.sieg { font-weight:700; color:var(--f); }
      .ztitel { text-align:center; font-size:.75em; color:var(--secondary-text-color); margin-bottom:2px; }
      .balken { display:flex; gap:3px; height:8px; }
      .balken .halb { flex:1; display:flex; background:var(--divider-color); border-radius:0 4px 4px 0; overflow:hidden; }
      .balken .halb.links { justify-content:flex-end; border-radius:4px 0 0 4px; }
      .balken .halb div { height:100%; transition:width .6s; }
      .gemeinsam { text-align:center; margin-top:10px; font-size:.9em; }
      .diagramm { width:100%; height:auto; font-size:11px; fill:var(--secondary-text-color); }
      .legende { display:flex; gap:14px; font-size:.85em; margin-top:4px; flex-wrap:wrap; }
      .legende i { display:inline-block; width:14px; height:4px; border-radius:2px; margin-right:6px; vertical-align:middle; }
      .monate { display:flex; gap:6px; align-items:flex-end; height:150px; }
      .monat { flex:1; display:flex; flex-direction:column; height:100%; min-width:0; }
      .saeulen { flex:1; display:flex; align-items:flex-end; gap:2px; border-bottom:1px solid var(--divider-color); }
      .saeule { flex:1; border-radius:3px 3px 0 0; position:relative; min-width:4px; transition:height .6s; }
      .saeule span { position:absolute; top:2px; left:0; right:0; text-align:center; font-size:10px; color:#fff; }
      .mname { text-align:center; font-size:.75em; color:var(--secondary-text-color); margin-top:3px; }
      .bestraster { display:grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap:10px; }
      .bestkarte { background:var(--card-background-color); border-radius:10px; padding:8px 10px; }
      .best { display:flex; gap:8px; margin-top:8px; font-size:.95em; }
      .lieb { display:flex; justify-content:space-between; align-items:center; gap:8px; padding:5px 0; border-bottom:1px solid var(--divider-color); }
      .lieb:last-child { border-bottom:none; }
      .lname { font-size:.92em; min-width:0; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
      .chip { color:#fff; border-radius:10px; padding:1px 8px; font-size:.75em; margin-left:4px; white-space:nowrap; }
      table { width:100%; border-collapse:collapse; font-size:.88em; }
      td { padding:5px 4px; border-bottom:1px solid var(--divider-color); vertical-align:top; }
      tr:last-child td { border-bottom:none; }
      td.zahl { text-align:right; white-space:nowrap; font-variant-numeric:tabular-nums; }
      .punkt { display:inline-block; width:9px; height:9px; border-radius:50%; margin-right:2px; }
    </style>
    <ha-card>${kopf}
      <div class="raster">
        <div class="spalte">${duell}${verlauf}${monatsBlock}</div>
        <div class="spalte">${best}${lieblinge}${einheiten}</div>
      </div>
    </ha-card>`;
    this._root.getElementById("saison").addEventListener("change", (ev) => {
      this._saison = ev.target.value.replace("Saison ", "");
      this._zeichnen();
    });
    this._root.getElementById("sync").addEventListener("click", async (ev) => {
      ev.target.disabled = true;
      ev.target.textContent = "Gleiche ab …";
      try {
        await this._hass.callApi("POST", "langlauf_allgaeu/tagebuch", { aktion: "sync" });
      } finally {
        this._laden(true);
      }
    });
    this._root.getElementById("heim")?.addEventListener("click", () => {
      history.pushState(null, "", this._config.zurueck);
      window.dispatchEvent(new CustomEvent("location-changed"));
    });
    this._root.getElementById("zurkarte").addEventListener("click", () => {
      const basis = location.pathname.split("/").slice(0, 2).join("/");
      history.pushState(null, "", `${basis}/${this._config.karte_pfad}#tagebuch`);
      window.dispatchEvent(new CustomEvent("location-changed"));
    });
  }
}

if (!customElements.get("langlauf-tagebuch-card")) {
  customElements.define("langlauf-tagebuch-card", LanglaufTagebuchCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "langlauf-tagebuch-card",
    name: "Langlauf Allgäu – Tagebuch",
    description: "Saison-Duell, Verlauf, Monate, Bestleistungen und Lieblingsloipen",
  });
}
