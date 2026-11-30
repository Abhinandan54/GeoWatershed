document.addEventListener('DOMContentLoaded', () => {
  const mapEl = document.getElementById('printReportMap');
  const metaEl = document.getElementById('print-overlay-meta');
  if (!mapEl || !metaEl || typeof L === 'undefined' || !window.GeoWatershedMap) {
    return;
  }

  const overlayMeta = JSON.parse(metaEl.textContent || '[]');
  const photosEl = document.getElementById('print-photo-markers');
  const photos = photosEl ? JSON.parse(photosEl.textContent || '[]') : [];
  const loadingEl = document.getElementById('printMapLoading');
  const tileWarningEl = document.getElementById('printTileWarning');
  const baseButtons = document.querySelectorAll('[data-print-base]');

  const map = L.map(mapEl, {
    center: [31.224, 75.7708], // Phagwara, Kapurthala, Punjab, India
    zoom: 10,
    zoomControl: true,
  });

  function syncButtons(activeKey) {
    baseButtons.forEach((btn) => {
      const isActive = btn.getAttribute('data-print-base') === activeKey;
      btn.classList.toggle('active', isActive);
      btn.classList.toggle('btn-ws-primary', isActive);
      btn.classList.toggle('btn-outline-secondary', !isActive);
    });
  }

  const layerController = window.GeoWatershedMap.attachBaseLayers(map, {
    showLayerControl: false,
    tileErrorBannerEl: tileWarningEl,
    onLayerChange: syncButtons,
  });

  baseButtons.forEach((btn) => {
    btn.addEventListener('click', () => {
      layerController.activateLayer(btn.getAttribute('data-print-base'));
    });
  });

  L.control.scale({ imperial: false, position: 'bottomleft' }).addTo(map);

  const bounds = L.latLngBounds([]);

  // Plot geotagged image locations
  photos.forEach((p) => {
    const marker = L.marker([p.latitude, p.longitude], {
      icon: window.GeoWatershedMap.createPinIcon(p.color),
    }).addTo(map);
    const pop = document.createElement('div');
    pop.className = 'small';
    pop.textContent = `${p.title} (${p.latitude_display}, ${p.longitude_display})`;
    marker.bindPopup(pop);
    bounds.extend([p.latitude, p.longitude]);
  });

  async function loadPrintOverlays() {
    const activeItems = overlayMeta.filter((m) => m.count > 0);
    if (!activeItems.length) {
      if (bounds.isValid()) map.fitBounds(bounds, { padding: [35, 35], maxZoom: 14 });
      return;
    }

    if (loadingEl) loadingEl.classList.remove('d-none');
    try {
      await Promise.all(
        activeItems.map(async (item) => {
          const resp = await fetch(item.url);
          if (!resp.ok) return;
          const fc = await resp.json();
          const styleCfg = fc.style || {};
          const layer = L.geoJSON(fc, {
            style: () => ({
              color: styleCfg.color || '#146c94',
              fillColor: styleCfg.fillColor || '#38bdf8',
              weight: styleCfg.weight || 2,
              fillOpacity: styleCfg.fillOpacity ?? 0.35,
              dashArray: styleCfg.dashArray || null,
            }),
            pointToLayer: (_f, latlng) =>
              L.circleMarker(latlng, {
                radius: 5,
                color: styleCfg.color || '#146c94',
                fillColor: styleCfg.fillColor || '#38bdf8',
                weight: 2,
                fillOpacity: 0.85,
              }),
          }).addTo(map);
          const b = layer.getBounds();
          if (b && b.isValid()) bounds.extend(b);
        })
      );
      if (bounds.isValid()) {
        map.fitBounds(bounds, { padding: [35, 35], maxZoom: 13 });
      }
    } finally {
      if (loadingEl) loadingEl.classList.add('d-none');
    }
  }

  loadPrintOverlays();

  const printBtn = document.getElementById('printMapBtn');
  if (printBtn) {
    printBtn.addEventListener('click', () => {
      map.invalidateSize();
      window.print();
    });
  }
});
