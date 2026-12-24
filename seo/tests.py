"""تستِ زنجیرهٔ رتبه: افزونه (کلیدِ محدود) → ثبتِ جایگاه → تبِ پروژه → گزارش."""
import io
import json
import zipfile
from datetime import date, timedelta

from django.test import TestCase, override_settings

from accounts.models import APIToken, Membership, Organization, User
from accounts.tenancy import set_current_org
from projects.models import Project
from reports import keywords as RK
from reports.models import Report

from . import ext, rank
from .models import KeywordRankSnapshot as Snap, TrackedKeyword as TK


@override_settings(STORAGES={'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                             'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class RankFlow(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='الف')
        self.user = User.objects.create_user('u1', password='x')
        Membership.objects.create(organization=self.org, user=self.user, role='owner')
        set_current_org(self.org)
        self.p = Project.objects.create(name='سایت', domain='example.ir', track_keyword_rank=True, organization=self.org)
        self.star = TK.objects.create(project=self.p, page_url='https://example.ir/a/', keyword='خرید کفش', is_starred=True)
        self.other = TK.objects.create(project=self.p, page_url='https://example.ir/b/', keyword='قیمت کفش')
        self.h = {'HTTP_AUTHORIZATION': 'Token ' + ext.org_key(self.org)}

    def snap(self, tk, days, pos, source='ext'):
        return Snap.objects.create(keyword=tk, date=date.today() - timedelta(days=days), position=pos, source=source)

    def ingest(self, body, **h):
        return self.client.post('/seo/api/rank-ingest/', json.dumps(body), content_type='application/json', **(h or self.h))

    def test_key_is_stable_scoped_and_resettable(self):
        key = ext.org_key(self.org)
        self.assertEqual(key, ext.org_key(self.org))
        self.assertIsNone(APIToken.authenticate(key))                      # توکنِ کامل نیست
        self.assertEqual(self.client.get('/connector/api/state/', **self.h).status_code, 401)
        self.assertEqual(self.client.get('/seo/api/tracked-domains/', **self.h).status_code, 200)
        ext.reset_key(self.org)
        self.assertEqual(self.client.get('/seo/api/tracked-domains/', **self.h).status_code, 401)

    def test_zip_is_ready_to_use(self):
        self.client.force_login(self.user)
        r = self.client.get('/seo/extension/download/', HTTP_HOST='panel.example.com')
        z = zipfile.ZipFile(io.BytesIO(r.content))
        cfg = z.read('rank-tracker/config.js').decode()
        self.assertIn('https://panel.example.com', cfg)
        self.assertIn(self.h['HTTP_AUTHORIZATION'][6:], cfg)
        self.assertIn('https://panel.example.com/*', json.loads(z.read('rank-tracker/manifest.json'))['host_permissions'])

    def test_ingest_batch_single_and_foreign(self):
        self.snap(self.star, 3, 9)
        r = self.ingest({'keyword': 'خريد كفش', 'results': [{'url': 'http://www.example.ir/a', 'position': 4},
                                                            {'url': 'https://other.com/', 'position': 1}]}).json()['results']
        self.assertEqual((r[0]['keyword_id'], r[0]['change'], r[0]['starred'], r[1]), (self.star.id, 5, True, None))
        self.assertTrue(self.ingest({'keyword': 'خرید کفش', 'url': 'https://example.ir/a/', 'position': 7}).json()['matched'])
        self.assertEqual(self.star.snapshots.get(date=date.today()).position, 4)   # بهترینِ روز می‌ماند
        self.assertEqual(TK.objects.count(), 2)
        self.assertEqual(self.ingest({'keyword': 'x', 'results': [{'url': 'https://example.ir', 'position': 0}]}).status_code, 400)

    def test_queue_only_starred_unchecked_first(self):
        s2 = TK.objects.create(project=self.p, page_url='https://example.ir/c/', keyword='کفش مردانه', is_starred=True)
        self.snap(self.star, 0, 3)
        q = self.client.get('/seo/api/ext/queue/', **self.h).json()['items']
        self.assertEqual([(i['id'], i['today']) for i in q], [(s2.id, False), (self.star.id, True)])

    def test_change_works_for_long_periods(self):
        self.snap(self.star, 150, 20)
        self.snap(self.star, 2, 5)
        with self.assertNumQueries(3):
            row = rank.keyword_rows(self.p, 90)[0]
        self.assertEqual((row['last_position'], row['change']), (5, 15))

    def test_report_auto_then_manual(self):
        today = date.today()
        self.snap(self.star, 40, 12)
        self.snap(self.star, 5, 6)
        self.client.force_login(self.user)
        from core.jalali import format_jalali
        self.client.post('/reports/add/', {'project': self.p.id, 'title': 'گ', 'date_from': format_jalali(today - timedelta(days=30)),
                                           'date_to': format_jalali(today)})
        rep = Report.objects.get()
        kw = rep.keywords.get()                                            # فقط ستاره‌دار
        self.assertEqual((kw.position, kw.change, kw.auto), ('6', 6, True))
        self.snap(self.star, 1, 3)
        RK.refresh(rep)
        kw.refresh_from_db()
        self.assertEqual((kw.position, kw.change), ('3', 9))
        save = lambda **k: self.client.post(f'/reports/api/{rep.id}/save-all/', json.dumps({'keywords': [{'id': kw.id, **k}]}),
                                            content_type='application/json')
        save(keyword=kw.keyword, position='3', change='+9', note='خوب')
        kw.refresh_from_db()
        self.assertTrue(kw.auto)                                           # ذخیرهٔ بی‌تغییر دستی‌اش نمی‌کند
        save(position='2')
        RK.refresh(rep)
        kw.refresh_from_db()
        self.assertEqual((kw.position, kw.auto, kw.note), ('2', False, 'خوب'))
        self.client.post(f'/reports/api/{rep.id}/keywords/refresh/', json.dumps({'id': kw.id}), content_type='application/json')
        kw.refresh_from_db()
        self.assertEqual((kw.position, kw.auto), ('3', True))
        r = self.client.post(f'/reports/api/{rep.id}/keywords/pick/', json.dumps({'ids': [self.star.id, self.other.id]}),
                             content_type='application/json').json()
        self.assertEqual(r['added'], 1)

    def test_pages_render(self):
        self.client.force_login(self.user)
        self.snap(self.star, 40, 12)
        self.snap(self.star, 5, 6)
        for u in (f'/seo/projects/{self.p.id}/keywords/', f'/seo/keywords/{self.star.id}/', '/seo/extension/',
                  f'/seo/projects/{self.p.id}/page/?url=https://example.ir/a/', f'/projects/{self.p.id}/'):
            self.assertEqual(self.client.get(u).status_code, 200, u)

    def test_mcp_report_and_undo(self):
        from mcpgate.models import MCPGate
        self.snap(self.star, 5, 6)
        gate = MCPGate.objects.create(organization=self.org, user=self.user, token='tok-test-1')
        def call(name, **a):
            r = self.client.post(f'/mcp/{gate.token}/panel/', json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
                                 'params': {'name': name, 'arguments': a}}), content_type='application/json').json()['result']
            self.assertFalse(r.get('isError'), r)
            return json.loads(r['content'][0]['text'])
        d = date.today()
        out = call('report_create', project='سایت', **{'from': (d - timedelta(days=30)).isoformat(), 'to': d.isoformat()})
        self.assertEqual(out['keywords'], 1)
        rep = Report.all_objects.get(pk=out['id'])
        up = call('report_update', id=rep.id, track_keywords=['قیمت کفش'])
        self.assertEqual(rep.keywords.count(), 2)
        call('undo', batch=up['batch'])
        self.assertEqual(rep.keywords.count(), 1)
        call('report_update', id=rep.id, keywords=[{'id': rep.keywords.get().id, 'position': '1'}])
        self.assertFalse(rep.keywords.get().auto)
