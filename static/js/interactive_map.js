document.addEventListener('DOMContentLoaded', () => {
  const mapElement = document.getElementById('interactiveMap');
  const dataScript = document.getElementById('watershed-markers-data');
  if (!mapElement || !dataScript || typeof L === 'undefined') return;

  const allMarkers = JSON.parse(dataScript.textContent || '[]');
  const configScript = document.getElementById('watershed-map-config');
  const config = configScript ? JSON.parse(configScript.textContent || '{}') : {};

  let activeCategory = config.selectedCategory || 'ALL';
  let searchQuery = '';

  const map = L.map('interactiveMap', {
    center: [20.5937, 78.9629],
    zoom: 4,
    zoomControl: true,
  });

  const layerInfoEl = document.getElementById('activeBaseLayerInfo');
  const tileWarningEl = document.getElementById('mapTileWarning');
  if (window.GeoWatershedMap) {
    window.GeoWatershedMap.attachBaseLayers(map, {
      showLayerControl: true,
      layerInfoEl,
      tileErrorBannerEl: tileWarningEl,
    });
  }

  L.control.scale({ imperial: false }).addTo(map);

  const markerLayer = L.layerGroup().addTo(map);
  const markerInstancesById = {};

  const visibleCountEl = document.getElementById('visibleMarkersCount');
  const noMatchAlert = document.getElementById('noFilterMatchAlert');
  const searchInput = document.getElementById('mapSearchInput');
  const cursorReadout = document.getElementById('cursorCoordsReadout');
  const filterButtons = document.querySelectorAll('.ws-filter-btn');

  map.on('mousemove', (event) => {
    if (!cursorReadout) return;
    const lat = event.latlng.lat.toFixed(5);
    const lon = event.latlng.lng.toFixed(5);
    cursorReadout.textContent = `Cursor: ${lat}, ${lon}`;
  });

  function createPinIcon(color) {
    if (window.GeoWatershedMap) {
      return window.GeoWatershedMap.createPinIcon(color);
    }
    return L.divIcon({
      className: 'ws-custom-pin-wrapper',
      html: `<div class="ws-custom-pin" style="background-color: ${color};"><span class="ws-custom-pin-dot"></span></div>`,
      iconSize: [28, 36],
      iconAnchor: [14, 34],
      popupAnchor: [0, -30],
    });
  }

  function buildSafePopupNode(item) {
    const container = document.createElement('div');
    container.className = 'ws-map-popup';

    const img = document.createElement('img');
    img.src = item.image_url;
    img.alt = item.title;
    img.className = 'ws-popup-thumb mb-2 rounded';
    img.onerror = () => {
      img.style.display = 'none';
    };
    container.appendChild(img);

    const title = document.createElement('div');
    title.className = 'fw-bold text-dark mb-1';
    title.textContent = item.title;
    container.appendChild(title);

    const badgeRow = document.createElement('div');
    badgeRow.className = 'd-flex flex-wrap gap-1 mb-2';

    const catBadge = document.createElement('span');
    catBadge.className = 'badge text-white';
    catBadge.style.backgroundColor = item.color;
    catBadge.textContent = item.category_label;
    badgeRow.appendChild(catBadge);

    const srcBadge = document.createElement('span');
    srcBadge.className =
      item.location_source === 'EXIF' ? 'badge text-bg-success' : 'badge text-bg-primary';
    srcBadge.textContent = item.location_source;
    badgeRow.appendChild(srcBadge);

    container.appendChild(badgeRow);

    const metaList = document.createElement('div');
    metaList.className = 'small text-muted d-grid gap-1 mb-2';

    const coordsLine = document.createElement('div');
    coordsLine.textContent = `Lat: ${item.latitude_display} | Lon: ${item.longitude_display}`;
    metaList.appendChild(coordsLine);

    const dateLine = document.createElement('div');
    dateLine.textContent = `Uploaded: ${item.uploaded_at}`;
    metaList.appendChild(dateLine);

    container.appendChild(metaList);

    const detailLink = document.createElement('a');
    detailLink.href = item.detail_url;
    detailLink.className = 'btn btn-sm btn-ws-primary w-100 text-white';
    detailLink.textContent = 'View Details';
    container.appendChild(detailLink);

    return container;
  }

  function getFilteredMarkers() {
    const q = searchQuery.trim().toLowerCase();
    return allMarkers.filter((item) => {
      const matchesCat = activeCategory === 'ALL' || item.category === activeCategory;
      if (!matchesCat) return false;
      if (!q) return true;
      const haystack = `${item.title} ${item.category_label} ${item.latitude_display} ${item.longitude_display}`.toLowerCase();
      return haystack.includes(q);
    });
  }

  function fitMapToMarkers(markersToFit) {
    if (!markersToFit.length) return;
    const bounds = L.latLngBounds(markersToFit.map((m) => [m.latitude, m.longitude]));
    if (markersToFit.length === 1) {
      map.setView([markersToFit[0].latitude, markersToFit[0].longitude], 14);
    } else {
      map.fitBounds(bounds, { padding: [45, 45], maxZoom: 15 });
    }
  }

  function renderMarkers(shouldFitBounds = true) {
    markerLayer.clearLayers();
    Object.keys(markerInstancesById).forEach((k) => delete markerInstancesById[k]);

    const visible = getFilteredMarkers();
    if (visibleCountEl) {
      visibleCountEl.textContent = String(visible.length);
    }
    if (noMatchAlert) {
      const showNoMatch = allMarkers.length > 0 && visible.length === 0;
      noMatchAlert.classList.toggle('d-none', !showNoMatch);
    }

    visible.forEach((item) => {
      const marker = L.marker([item.latitude, item.longitude], {
        icon: createPinIcon(item.color),
      });
      marker.bindPopup(buildSafePopupNode(item), { maxWidth: 250 });
      marker.addTo(markerLayer);
      markerInstancesById[item.id] = marker;
    });

    if (shouldFitBounds && visible.length > 0) {
      fitMapToMarkers(visible);
    }
  }

  function setActiveFilterButton(category) {
    filterButtons.forEach((btn) => {
      btn.classList.toggle('active', btn.getAttribute('data-category') === category);
    });
  }

  function resetAllFilters() {
    activeCategory = 'ALL';
    searchQuery = '';
    if (searchInput) searchInput.value = '';
    setActiveFilterButton('ALL');
    renderMarkers(true);
  }

  filterButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      activeCategory = btn.getAttribute('data-category') || 'ALL';
      setActiveFilterButton(activeCategory);
      renderMarkers(true);
    });
  });

  if (searchInput) {
    searchInput.addEventListener('input', () => {
      searchQuery = searchInput.value;
      renderMarkers(true);
    });
  }

  const fitBtn = document.getElementById('fitMarkersBtn');
  if (fitBtn) {
    fitBtn.addEventListener('click', () => {
      const visible = getFilteredMarkers();
      if (visible.length) {
        fitMapToMarkers(visible);
      } else {
        map.setView([20.5937, 78.9629], 4);
      }
    });
  }

  const resetBtn = document.getElementById('resetFiltersBtn');
  if (resetBtn) resetBtn.addEventListener('click', resetAllFilters);

  const inlineResetBtn = document.getElementById('inlineResetFiltersBtn');
  if (inlineResetBtn) inlineResetBtn.addEventListener('click', resetAllFilters);

  // Initial render
  setActiveFilterButton(activeCategory);
  renderMarkers(true);

  // Optional ?focus=<id> from Image Details page
  if (config.focusId && markerInstancesById[config.focusId]) {
    const targetMarker = markerInstancesById[config.focusId];
    map.setView(targetMarker.getLatLng(), 15);
    targetMarker.openPopup();
  }
});
