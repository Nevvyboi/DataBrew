"""Shared factory-boy factories for building test fixtures."""
import factory
from django.contrib.auth import get_user_model

from apps.accounts.models import Tenant
from apps.mapping.models import Category, MappingRule, MasterProduct

User = get_user_model()


class TenantFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Tenant

    name = factory.Sequence(lambda n: f"Tenant {n}")
    slug = factory.Sequence(lambda n: f"tenant-{n}")


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User

    email = factory.Sequence(lambda n: f"user{n}@example.com")
    username = factory.Sequence(lambda n: f"user{n}")
    first_name = "Test"
    last_name = "User"
    role = "client_viewer"

    @factory.post_generation
    def password(obj, create, extracted, **kwargs):
        obj.set_password(extracted or "pw12345!")
        if create:
            obj.save()


class CategoryFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Category

    name = factory.Sequence(lambda n: f"Category {n}")
    slug = factory.Sequence(lambda n: f"category-{n}")


class MasterProductFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = MasterProduct

    tenant = factory.SubFactory(TenantFactory)
    category = factory.SubFactory(CategoryFactory)
    name = factory.Sequence(lambda n: f"Product {n}")
    brand = "Castle"
    unit_size = 330
    unit_measure = "ml"
    pack_size = 1


class MappingRuleFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = MappingRule

    tenant = factory.SubFactory(TenantFactory)
    raw_name = factory.Sequence(lambda n: f"RAW PRODUCT {n}")
    mapping_type = "single"
    status = "approved"
