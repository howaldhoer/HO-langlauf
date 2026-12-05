// Langlauf Allgäu – Kartenkarte für Home Assistant
// Zeigt Loipenverläufe (OpenStreetMap), Gebietsstatus (loipen-allgaeu.de),
// Filter, Favoriten und Details. Daten kommen über die angemeldete HA-API.

const LEAFLET_JS = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.js";
const LEAFLET_CSS = "https://cdn.jsdelivr.net/npm/leaflet@1.9.4/dist/leaflet.css";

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
const SPEICHER = "langlauf_karte_filter_v1";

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

function alterText(h) {
  if (h === null || h === undefined) return "keine Meldung";
  if (h < 1) return "vor weniger als 1 h";
  if (h < 48) return `vor ${Math.round(h)} h`;
  return `vor ${Math.round(h / 24)} Tagen`;
}
function datumText(iso) {
  if (!iso) return "–";
  const d = new Date(iso);
  return d.toLocaleString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
function gruppe(st) {
  return st === "keine_meldung" ? "unbekannt" : st;
}

class LanglaufKarteCard extends HTMLElement {
  setConfig(config) {
    this._config = { hoehe: "calc(100vh - 120px)", ...config };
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
    const standard = { status: ["skating_gespurt", "nur_klassisch", "nicht_gespurt", "unbekannt"], fav: false, maxKm: 0, nurSkating: false };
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
    this._auswahl = null;
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `
      <link rel="stylesheet" href="${LEAFLET_CSS}">
      <style>
        :host { display:block; }
        ha-card { overflow:hidden; display:flex; flex-direction:column; height:${this._config.hoehe}; min-height:480px; }
        .kopf { display:flex; flex-wrap:wrap; gap:6px; align-items:center; padding:8px 10px; border-bottom:1px solid var(--divider-color); }
        .titel { font-weight:600; font-size:1.05em; margin-right:8px; }
        .stand { font-size:.8em; color:var(--secondary-text-color); margin-right:auto; }
        .chip { border:1px solid var(--divider-color); border-radius:14px; padding:3px 10px; font-size:.82em; cursor:pointer; user-select:none; background:var(--card-background-color); color:var(--primary-text-color); display:inline-flex; align-items:center; gap:5px; }
        .chip.an { background:var(--primary-color); color:var(--text-primary-color, #fff); border-color:var(--primary-color); }
        .punkt { width:9px; height:9px; border-radius:50%; display:inline-block; }
        select, button.knopf { font:inherit; font-size:.82em; border:1px solid var(--divider-color); border-radius:14px; padding:3px 8px; background:var(--card-background-color); color:var(--primary-text-color); cursor:pointer; }
        .inhalt { flex:1; display:flex; min-height:0; }
        #karte { flex:1; min-width:0; }
        .seite { width:360px; overflow:auto; border-left:1px solid var(--divider-color); }
        @media (max-width: 800px) { .inhalt { flex-direction:column; } #karte { flex:none; height:55%; } .seite { width:auto; border-left:none; border-top:1px solid var(--divider-color); flex:1; } }
        .zeile { padding:8px 10px; border-bottom:1px solid var(--divider-color); cursor:pointer; display:flex; gap:8px; align-items:flex-start; }
        .zeile:hover { background:var(--secondary-background-color); }
        .zeile .name { font-weight:500; }
        .klein { font-size:.8em; color:var(--secondary-text-color); }
        .badge { display:inline-block; font-size:.72em; padding:1px 7px; border-radius:9px; color:#fff; white-space:nowrap; }
        .stern { cursor:pointer; font-size:1.2em; line-height:1; color:var(--secondary-text-color); }
        .stern.an { color:#f4b400; }
        .detail { padding:10px 12px; }
        .detail h2 { margin:4px 0 6px; font-size:1.2em; display:flex; gap:8px; align-items:center; }
        .raster { display:grid; grid-template-columns: auto 1fr; gap:3px 10px; font-size:.88em; margin:8px 0; }
        .raster b { font-weight:500; color:var(--secondary-text-color); }
        table { width:100%; border-collapse:collapse; font-size:.8em; margin-top:6px; }
        th, td { text-align:left; padding:4px 3px; border-bottom:1px solid var(--divider-color); vertical-align:top; }
        .hinweis { font-size:.75em; color:var(--secondary-text-color); margin-top:10px; line-height:1.4; }
        a { color:var(--primary-color); }
        .legende { background:rgba(255,255,255,.92); color:#222; padding:6px 8px; border-radius:6px; font-size:12px; line-height:1.5; box-shadow:0 1px 4px rgba(0,0,0,.3); }
        .legende i { display:inline-block; width:18px; height:0; border-top:4px solid; vertical-align:middle; margin-right:5px; }
        .fehler { padding:16px; color:var(--error-color); }
        .leer { padding:16px; color:var(--secondary-text-color); }
      </style>
      <ha-card>
        <div class="kopf">
          <span class="titel">⛷️ Langlauf Allgäu</span>
          <span class="stand" id="stand">lädt …</span>
          <button class="knopf" id="aktualisieren" title="Loipenstatus jetzt abrufen">⟳ Abrufen</button>
        </div>
        <div class="kopf" id="filter"></div>
        <div class="inhalt">
          <div id="karte"></div>
          <div class="seite" id="seite"><div class="leer">Lade Daten …</div></div>
        </div>
      </ha-card>`;
    this._root = root;
    root.getElementById("aktualisieren").addEventListener("click", () => this._abrufen());
    this._filterZeichnen();

    try {
      const L = await ladeLeaflet();
      this._L = L;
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
    this._karte = L.map(el, { preferCanvas: true, zoomControl: true }).setView([47.65, 10.35], 9);
    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 18,
      referrerPolicy: "strict-origin-when-cross-origin",
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank">OpenStreetMap</a>-Mitwirkende · Status: <a href="http://www.loipen-allgaeu.de/" target="_blank">loipen-allgaeu.de</a>',
    }).addTo(this._karte);
    this._wegeEbene = L.layerGroup().addTo(this._karte);
    this._punktEbene = L.layerGroup().addTo(this._karte);
    const legende = L.control({ position: "bottomleft" });
    legende.onAdd = () => {
      const d = L.DomUtil.create("div", "legende");
      d.innerHTML = `
        <div><i style="border-color:${FARBE.skating_gespurt}"></i>Skating gespurt</div>
        <div><i style="border-color:${FARBE.nur_klassisch}"></i>Nur klassisch gespurt</div>
        <div><i style="border-color:${FARBE.nicht_gespurt}"></i>Nicht gespurt</div>
        <div><i style="border-color:${FARBE.unbekannt}"></i>Unbekannt / veraltet</div>
        <div><i style="border-color:#555;border-top-style:dashed"></i>Strecke nur klassisch</div>
        <div style="opacity:.75">Farbe = Gebietsstatus</div>`;
      return d;
    };
    legende.addTo(this._karte);
    new ResizeObserver(() => this._karte && this._karte.invalidateSize()).observe(el);
  }

  async _ladeDaten() {
    try {
      this._daten = await this._hass.callApi("GET", "langlauf_allgaeu/daten");
      this._standZeigen();
      this._zeichnen();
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
    } catch (e) {
      /* Geometrie optional */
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
    const neueste = meldungen.length ? datumText(meldungen[meldungen.length - 1]) : "–";
    const teile = [
      d.laeuft ? "⏳ Abruf läuft …" : `Abruf: ${datumText(q.letzter_erfolg)}`,
      `neueste Meldung: ${neueste}`,
    ];
    if (q.fehler) teile.push(`⚠️ ${q.fehler}`);
    if (!this._geometrie?.wege?.length) teile.push("Streckenverläufe werden geladen …");
    this._root.getElementById("stand").textContent = teile.join(" · ");
  }

  _sichtbar(key) {
    const g = this._daten?.gebiete?.[key];
    if (!g) return false;
    const f = this._filter;
    if (!f.status.includes(gruppe(g.status))) return false;
    if (f.fav && !g.favorit) return false;
    if (f.maxKm && (g.entfernung_km === null || g.entfernung_km === undefined || g.entfernung_km > f.maxKm)) return false;
    return true;
  }

  _filterZeichnen() {
    const el = this._root.getElementById("filter");
    const f = this._filter;
    el.innerHTML =
      STATUS_FILTER.map(
        ([k, t]) => `<span class="chip ${f.status.includes(k) ? "an" : ""}" data-status="${k}"><span class="punkt" style="background:${FARBE[k]}"></span>${t}</span>`
      ).join("") +
      `<span class="chip ${f.fav ? "an" : ""}" data-fav="1">★ Favoriten</span>
       <span class="chip ${f.nurSkating ? "an" : ""}" data-skating="1">Nur Skating-Strecken</span>
       <select id="maxkm" title="Luftlinie ab Zuhause">
         ${[0, 20, 30, 45, 60, 80].map((v) => `<option value="${v}" ${f.maxKm === v ? "selected" : ""}>${v ? `≤ ${v} km Luftlinie` : "Alle Entfernungen"}</option>`).join("")}
       </select>`;
    el.querySelectorAll("[data-status]").forEach((c) =>
      c.addEventListener("click", () => {
        const k = c.dataset.status;
        f.status = f.status.includes(k) ? f.status.filter((x) => x !== k) : [...f.status, k];
        this._filterGeaendert();
      })
    );
    el.querySelector("[data-fav]").addEventListener("click", () => {
      f.fav = !f.fav;
      this._filterGeaendert();
    });
    el.querySelector("[data-skating]").addEventListener("click", () => {
      f.nurSkating = !f.nurSkating;
      this._filterGeaendert();
    });
    el.querySelector("#maxkm").addEventListener("change", (e) => {
      f.maxKm = Number(e.target.value);
      this._filterGeaendert();
    });
  }

  _filterGeaendert() {
    this._filterSpeichern();
    this._filterZeichnen();
    this._zeichnen();
  }

  _zeichnen() {
    if (!this._daten || !this._karte) return;
    this._zeichnePunkte();
    this._zeichneWege();
    if (this._auswahl && this._daten.gebiete[this._auswahl]) this._zeigeDetail(this._auswahl);
    else this._zeigeListe();
  }

  _zeichnePunkte() {
    const L = this._L;
    this._punktEbene.clearLayers();
    for (const [key, g] of Object.entries(this._daten.gebiete)) {
      if (g.lat === undefined || g.lat === null || !this._sichtbar(key)) continue;
      const m = L.circleMarker([g.lat, g.lon], {
        radius: g.favorit ? 9 : 7,
        color: g.favorit ? "#f4b400" : "#fff",
        weight: g.favorit ? 3 : 2,
        fillColor: FARBE[g.status],
        fillOpacity: g.frische === "aktuell" ? 1 : 0.6,
      });
      m.bindTooltip(`${esc(g.name)} – ${esc(g.status_text)}`);
      m.on("click", () => this._zeigeDetail(key, true));
      m.addTo(this._punktEbene);
    }
  }

  _zeichneWege() {
    if (!this._geometrie?.wege || !this._karte || !this._daten) return;
    const L = this._L;
    this._wegeEbene.clearLayers();
    const renderer = this._renderer || (this._renderer = L.canvas({ padding: 0.3 }));
    for (const w of this._geometrie.wege) {
      const g = w.gb ? this._daten.gebiete[w.gb] : null;
      if (g && !this._sichtbar(w.gb)) continue;
      if (!g && (this._filter.fav || this._filter.maxKm || !this._filter.status.includes("unbekannt"))) continue;
      const skatingStrecke = (w.g || "").includes("skating");
      if (this._filter.nurSkating && !skatingStrecke) continue;
      const nurKlassisch = w.g === "classic";
      const farbe = g ? FARBE[g.status] : FARBE.unbekannt;
      const linie = L.polyline(w.c, {
        renderer,
        color: farbe,
        weight: skatingStrecke ? 4 : 3,
        opacity: g ? (g.frische === "aktuell" ? 0.9 : 0.55) : 0.4,
        dashArray: nurKlassisch ? "6 6" : w.g ? null : "2 6",
      });
      const technik = w.g ? w.g.replace("classic", "klassisch").replace("+", " + ") : "Technik unbekannt";
      linie.bindTooltip(`${esc(w.n || "Loipenabschnitt")} · ${esc(technik)}${w.l ? " · beleuchtet" : ""}${g ? ` · ${esc(g.name)}` : ""}`, { sticky: true });
      if (w.gb) linie.on("click", () => this._zeigeDetail(w.gb, false));
      linie.addTo(this._wegeEbene);
    }
  }

  _sortiert() {
    return Object.entries(this._daten.gebiete)
      .filter(([k]) => this._sichtbar(k))
      .sort(([, a], [, b]) =>
        (RANG[a.status] - RANG[b.status]) ||
        ((b.meldung?.km_skating_gespurt || 0) - (a.meldung?.km_skating_gespurt || 0)) ||
        ((a.entfernung_km ?? 999) - (b.entfernung_km ?? 999))
      );
  }

  _zeigeListe() {
    this._auswahl = null;
    const liste = this._sortiert();
    const el = this._root.getElementById("seite");
    if (!liste.length) {
      el.innerHTML = `<div class="leer">Keine Gebiete für diese Filter.</div>`;
      return;
    }
    el.innerHTML = liste
      .map(([key, g]) => {
        const m = g.meldung || {};
        return `<div class="zeile" data-key="${esc(key)}">
          <span class="stern ${g.favorit ? "an" : ""}" data-stern="${esc(key)}" title="Favorit">${g.favorit ? "★" : "☆"}</span>
          <div style="flex:1">
            <div class="name">${esc(g.name)}</div>
            <div class="klein">Skating ${km(m.km_skating_gespurt)} von ${km(g.skating_km_gesamt)} · Klassisch ${km(m.km_klassisch_gespurt)}</div>
            <div class="klein">${g.entfernung_km != null ? `${Math.round(g.entfernung_km)} km Luftlinie · ` : ""}Meldung ${esc(alterText(g.alter_h))}</div>
          </div>
          <span class="badge" style="background:${FARBE[g.status]};opacity:${g.frische === "aktuell" ? 1 : 0.65}">${esc(g.status_text)}</span>
        </div>`;
      })
      .join("");
    el.querySelectorAll(".zeile").forEach((z) => z.addEventListener("click", () => this._zeigeDetail(z.dataset.key, true)));
    el.querySelectorAll("[data-stern]").forEach((s) =>
      s.addEventListener("click", (e) => {
        e.stopPropagation();
        this._favorit(s.dataset.stern);
      })
    );
  }

  async _favorit(key) {
    const g = this._daten.gebiete[key];
    await this._hass.callService("langlauf_allgaeu", "favorit_setzen", { gebiet: key, favorit: !g.favorit });
    g.favorit = !g.favorit;
    this._zeichnen();
  }

  _zeigeDetail(key, zoomen) {
    const g = this._daten.gebiete[key];
    if (!g) return;
    this._auswahl = key;
    const m = g.meldung || {};
    const gespurt = (v) => (v === true ? "✅" : v === false ? "❌" : "❔");
    const loipen = (g.loipen || [])
      .map(
        (l) => `<tr>
          <td><b>${esc(l.name)}</b>${l.startpunkt ? `<div class="klein">Start: ${esc(l.startpunkt)}${l.starthoehe_m ? `, ${l.starthoehe_m} m` : ""}</div>` : ""}</td>
          <td>${esc(l.schwierigkeit || "–")}${l.max_hoehendiff_m != null ? `<div class="klein">Δ ${l.max_hoehendiff_m} m</div>` : ""}</td>
          <td>${l.skating_km ? `${gespurt(l.skating_gespurt)} ${km(l.skating_km)}` : "–"}</td>
          <td>${l.klassisch_km ? `${gespurt(l.klassisch_gespurt)} ${km(l.klassisch_km)}` : "–"}</td>
        </tr>`
      )
      .join("");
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
      <span class="klein"> · Meldung ${esc(alterText(g.alter_h))}</span>
      <div class="raster">
        <b>Skating gespurt</b><span>${km(m.km_skating_gespurt)} von ${km(g.skating_km_gesamt)}</span>
        <b>Klassisch gespurt</b><span>${km(m.km_klassisch_gespurt)} von ${km(g.klassisch_km_gesamt)}</span>
        <b>Schneehöhe</b><span>${m.schneehoehe_cm != null ? `${m.schneehoehe_cm} cm` : "–"}</span>
        <b>Meldung vom</b><span>${esc(datumText(m.gemeldet_am))}</span>
        <b>Quelle</b><span>${g.quelle ? `<a href="${esc(g.quelle.url)}" target="_blank">${esc(g.quelle.name)}</a> (offiziell gemeldet)` : "–"}</span>
        <b>Abgerufen</b><span>${esc(datumText(m.abgerufen_am))}</span>
        <b>Höhenlage</b><span>${g.hoehe_min ? `${g.hoehe_min}${g.hoehe_max !== g.hoehe_min ? `–${g.hoehe_max}` : ""} m` : "–"}</span>
        <b>Entfernung</b><span>${g.entfernung_km != null ? `${Math.round(g.entfernung_km)} km Luftlinie` : "unbekannt"}</span>
      </div>
      ${g.beschreibung ? `<div class="klein" style="margin:6px 0">${esc(g.beschreibung)}</div>` : ""}
      <table><tr><th>Loipe</th><th>Schwierigkeit</th><th>Skating</th><th>Klassisch</th></tr>${loipen || `<tr><td colspan="4">Keine Loipen-Details</td></tr>`}</table>
      <div style="margin-top:8px; display:flex; gap:10px; flex-wrap:wrap">${links.join("")}</div>
      <div class="hinweis">
        ✅/❌ = laut Meldung gespurt/nicht gespurt. Ist die Meldung älter als 7 Tage, gilt „0 km“ als unbekannt.<br>
        Standortpunkt: ${esc(g.geo_quelle || "unbekannt")}.<br>
        Linien: Streckenverläufe aus OpenStreetMap, automatisch dem nächstgelegenen Gebiet zugeordnet (ungefähr).
      </div>
    </div>`;
    el.querySelector("#zurueck").addEventListener("click", () => this._zeigeListe());
    el.querySelector("#stern").addEventListener("click", () => this._favorit(key));
    if (zoomen && g.lat != null) this._karte.setView([g.lat, g.lon], Math.max(this._karte.getZoom(), 12));
  }
}

if (!customElements.get("langlauf-karte-card")) {
  customElements.define("langlauf-karte-card", LanglaufKarteCard);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "langlauf-karte-card",
    name: "Langlauf Allgäu – Karte",
    description: "Loipenverläufe, Status, Filter und Favoriten",
  });
}
