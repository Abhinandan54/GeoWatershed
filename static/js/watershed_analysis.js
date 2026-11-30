document.addEventListener('DOMContentLoaded', () => {
  const mapEl = document.getElementById('analysisMap');
  const metaEl = document.getElementById('analysis-overlay-meta');
  if (!mapEl || !metaEl || typeof L === 'undefined' || !window.GeoWatershedMap) {
    return;
  }

  const overlayMeta = JSON.parse(metaEl.textContent || '[]');
  const photosEl = document.getElementById('analysis-photo-markers');
  const photos = photosEl ? JSON.parse(photosEl.textContent || '[]') : [];
  const chartEl = document.getElementById('analysis-chart-payload');
  const chartPayload = chartEl ? JSON.parse(chartEl.textContent || '{}') : {};
  const configEl = document.getElementById('analysis-map-config');
  const config = configEl ? JSON.parse(configEl.textContent || '{}') : {};

  const loadingEl = document.getElementById('analysisMapLoading');
  const tileWarningEl = document.getElementById('analysisTileWarning');
  const baseInfoEl = document.getElementById('analysisBaseInfo');
  const baseButtons = document.querySelectorAll('[data-analysis-base]');

  const map = L.map(mapEl, {
    center: [20.5937, 78.9629],
    zoom: 3,
    zoomControl: true,
  });

  const baseLabels = {
    standard: 'Active: Standard',
    satellite: 'Active: Satellite',
    topographic: 'Active: Topographic',
  };

  function syncBaseButtons(activeKey) {
    baseButtons.forEach((btn) => {
      const isActive = btn.getAttribute('data-analysis-base') === activeKey;
      btn.classList.toggle('active', isActive);
      btn.classList.toggle('btn-ws-primary', isActive);
      btn.classList.toggle('btn-outline-secondary', !isActive);
    });
    if (baseInfoEl && baseLabels[activeKey]) {
      baseInfoEl.textContent = baseLabels[activeKey];
    }
  }

  const layerController = window.GeoWatershedMap.attachBaseLayers(map, {
    showLayerControl: false,
    layerInfoEl: baseInfoEl,
    tileErrorBannerEl: tileWarningEl,
    onLayerChange: syncBaseButtons,
  });

  baseButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      layerController.activateLayer(btn.getAttribute('data-analysis-base'));
    });
  });

  L.control.scale({ imperial: false }).addTo(map);

  function buildFeaturePopup(feature) {
    const meta = feature.meta || {};
    const props = feature.properties || {};

    const container = document.createElement('div');
    container.style.minWidth = '210px';
    container.style.maxWidth = '280px';

    const title = document.createElement('div');
    title.className = 'fw-bold text-dark mb-1';
    title.textContent = meta.feature_name || 'Geographical Feature';
    container.appendChild(title);

    const source = document.createElement('div');
    source.className = 'small text-muted mb-2';
    source.textContent = `${meta.category_label || ''} • ${meta.dataset_name || ''}`;
    container.appendChild(source);

    const entries = Object.entries(props).filter(
      ([k, v]) =>
        !k.startsWith('name_') &&
        !k.startsWith('FCLASS_') &&
        v !== null &&
        v !== undefined &&
        String(v).trim() !== ''
    );

    if (entries.length) {
      const table = document.createElement('table');
      table.className = 'table table-sm table-bordered mb-0 small';
      const tbody = document.createElement('tbody');
      entries.slice(0, 8).forEach(([k, v]) => {
        const tr = document.createElement('tr');
        const th = document.createElement('th');
        th.className = 'bg-light fw-semibold';
        th.textContent = String(k);
        const td = document.createElement('td');
        td.textContent = typeof v === 'object' ? JSON.stringify(v) : String(v);
        tr.appendChild(th);
        tr.appendChild(td);
        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      container.appendChild(table);
    }
    return container;
  }

  // Separate Geotagged Photos layer
  const photoLayer = L.layerGroup();
  photos.forEach((p) => {
    const marker = L.marker([p.latitude, p.longitude], {
      icon: window.GeoWatershedMap.createPinIcon(p.color),
    });
    const div = document.createElement('div');
    const t = document.createElement('div');
    t.className = 'fw-bold small mb-1';
    t.textContent = p.title;
    div.appendChild(t);
    const coords = document.createElement('div');
    coords.className = 'small text-muted mb-1';
    coords.textContent = `${p.latitude_display}, ${p.longitude_display} (${p.location_source})`;
    div.appendChild(coords);
    const link = document.createElement('a');
    link.href = p.detail_url;
    link.className = 'small text-decoration-none fw-semibold';
    link.textContent = 'View Image Details';
    div.appendChild(link);
    marker.bindPopup(div);
    photoLayer.addLayer(marker);
  });

  if (photos.length) {
    photoLayer.addTo(map);
  }

  const photoToggle = document.getElementById('analysisTogglePhotos');
  if (photoToggle) {
    photoToggle.addEventListener('change', () => {
      if (photoToggle.checked) photoLayer.addTo(map);
      else map.removeLayer(photoLayer);
    });
  }

  // Async overlay loader per category
  const loadedOverlays = {};
  let selectedBoundaryLayer = null;

  function fitAnalysisView() {
    if (selectedBoundaryLayer) {
      const b = selectedBoundaryLayer.getBounds();
      if (b && b.isValid()) {
        map.fitBounds(b, { padding: [35, 35], maxZoom: 14 });
        return;
      }
    }
    const combined = L.latLngBounds([]);
    Object.values(loadedOverlays).forEach((layer) => {
      if (map.hasLayer(layer)) {
        const b = layer.getBounds();
        if (b && b.isValid()) combined.extend(b);
      }
    });
    if (map.hasLayer(photoLayer)) {
      photos.forEach((p) => combined.extend([p.latitude, p.longitude]));
    }
    if (combined.isValid()) {
      map.fitBounds(combined, { padding: [35, 35], maxZoom: 13 });
    }
  }

  const fitBtn = document.getElementById('analysisFitBtn');
  if (fitBtn) fitBtn.addEventListener('click', fitAnalysisView);

  async function loadAllAvailableOverlays() {
    const activeItems = overlayMeta.filter((m) => m.count > 0);
    if (!activeItems.length) {
      fitAnalysisView();
      return;
    }

    if (loadingEl) loadingEl.classList.remove('d-none');
    try {
      await Promise.all(
        activeItems.map(async (item) => {
          let fetchUrl = item.url;
          if (item.key === 'WATER_BODIES' && config.waterClassFilter) {
            fetchUrl += `?water_class=${encodeURIComponent(config.waterClassFilter)}`;
          }
          const resp = await fetch(fetchUrl);
          if (!resp.ok) return;
          const fc = await resp.json();
          const styleCfg = fc.style || {};

          const layer = L.geoJSON(fc, {
            style: (feature) => {
              const isSelected =
                config.selectedBoundaryId &&
                feature.meta &&
                feature.meta.feature_id === config.selectedBoundaryId;
              return {
                color: isSelected ? '#1d4ed8' : styleCfg.color || '#146c94',
                fillColor: styleCfg.fillColor || '#38bdf8',
                weight: isSelected ? 4 : styleCfg.weight || 2,
                fillOpacity: isSelected ? 0.16 : styleCfg.fillOpacity ?? 0.35,
                dashArray: styleCfg.dashArray || null,
              };
            },
            pointToLayer: (_feat, latlng) =>
              L.circleMarker(latlng, {
                radius: 6,
                color: styleCfg.color || '#146c94',
                fillColor: styleCfg.fillColor || '#38bdf8',
                weight: 2,
                fillOpacity: 0.85,
              }),
            onEachFeature: (feature, featLayer) => {
              featLayer.bindPopup(buildFeaturePopup(feature), { maxWidth: 300 });
              if (
                config.selectedBoundaryId &&
                feature.meta &&
                feature.meta.feature_id === config.selectedBoundaryId
              ) {
                selectedBoundaryLayer = featLayer;
              }
            },
          });

          loadedOverlays[item.key] = layer;
          const toggle = document.querySelector(`[data-analysis-overlay="${item.key}"]`);
          if (!toggle || toggle.checked) {
            layer.addTo(map);
          }
        })
      );
      fitAnalysisView();
    } finally {
      if (loadingEl) loadingEl.classList.add('d-none');
    }
  }

  document.querySelectorAll('[data-analysis-overlay]').forEach((checkbox) => {
    checkbox.addEventListener('change', () => {
      const key = checkbox.getAttribute('data-analysis-overlay');
      const layer = loadedOverlays[key];
      if (!layer) return;
      if (checkbox.checked) layer.addTo(map);
      else map.removeLayer(layer);
    });
  });

  loadAllAvailableOverlays();

  // Charts
  if (typeof Chart !== 'undefined') {
    const barCanvas = document.getElementById('analysisCategoryBarChart');
    if (barCanvas && Array.isArray(chartPayload.categoryLabels)) {
      new Chart(barCanvas, {
        type: 'bar',
        data: {
          labels: chartPayload.categoryLabels,
          datasets: [
            {
              label: 'Features',
              data: chartPayload.categoryCounts,
              backgroundColor: chartPayload.categoryColors,
              borderRadius: 6,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { y: { beginAtZero: true, ticks: { precision: 0 } } },
        },
      });
    }

    const pieCanvas = document.getElementById('analysisWaterPieChart');
    if (pieCanvas && Array.isArray(chartPayload.waterClassLabels) && chartPayload.waterClassLabels.length) {
      new Chart(pieCanvas, {
        type: 'doughnut',
        data: {
          labels: chartPayload.waterClassLabels,
          datasets: [
            {
              data: chartPayload.waterClassCounts,
              backgroundColor: [
                '#0284c7',
                '#38bdf8',
                '#0ea5e9',
                '#146c94',
                '#247a4d',
                '#64748b',
                '#f59e0b',
                '#4338ca',
              ],
              borderColor: '#ffffff',
              borderWidth: 2,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { position: 'bottom' } },
        },
      });
    }
  }
});
