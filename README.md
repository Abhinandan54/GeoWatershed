# GeoWatershed

**Application of Geospatial Techniques for Visualization and Analysis to Interpret Geocoded Images to Enhance Watershed Development Outcomes**

GeoWatershed is a full-stack Django GIS web application for collecting geocoded field photographs, validating and visualizing GeoJSON spatial datasets, performing ellipsoidal WGS84 watershed spatial analysis, and exporting scientific reports (PDF, CSV, GeoJSON, and printable cartographic maps).

---

## Key Features

- **User Authentication & Data Isolation (`accounts`)**
  - Registration, login/logout, "Remember me" session duration (14 days vs. browser-close expiry), and profile management.
  - All uploaded images, geospatial datasets, and analysis reports are strictly scoped per user.

- **Field Image Upload & EXIF GPS Extraction (`imagery`)**
  - Accepts `.jpg`, `.jpeg`, and `.png` images up to **10 MB** with actual binary signature verification via Pillow.
  - Automatically extracts GPS coordinates (DMS to WGS84 decimal degrees) and capture timestamps using `ExifRead` with a Pillow EXIF fallback.
  - Supports interactive manual location picking via Leaflet when EXIF GPS metadata is absent or needs adjustment.

- **Interactive Map & GeoJSON Dataset Visualization (`gis_maps`)**
  - Interactive Leaflet map with OpenStreetMap Standard, Esri Satellite, and Esri Topographic base layers, category filters, and image popups.
  - GeoJSON upload validator supporting files up to **50 MB** via chunked streaming.
  - Automatic Coordinate Reference System (CRS) detection and reprojection from **EPSG:7755 (India NSF LCC)** to **WGS84 (EPSG:4326 / CRS84)** via `pyproj`, while preserving the original source file.
  - Overlay toggles by dataset category (`Water Bodies`, `Agricultural Land`, `Vegetation`, `Barren Land`, `Watershed Boundaries`, `Drainage Network`, `Other`) and Chart.js distribution charts.

- **Geodesic Spatial Analysis & Scientific Integrity (`analysis`)**
  - Computes real ellipsoidal polygon area ($\text{km}^2$ and hectares), perimeter ($\text{km}$), and drainage length ($\text{km}$) using `pyproj.Geod(ellps='WGS84')` and `shapely`.
  - Performs point-in-polygon containment for geotagged photos and spatial intersection / line clipping against selected watershed boundaries.
  - Safeguards against misleading results by excluding Natural Earth Admin-1/Admin-0 state boundaries from watershed basin calculations and reporting actual WGS84 extents for large/external reference datasets.

- **Reports & Multi-Format Exports (`analysis`)**
  - **PDF Reports:** Generated with ReportLab, including metadata tables, dataset summaries, spatial containment results, and vector bar charts.
  - **CSV Exports:** UTF-8-SIG downloads for datasets, water bodies, drainage networks, geocoded photos, and spatial analysis summaries.
  - **GeoJSON Exports:** Standardized WGS84 (`CRS84`) FeatureCollections per dataset or category.
  - **Printable Map Sheet:** Cartographic print view with legend, scale bar, and North arrow.

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3.13, Django 6.1.3, SQLite (`db.sqlite3`), `python-dotenv` |
| **Imagery & EXIF** | Pillow 13.0.0, ExifRead 3.5.1 |
| **Geospatial & Math** | Shapely 2.2.0, PyProj 3.8.0, GeoPandas 1.2.0 |
| **Reporting** | ReportLab 5.1.2 (PDF & vector charts) |
| **Frontend** | Bootstrap 5.3.3, Bootstrap Icons 1.11.3, Leaflet 1.9.4, Chart.js 4.4.3 |

---

## Project Structure

```text
GeoWatershed-main/
├── accounts/                  # Registration, login, logout, profile management
├── analysis/                  # Spatial analysis service, PDF/CSV/GeoJSON exports, print map
├── basin_cwc_geojson/         # Sample Phagwara & CWC basin GeoJSON boundaries
├── core/                      # Public homepage & protected dashboard
├── datasets/                  # Sample Natural Earth & Phagwara land-use GeoJSON layers
├── gis_maps/                  # Interactive map, GeoJSON validation/CRS reprojection, overlays
├── imagery/                   # Field image upload, EXIF GPS extraction, gallery, detail/edit
├── static/                    # CSS, client-side Leaflet/Chart.js scripts, and favicon assets
├── templates/                 # Shared base & dashboard layout templates
├── watershed_gis/             # Django project settings, URLs, WSGI/ASGI configuration
├── .env.example               # Environment variable template
├── manage.py                  # Django CLI entry point
├── requirements.txt           # Pinned Python dependencies
├── GeoWatershed_Project_Report.docx
└── GeoWatershed_Project_Report.pdf
```

---

## Local Setup & Running

### 1. Clone the repository
```bash
git clone https://github.com/Abhinandan54/GeoWatershed.git
cd GeoWatershed
```

### 2. Create a virtual environment and install dependencies

**Windows (PowerShell):**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure environment variables (optional for local dev)
`watershed_gis/settings.py` includes development defaults, or you can copy `.env.example` to `.env` and customize it:
```bash
cp .env.example .env
```

### 4. Apply database migrations and start the server
```bash
python manage.py migrate
python manage.py runserver
```

Open `http://127.0.0.1:8000/` in your browser.

---

## Running Tests

The project includes **44 automated unit and integration tests** covering authentication, EXIF GPS parsing, 50 MB GeoJSON upload validation, EPSG:7755 reprojection, geodesic spatial analysis, ownership isolation, and PDF/CSV/GeoJSON exports:

```bash
python manage.py check
python manage.py test -v 2
```

---

## Sample Geospatial Datasets Included

- `basin_cwc_geojson/phagwara_watershed.geojson` — Local sub-watershed polygon boundaries (`EPSG:4326`, 8 features)
- `basin_cwc_geojson/basin_cwc.GeoJSON` — CWC basin boundaries (`EPSG:7755`, auto-reprojected to `EPSG:4326` on upload, 25 features)
- `datasets/phagwara_agricultural_land.geojson` — Agricultural land polygons (`3,909` features)
- `datasets/phagwara_barren_land.geojson` — Barren land polygons (`1,518` features)
- `datasets/phagwara_vegetation.geojson` — Vegetation cover polygons (`34,635` features)
- `datasets/ne_10m_lakes.json` & `datasets/ne_10m_rivers_lake_centerlines.json` — Natural Earth surface water and drainage reference layers
- `datasets/ne_110m_admin_1_states_provinces.json` — Administrative reference boundaries

> **Note:** Genuine watershed boundary delineation from elevation requires Digital Elevation Model (DEM) and flow-direction rasters. GeoWatershed performs vector overlay, spatial containment, and ellipsoidal geometric analysis on uploaded GeoJSON boundaries without fabricating hydrological measurements.

---

## Main Application Routes

| Route | Description |
| :--- | :--- |
| `/` | Public landing page and system overview |
| `/accounts/register/`, `/accounts/login/`, `/accounts/profile/` | User authentication & profile settings |
| `/dashboard/` | Protected GIS workspace summary & mini-map |
| `/images/` & `/images/upload/` | Geocoded image gallery & EXIF upload |
| `/map/` | Interactive Leaflet photo map with category filters |
| `/map/visualization/` | GeoJSON dataset upload, overlays & distribution charts |
| `/analysis/` | Geodesic watershed spatial analysis & containment |
| `/analysis/reports/` | PDF, CSV, GeoJSON exports & printable map view |
