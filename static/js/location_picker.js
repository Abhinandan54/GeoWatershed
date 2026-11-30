document.addEventListener('DOMContentLoaded', () => {
  const mapEl = document.getElementById('locationPickerMap');
  const latInput = document.getElementById('id_latitude');
  const lonInput = document.getElementById('id_longitude');
  if (!mapEl || !latInput || !lonInput || typeof L === 'undefined' || !window.GeoWatershedMap) {
    return;
  }

  const readoutEl = document.getElementById('selectedCoordsReadout');
  const badgeEl = document.getElementById('locationSourceBadge');
  const exifStatusEl = document.getElementById('exifExtractionStatus');
  const resetBtn = document.getElementById('resetLocationBtn');
  const tileWarningEl = document.getElementById('pickerTileWarning');
  const imageInput = document.getElementById('id_image');
  const extractUrl = mapEl.getAttribute('data-extract-url');

  const DEFAULT_CENTER = [20.5937, 78.9629];
  const DEFAULT_ZOOM = 4;

  const map = L.map(mapEl, {
    center: DEFAULT_CENTER,
    zoom: DEFAULT_ZOOM,
    zoomControl: true,
  });

  window.GeoWatershedMap.attachBaseLayers(map, {
    showLayerControl: true,
    tileErrorBannerEl: tileWarningEl,
  });
  L.control.scale({ imperial: false }).addTo(map);

  let marker = null;
  let lastAppliedWasExif = false;

  function setBadge(label, variant) {
    if (!badgeEl) return;
    badgeEl.textContent = label;
    badgeEl.className = `badge ${variant}`;
  }

  function updateReadout(lat, lon) {
    if (!readoutEl) return;
    if (lat === null || lon === null) {
      readoutEl.textContent = 'No location selected — click the map or enter coordinates.';
    } else {
      readoutEl.textContent = `Selected Coordinates: ${lat.toFixed(6)}, ${lon.toFixed(6)}`;
    }
  }

  function isValidPair(lat, lon) {
    return (
      Number.isFinite(lat) &&
      Number.isFinite(lon) &&
      lat >= -90 &&
      lat <= 90 &&
      lon >= -180 &&
      lon <= 180
    );
  }

  function placeOrMoveMarker(lat, lon, sourceType, shouldCenter = true, targetZoom = 14) {
    if (!isValidPair(lat, lon)) return;

    latInput.value = lat.toFixed(6);
    lonInput.value = lon.toFixed(6);
    updateReadout(lat, lon);

    if (sourceType === 'EXIF') {
      lastAppliedWasExif = true;
      setBadge('EXIF GPS Detected', 'text-bg-success');
    } else {
      lastAppliedWasExif = false;
      setBadge('Manual Location', 'text-bg-primary');
    }

    if (!marker) {
      marker = L.marker([lat, lon], {
        draggable: true,
        icon: window.GeoWatershedMap.createPinIcon(sourceType === 'EXIF' ? '#198754' : '#146c94'),
      }).addTo(map);

      marker.on('dragend', () => {
        const pos = marker.getLatLng();
        placeOrMoveMarker(pos.lat, pos.lng, 'MANUAL', false);
        if (exifStatusEl) {
          exifStatusEl.textContent = 'Marker dragged — coordinates updated manually.';
          exifStatusEl.className = 'small text-primary mt-2';
        }
      });
    } else {
      marker.setLatLng([lat, lon]);
      marker.setIcon(
        window.GeoWatershedMap.createPinIcon(sourceType === 'EXIF' ? '#198754' : '#146c94')
      );
    }

    if (shouldCenter) {
      map.setView([lat, lon], Math.max(map.getZoom(), targetZoom));
    }
  }

  function clearSelectedLocation() {
    latInput.value = '';
    lonInput.value = '';
    lastAppliedWasExif = false;
    updateReadout(null, null);
    setBadge('Not Selected', 'text-bg-secondary');

    if (marker) {
      map.removeLayer(marker);
      marker = null;
    }
    map.setView(DEFAULT_CENTER, DEFAULT_ZOOM);

    if (exifStatusEl) {
      exifStatusEl.textContent = '';
    }
  }

  // Click anywhere on the map to select a location
  map.on('click', (event) => {
    placeOrMoveMarker(event.latlng.lat, event.latlng.lng, 'MANUAL', false);
    if (exifStatusEl) {
      exifStatusEl.textContent = 'Location selected on map. Drag the pin anytime to fine-tune.';
      exifStatusEl.className = 'small text-primary mt-2';
    }
  });

  // Sync manual typing into Latitude / Longitude fields with map marker
  function handleManualInputChange() {
    const latStr = latInput.value.trim();
    const lonStr = lonInput.value.trim();
    if (!latStr || !lonStr) {
      if (!latStr && !lonStr && marker) {
        map.removeLayer(marker);
        marker = null;
        updateReadout(null, null);
        setBadge('Not Selected', 'text-bg-secondary');
      }
      return;
    }
    const lat = parseFloat(latStr);
    const lon = parseFloat(lonStr);
    if (isValidPair(lat, lon)) {
      placeOrMoveMarker(lat, lon, 'MANUAL', true, 14);
    }
  }

  latInput.addEventListener('change', handleManualInputChange);
  lonInput.addEventListener('change', handleManualInputChange);

  if (resetBtn) {
    resetBtn.addEventListener('click', clearSelectedLocation);
  }

  // Initialize marker from pre-populated coordinates (Edit page or validation re-render)
  const initialLat = parseFloat(latInput.value.trim());
  const initialLon = parseFloat(lonInput.value.trim());
  if (latInput.value.trim() !== '' && lonInput.value.trim() !== '' && isValidPair(initialLat, initialLon)) {
    const initialSource = mapEl.getAttribute('data-initial-source') || 'MANUAL';
    placeOrMoveMarker(initialLat, initialLon, initialSource, true, 14);
  } else {
    updateReadout(null, null);
  }

  // Automatically extract EXIF GPS metadata when user picks an image on the upload page
  if (imageInput && extractUrl) {
    imageInput.addEventListener('change', async () => {
      const file = imageInput.files && imageInput.files[0];
      if (!file) return;

      const csrfEl = document.querySelector('input[name="csrfmiddlewaretoken"]');
      const formData = new FormData();
      formData.append('image', file);

      if (exifStatusEl) {
        exifStatusEl.textContent = 'Checking image for EXIF GPS metadata...';
        exifStatusEl.className = 'small text-muted mt-2';
      }

      try {
        const resp = await fetch(extractUrl, {
          method: 'POST',
          headers: csrfEl ? { 'X-CSRFToken': csrfEl.value } : {},
          body: formData,
        });
        const data = await resp.json();

        if (!resp.ok || !data.valid) {
          if (exifStatusEl) {
            exifStatusEl.textContent = data.error || 'Could not read image metadata.';
            exifStatusEl.className = 'small text-danger mt-2';
          }
          return;
        }

        if (data.has_gps && data.latitude !== null && data.longitude !== null) {
          const exifLat = parseFloat(data.latitude);
          const exifLon = parseFloat(data.longitude);
          placeOrMoveMarker(exifLat, exifLon, 'EXIF', true, 15);
          if (exifStatusEl) {
            exifStatusEl.textContent = `EXIF GPS found (${data.latitude}, ${data.longitude}) — map centered automatically.`;
            exifStatusEl.className = 'small text-success fw-semibold mt-2';
          }
        } else {
          if (lastAppliedWasExif) {
            clearSelectedLocation();
          }
          if (exifStatusEl) {
            exifStatusEl.textContent =
              'No EXIF GPS metadata found. Click anywhere on the map below to set a location manually.';
            exifStatusEl.className = 'small text-muted mt-2';
          }
        }
      } catch (err) {
        if (exifStatusEl) {
          exifStatusEl.textContent =
            'Could not pre-scan EXIF metadata; coordinates will still be extracted on upload.';
          exifStatusEl.className = 'small text-muted mt-2';
        }
      }
    });
  }
});
