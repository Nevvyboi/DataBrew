from django.db import models


class SiteConfig(models.Model):
    """Singleton site-wide configuration -> one row only."""

    # Contact email for website form submissions
    contact_email = models.EmailField(blank=True, default='')
    contact_email_verified = models.BooleanField(default=False)
    verification_code = models.CharField(max_length=6, blank=True, default='')
    verification_sent_at = models.DateTimeField(null=True, blank=True)

    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        'accounts.User', on_delete=models.SET_NULL,
        null=True, blank=True,
    )

    class Meta:
        verbose_name = 'Site Configuration'
        verbose_name_plural = 'Site Configuration'

    def __str__(self):
        return 'Site Configuration'

    def save(self, *args, **kwargs):
        # Enforce singleton -> always use pk=1
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
