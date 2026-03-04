from django.contrib.sitemaps import Sitemap
from django.urls import reverse


class StaticSitemap(Sitemap):
    protocol = 'https'
    changefreq = 'weekly'
    priority = 0.8

    def get_urls(self, **kwargs):
        kwargs['site'] = type('Site', (), {
            'domain': 'databrew.works',
            'name': 'DataBrew',
        })()
        return super().get_urls(**kwargs)

    def items(self):
        return [
            {'name': 'home', 'priority': 1.0, 'changefreq': 'weekly'},
            {'name': 'legal', 'priority': 0.6, 'changefreq': 'monthly'},
        ]

    def location(self, item):
        return reverse(item['name'])

    def priority(self, item):
        return item['priority']

    def changefreq(self, item):
        return item['changefreq']
