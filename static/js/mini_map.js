document.addEventListener('DOMContentLoaded', () => {
  if (typeof L === 'undefined' || !window.GeoWatershedMap) return;

  document.querySelectorAll('[data-mini-map]').forEach((container) => {
    const scriptId = container.getAttribute('data-mini-map');
    const dataEl = document.getElementById(scriptId);
    if (!dataEl) return;

    const markers = JSON.parse(dataEl.textContent || '[]');
    const showLayers = container.getAttribute('data-show-layers') === 'true';
    const cardRoot = container.closest('.ws-card') || container.parentElement;
    const tileWarningEl = cardRoot ? cardRoot.querySelector('[data-tile-warning]') : null;
    const layerSwitchBtns = cardRoot ? cardRoot.querySelectorAll('[data-layer-switch]') : [];

    const map = L.map(container, {
      center: [20.5937, 78.9629],
      zoom: 4,
      zoomControl: true,
    });

    function syncLayerButtons(activeKey) {
      layerSwitchBtns.forEach((btn) => {
        const isActive = btn.getAttribute('data-layer-switch') === activeKey;
        btn.classList.toggle('active', isActive);
        btn.classList.toggle('btn-ws-primary', isActive);
        btn.classList.toggle('btn-outline-secondary', !isActive);
      });
    }

    const useDetailLabels = layerSwitchBtns.length > 0;
    const layerController = window.GeoWatershedMap.attachBaseLayers(map, {
      showLayerControl: showLayers,
      layerLabels: useDetailLabels
        ? {
            standard: 'Standard Map',
            satellite: 'Satellite Map',
            topographic: 'Topographic Map',
          }
        : {
            standard: 'Standard',
            topographic: 'Topographic',
            satellite: 'Satellite',
          },
      tileErrorBannerEl: tileWarningEl,
      onLayerChange: syncLayerButtons,
    });

    layerSwitchBtns.forEach((btn) => {
      btn.addEventListener('click', () => {
        const targetKey = btn.getAttribute('data-layer-switch');
        layerController.activateLayer(targetKey);
      });
    });

    L.control.scale({ imperial: false }).addTo(map);

    if (!markers.length) return;

    const bounds = [];
    markers.forEach((item) => {
      const icon = window.GeoWatershedMap.createPinIcon(item.color);

      const popup = document.createElement('div');
      const title = document.createElement('div');
      title.className = 'fw-bold small mb-1';
      title.textContent = item.title;
      popup.appendChild(title);

      const coords = document.createElement('div');
      coords.className = 'small text-muted mb-1';
      coords.textContent = `${item.latitude_display}, ${item.longitude_display}`;
      popup.appendChild(coords);

      if (container.id !== 'detailMiniMap') {
        const link = document.createElement('a');
        link.href = item.detail_url;
        link.className = 'small fw-semibold text-decoration-none';
        link.textContent = 'View Details';
        popup.appendChild(link);
      }

      const marker = L.marker([item.latitude, item.longitude], { icon })
        .bindPopup(popup)
        .addTo(map);

      if (container.id === 'detailMiniMap' && markers.length === 1) {
        marker.openPopup();
      }
      bounds.push([item.latitude, item.longitude]);
    });

    if (bounds.length === 1) {
      map.setView(bounds[0], 15);
    } else {
      map.fitBounds(bounds, { padding: [35, 35], maxZoom: 14 });
    }
  });
});
