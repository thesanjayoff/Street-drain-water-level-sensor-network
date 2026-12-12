const state = {
  lang: "en",
  config: null,
  translations: {},
  sites: [],
  alerts: [],
  authToken: "",
  authRole: "",
  map: null,
  markers: [],
  selectedWard: "all",
  selectedStatus: "all",
  selectedStructure: "all",
};

function authHeaders(extra = {}) {
  const h = { ...extra };
  if (state.authToken) h.Authorization = `Bearer ${state.authToken}`;
  return h;
}

const STATE_COLORS = {
  normal: "#1b8a5a",
  watch: "#c87b00",
  high: "#d94e1f",
  overflow: "#a9152c",
  suspect: "#7c4dff",
  no_data: "#6b7280",
};

function t(key, vars = {}) {
  let str = state.translations[key] || key;
  const appName = state.config
    ? (state.lang === "ta" ? state.config.app_name_ta : state.config.app_name)
    : "Neermattam";
  str = str.replaceAll("{appName}", appName);
  for (const [k, v] of Object.entries(vars)) {
    str = str.replaceAll(`{${k}}`, String(v));
  }
  return str;
}

function rorArrow(ror) {
  if (ror === null || ror === undefined) return "•";
  if (ror >= 3.0) return "↑";
  if (ror >= 0.8) return "↗";
  if (ror <= -0.8) return "↘";
  return "→";
}

function escapeHtml(s) {
  return String(s ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

async function loadTranslations(lang) {
  const res = await fetch(`/dashboard/i18n/${lang}.json`);
  state.translations = await res.json();
  state.lang = lang;
  document.documentElement.lang = lang;
  applyTranslations();
}

function applyTranslations() {
  if (!state.config) return;
  document.title = t("appTitle");
  document.getElementById("app-brand-name").textContent =
    state.lang === "ta" ? state.config.app_name_ta : state.config.app_name;
  document.getElementById("app-tagline").textContent =
    state.lang === "ta" ? state.config.tagline_ta : state.config.tagline_en;
  document.getElementById("footer-verified-date").textContent =
    t("verifiedAsOf", { date: state.config.emergency_numbers_verified_date });

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    el.textContent = t(key);
  });
  renderFilters();
  renderLegend();
  renderSites();
  renderStormTable();
  renderVolunteerConsole();
}

function renderLegend() {
  const el = document.getElementById("map-legend");
  const keys = ["normal", "watch", "high", "overflow", "suspect", "no_data"];
  el.innerHTML = keys
    .map(
      (k) =>
        `<span><span class="pill state-${k}">${escapeHtml(t(`state_${k}`))}</span></span>`
    )
    .join("");
}

function renderFilters() {
  const wardSel = document.getElementById("filter-ward");
  const statusSel = document.getElementById("filter-status");
  const structSel = document.getElementById("filter-structure");
  const wards = [...new Set(state.sites.map((s) => s.ward))];

  wardSel.innerHTML =
    `<option value="all">${escapeHtml(t("filterAllWards"))}</option>` +
    wards.map((w) => `<option value="${escapeHtml(w)}">${escapeHtml(w)}</option>`).join("");
  wardSel.value = state.selectedWard;

  const statuses = ["normal", "watch", "high", "overflow", "suspect", "no_data"];
  statusSel.innerHTML =
    `<option value="all">${escapeHtml(t("filterAllStatuses"))}</option>` +
    statuses.map((s) => `<option value="${s}">${escapeHtml(t(`state_${s}`))}</option>`).join("");
  statusSel.value = state.selectedStatus;

  const structs = ["street_drain", "culvert", "underpass", "lake_inlet"];
  structSel.innerHTML =
    `<option value="all">${escapeHtml(t("filterAllStructures"))}</option>` +
    structs.map((s) => `<option value="${s}">${escapeHtml(s.replace("_", " "))}</option>`).join("");
  structSel.value = state.selectedStructure;
}

function filteredSites() {
  return state.sites.filter((s) => {
    if (state.selectedWard !== "all" && s.ward !== state.selectedWard) return false;
    if (state.selectedStatus !== "all" && s.effective_state !== state.selectedStatus) return false;
    if (state.selectedStructure !== "all" && s.structure_type !== state.selectedStructure) return false;
    return true;
  });
}

function siteName(site) {
  return state.lang === "ta" ? site.name_ta : site.name;
}

function renderSites() {
  const list = filteredSites();
  const counts = {};
  for (const s of state.sites) {
    counts[s.effective_state] = (counts[s.effective_state] || 0) + 1;
  }
  document.getElementById("summary-pills").innerHTML = Object.entries(counts)
    .map(([k, v]) => `<span class="pill state-${k}">${escapeHtml(t(`state_${k}`))}: ${v}</span>`)
    .join("");

  const container = document.getElementById("site-cards-list");
  container.innerHTML = list
    .map((s) => {
      const latest = s.latest || {};
      const cap = latest.capacity_pct !== null && latest.capacity_pct !== undefined ? `${latest.capacity_pct}%` : "—";
      const ror = latest.rate_of_rise_cm_per_10m;
      const ageTxt = s.data_age_min !== null ? t("minsAgo", { m: s.data_age_min }) : "—";
      const hStatus = s.health ? t(`health_${s.health.status}`) : "—";
      return `
        <article class="site-card" data-state="${escapeHtml(s.effective_state)}">
          <div class="site-card-head">
            <div>
              <h3 class="site-card-title">${escapeHtml(siteName(s))}</h3>
              <small>${escapeHtml(s.ward)} • ${escapeHtml(s.structure_type.replace("_", " "))}</small>
            </div>
            <span class="pill state-${escapeHtml(s.effective_state)}">
              ${rorArrow(ror)} ${escapeHtml(t(`state_${s.effective_state}`))}
            </span>
          </div>
          <div class="site-meta">
            <span><strong>${escapeHtml(t("capacity"))}:</strong> ${escapeHtml(cap)}</span>
            <span><strong>${escapeHtml(t("rateOfRise"))}:</strong> ${ror !== null && ror !== undefined ? escapeHtml(t("cmPer10m", { v: ror })) : "—"}</span>
            <span><strong>${escapeHtml(t("dataAge"))}:</strong> ${escapeHtml(ageTxt)}</span>
            <span><strong>${escapeHtml(t("sensorHealth"))}:</strong> ${escapeHtml(hStatus)}</span>
          </div>
          ${s.location_generalized ? `<small>${escapeHtml(t("locationGeneralized"))}</small>` : ""}
          <div>
            <button type="button" class="btn-small open-site-btn" data-site="${escapeHtml(s.site_id)}">${escapeHtml(t("siteDetails"))}</button>
          </div>
        </article>
      `;
    })
    .join("");

  container.querySelectorAll(".open-site-btn").forEach((btn) => {
    btn.addEventListener("click", () => openSiteModal(btn.dataset.site));
  });

  renderMapMarkers(list);
}

function initMap() {
  const container = document.getElementById("map-container");
  const fallbackSvg = document.getElementById("offline-map-fallback");
  if (typeof window.maplibregl === "undefined") {
    container.style.display = "none";
    fallbackSvg.classList.add("active");
    return;
  }

  try {
    state.map = new window.maplibregl.Map({
      container: "map-container",
      style: {
        version: 8,
        sources: {
          osm: {
            type: "raster",
            tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
            tileSize: 256,
            attribution: "© OpenStreetMap contributors",
          },
        },
        layers: [{ id: "osm", type: "raster", source: "osm" }],
      },
      center: [80.235, 12.985],
      zoom: 12.5,
    });
    state.map.on("error", () => {
      // Fall back cleanly if tile network is blocked/offline
      fallbackSvg.classList.add("active");
    });
  } catch {
    fallbackSvg.classList.add("active");
  }
}

function renderMapMarkers(list) {
  state.markers.forEach((m) => m.remove());
  state.markers = [];

  if (state.map && typeof window.maplibregl !== "undefined") {
    for (const s of list) {
      const el = document.createElement("button");
      el.type = "button";
      el.className = "pill state-" + s.effective_state;
      el.style.border = "2px solid #fff";
      el.style.cursor = "pointer";
      const cap = s.latest?.capacity_pct != null ? `${Math.round(s.latest.capacity_pct)}%` : "?";
      el.textContent = `${rorArrow(s.latest?.rate_of_rise_cm_per_10m)} ${cap}`;
      el.setAttribute("aria-label", `${siteName(s)} (${t(`state_${s.effective_state}`)})`);
      el.addEventListener("click", () => openSiteModal(s.site_id));
      const marker = new window.maplibregl.Marker({ element: el }).setLngLat([s.lon, s.lat]).addTo(state.map);
      state.markers.push(marker);
    }
  }

  // Always update SVG spatial fallback too
  const svg = document.getElementById("offline-map-fallback");
  if (!list.length) {
    svg.innerHTML = "";
    return;
  }
  const lats = list.map((s) => s.lat);
  const lons = list.map((s) => s.lon);
  const minLat = Math.min(...lats) - 0.005;
  const maxLat = Math.max(...lats) + 0.005;
  const minLon = Math.min(...lons) - 0.005;
  const maxLon = Math.max(...lons) + 0.005;

  const points = list
    .map((s) => {
      const x = 60 + ((s.lon - minLon) / Math.max(0.001, maxLon - minLon)) * 680;
      const y = 460 - ((s.lat - minLat) / Math.max(0.001, maxLat - minLat)) * 400;
      const col = STATE_COLORS[s.effective_state] || STATE_COLORS.no_data;
      const cap = s.latest?.capacity_pct != null ? `${Math.round(s.latest.capacity_pct)}%` : "?";
      return `
        <g class="svg-pin" data-site="${escapeHtml(s.site_id)}" style="cursor:pointer">
          <circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="15" fill="${col}" stroke="#fff" stroke-width="2.5"></circle>
          <text x="${x.toFixed(1)}" y="${(y + 4).toFixed(1)}" text-anchor="middle" fill="#fff" font-size="10" font-weight="700">${escapeHtml(cap)}</text>
          <text x="${x.toFixed(1)}" y="${(y + 28).toFixed(1)}" text-anchor="middle" fill="#12202b" font-size="10">${escapeHtml(s.site_id)}</text>
        </g>
      `;
    })
    .join("");
  svg.innerHTML = `<rect width="800" height="520" fill="none"/>${points}`;
  svg.querySelectorAll(".svg-pin").forEach((pin) => {
    pin.addEventListener("click", () => openSiteModal(pin.dataset.site));
  });
}

function buildLineChartSvg(readings, site) {
  if (!readings.length) return "<p>No readings available.</p>";
  const w = 720, h = 180, pad = 28;
  const levels = readings.map((r) => r.water_level_mm ?? 0);
  const maxY = Math.max(site.drain_depth_mm * 1.15, ...levels, 100);
  const pts = readings.map((r, i) => {
    const x = pad + (i / Math.max(1, readings.length - 1)) * (w - 2 * pad);
    const y = h - pad - ((r.water_level_mm ?? 0) / maxY) * (h - 2 * pad);
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  const threshLine = (mm, color, label) => {
    const y = h - pad - (mm / maxY) * (h - 2 * pad);
    return `<line x1="${pad}" y1="${y.toFixed(1)}" x2="${w - pad}" y2="${y.toFixed(1)}" stroke="${color}" stroke-dasharray="4 4" stroke-width="1.2"/>
            <text x="${w - pad - 4}" y="${(y - 3).toFixed(1)}" text-anchor="end" fill="${color}" font-size="10">${label}</text>`;
  };

  const rainBars = readings
    .map((r, i) => {
      if (!r.rain_tips) return "";
      const x = pad + (i / Math.max(1, readings.length - 1)) * (w - 2 * pad);
      const bh = Math.min(40, r.rain_tips * 2.2);
      return `<rect x="${(x - 2).toFixed(1)}" y="${(h - pad - bh).toFixed(1)}" width="4" height="${bh.toFixed(1)}" fill="rgba(12,94,134,0.35)"/>`;
    })
    .join("");

  return `
    <svg class="chart-svg" viewBox="0 0 ${w} ${h}" role="img" aria-label="Water level and rainfall history chart">
      ${rainBars}
      ${threshLine(site.thresholds_mm.watch, "#c87b00", "Watch")}
      ${threshLine(site.thresholds_mm.high, "#d94e1f", "High")}
      ${threshLine(site.thresholds_mm.overflow, "#a9152c", "Overflow")}
      <polyline fill="none" stroke="#0c5e86" stroke-width="2.5" points="${pts.join(" ")}"/>
    </svg>
  `;
}

async function openSiteModal(siteId) {
  const res = await fetch(`/api/v1/sites/${encodeURIComponent(siteId)}`);
  if (!res.ok) return;
  const data = await res.json();
  const s = data.site;
  const latest = s.latest || {};
  const dlg = document.getElementById("site-dialog");
  document.getElementById("site-dialog-title").textContent = siteName(s);

  const ttoText =
    latest.time_to_overflow_min != null
      ? `<p class="safety-box">${escapeHtml(t("roughTto", { min: latest.time_to_overflow_min, unc: latest.time_to_overflow_uncertainty_min ?? 15 }))}</p>`
      : "";

  const maintRows = (data.maintenance || [])
    .slice(0, 5)
    .map((m) => `<li>${escapeHtml(m.ts.slice(0, 10))} — <strong>${escapeHtml(m.action_type)}</strong>: ${escapeHtml(m.notes)} (${escapeHtml(m.performed_by)})</li>`)
    .join("");

  document.getElementById("site-dialog-body").innerHTML = `
    <div class="site-meta">
      <span class="pill state-${escapeHtml(s.effective_state)}">${escapeHtml(t(`state_${s.effective_state}`))}</span>
      <span><strong>${escapeHtml(t("dataAge"))}:</strong> ${s.data_age_min != null ? escapeHtml(t("minsAgo", { m: s.data_age_min })) : "—"}</span>
      <span><strong>${escapeHtml(t("qualityFlag"))}:</strong> ${escapeHtml(latest.quality_flag || "no_data")} (${escapeHtml(t("confidence"))}: ${latest.confidence ?? "—"})</span>
      <span><strong>${escapeHtml(t("battery"))}:</strong> ${latest.battery_mv ?? "—"} mV</span>
      <span><strong>${escapeHtml(t("signal"))}:</strong> ${latest.rssi ?? "—"} dBm / SNR ${latest.snr ?? "—"}</span>
    </div>
    ${ttoText}
    <div>
      <h3>${escapeHtml(t("rainOverlay"))}</h3>
      ${buildLineChartSvg(data.readings || [], s)}
    </div>
    <div>
      <h3>${escapeHtml(t("calibrationPanel"))}</h3>
      <p>Mounting height: ${s.mounting_height_mm} mm • Drain depth: ${s.drain_depth_mm} mm • Calibration offset: ${s.calibration.offset_mm} mm (±${s.calibration.uncertainty_mm} mm)</p>
      <p>Permission: ${escapeHtml(s.owner_authority)} (${escapeHtml(s.permission_doc_ref)})</p>
      <p><em>${escapeHtml(s.known_limitations)}</em></p>
    </div>
    <div>
      <h3>${escapeHtml(t("maintenanceHistory"))}</h3>
      <ul>${maintRows || "<li>No records yet.</li>"}</ul>
    </div>
  `;
  dlg.showModal();
}

function renderStormTable() {
  const sorted = [...state.sites].sort((a, b) => {
    const ca = a.latest?.capacity_pct ?? -1;
    const cb = b.latest?.capacity_pct ?? -1;
    return cb - ca;
  });
  const tbody = document.getElementById("storm-table-body");
  tbody.innerHTML = sorted
    .map((s) => {
      const l = s.latest || {};
      const tto = l.time_to_overflow_min != null ? `~${l.time_to_overflow_min}m (±${l.time_to_overflow_uncertainty_min ?? 15}m)` : "—";
      return `
        <tr>
          <th scope="row">${escapeHtml(siteName(s))}</th>
          <td><span class="pill state-${escapeHtml(s.effective_state)}">${escapeHtml(t(`state_${s.effective_state}`))}</span></td>
          <td>${l.water_level_mm ?? "—"} mm (${l.capacity_pct ?? "—"}%)</td>
          <td>${rorArrow(l.rate_of_rise_cm_per_10m)} ${l.rate_of_rise_cm_per_10m ?? "—"} cm/10m</td>
          <td>${escapeHtml(tto)}</td>
          <td>${s.data_age_min != null ? `${s.data_age_min}m` : "—"}</td>
          <td>${escapeHtml(s.health?.status || "—")} / ${escapeHtml(l.quality_flag || "no_data")}</td>
        </tr>
      `;
    })
    .join("");
}

function renderVolunteerConsole() {
  const siteSel = document.getElementById("maint-site");
  siteSel.innerHTML = state.sites.map((s) => `<option value="${escapeHtml(s.site_id)}">${escapeHtml(siteName(s))}</option>`).join("");

  const alertsEl = document.getElementById("volunteer-alerts-list");
  alertsEl.innerHTML = state.alerts.length
    ? state.alerts
        .map(
          (a) => `
          <div class="site-card" data-state="${escapeHtml(a.level_state)}">
            <strong>${escapeHtml(state.lang === "ta" ? a.title_ta : a.title_en)}</strong>
            <p>${escapeHtml(state.lang === "ta" ? a.body_ta : a.body_en)}</p>
            <small>${escapeHtml(a.ts)} • ${a.acknowledged ? "Acknowledged" : "Unacknowledged"}</small>
            <div style="display:flex;gap:0.4rem;flex-wrap:wrap">
              <button type="button" class="btn-small ack-btn" data-id="${escapeHtml(a.alert_id)}" data-site="${escapeHtml(a.site_id)}" data-type="aware">${escapeHtml(t("ackAware"))}</button>
              <button type="button" class="btn-small ack-btn" data-id="${escapeHtml(a.alert_id)}" data-site="${escapeHtml(a.site_id)}" data-type="checked_safe_distance">${escapeHtml(t("ackChecked"))}</button>
            </div>
          </div>`
        )
        .join("")
    : "<p>No alerts.</p>";

  alertsEl.querySelectorAll(".ack-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await fetch(`/api/v1/alerts/${encodeURIComponent(btn.dataset.id)}/ack`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ site_id: btn.dataset.site, ack_type: btn.dataset.type }),
      });
      await refreshData();
    });
  });

  const suspEl = document.getElementById("suspend-controls");
  suspEl.innerHTML = state.sites
    .slice(0, 6)
    .map(
      (s) => `
      <div style="display:flex;justify-content:space-between;align-items:center;gap:0.5rem">
        <span>${escapeHtml(siteName(s))}</span>
        <button type="button" class="btn-small suspend-btn" data-site="${escapeHtml(s.site_id)}" data-suspended="${s.alerts_suspended ? "1" : "0"}">
          ${escapeHtml(s.alerts_suspended ? t("resumeAlerts") : t("suspendAlerts"))}
        </button>
      </div>`
    )
    .join("");

  suspEl.querySelectorAll(".suspend-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const next = btn.dataset.suspended !== "1";
      await fetch(`/api/v1/sites/${encodeURIComponent(btn.dataset.site)}/suspend-alerts`, {
        method: "POST",
        headers: authHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ suspended: next, reason: "Volunteer console toggle" }),
      });
      await refreshData();
    });
  });
}

function openEmergencyModal() {
  const dlg = document.getElementById("emergency-dialog");
  const nums = (state.config?.emergency_numbers || [])
    .map(
      (n) => `<li><strong>${escapeHtml(state.lang === "ta" ? n.label_ta : n.label_en)}:</strong> <a href="tel:${escapeHtml(n.number)}">${escapeHtml(n.number)}</a> <small>(${escapeHtml(n.source)}, verified ${escapeHtml(n.verified_date)})</small></li>`
    )
    .join("");
  const portals = (state.config?.official_portals || [])
    .map((p) => `<li><a href="${escapeHtml(p.url)}" target="_blank" rel="noopener">${escapeHtml(state.lang === "ta" ? p.name_ta : p.name_en)}</a></li>`)
    .join("");
  document.getElementById("emergency-dialog-body").innerHTML = `
    <p class="safety-box">${escapeHtml(t("advisoryBannerBody"))}</p>
    <ul>${nums}</ul>
    <h3>Official Portals</h3>
    <ul>${portals}</ul>
  `;
  dlg.showModal();
}

async function refreshData() {
  const [sitesRes, alertsRes] = await Promise.all([fetch("/api/v1/sites"), fetch("/api/v1/alerts")]);
  state.sites = (await sitesRes.json()).sites || [];
  state.alerts = (await alertsRes.json()).alerts || [];
  renderFilters();
  renderSites();
  renderStormTable();
  renderVolunteerConsole();
}

async function boot() {
  state.config = await (await fetch("/api/v1/config")).json();
  initMap();
  await loadTranslations("en");
  await refreshData();

  document.querySelectorAll(".nav-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".nav-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      const view = btn.dataset.view;
      document.querySelectorAll("main > section.view").forEach((sec) => {
        const match = sec.id === `view-${view}`;
        sec.hidden = !match;
        sec.classList.toggle("active", match);
      });
      if (view === "map" && state.map) state.map.resize();
    });
  });

  document.querySelectorAll(".lang-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".lang-btn").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      loadTranslations(btn.dataset.lang);
    });
  });

  document.getElementById("filter-ward").addEventListener("change", (e) => { state.selectedWard = e.target.value; renderSites(); });
  document.getElementById("filter-status").addEventListener("change", (e) => { state.selectedStatus = e.target.value; renderSites(); });
  document.getElementById("filter-structure").addEventListener("change", (e) => { state.selectedStructure = e.target.value; renderSites(); });
  document.getElementById("official-alerts-btn").addEventListener("click", openEmergencyModal);
  document.getElementById("close-site-dialog").addEventListener("click", () => document.getElementById("site-dialog").close());
  document.getElementById("close-emergency-dialog").addEventListener("click", () => document.getElementById("emergency-dialog").close());

  document.getElementById("auth-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const res = await fetch("/api/v1/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        username: document.getElementById("auth-user").value,
        password: document.getElementById("auth-pass").value,
      }),
    });
    if (res.ok) {
      const d = await res.json();
      state.authToken = d.access_token;
      state.authRole = d.role;
      document.getElementById("auth-status").textContent = `Signed in as ${d.actor} (${d.role})`;
    } else {
      document.getElementById("auth-status").textContent = "Sign in failed";
    }
  });

  document.getElementById("maintenance-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const siteId = document.getElementById("maint-site").value;
    const payload = {
      performed_by: document.getElementById("maint-actor").value,
      action_type: document.getElementById("maint-action").value,
      notes: document.getElementById("maint-notes").value,
    };
    const res = await fetch(`/api/v1/sites/${encodeURIComponent(siteId)}/maintenance`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    });
    document.getElementById("maint-status").textContent = res.ok ? "Maintenance logged." : "Sign in as volunteer/maintainer first.";
    if (res.ok) {
      e.target.reset();
      await refreshData();
    }
  });
}

boot();
