#Test factories for creating realistic test data.
#
#Usage:
#    tenant = TenantFactory()
#    user = UserFactory(tenant=tenant, role='data_engineer')
#    source = DataSourceFactory(tenant=tenant)

import factory

from apps.accounts.models import Tenant, User


class TenantFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = Tenant

    name = factory.Sequence(lambda n: f'Test Client {n}')
    slug = factory.Sequence(lambda n: f'test-client-{n}')
    is_active = True
    industry = 'restaurant'
    primary_color = '#e8740c'


class UserFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = User

    email = factory.Sequence(lambda n: f'user{n}@databrew.works')
    username = factory.Sequence(lambda n: f'user_{n}')
    first_name = factory.Faker('first_name')
    last_name = factory.Faker('last_name')
    tenant = factory.SubFactory(TenantFactory)
    role = 'delivery'
    job_title = 'Test User'
    is_active = True

    @factory.post_generation
    def password(self, create, extracted, **kwargs):
        self.set_password(extracted or 'testpass123')
        if create:
            self.save()


class SuperAdminFactory(UserFactory):
    role = 'superadmin'
    email = factory.Sequence(lambda n: f'admin{n}@databrew.works')
    username = factory.Sequence(lambda n: f'admin_{n}')
    job_title = 'Test Admin'
    tenant = None


class DataSourceFactory(factory.django.DjangoModelFactory):
    class Meta:
        model = 'ingestion.DataSource'

    tenant = factory.SubFactory(TenantFactory)
    name = factory.Sequence(lambda n: f'Test Source {n}')
    source_type = 'upload'
    business_type = 'restaurant'
    is_active = True
    refresh_frequency = 'monthly'
