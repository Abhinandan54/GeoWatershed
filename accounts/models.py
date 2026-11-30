from django.conf import settings
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver


class UserProfile(models.Model):
    """Stores extended display details for registered GeoWatershed users."""

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile',
    )
    full_name = models.CharField(max_length=150, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.get_display_name()

    def get_display_name(self):
        """Return the user's full name if present, falling back to username."""
        if self.full_name and self.full_name.strip():
            return self.full_name.strip()
        user_full = self.user.get_full_name().strip()
        return user_full or self.user.username


@receiver(post_save, sender=settings.AUTH_USER_MODEL)
def ensure_user_profile(sender, instance, created, **kwargs):
    """Automatically provision a UserProfile whenever a User is created."""
    if created:
        UserProfile.objects.get_or_create(
            user=instance,
            defaults={'full_name': instance.get_full_name().strip()},
        )
