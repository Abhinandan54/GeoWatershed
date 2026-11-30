from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts.forms import get_user_display_name
from gis_maps.services import (
    has_accessible_image_file,
    is_valid_coordinate_pair,
    serialize_image_marker,
)

from .exif_utils import validate_and_extract_image_metadata
from .forms import ImageEditForm, ImageUploadForm
from .models import UploadedImage


@login_required
def upload_image_view(request):
    """Handle geocoded image upload, validation, and EXIF GPS extraction."""
    if request.method == 'POST':
        form = ImageUploadForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded_obj = form.save(user=request.user)
            if uploaded_obj.location_source == 'EXIF':
                messages.success(
                    request,
                    f'Image "{uploaded_obj.title}" uploaded! GPS coordinates '
                    f'({uploaded_obj.latitude}, {uploaded_obj.longitude}) were extracted from EXIF metadata.',
                )
            elif uploaded_obj.location_source == 'MANUAL':
                messages.success(
                    request,
                    f'Image "{uploaded_obj.title}" uploaded with manually entered coordinates '
                    f'({uploaded_obj.latitude}, {uploaded_obj.longitude}).',
                )
            else:
                messages.warning(
                    request,
                    f'Image "{uploaded_obj.title}" uploaded, but no EXIF GPS metadata was found. '
                    'You can add coordinates manually by editing this image.',
                )
            return redirect('imagery:detail', pk=uploaded_obj.pk)
        messages.error(request, 'Please fix the errors below and try uploading again.')
    else:
        form = ImageUploadForm()

    context = {
        'form': form,
        'display_name': get_user_display_name(request.user),
        'active_nav': 'upload-images',
    }
    return render(request, 'imagery/upload.html', context)


@login_required
def gallery_view(request):
    """Display only the authenticated user's uploaded images with optional filters."""
    images_qs = UploadedImage.objects.filter(user=request.user)

    selected_category = request.GET.get('category', '').strip()
    valid_categories = dict(UploadedImage.CATEGORY_CHOICES)
    if selected_category in valid_categories:
        images_qs = images_qs.filter(category=selected_category)
    else:
        selected_category = ''

    gps_filter = request.GET.get('gps', '').strip()
    if gps_filter == 'mapped':
        images_qs = images_qs.filter(latitude__isnull=False, longitude__isnull=False)
    elif gps_filter == 'unmapped':
        images_qs = images_qs.filter(latitude__isnull=True)
    else:
        gps_filter = ''

    context = {
        'images': images_qs,
        'categories': UploadedImage.CATEGORY_CHOICES,
        'selected_category': selected_category,
        'gps_filter': gps_filter,
        'display_name': get_user_display_name(request.user),
        'active_nav': 'image-gallery',
    }
    return render(request, 'imagery/gallery.html', context)


@login_required
def image_detail_view(request, pk):
    """Display full metadata and preview for an image owned by the logged-in user."""
    image_obj = get_object_or_404(UploadedImage, pk=pk, user=request.user)
    single_marker = None
    is_valid, lat, lon = is_valid_coordinate_pair(image_obj.latitude, image_obj.longitude)
    if is_valid and has_accessible_image_file(image_obj):
        single_marker = [serialize_image_marker(image_obj, lat, lon)]

    context = {
        'image_obj': image_obj,
        'single_marker': single_marker,
        'display_name': get_user_display_name(request.user),
        'active_nav': 'image-gallery',
    }
    return render(request, 'imagery/detail.html', context)


@login_required
def image_edit_view(request, pk):
    """Allow the owner to edit image details and manual coordinates."""
    image_obj = get_object_or_404(UploadedImage, pk=pk, user=request.user)

    if request.method == 'POST':
        form = ImageEditForm(request.POST, instance=image_obj)
        if form.is_valid():
            updated = form.save()
            messages.success(request, f'Updated details for "{updated.title}".')
            return redirect('imagery:detail', pk=updated.pk)
        messages.error(request, 'Please correct the highlighted errors.')
    else:
        form = ImageEditForm(instance=image_obj)

    context = {
        'form': form,
        'image_obj': image_obj,
        'display_name': get_user_display_name(request.user),
        'active_nav': 'image-gallery',
    }
    return render(request, 'imagery/edit.html', context)


@login_required
def image_delete_view(request, pk):
    """Confirm and delete an uploaded image owned by the logged-in user."""
    image_obj = get_object_or_404(UploadedImage, pk=pk, user=request.user)

    if request.method == 'POST':
        title = image_obj.title
        if image_obj.image:
            image_obj.image.delete(save=False)
        image_obj.delete()
        messages.success(request, f'Image "{title}" has been deleted.')
        return redirect('imagery:gallery')

    context = {
        'image_obj': image_obj,
        'display_name': get_user_display_name(request.user),
        'active_nav': 'image-gallery',
    }
    return render(request, 'imagery/confirm_delete.html', context)


@login_required
@require_POST
def extract_exif_preview_view(request):
    """Validate an image upload candidate and return extracted EXIF GPS metadata as JSON."""
    uploaded_file = request.FILES.get('image')
    if not uploaded_file:
        return JsonResponse(
            {'valid': False, 'error': 'Please select an image file.'},
            status=400,
        )

    try:
        meta = validate_and_extract_image_metadata(uploaded_file)
    except ValidationError as exc:
        return JsonResponse(
            {'valid': False, 'error': exc.messages[0]},
            status=400,
        )

    lat = meta.get('latitude')
    lon = meta.get('longitude')
    has_gps = lat is not None and lon is not None
    captured_at = meta.get('captured_at')

    return JsonResponse(
        {
            'valid': True,
            'has_gps': has_gps,
            'latitude': f'{lat:.6f}' if lat is not None else None,
            'longitude': f'{lon:.6f}' if lon is not None else None,
            'width': meta.get('width'),
            'height': meta.get('height'),
            'image_format': meta.get('image_format'),
            'captured_at': (
                timezone.localtime(captured_at).strftime('%b %d, %Y, %I:%M %p')
                if captured_at
                else None
            ),
        }
    )
