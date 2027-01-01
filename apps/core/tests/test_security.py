#Security tests. Run: manage.py test apps.core
#The sample data gets names that carry attack code, then every page is opened.

import re
from io import BytesIO
from unittest import mock

from django.core.cache import cache
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings
from django.urls import get_resolver

from apps.accounts.models import Tenant, User
from apps.dashboards.models import DimProduct, DimStore, SharedDashboard
from apps.ingestion.models import DataSource, ImportJob
from apps.mapping.models import Category, MappedLocation, MappingRule, MasterProduct
from apps.pipeline.models import AnalyticsRecord

EVIL = "</script><img src=x onerror=PWNED(1)>'\"\\"
LOCAL = override_settings(
    MEDIA_ROOT = '/tmp',
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}},
    SESSION_ENGINE = 'django.contrib.sessions.backends.db',
    EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend',
    STORAGES = {'default': {'BACKEND': 'django.core.files.storage.InMemoryStorage'},
                'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}},
)


def poison():
    #Every name a client can upload or type now carries attack code.
    from django.db.models import CharField, F, Value
    from django.db.models.functions import Concat
    def add(model, *fields):
        for f in fields:
            keep = 90 - len(EVIL)
            from django.db.models.functions import Left
            model.objects.update(**{f: Concat(Left(F(f), keep), Value(EVIL), output_field = CharField())})
    add(Tenant, 'name', 'tagline')
    add(DataSource, 'name')
    add(Category, 'name')
    add(MasterProduct, 'name')
    add(MappedLocation, 'name', 'region')
    add(DimProduct, 'name', 'category_l1')
    add(DimStore, 'name', 'region')
    for m in (AnalyticsRecord, MappingRule):
        names = [f.name for f in m._meta.fields if isinstance(f, CharField) and not f.choices and not f.unique
                 and f.max_length >= 90 and re.search('name|location|category|region|brand|product', f.name)]
        add(m, *names)
    User.objects.update(first_name = 'Ann' + EVIL, last_name = 'Lee' + EVIL)


def patterns(resolver = None, prefix = '', ns = ''):
    for p in (resolver or get_resolver()).url_patterns:
        if hasattr(p, 'url_patterns'):
            yield from patterns(p, prefix + str(p.pattern), ns)
        else:
            yield prefix + str(p.pattern), p


@LOCAL
class EveryPage(TestCase):

    @classmethod
    def setUpTestData(cls):
        import random

        from apps.dashboards.management.commands import generate_sample_data as g
        random.seed(7)
        small = [dict(s, months_back = 2, products_per_day = (4, 6)) for s in g.SOURCES]
        with mock.patch.object(g, 'SOURCES', small):
            call_command('generate_sample_data', stdout = BytesIOText())
        poison()
        cls.tenant = User.objects.get(email = 'demo@flamebird.co.za').tenant
        cls.client_user = User.objects.get(email = 'demo@flamebird.co.za')
        cls.boss = User.objects.create_superuser(
            email = 'boss@example.test', password = 'x', username = 'boss', first_name = 'B' + EVIL, last_name = 'C')
        cls.source = DataSource.objects.filter(tenant = cls.tenant).first()
        cls.shared = SharedDashboard.objects.create(
            tenant = cls.tenant, created_by = cls.client_user, title = 'T' + EVIL, show_cost = True, show_quality = True)

        from apps.accounts.models import OnboardingSession
        cls.onboarding = OnboardingSession.objects.create(
            created_by = cls.boss, company_name = 'Co' + EVIL, slug = 'co', current_step = 4, detected_columns = ['Col' + EVIL, 'qty'],
            detected_rows_preview = [{'Col' + EVIL: 'v' + EVIL, 'qty': '1'}])

    def values(self):
        return {
            'session_id': self.onboarding.pk,
            'tenant_slug': self.tenant.slug, 'slug': self.tenant.slug, 'source_id': self.source.pk,
            'job_id': ImportJob.objects.filter(data_source = self.source).first().pk,
            'product_id': MasterProduct.objects.first().pk, 'rule_id': MappingRule.objects.first().pk,
            'location_id': MappedLocation.objects.filter(tenant = self.tenant).first().pk,
            'user_id': self.client_user.pk, 'token': self.shared.token, 'pk': self.source.pk,
        }

    def urls(self):
        vals = self.values()
        for route, p in patterns():
            if route.startswith(('img/', 'api/v1/')) or 'logout' in route or '(?P' in route:
                continue
            names = re.findall(r'<(?:\w+:)?(\w+)>', route)
            if any(n not in vals for n in names):
                continue
            yield '/' + re.sub(r'<(?:\w+:)?(\w+)>', lambda m: str(vals[m[1]]), route)

    def sweep(self, user):
        self.client.force_login(user, backend = 'django.contrib.auth.backends.ModelBackend')
        self.client.raise_request_exception = False
        seen, broken, leaks = {}, [], []
        tabs = ['?tab=' + t for t in ('overview', 'products', 'locations', 'intelligence', 'volume', 'combos', 'operations', 'quality')]
        urls = list(self.urls())
        base = f'/c/{self.tenant.slug}/'
        urls += [base + t for t in tabs] + [base + 'tab/' + t[5:] + '/' for t in tabs]
        for url in urls:
            for extra in ({}, {'HTTP_HX_REQUEST': 'true'}):
                r = self.client.get(url, secure = True, **extra)
                seen[url] = r.status_code
                if r.status_code >= 500:
                    broken.append((url, r.status_code))
                if r.get('Content-Type', '').startswith('text/html') and not r.streaming:
                    body = r.content.decode()
                    if '</script><img' in body or '<img src=x' in body:
                        i = body.find('<img src=x')
                        leaks.append((url, body[max(0, i - 120):i + 20]))
        import os
        if os.environ.get('SHOW'):
            print('\n'.join(f'{v} {k}' for k, v in sorted(seen.items())))
        self.assertGreater(sum(1 for s in seen.values() if s == 200), 25)
        self.assertEqual(broken, [])
        self.assertEqual(leaks, [])

    def test_staff_pages(self):
        self.sweep(self.boss)

    def test_client_pages(self):
        self.sweep(self.client_user)

    def test_shared_link_signed_out(self):
        r = self.client.get(f'/shared/{self.shared.token}/', secure = True)
        self.assertEqual(r.status_code, 200)
        self.assertNotIn(b'</script><img', r.content)
        self.assertNotIn(b'<img src=x', r.content)
        self.assertIn(b'\\u003C/script', r.content)


class BytesIOText:
    def write(self, *a): pass
    def flush(self): pass


@LOCAL
class SignInLock(TestCase):

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email = 'real@example.test', password = 'right-pass-123', username = 'real', role = 'superadmin')

    def sign_in(self, password, ip):
        return self.client.post('/accounts/login/', {'username': 'real@example.test', 'password': password},
                                secure = True, REMOTE_ADDR = '172.18.0.5', HTTP_X_REAL_IP = ip,
                                HTTP_X_FORWARDED_FOR = '9.9.9.9')

    def test_only_the_guesser_is_locked_out(self):
        for _ in range(6):
            self.sign_in('wrong', '203.0.113.7')
        self.assertNotEqual(self.sign_in('right-pass-123', '203.0.113.7').status_code, 302)
        self.assertEqual(self.sign_in('right-pass-123', '198.51.100.2').status_code, 302)

    def test_ipv6_neighbours_count_as_one(self):
        for n in range(6):
            self.sign_in('wrong', f'2001:db8:1:2::{n + 1}')
        self.assertNotEqual(self.sign_in('right-pass-123', '2001:db8:1:2::99').status_code, 302)
        self.assertEqual(self.sign_in('right-pass-123', '2001:db8:1:3::1').status_code, 302)

    def test_address_cannot_be_made_up(self):
        from apps.accounts.audit import _get_ip
        rf = RequestFactory()
        self.assertEqual(_get_ip(rf.get('/', HTTP_X_REAL_IP = '203.0.113.7', HTTP_X_FORWARDED_FOR = '1.1.1.1')), '203.0.113.7')
        self.assertEqual(_get_ip(rf.get('/', HTTP_X_REAL_IP = '<b>x', REMOTE_ADDR = '10.0.0.1')), '10.0.0.1')


def picture(fmt):
    from PIL import Image
    b = BytesIO()
    Image.new('RGB', (40, 40), 'red').save(b, fmt)
    return b.getvalue()


@LOCAL
class Pictures(TestCase):

    def test_type_comes_from_the_file(self):
        from django.core.files.uploadedfile import SimpleUploadedFile as Up

        from apps.accounts.forms import _save_image_field
        t = Tenant(name = 'T', slug = 't')
        _save_image_field(t, Up('a.html', picture('PNG') + b'<script>PWNED(1)</script>', 'text/html'), 'logo_data', 'logo_content_type')
        self.assertEqual(t.__dict__['logo_content_type'], 'image/png')

    def test_other_formats_refused(self):
        from django import forms
        from django.core.files.uploadedfile import SimpleUploadedFile as Up

        from apps.accounts.forms import PictureField
        self.assertTrue(PictureField().clean(Up('a.png', picture('PNG'), 'image/png')))
        for bad in (picture('TIFF'), picture('ICO'), b'<svg onload=PWNED(1)>'):
            with self.assertRaises(forms.ValidationError):
                PictureField().clean(Up('a.png', bad, 'image/png'))

    def test_old_row_with_page_type_is_not_a_page(self):
        t = Tenant.objects.create(name = 'T', slug = 't')
        t.__dict__.update(logo_data = b'<script>PWNED(1)</script>', logo_content_type = 'text/html')
        t.save()
        u = User.objects.create_user(email = 'a@example.test', password = 'x', username = 'a', role = 'superadmin')
        self.client.force_login(u, backend = 'django.contrib.auth.backends.ModelBackend')
        r = self.client.get(f'/img/tenant/{t.pk}/logo/', secure = True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'application/octet-stream')

    def test_avatar(self):
        from django.core.files.uploadedfile import SimpleUploadedFile as Up
        u = User.objects.create_user(email = 'a@example.test', password = 'x', username = 'a', role = 'superadmin')
        self.client.force_login(u, backend = 'django.contrib.auth.backends.ModelBackend')
        for data, want in ((picture('PNG'), 302), (picture('TIFF'), 400)):
            r = self.client.post('/accounts/profile/picture/', {'avatar': Up('a.png', data, 'image/png')}, secure = True)
            self.assertEqual(r.status_code, want, r.content[:200])


@LOCAL
class SmallerPoints(TestCase):

    def test_who_has_an_account_is_staff_only(self):
        u = User.objects.create_user(email = 'a@example.test', password = 'x', username = 'a', role = 'client_viewer')
        ask = lambda: self.client.post('/api/check-email/', {'email': 'a@example.test'}, content_type = 'application/json', secure = True)
        self.assertEqual(ask().status_code, 403)
        self.client.force_login(u, backend = 'django.contrib.auth.backends.ModelBackend')
        self.assertEqual(ask().status_code, 403)

    def test_badge_hint_is_text(self):
        from apps.dashboards.templatetags.dashboard_tags import unit_badge
        self.assertNotIn('<img', str(unit_badge('<img src=x>')))

    def test_slack_only(self):
        from apps.notifications import dispatch
        with mock.patch('requests.post') as post:
            try:
                dispatch._send_slack_notification('http://169.254.169.254/latest', mock.Mock())
            except TypeError:
                self.fail('signature changed')
            post.assert_not_called()
