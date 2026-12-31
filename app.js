// Startup map module. Loads data/startups.json (written by pipeline/run.py) and renders map + list.
(() => {
  const DATA_URL = 'data/startups.json';
  const TODAY = new Date();
  const NEW_DAYS = 30;                  // "neu" = first found by the pipeline within this many days
  const HOME_CITY = 'Münster';          // VCM home base, gets a tag on the map
  // Link of the "Startup eintragen" button: the GitHub issue form of the repo that hosts the map, e.g.
  // 'https://github.com/<org>/startup-karte/issues/new?template=startup-eintragen.yml'. Empty = no button.
  const SUBMIT_URL = window.SM_SUBMIT_URL || '';
  const DETAIL_ZOOM = 9;                // below: one bubble per city; from here on: single startups
  const SYMBOL_ZOOM = 13;               // single startups: a small dot before, their sector symbol from here on

  // Sector → Lucide icon (https://lucide.dev/icons). Categories come from pipeline/sectors.py; without one ("Noch offen") a plain briefcase.
  const SECTORS = {
    'KI & Daten': 'BrainCircuit',
    'Software & SaaS': 'Code',
    'IT-Sicherheit': 'ShieldCheck',
    'Marketing & Medien': 'Megaphone',
    'Handel & E-Commerce': 'ShoppingCart',
    'Recht & Verwaltung': 'Scale',
    'Fintech & Insurtech': 'Landmark',
    'Medizintechnik': 'Stethoscope',
    'Biotech & Pharma': 'Dna',
    'Gesundheit & Pflege': 'HeartPulse',
    'Klima & Energie': 'Leaf',
    'Landwirtschaft': 'Wheat',
    'Mobilität & Logistik': 'Truck',
    'Luft- & Raumfahrt': 'Rocket',
    'Robotik': 'Bot',
    'Chips & Photonik': 'Cpu',
    'Industrie & Hardware': 'Factory',
    'Food & Getränke': 'Utensils',
    'Mode & Lifestyle': 'Shirt',
    'Gaming & Freizeit': 'Gamepad2',
    'Bildung': 'GraduationCap',
    'HR & Recruiting': 'Users',
    'Immobilien & Bau': 'Building2',
    'Gesellschaft & Soziales': 'HeartHandshake',
  };

  // Base maps to compare. Esri services load without a key or Referer, so they also work from disk.
  // Mockup only: use a licensed provider in production.
  const ESRI = 'https://server.arcgisonline.com/ArcGIS/rest/services/';
  const ESRI_ATTR = 'Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors';
  // labelsFrom: place names only from about the size of a federal state on,
  // further out they stick out from behind the bubbles.
  const MAP_STYLES = {
    hell:     { base: 'Canvas/World_Light_Gray_Base', labels: 'Canvas/World_Light_Gray_Reference', labelsFrom: 7.5, tint: true },
    strasse:  { base: 'World_Street_Map', tint: false },
    topo:     { base: 'World_Topo_Map', tint: false },
    satellit: { base: 'World_Imagery', labels: 'Reference/World_Boundaries_and_Places', tint: false },
  };

  const state = { all: [], view: 'all', query: '', sector: '', activeId: null, style: 'hell', baseline: '' };
  const $ = id => document.getElementById(id);
  const ageDays = s => Math.floor((TODAY - new Date(s.firstSeen)) / 864e5);
  // Startups from the very first import are not "new"; later finds are, for NEW_DAYS days.
  const isNew = s => s.firstSeen > state.baseline && ageDays(s) <= NEW_DAYS;
  const fmtEur = n => !n ? '' : n >= 1e9 ? (n / 1e9).toLocaleString('de-DE', { maximumFractionDigits: 1 }) + ' Mrd. €'
    : n >= 1e6 ? (n / 1e6).toLocaleString('de-DE', { maximumFractionDigits: 1 }) + ' Mio. €'
    : Math.round(n / 1e3).toLocaleString('de-DE') + ' Tsd. €';
  const host = url => url.replace(/^https?:\/\/(www\.)?/, '').replace(/\/.*$/, '');
  // Logo tile fallback until real logos arrive: first letter plus the next capital ("PiraForge" → "PF").
  const esc = str => String(str).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const store = {
    get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) {} },
  };

  // Lucide icon as SVG markup
  function icon(name, size = 16) {
    const node = window.lucide && lucide.icons[name];
    if (!node) return '';
    const el = lucide.createElement(node);
    el.setAttribute('width', size); el.setAttribute('height', size); el.setAttribute('aria-hidden', 'true');
    return el.outerHTML;
  }
  const sectorIcon = (sector, size) => icon(SECTORS[sector] || 'Briefcase', size);

  // ---- Theme ----
  const isDark = () => {
    const t = document.documentElement.dataset.theme;
    return t ? t === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches;
  };
  $('sm-theme').addEventListener('click', () => {
    const next = isDark() ? 'light' : 'dark';
    document.documentElement.dataset.theme = next;
    store.set('sm-theme', next);
  });

  // ---- Map ----
  // Fractional zoom + flyTo for clicks; wheel/touchpad zoom is handled by smoothWheelZoom() below.
  const map = L.map('sm-map', {
    zoomControl: false, scrollWheelZoom: false,
    zoomSnap: 0.1, zoomDelta: 1,
    minZoom: 5, maxZoom: 16, maxBounds: [[45.5, 3], [57.5, 18]], maxBoundsViscosity: 0.7,
  }).setView([51.1, 10.4], 6);
  window.smMap = map; // handy for debugging in the console

  // Continuous zoom like Google Maps: every wheel/touchpad event moves a target zoom, and the map
  // glides towards it each frame, keeping the point under the cursor in place. Leaflet's own wheel
  // zoom chops touchpad gestures into small separate steps, which felt slow and jerky.
  const WHEEL_SPEED = 1 / 160;  // zoom levels per pixel of two-finger scroll / mouse wheel
  const PINCH_SPEED = 1 / 45;   // zoom levels per pixel of touchpad pinch (ctrl + wheel)
  (function smoothWheelZoom() {
    let target = null, anchor = null, raf = 0;
    function frame() {
      const z = map.getZoom(), diff = target - z;
      const next = Math.abs(diff) < 0.004 ? target : z + diff * (reducedMotion ? 1 : 0.25);
      const half = map.getSize().divideBy(2);
      const offset = anchor.subtract(half).multiplyBy(1 - 1 / map.getZoomScale(next, z));
      map._move(map.containerPointToLatLng(half.add(offset)), next);
      if (next === target) { raf = 0; map._moveEnd(true); return; }
      raf = requestAnimationFrame(frame);
    }
    map.getContainer().addEventListener('wheel', e => {
      e.preventDefault();
      const px = e.deltaY * (e.deltaMode === 1 ? 33 : e.deltaMode === 2 ? 400 : 1);
      const step = Math.max(-1.5, Math.min(1.5, -px * (e.ctrlKey ? PINCH_SPEED : WHEEL_SPEED)));
      if (!raf) { map._stop(); map._moveStart(true, false); target = map.getZoom(); }
      target = Math.max(map.getMinZoom(), Math.min(map.getMaxZoom(), target + step));
      anchor = map.mouseEventToContainerPoint(e);
      if (!raf) raf = requestAnimationFrame(frame);
    }, { passive: false });
  })();
  L.control.zoom({ position: 'bottomright', zoomInTitle: 'Hineinzoomen', zoomOutTitle: 'Herauszoomen' }).addTo(map);

  const labelPane = map.createPane('basemap-labels');
  labelPane.style.zIndex = 350; labelPane.style.pointerEvents = 'none';
  let baseLayer = null, labelLayer = null;
  function setStyle(key) {
    const st = MAP_STYLES[key] || MAP_STYLES.hell;
    state.style = key;
    if (baseLayer) map.removeLayer(baseLayer);
    if (labelLayer) map.removeLayer(labelLayer);
    baseLayer = L.tileLayer(`${ESRI}${st.base}/MapServer/tile/{z}/{y}/{x}`, { maxZoom: 16, attribution: ESRI_ATTR }).addTo(map);
    labelLayer = st.labels
      ? L.tileLayer(`${ESRI}${st.labels}/MapServer/tile/{z}/{y}/{x}`, { minZoom: st.labelsFrom || 0, maxZoom: 16, pane: 'basemap-labels' }).addTo(map)
      : null;
    $('sm-map').dataset.style = key;
    $('sm-map').classList.toggle('is-tinted', st.tint);
    document.querySelectorAll('#sm-style button').forEach(b => b.classList.toggle('on', b.dataset.style === key));
    store.set('sm-mapstyle', key);
  }
  $('sm-style').addEventListener('click', e => { const b = e.target.closest('button'); if (b) setStyle(b.dataset.style); });

  // Detail level: wide bubbles while far away, so a city does not fall apart into bubbles and single pins;
  // the closer, the smaller the radius, and from zoom 15 on every startup stands alone.
  const cluster = L.markerClusterGroup({
    showCoverageOnHover: false,
    maxClusterRadius: z => (z < SYMBOL_ZOOM ? 90 : z < 14 ? 65 : 45),
    spiderfyOnMaxZoom: true,
    disableClusteringAtZoom: 15,
    iconCreateFunction: c => {
      const n = c.getChildCount();
      const size = n < 10 ? 34 : n < 50 ? 42 : 50;
      return L.divIcon({ html: `<div class="sm-cluster">${n}</div>`, className: '', iconSize: [size, size] });
    },
  });
  // Overview level: one bubble per city.
  const cityLayer = L.layerGroup();
  const markers = new Map();

  function popupHtml(s) {
    const facts = [
      s.status !== 'aktiv' && s.status,
      s.incorporatedAt ? `Eingetragen ${new Date(s.incorporatedAt).toLocaleDateString('de-DE')}` : s.foundedYear && `Gegründet ${s.foundedYear}`,
      s.register && s.register.number,
    ].filter(Boolean);
    const money = (s.funding || []).slice(0, 3).map(f =>
      `<a class="pp-fund" href="${esc(f.url)}" target="_blank" rel="noopener">${icon(f.kind === 'EU-Förderung' ? 'Landmark' : 'TrendingUp', 13)}
        <b>${esc(fmtEur(f.amountEUR))}</b> ${esc(f.kind === 'EU-Förderung' ? f.title : 'Finanzierungsrunde')}${f.date ? ' · ' + esc(new Date(f.date).toLocaleDateString('de-DE', { month: 'short', year: 'numeric' })) : ''}</a>`).join('');
    const src = (s.sources || []).map(q => q.url ? `<a href="${esc(q.url)}" target="_blank" rel="noopener">${esc(q.name)}</a>` : esc(q.name)).join(', ');
    return `<div class="pp-head"><span class="pp-ic">${sectorIcon(s.sector, 18)}</span>
        <div><div class="pp-name">${esc(s.name)}</div><div class="pp-sub">${esc(s.city)} · ${esc(s.sector)}</div></div></div>
      ${s.pitch ? `<p class="pp-pitch">${esc(s.pitch)}</p>` : ''}
      ${facts.length ? `<div class="pp-facts">${facts.map(f => `<span class="tag${f === s.status ? ' is-warn' : ''}">${esc(f)}</span>`).join('')}</div>` : ''}
      ${money ? `<div class="pp-money">${money}</div>` : ''}
      <div class="pp-links">${s.website ? `<a href="${esc(s.website)}" target="_blank" rel="noopener">${icon('ExternalLink', 14)}${esc(host(s.website))}</a>` : ''}
        ${src ? `<span class="pp-src">Quelle: ${src}</span>` : ''}</div>`;
  }

  function startupMarker(s) {
    const icon = L.divIcon({
      className: '',
      html: `<div class="sm-pin${isNew(s) ? ' is-new' : ''}${s.status !== 'aktiv' ? ' is-closing' : ''}" title="${esc(s.sector)}">${sectorIcon(s.sector, 16)}</div>`,
      iconSize: [32, 32], iconAnchor: [16, 16], popupAnchor: [0, -16],
    });
    const m = L.marker([s.lat, s.lng], { icon, title: s.name }).bindPopup(popupHtml(s), popupOptions);
    m.on('popupopen', () => setActive(s.id, false));
    return m;
  }

  // On phones the info window has to fit next to the map's edges and below the buttons.
  const narrow = $('sm-map').clientWidth < 480;
  const popupOptions = {
    maxWidth: narrow ? Math.min(320, $('sm-map').clientWidth - 72) : 320, minWidth: narrow ? 200 : 240,
    autoPanPaddingTopLeft: narrow ? [12, 64] : [40, 64], autoPanPaddingBottomRight: narrow ? [12, 12] : [40, 40],
  };
  function buildMarkers() {
    for (const s of state.all) markers.set(s.id, startupMarker(s));
  }

  // Fly so that all startups of a city fill the view.
  function flyToStartups(list) {
    if (!list.length) return;
    const b = L.latLngBounds(list.map(s => [s.lat, s.lng]));
    const target = Math.max(map.getBoundsZoom(b.pad(0.15)), DETAIL_ZOOM);
    map.flyTo(b.getCenter(), Math.min(target, 14), { duration: reducedMotion ? 0 : 1.1 });
  }

  function cityCenter(list) {
    return [list.reduce((a, s) => a + s.lat, 0) / list.length, list.reduce((a, s) => a + s.lng, 0) / list.length];
  }

  // Overview: one bubble per city, bubbles that would touch are merged into the bigger one,
  // a startup on its own is shown as itself. The map's own place names are enough.
  function renderCities(list) {
    cityLayer.clearLayers();
    const z = map.getZoom();
    if (z >= DETAIL_ZOOM) return;
    const byCity = new Map();
    list.forEach(s => (byCity.get(s.city) || byCity.set(s.city, []).get(s.city)).push(s));
    const cities = [...byCity.entries()].sort((a, b) => b[1].length - a[1].length);

    // Biggest cities lead the groups. The home city always keeps its own bubble,
    // but never absorbs a bigger neighbour.
    const groups = [];
    for (const [city, items] of cities) {
      const center = cityCenter(items);
      const pt = map.project(center, z);
      const r = bubbleSize(items.length) / 2;
      const near = city === HOME_CITY ? null : groups.find(g => Math.hypot(g.pt.x - pt.x, g.pt.y - pt.y) < g.r + r + 16);
      if (near) { near.cities.push(city); near.items.push(...items); continue; }
      groups.push({ city, center, pt, r, cities: [city], items: [...items] });
    }
    for (const g of groups) {
      if (g.items.length === 1) { cityLayer.addLayer(startupMarker(g.items[0])); continue; } // no bubble with a "1"
      const n = g.items.length, d = bubbleSize(n);
      const more = g.cities.length > 1 ? ` und ${g.cities.length - 1} weitere Orte` : '';
      const m = L.marker(g.center, {
        title: `${g.city}${more}: ${n} Startups`, zIndexOffset: n,
        icon: L.divIcon({
          className: '', iconSize: [d, d], iconAnchor: [d / 2, d / 2],
          html: `<div class="sm-city"><span class="sm-cluster" style="width:${d}px;height:${d}px">${n}</span></div>`,
        }),
      }).on('click', () => flyToStartups(byCity.get(g.city))); // zoom into the named city itself
      cityLayer.addLayer(m);
    }
  }
  const bubbleSize = n => (n < 10 ? 34 : n < 30 ? 40 : n < 80 ? 46 : 54);

  function syncLevel() {
    const detail = map.getZoom() >= DETAIL_ZOOM;
    map.getContainer().classList.toggle('is-far', map.getZoom() < SYMBOL_ZOOM);
    if (detail) { if (map.hasLayer(cityLayer)) map.removeLayer(cityLayer); if (!map.hasLayer(cluster)) map.addLayer(cluster); }
    else { if (map.hasLayer(cluster)) map.removeLayer(cluster); map.addLayer(cityLayer); }
    renderCities(filtered());
  }
  map.on('zoomend', syncLevel);

  // ---- Filtering ----
  const collator = new Intl.Collator('de');
  function filtered() {
    const q = state.query.trim().toLowerCase();
    return state.all
      .filter(s =>
        (!state.sector || s.sector === state.sector) &&
        (state.view === 'all' || (state.view === 'verified' ? s.verified : state.view === 'funded' ? (s.funding || []).length : isNew(s))) &&
        (!q || s.name.toLowerCase().includes(q) || s.city.toLowerCase().includes(q) || (s.pitch || '').toLowerCase().includes(q)))
      .sort((a, b) => isNew(b) - isNew(a) || collator.compare(a.name, b.name));
  }

  // Rolls a number up from its current value (DESIGN.md stat-counter: 1600 ms, out-expo; shorter for filter changes).
  function countTo(el, target) {
    const from = +el.dataset.v || 0;
    el.dataset.v = target;
    if (reducedMotion || from === target) { el.textContent = target; return; }
    const t0 = performance.now(), dur = from === 0 ? 1600 : 600;
    const step = now => {
      const p = Math.min(1, (now - t0) / dur), e = p === 1 ? 1 : 1 - Math.pow(2, -10 * p);
      el.textContent = Math.round(from + (target - from) * e);
      if (p < 1 && el.dataset.v == target) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }

  function render() {
    const list = filtered();

    cluster.clearLayers();
    cluster.addLayers(list.map(s => markers.get(s.id)));
    renderCities(list);

    countTo($('stat-total'), list.length);
    countTo($('stat-month'), list.filter(s => s.city === HOME_CITY).length);

    const ul = $('sm-items');
    if (!list.length) {
      ul.innerHTML = '<li class="sm-empty">Keine Treffer.</li>';
      shown = [];
      return;
    }
    ul.innerHTML = '';
    shown = list;
    showMore();
    ul.scrollTop = 0;
  }

  // The list grows while scrolling: thousands of rows at once would make every filter click slow.
  const PAGE = 120;
  let shown = [];
  function showMore(upTo = 0) {
    const ul = $('sm-items'), from = ul.childElementCount;
    if (from >= shown.length) return;
    ul.insertAdjacentHTML('beforeend', shown.slice(from, Math.max(from + PAGE, upTo)).map((s, k) => [s, from + k]).map(([s, i]) => `
      <li data-id="${s.id}" class="${s.id === state.activeId ? 'active' : ''}${i < 10 ? ' in' : ''}"${i < 10 ? ` style="animation-delay:${i * 60}ms"` : ''}>
        <span class="ic" role="img" title="${esc(s.sector)}" aria-label="${esc(s.sector)}">${sectorIcon(s.sector, 22)}</span>
        <span class="txt"><span class="name">${esc(s.name)}</span>${s.pitch ? `<span class="pitch">${esc(s.pitch)}</span>` : ''}<span class="city">${esc(s.city)}</span></span>
      </li>`).join(''));
  }
  $('sm-items').addEventListener('scroll', e => {
    if (e.target.scrollTop + e.target.clientHeight > e.target.scrollHeight - 600) showMore();
  }, { passive: true });

  let arrive = () => {};
  function setActive(id, fly) {
    state.activeId = id;
    const at = shown.findIndex(s => s.id === id);
    if (at >= $('sm-items').childElementCount) showMore(at + 20);
    document.querySelectorAll('#sm-items li').forEach(li => li.classList.toggle('active', li.dataset.id === id));
    if (fly) {
      // All the way in to the startup, in one flight; it ends below the middle so the info window fits above it.
      const m = markers.get(id), zoom = map.getMaxZoom();
      const center = map.unproject(map.project(m.getLatLng(), zoom).subtract([0, map.getSize().y * 0.25]), zoom);
      map.closePopup();
      map.off('moveend', arrive);
      arrive = () => cluster.zoomToShowLayer(m, () => { if (state.activeId === id) m.openPopup(); });
      map.once('moveend', arrive);
      map.flyTo(center, zoom, { animate: !reducedMotion, duration: 1.4 });
    } else {
      document.querySelector(`#sm-items li[data-id="${id}"]`)?.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  }

  // ---- Controls ----
  // Filter menu like in the VCM app: a chip with the filter symbol that names the chosen value, options below.
  // <details> opens by itself; here it also closes after a choice, on Esc and on a press next to it.
  function filterMenu(id, name, options, onPick) {
    const el = $(id), chip = el.querySelector('summary');
    const mark = value => {
      const chosen = options.find(o => o.value === value);
      el.classList.toggle('is-set', !!value);
      chip.querySelector('.lbl').textContent = value ? chosen.label : name;
      chip.setAttribute('aria-label', `${name}: ${chosen.label}, Filter ändern`);
      el.querySelectorAll('ul button').forEach(b => b.setAttribute('aria-pressed', b.dataset.value === value));
    };
    el.querySelector('ul').innerHTML = options.map(o =>
      `<li><button type="button" data-value="${esc(o.value)}"${o.title ? ` title="${esc(o.title)}"` : ''}>${o.icon || ''}<span class="lbl">${esc(o.label)}</span>${o.n ? `<span class="n">${o.n}</span>` : ''}${icon('Check', 16)}</button></li>`).join('');
    mark('');
    el.querySelector('ul').addEventListener('click', e => {
      const btn = e.target.closest('button');
      if (!btn) return;
      el.open = false; chip.focus();
      mark(btn.dataset.value); onPick(btn.dataset.value); render();
    });
    el.addEventListener('keydown', e => { if (e.key === 'Escape' && el.open) { e.stopPropagation(); el.open = false; chip.focus(); } });
    document.addEventListener('pointerdown', e => { if (el.open && !el.contains(e.target)) el.open = false; });
  }
  function buildFilters() {
    const counts = {};
    state.all.forEach(s => (counts[s.sector] = (counts[s.sector] || 0) + 1));
    const sectors = Object.keys(counts).sort((a, b) => !SECTORS[a] - !SECTORS[b] || a.localeCompare(b, 'de')); // "Noch offen" last
    filterMenu('sm-sectors', 'Branche', [{ value: '', label: 'Alle Branchen' },
      ...sectors.map(s => ({ value: s, label: s, n: counts[s], icon: sectorIcon(s, 16) }))], v => { state.sector = v; });
    filterMenu('sm-range', 'Auswahl', [
      { value: '', label: 'Alle Startups' },
      { value: 'verified', label: 'Im Register', title: 'Impressum nennt einen Handelsregistereintrag' },
      { value: 'funded', label: 'Finanziert', title: 'Finanzierungsrunde oder EU-Förderung bekannt' },
      { value: 'new', label: 'Neu', title: 'In den letzten 30 Tagen neu gefunden' },
    ], v => { state.view = v || 'all'; });
  }
  let searchTimer;
  $('sm-search').addEventListener('input', e => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => { state.query = e.target.value; render(); }, 120);
  });
  $('sm-items').addEventListener('click', e => {
    const li = e.target.closest('li[data-id]');
    if (li) setActive(li.dataset.id, true);
  });

  const DE_VIEW = L.latLngBounds([47.27, 5.87], [55.06, 15.04]);
  $('sm-reset').addEventListener('click', () => map.flyToBounds(DE_VIEW, { duration: reducedMotion ? 0 : 1 }));

  // Fullscreen: map + list fill the window at once (is-fs), real fullscreen comes on top where the browser allows it.
  // Never wait for requestFullscreen(): embedded browsers may leave it unanswered, neither resolved nor rejected.
  const body = $('sm-body');
  const isFs = () => document.fullscreenElement === body || body.classList.contains('is-fs');
  function syncFs() {
    const on = isFs();
    $('sm-fs').innerHTML = icon(on ? 'Minimize' : 'Maximize', 18);
    $('sm-fs').title = on ? 'Vollbild beenden' : 'Vollbild';
    document.documentElement.classList.toggle('sm-noscroll', body.classList.contains('is-fs'));
    setTimeout(() => map.invalidateSize(), 80);
  }
  $('sm-fs').addEventListener('click', () => {
    const on = !isFs();
    body.classList.toggle('is-fs', on);
    if (on) body.requestFullscreen?.()?.catch(() => {});
    else if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    syncFs();
  });
  document.addEventListener('fullscreenchange', () => {
    if (!document.fullscreenElement) body.classList.remove('is-fs'); // left with Esc
    syncFs();
  });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && body.classList.contains('is-fs')) { body.classList.remove('is-fs'); syncFs(); } });

  // Footer: test-data tag for mock feeds, otherwise data date and sources.
  function renderFoot(data) {
    const date = new Date(data.generatedAt).toLocaleDateString('de-DE', { day: 'numeric', month: 'long', year: 'numeric' });
    $('sm-foot').innerHTML = data.mock
      ? '<span class="tag">Testdaten</span> Fiktive Beispieldaten'
      : `<span class="tag">Stand ${esc(date)}</span> Quellen: ${esc((data.sources || []).join(', '))}, Impressum der Websites, Handelsregister-Bekanntmachungen`;
  }

  if (SUBMIT_URL) { $('sm-submit').href = SUBMIT_URL; $('sm-submit').hidden = false; }

  // ---- Boot ----
  window.lucide?.createIcons();
  setStyle(store.get('sm-mapstyle') || 'hell');
  map.fitBounds(DE_VIEW);
  new ResizeObserver(() => map.invalidateSize({ animate: false })).observe($('sm-map'));
  // data/startups.js sets window.SM_DATA so the page works from file:// (fetch is blocked there).
  // With a real backend, drop that script and the fetch below takes over.
  (window.SM_DATA ? Promise.resolve(window.SM_DATA) : fetch(DATA_URL, { cache: 'no-store' }).then(r => r.json()))
    .then(data => {
      state.all = data.startups;
      state.baseline = data.startups.reduce((m, s) => (!m || s.firstSeen < m ? s.firstSeen : m), '');
      renderFoot(data);
      map.invalidateSize({ animate: false }); // the foot takes its space only now
      map.fitBounds(DE_VIEW, { animate: false });
      buildMarkers();
      buildFilters();
      render();
      syncLevel();
    })
    .catch(err => {
      $('sm-items').innerHTML = `<li class="sm-empty">Daten konnten nicht geladen werden (${esc(err.message)}).</li>`;
    });
})();
