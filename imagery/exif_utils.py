import io
import math
import os
import struct
from datetime import datetime
from decimal import Decimal, InvalidOperation

import exifread
from django.core.exceptions import ValidationError
from django.utils import timezone
from PIL import Image, UnidentifiedImageError

MAX_IMAGE_SIZE_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_EXTENSIONS = {'.jpg', '.jpeg', '.png'}
ALLOWED_PIL_FORMATS = {'JPEG', 'PNG'}
GPS_IFD_TAG = 0x8825


def _ratio_to_float(value):
    """Convert an ExifRead Ratio, Pillow IFDRational, tuple, or number to float."""
    if hasattr(value, 'num') and hasattr(value, 'den'):
        if value.den == 0:
            raise ZeroDivisionError('EXIF rational denominator is zero.')
        return float(value.num) / float(value.den)
    if isinstance(value, (tuple, list)) and len(value) == 2:
        num, den = value
        if den == 0:
            raise ZeroDivisionError('EXIF rational denominator is zero.')
        return float(num) / float(den)
    return float(value)


def dms_to_decimal(dms_values, ref):
    """
    Convert GPS degrees/minutes/seconds and hemisphere reference (N/S/E/W)
    into signed decimal degrees.
    """
    if not dms_values or len(dms_values) != 3:
        return None

    degrees = _ratio_to_float(dms_values[0])
    minutes = _ratio_to_float(dms_values[1])
    seconds = _ratio_to_float(dms_values[2])

    if any(math.isnan(v) or math.isinf(v) for v in (degrees, minutes, seconds)):
        return None

    decimal_val = degrees + (minutes / 60.0) + (seconds / 3600.0)

    if isinstance(ref, (list, tuple)):
        ref = ref[0] if ref else ''
    if isinstance(ref, bytes):
        ref_str = ref.decode('ascii', errors='ignore')
    else:
        ref_str = str(ref or '')
    ref_str = ref_str.strip().strip('\x00').upper()

    if ref_str in ('S', 'W'):
        decimal_val = -abs(decimal_val)
    elif ref_str in ('N', 'E'):
        decimal_val = abs(decimal_val)
    else:
        return None

    return decimal_val


def _to_validated_decimal(value, min_val, max_val):
    """Convert a float coordinate to a 6-decimal-place Decimal within bounds."""
    if value is None or math.isnan(value) or math.isinf(value):
        return None
    if value < min_val or value > max_val:
        return None
    try:
        return Decimal(f'{value:.6f}')
    except InvalidOperation:
        return None


def _parse_exif_datetime(raw_value):
    """Parse standard EXIF datetime strings into a timezone-aware datetime."""
    if not raw_value:
        return None
    text = str(raw_value).strip().strip('\x00')
    for fmt in ('%Y:%m:%d %H:%M:%S', '%Y-%m-%d %H:%M:%S'):
        try:
            naive_dt = datetime.strptime(text, fmt)
            return timezone.make_aware(naive_dt, timezone.get_current_timezone())
        except ValueError:
            continue
    return None


def _extract_with_exifread(raw_bytes):
    """Extract GPS coordinates and capture time using ExifRead."""
    stream = io.BytesIO(raw_bytes)
    tags = exifread.process_file(stream, details=False)
    if not tags:
        return None, None, None

    lat = None
    lon = None

    lat_tag = tags.get('GPS GPSLatitude')
    lat_ref = tags.get('GPS GPSLatitudeRef')
    lon_tag = tags.get('GPS GPSLongitude')
    lon_ref = tags.get('GPS GPSLongitudeRef')

    if lat_tag and lat_ref and lon_tag and lon_ref:
        lat_float = dms_to_decimal(getattr(lat_tag, 'values', None), lat_ref.values)
        lon_float = dms_to_decimal(getattr(lon_tag, 'values', None), lon_ref.values)
        lat = _to_validated_decimal(lat_float, -90.0, 90.0)
        lon = _to_validated_decimal(lon_float, -180.0, 180.0)
        if lat is None or lon is None:
            lat, lon = None, None

    captured_at = None
    for tag_name in ('EXIF DateTimeOriginal', 'EXIF DateTimeDigitized', 'Image DateTime'):
        if tag_name in tags:
            captured_at = _parse_exif_datetime(tags[tag_name].values)
            if captured_at:
                break

    return lat, lon, captured_at


def _extract_with_pillow(pil_img):
    """Fallback EXIF GPS and timestamp extraction using Pillow's EXIF API."""
    exif = pil_img.getexif()
    if not exif:
        return None, None, None

    lat = None
    lon = None

    try:
        gps_ifd = exif.get_ifd(GPS_IFD_TAG)
    except (KeyError, ValueError, TypeError):
        gps_ifd = {}

    if gps_ifd:
        lat_vals = gps_ifd.get(2)
        lat_ref = gps_ifd.get(1)
        lon_vals = gps_ifd.get(4)
        lon_ref = gps_ifd.get(3)
        if lat_vals and lat_ref and lon_vals and lon_ref:
            lat_float = dms_to_decimal(lat_vals, lat_ref)
            lon_float = dms_to_decimal(lon_vals, lon_ref)
            lat = _to_validated_decimal(lat_float, -90.0, 90.0)
            lon = _to_validated_decimal(lon_float, -180.0, 180.0)
            if lat is None or lon is None:
                lat, lon = None, None

    captured_at = None
    for tag_id in (36867, 36868, 306):
        if tag_id in exif:
            captured_at = _parse_exif_datetime(exif[tag_id])
            if captured_at:
                break

    return lat, lon, captured_at


def validate_and_extract_image_metadata(uploaded_file):
    """
    Validate an uploaded file (extension, size <= 10MB, real JPEG/PNG signature)
    and safely extract dimensions, format, capture time, and EXIF GPS coordinates.
    """
    if not uploaded_file:
        raise ValidationError('Please select an image file to upload.')

    filename = os.path.basename(getattr(uploaded_file, 'name', '') or '')
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValidationError('Only JPG, JPEG, and PNG image files are allowed.')

    file_size = getattr(uploaded_file, 'size', None)
    if file_size is None or file_size <= 0:
        raise ValidationError('The uploaded file is empty.')
    if file_size > MAX_IMAGE_SIZE_BYTES:
        raise ValidationError('Image file size must not exceed 10 MB.')

    uploaded_file.seek(0)
    raw_bytes = uploaded_file.read()
    uploaded_file.seek(0)

    if len(raw_bytes) > MAX_IMAGE_SIZE_BYTES:
        raise ValidationError('Image file size must not exceed 10 MB.')

    # Verify actual image signature and structure with Pillow (do not trust extension)
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img_verify:
            img_verify.verify()
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img.load()
            image_format = (img.format or '').upper()
            if image_format not in ALLOWED_PIL_FORMATS:
                raise ValidationError(
                    'Invalid image content. Only valid JPEG and PNG files are supported.'
                )
            width, height = img.size

            lat, lon, captured_at = None, None, None
            exif_error = False

            # Primary EXIF extraction via ExifRead for JPEGs, fallback to Pillow EXIF
            if image_format == 'JPEG':
                try:
                    lat, lon, captured_at = _extract_with_exifread(raw_bytes)
                except (ValueError, TypeError, ZeroDivisionError, KeyError, OSError, struct.error):
                    exif_error = True

            if lat is None or lon is None or captured_at is None:
                try:
                    p_lat, p_lon, p_captured = _extract_with_pillow(img)
                    if lat is None and lon is None and p_lat is not None and p_lon is not None:
                        lat, lon = p_lat, p_lon
                    if captured_at is None and p_captured is not None:
                        captured_at = p_captured
                except (ValueError, TypeError, ZeroDivisionError, KeyError, OSError, struct.error):
                    exif_error = True

    except ValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise ValidationError(
            'The selected file is not a valid or readable JPG/PNG image.'
        ) from exc

    return {
        'width': width,
        'height': height,
        'image_format': image_format,
        'file_size': len(raw_bytes),
        'original_filename': filename[:255],
        'latitude': lat,
        'longitude': lon,
        'captured_at': captured_at,
        'exif_error': exif_error,
    }
