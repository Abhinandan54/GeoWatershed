document.addEventListener('DOMContentLoaded', () => {
  // Frontend GeoJSON upload validation (50 MB max; backend independently validates)
  const uploadForm = document.getElementById('datasetUploadForm');
  const uploadClientErr = document.getElementById('datasetUploadClientError');
  if (uploadForm) {
    const fileInput = uploadForm.querySelector('input[type="file"]');
    const DEFAULT_MAX_BYTES = 50 * 1024 * 1024;

    function showUploadError(msg) {
      if (!uploadClientErr) return;
      uploadClientErr.textContent = msg;
      uploadClientErr.classList.remove('d-none');
    }

    function clearUploadError() {
      if (!uploadClientErr) return;
      uploadClientErr.textContent = '';
      uploadClientErr.classList.add('d-none');
    }

    function validateSelectedDatasetFile() {
      if (!fileInput || !fileInput.files || !fileInput.files.length) {
        clearUploadError();
        return true;
      }
      const file = fileInput.files[0];
      const maxBytes = Number(fileInput.getAttribute('data-max-bytes')) || DEFAULT_MAX_BYTES;
      const lowerName = (file.name || '').toLowerCase();

      if (!lowerName.endsWith('.geojson') && !lowerName.endsWith('.json')) {
        showUploadError('Unsupported file type. Only .geojson or .json files are supported.');
        return false;
      }
      if (file.size <= 0) {
        showUploadError('The selected GeoJSON file is empty.');
        return false;
      }
      if (file.size > maxBytes) {
        const sizeMb = (file.size / (1024 * 1024)).toFixed(1);
        showUploadError(
          `Selected file is ${sizeMb} MB, which exceeds the limit. Maximum dataset upload size is 50 MB.`
        );
        return false;
      }
      clearUploadError();
      return true;
    }

    if (fileInput) {
      fileInput.addEventListener('change', validateSelectedDatasetFile);
    }
    uploadForm.addEventListener('submit', (event) => {
      if (!validateSelectedDatasetFile()) {
        event.preventDefault();
      }
    });
  }

  const mapEl = document.getElementById('visualizationMap');
  const overlaysScript = document.getElementById('geospatial-overlays-data');
  if (!mapEl || !overlaysScript || typeof L === 'undefined' || !window.GeoWatershedMap) {
    return;
  }

  const overlayCollections = JSON.parse(overlaysScript.textContent || '{}');
  const refImagesEl = document.getElementById('geospatial-reference-images');
  const refImages = refImagesEl ? JSON.parse(refImagesEl.textContent || '[]') : [];
  const chartDataEl = document.getElementById('geospatial-chart-data');
  const chartData = chartDataEl ? JSON.parse(chartDataEl.textContent || '{}') : {};

  const tileWarningEl = document.getElementById('vizTileWarning');
  const baseInfoEl = document.getElementById('vizBaseLayerInfo');
  const visibleReadoutEl = document.getElementById('vizVisibleFeaturesReadout');
  const baseButtons = document.querySelectorAll('[data-viz-base]');

  const map = L.map(mapEl, {
    center: [20.5937, 78.9629],
    zoom: 4,
    zoomControl: true,
  });

  const baseLabels = {
    standard: 'Active: OpenStreetMap Standard',
    satellite: 'Active: Satellite (Esri World Imagery)',
    topographic: 'Active: Topographic (Esri World Topo)',
  };

  function syncBaseButtons(activeKey) {
    baseButtons.forEach((btn) => {
      const isActive = btn.getAttribute('data-viz-base') === activeKey;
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
      const targetKey = btn.getAttribute('data-viz-base');
      layerController.activateLayer(targetKey);
    });
  });

  L.control.scale({ imperial: false }).addTo(map);

  // Build safe DOM popup for a GeoJSON feature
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

    const badgeRow = document.createElement('div');
    badgeRow.className = 'd-flex flex-wrap gap-1 mb-2';
    const catBadge = document.createElement('span');
    catBadge.className = 'badge text-bg-success';
    catBadge.textContent = meta.category_label || 'Dataset';
    badgeRow.appendChild(catBadge);
    container.appendChild(badgeRow);

    const srcLine = document.createElement('div');
    srcLine.className = 'small text-muted mb-2';
    srcLine.textContent = `Dataset: ${meta.dataset_name || 'Uploaded GeoJSON'}`;
    container.appendChild(srcLine);

    const propEntries = Object.entries(props).filter(
      ([, v]) => v !== null && v !== undefined && String(v).trim() !== ''
    );

    if (propEntries.length) {
      const table = document.createElement('table');
      table.className = 'table table-sm table-bordered mb-0 small';
      const tbody = document.createElement('tbody');
      propEntries.slice(0, 8).forEach(([k, v]) => {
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
    } else {
      const emptyProps = document.createElement('div');
      emptyProps.className = 'small text-muted fst-italic';
      emptyProps.textContent = 'No feature properties available.';
      container.appendChild(emptyProps);
    }

    return container;
  }

  // Build separate L.geoJSON overlay per category
  const leafletOverlays = {};

  Object.entries(overlayCollections).forEach(([key, group]) => {
    const features = group.features || [];
    const styleCfg = group.style || {};

    const geoLayer = L.geoJSON(
      { type: 'FeatureCollection', features },
      {
        style: () => ({
          color: styleCfg.color || '#146c94',
          fillColor: styleCfg.fillColor || '#38bdf8',
          weight: styleCfg.weight || 2,
          fillOpacity: styleCfg.fillOpacity ?? 0.35,
          dashArray: styleCfg.dashArray || null,
        }),
        pointToLayer: (_feature, latlng) =>
          L.circleMarker(latlng, {
            radius: 7,
            color: styleCfg.color || '#146c94',
            fillColor: styleCfg.fillColor || '#38bdf8',
            weight: 2,
            fillOpacity: 0.85,
          }),
        onEachFeature: (feature, layer) => {
          layer.bindPopup(buildFeaturePopup(feature), { maxWidth: 300 });
        },
      }
    );

    geoLayer.addTo(map);
    leafletOverlays[key] = { layer: geoLayer, count: features.length };
  });

  function updateVisibleFeatureCount() {
    if (!visibleReadoutEl) return;
    let total = 0;
    Object.values(leafletOverlays).forEach(({ layer, count }) => {
      if (map.hasLayer(layer)) total += count;
    });
    visibleReadoutEl.textContent = `Visible features: ${total}`;
  }

  function fitToOverlayKeys(keys) {
    const combinedBounds = L.latLngBounds([]);
    keys.forEach((key) => {
      const entry = leafletOverlays[key];
      if (!entry || entry.count === 0) return;
      const b = entry.layer.getBounds();
      if (b && b.isValid()) {
        combinedBounds.extend(b);
      }
    });
    if (combinedBounds.isValid()) {
      map.fitBounds(combinedBounds, { padding: [35, 35], maxZoom: 15 });
    }
  }

  // Toggle checkboxes for category overlays
  document.querySelectorAll('[data-overlay-toggle]').forEach((checkbox) => {
    checkbox.addEventListener('change', () => {
      const key = checkbox.getAttribute('data-overlay-toggle');
      const entry = leafletOverlays[key];
      if (!entry) return;
      if (checkbox.checked) {
        entry.layer.addTo(map);
      } else {
        map.removeLayer(entry.layer);
      }
      updateVisibleFeatureCount();
    });
  });

  // Fit-to-layer buttons
  document.querySelectorAll('[data-fit-overlay]').forEach((btn) => {
    btn.addEventListener('click', () => {
      const key = btn.getAttribute('data-fit-overlay');
      const entry = leafletOverlays[key];
      if (!entry) return;
      const toggle = document.querySelector(`[data-overlay-toggle="${key}"]`);
      if (toggle && !toggle.checked) {
        toggle.checked = true;
        entry.layer.addTo(map);
        updateVisibleFeatureCount();
      }
      fitToOverlayKeys([key]);
    });
  });

  const fitAllBtn = document.getElementById('vizFitAllBtn');
  if (fitAllBtn) {
    fitAllBtn.addEventListener('click', () => {
      const activeKeys = Object.keys(leafletOverlays).filter((k) =>
        map.hasLayer(leafletOverlays[k].layer)
      );
      fitToOverlayKeys(activeKeys.length ? activeKeys : Object.keys(leafletOverlays));
    });
  }

  // Optional separate Reference Image Markers layer (kept off by default)
  const refImageLayer = L.layerGroup();
  refImages.forEach((item) => {
    const marker = L.marker([item.latitude, item.longitude], {
      icon: window.GeoWatershedMap.createPinIcon(item.color),
    });
    const pop = document.createElement('div');
    const t = document.createElement('div');
    t.className = 'fw-bold small mb-1';
    t.textContent = `${item.title} (Field Photo)`;
    pop.appendChild(t);
    const link = document.createElement('a');
    link.href = item.detail_url;
    link.className = 'small text-decoration-none';
    link.textContent = 'View Image Details';
    pop.appendChild(link);
    marker.bindPopup(pop);
    refImageLayer.addLayer(marker);
  });

  const refToggle = document.getElementById('toggleReferenceImages');
  if (refToggle) {
    refToggle.addEventListener('change', () => {
      if (refToggle.checked) {
        refImageLayer.addTo(map);
      } else {
        map.removeLayer(refImageLayer);
      }
    });
  }

  // Initial fit to all loaded GeoJSON overlays
  fitToOverlayKeys(Object.keys(leafletOverlays));
  updateVisibleFeatureCount();

  // Delete Dataset modal wiring
  const deleteModal = document.getElementById('deleteDatasetModal');
  if (deleteModal) {
    deleteModal.addEventListener('show.bs.modal', (event) => {
      const trigger = event.relatedTarget;
      if (!trigger) return;
      const url = trigger.getAttribute('data-delete-url');
      const name = trigger.getAttribute('data-dataset-name');
      const form = document.getElementById('deleteDatasetModalForm');
      const nameEl = document.getElementById('deleteDatasetModalName');
      if (form && url) form.action = url;
      if (nameEl && name) nameEl.textContent = name;
    });
  }

  // Render Chart.js visualizations strictly from real counts
  if (typeof Chart !== 'undefined') {
    const barCanvas = document.getElementById('categoryBarChart');
    if (barCanvas && Array.isArray(chartData.categoryLabels)) {
      new Chart(barCanvas, {
        type: 'bar',
        data: {
          labels: chartData.categoryLabels,
          datasets: [
            {
              label: 'Number of Features',
              data: chartData.categoryCounts,
              backgroundColor: chartData.categoryColors,
              borderRadius: 6,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { display: false },
          },
          scales: {
            y: {
              beginAtZero: true,
              ticks: { precision: 0 },
            },
          },
        },
      });
    }

    const pieCanvas = document.getElementById('landUsePieChart');
    if (pieCanvas && Array.isArray(chartData.landUseLabels)) {
      new Chart(pieCanvas, {
        type: 'doughnut',
        data: {
          labels: chartData.landUseLabels,
          datasets: [
            {
              data: chartData.landUseCounts,
              backgroundColor: chartData.landUseColors,
              borderWidth: 2,
              borderColor: '#ffffff',
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: {
            legend: { position: 'bottom' },
          },
        },
      });
    }
  }
});
