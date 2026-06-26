#Signals -> auto-create related objects when models are saved.

from django.db.models.signals import post_save
from django.dispatch import receiver

from apps.accounts.models import Tenant


@receiver(post_save, sender = Tenant, dispatch_uid = 'create_tenant_defaults')
def create_tenant_defaults(sender, instance, created, **kwargs):
    #When a new tenant is created, set up their default data source.
    #Skip if onboarding wizard sets _skip_default_source (it creates its own).
    if created and not getattr(instance, '_skip_default_source', False):
        # Lazy import to avoid circular import between accounts and ingestion
        from apps.ingestion.models import DataSource
        DataSource.objects.create(
            tenant = instance,
            name = f'{instance.name} -> File Upload',
            source_type = 'upload',
            business_type = instance.industry or 'restaurant',
        )
