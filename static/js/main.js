// Core frontend helpers for GeoWatershed GIS
document.addEventListener('DOMContentLoaded', () => {
  // Password visibility toggles (used on login and registration forms)
  document.querySelectorAll('[data-toggle-password]').forEach((button) => {
    button.addEventListener('click', () => {
      const targetId = button.getAttribute('data-toggle-password');
      const input = document.getElementById(targetId);
      const icon = button.querySelector('i');
      if (!input) return;

      const isPassword = input.type === 'password';
      input.type = isPassword ? 'text' : 'password';
      button.setAttribute('aria-label', isPassword ? 'Hide password' : 'Show password');
      if (icon) {
        icon.classList.toggle('bi-eye', !isPassword);
        icon.classList.toggle('bi-eye-slash', isPassword);
      }
    });
  });

  // Live image preview and size check on the image upload form
  const imageInput = document.getElementById('id_image');
  const previewBox = document.getElementById('imagePreviewBox');
  const previewImg = document.getElementById('imagePreviewImg');
  const previewMeta = document.getElementById('imagePreviewMeta');
  const sizeWarning = document.getElementById('imageSizeWarning');

  if (imageInput && previewBox && previewImg) {
    imageInput.addEventListener('change', () => {
      const file = imageInput.files && imageInput.files[0];
      if (!file) {
        previewBox.classList.add('d-none');
        if (sizeWarning) sizeWarning.classList.add('d-none');
        return;
      }

      const maxBytes = 10 * 1024 * 1024;
      if (sizeWarning) {
        sizeWarning.classList.toggle('d-none', file.size <= maxBytes);
      }

      const sizeMb = (file.size / (1024 * 1024)).toFixed(2);
      const reader = new FileReader();
      reader.onload = (event) => {
        previewImg.src = event.target.result;
        previewBox.classList.remove('d-none');
        if (previewMeta) {
          previewMeta.textContent = `${file.name} (${sizeMb} MB)`;
        }
      };
      reader.readAsDataURL(file);
    });
  }

  // Loading feedback on image upload form submission
  const uploadForm = document.getElementById('imageUploadForm');
  const submitBtn = document.getElementById('uploadSubmitBtn');
  const uploadProgress = document.getElementById('uploadProgressBox');

  if (uploadForm && submitBtn) {
    uploadForm.addEventListener('submit', () => {
      submitBtn.disabled = true;
      submitBtn.innerHTML =
        '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Uploading &amp; Extracting Metadata...';
      if (uploadProgress) {
        uploadProgress.classList.remove('d-none');
      }
    });
  }

  // Populate shared delete confirmation modal from gallery/detail delete buttons
  const deleteModal = document.getElementById('deleteImageModal');
  if (deleteModal) {
    deleteModal.addEventListener('show.bs.modal', (event) => {
      const trigger = event.relatedTarget;
      if (!trigger) return;
      const deleteUrl = trigger.getAttribute('data-delete-url');
      const imageTitle = trigger.getAttribute('data-image-title');
      const form = document.getElementById('deleteImageModalForm');
      const titleTarget = document.getElementById('deleteImageModalTitle');
      if (form && deleteUrl) form.action = deleteUrl;
      if (titleTarget && imageTitle) titleTarget.textContent = imageTitle;
    });
  }
});
