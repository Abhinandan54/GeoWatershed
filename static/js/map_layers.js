// Shared Leaflet tile provider configuration and single-step fallback helper
window.GeoWatershedMap = (() => {
  function attachBaseLayers(map, options = {}) {
    const {
      showLayerControl = true,
      layerLabels = {
        standard: 'Standard',
        topographic: 'Topographic',
        satellite: 'Satellite',
      },
      layerInfoEl = null,
      tileErrorBannerEl = null,
      onLayerChange = null,
    } = options;

    const osmLayer = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      referrerPolicy: 'strict-origin-when-cross-origin',
      attribution:
        '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    });

    const esriTopoLayer = L.tileLayer(
      'https://server.arcgisonline.com/ArcGIS/rest/services/World_Topo_Map/MapServer/tile/{z}/{y}/{x}',
      {
        maxZoom: 19,
        attribution:
          'Tiles &copy; Esri &mdash; Esri, USGS, NOAA, and OpenStreetMap contributors',
      }
    );

    const esriSatelliteLayer = L.tileLayer(
      'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      {
        maxZoom: 19,
        attribution:
          'Tiles &copy; Esri, Maxar, Earthstar Geographics, and the GIS User Community',
      }
    );

    osmLayer.addTo(map);

    if (showLayerControl) {
      const baseLayers = {
        [layerLabels.standard]: osmLayer,
        [layerLabels.satellite]: esriSatelliteLayer,
        [layerLabels.topographic]: esriTopoLayer,
      };
      L.control.layers(baseLayers, null, { position: 'topright' }).addTo(map);
    }

    const layerByKey = {
      standard: osmLayer,
      satellite: esriSatelliteLayer,
      topographic: esriTopoLayer,
    };

    function activateLayer(key) {
      const target = layerByKey[key];
      if (!target) return;
      Object.values(layerByKey).forEach((layer) => {
        if (layer !== target && map.hasLayer(layer)) {
          map.removeLayer(layer);
        }
      });
      if (!map.hasLayer(target)) {
        target.addTo(map);
      }
      if (tileErrorBannerEl) {
        tileErrorBannerEl.classList.add('d-none');
      }
      if (typeof onLayerChange === 'function') {
        onLayerChange(key);
      }
    }

    map.on('baselayerchange', (event) => {
      if (typeof onLayerChange !== 'function') return;
      if (event.layer === osmLayer) onLayerChange('standard');
      else if (event.layer === esriSatelliteLayer) onLayerChange('satellite');
      else if (event.layer === esriTopoLayer) onLayerChange('topographic');
    });

    // Switch at most once if OSM tiles fail (e.g. strict Referer/webview restriction)
    let osmErrors = 0;
    let switchedOnce = false;
    let topoErrors = 0;
    let satErrors = 0;

    function showTileWarning(message) {
      if (!tileErrorBannerEl) return;
      tileErrorBannerEl.textContent = message;
      tileErrorBannerEl.classList.remove('d-none');
    }

    osmLayer.on('tileerror', () => {
      osmErrors += 1;
      if (!switchedOnce && osmErrors >= 2 && map.hasLayer(osmLayer)) {
        switchedOnce = true;
        activateLayer('topographic');
        if (layerInfoEl) {
          layerInfoEl.innerHTML =
            '<strong>Base Layer:</strong> Topographic (auto-switched because OpenStreetMap tiles were blocked in this browser environment).';
        }
      }
    });

    esriTopoLayer.on('tileerror', () => {
      topoErrors += 1;
      if (topoErrors >= 3 && map.hasLayer(esriTopoLayer)) {
        showTileWarning(
          'Map tiles could not load. Please check your internet connection or switch map layers.'
        );
      }
    });

    esriSatelliteLayer.on('tileerror', () => {
      satErrors += 1;
      if (satErrors >= 3 && map.hasLayer(esriSatelliteLayer)) {
        showTileWarning(
          'Satellite tiles could not load. Try switching to Standard or Topographic.'
        );
      }
    });

    // Ensure proper tile sizing after responsive layout settles
    setTimeout(() => map.invalidateSize(), 150);

    return { osmLayer, esriTopoLayer, esriSatelliteLayer, activateLayer };
  }

  function createPinIcon(color = '#146c94') {
    return L.divIcon({
      className: 'ws-custom-pin-wrapper',
      html: `<div class="ws-custom-pin" style="background-color: ${color};"><span class="ws-custom-pin-dot"></span></div>`,
      iconSize: [28, 36],
      iconAnchor: [14, 34],
      popupAnchor: [0, -30],
    });
  }

  return { attachBaseLayers, createPinIcon };
})();
