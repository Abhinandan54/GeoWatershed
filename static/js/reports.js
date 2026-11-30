document.addEventListener('DOMContentLoaded', () => {
  const statusAlert = document.getElementById('exportStatusAlert');

  function showExportStatus(message, type) {
    if (!statusAlert) return;
    statusAlert.className = `alert alert-${type} small mb-4`;
    statusAlert.textContent = message;
    statusAlert.classList.remove('d-none');
  }

  function extractFilename(dispositionHeader, fallback) {
    if (!dispositionHeader) return fallback;
    const match = /filename="?([^";]+)"?/i.exec(dispositionHeader);
    return match && match[1] ? match[1] : fallback;
  }

  // Handle PDF, CSV, and GeoJSON downloads with loading feedback
  document.querySelectorAll('[data-export-download]').forEach((link) => {
    link.addEventListener('click', async (event) => {
      event.preventDefault();
      const label = link.getAttribute('data-export-download') || 'Export';
      const url = link.getAttribute('href');
      if (!url) return;

      const originalHtml = link.innerHTML;
      const isButton = link.classList.contains('btn');
      if (isButton) {
        link.classList.add('disabled');
        link.innerHTML =
          '<span class="spinner-border spinner-border-sm me-1" role="status" aria-hidden="true"></span>Preparing...';
      }
      showExportStatus(`Preparing ${label}...`, 'info');

      try {
        const resp = await fetch(url);
        if (!resp.ok) {
          throw new Error(`Export failed with HTTP ${resp.status}`);
        }
        const blob = await resp.blob();
        const filename = extractFilename(
          resp.headers.get('Content-Disposition'),
          'geowatershed_export'
        );

        const blobUrl = URL.createObjectURL(blob);
        const tempAnchor = document.createElement('a');
        tempAnchor.href = blobUrl;
        tempAnchor.download = filename;
        document.body.appendChild(tempAnchor);
        tempAnchor.click();
        tempAnchor.remove();
        URL.revokeObjectURL(blobUrl);

        showExportStatus(`${label} downloaded (${filename}).`, 'success');
      } catch (err) {
        showExportStatus(`Could not complete ${label}. Please try again.`, 'danger');
      } finally {
        if (isButton) {
          link.classList.remove('disabled');
          link.innerHTML = originalHtml;
        }
      }
    });
  });

  // Chart.js visualizations on Reports page
  const chartScript = document.getElementById('reports-chart-payload');
  if (chartScript && typeof Chart !== 'undefined') {
    const payload = JSON.parse(chartScript.textContent || '{}');

    const catCanvas = document.getElementById('reportsCategoryChart');
    if (catCanvas && Array.isArray(payload.categoryLabels)) {
      new Chart(catCanvas, {
        type: 'bar',
        data: {
          labels: payload.categoryLabels,
          datasets: [
            {
              label: 'Features',
              data: payload.categoryCounts,
              backgroundColor: payload.categoryColors,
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

    const measCanvas = document.getElementById('reportsMeasurementsChart');
    if (
      measCanvas &&
      Array.isArray(payload.measurementLabels) &&
      payload.measurementLabels.length > 0
    ) {
      new Chart(measCanvas, {
        type: 'bar',
        data: {
          labels: payload.measurementLabels,
          datasets: [
            {
              label: 'Measured Value',
              data: payload.measurementValues,
              backgroundColor: ['#4338ca', '#0369a1', '#146c94'],
              borderRadius: 6,
            },
          ],
        },
        options: {
          responsive: true,
          maintainAspectRatio: false,
          plugins: { legend: { display: false } },
          scales: { y: { beginAtZero: true } },
        },
      });
    }
  }
});
