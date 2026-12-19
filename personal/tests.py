from types import SimpleNamespace
from tasks.recurrence import occurrence_label
from datetime import date, timedelta
from uuid import uuid4

from django.test import TestCase, RequestFactory
from accounts.models import User, Membership, Organization
from accounts.tenancy import set_current_org, clear_current_org
from colleagues.models import Colleague
from projects.models import Project
from tasks.models import Task, TaskTypeDef, RecurrenceRule
from mcpgate.models import MCPGate
from mcpgate.panel.tasks import tasks_query, tasks_save
from mcpgate.panel.ctx import ToolError
from calendarapp.views import _virtual_recurrence


class BoardTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='test')
        set_current_org(self.org)
        self.addCleanup(clear_current_org)
        self.user = User.objects.create(username='admin', is_superuser=True)
        self.membership = Membership.objects.create(user=self.user, organization=self.org, role='owner')
        self.me = Colleague.objects.create(full_name='a', user=self.user, organization=self.org)
        self.other = Colleague.objects.create(full_name='b', organization=self.org)
        self.private = Project.objects.get(personal_owner=self.me)
        self.kind = TaskTypeDef.objects.create(name='شخصی', organization=self.org)
        self.client.force_login(self.user)
        self.gate = MCPGate.objects.create(organization=self.org, user=self.user)

    def send(self, **kw):
        return self.client.post('/personal/api/capture/', dict(self.data, **kw), content_type='application/json')

    def test_receipt_and_scope(self):
        self.data = dict(title='example', key=str(uuid4()), owner=self.client.get('/personal/api/capture/').json()['owner'])
        self.assertEqual(self.send(owner='wrong').status_code, 409)
        self.assertEqual(self.send(project=Project.objects.get(personal_owner=self.other).id).status_code, 403)
        self.assertEqual(self.send(lane='idea').status_code, 201)
        self.assertTrue(self.send().json()['repeat'])
        self.assertEqual(Task.objects.count(), 1)
        card = self.client.get('/personal/api/board/').json()['tasks'][0]
        self.assertEqual(card['lane'], 'idea')
        payload = dict(id=card['id'], version=card['version'], lane='doing', date='2026-12-19', time='10:15', minutes=45)
        for expected in [200, 409]:
            self.assertEqual(self.client.patch('/personal/api/board/', payload, content_type='application/json').status_code, expected)
        self.assertEqual(Task.objects.get().status, 'doing')
        self.client.logout()
        self.assertNotEqual(self.client.get('/personal/api/board/').status_code, 200)

    def test_board_events_and_doing(self):
        today = date.today()
        doing = Task.objects.create(title='run', project=self.private, assignee=self.me, status='doing',
                                    planned_date=today - timedelta(days=2))
        Task.objects.create(title='🎂 تولد x', project=self.private, assignee=self.me, planned_date=today)
        Task.objects.create(title='party', project=self.private, assignee=self.me, personal_lane='event')
        r = self.client.get('/personal/api/board/').json()
        self.assertEqual([t['title'] for t in r['tasks']], ['run'])
        # گذاشتن در برنامهٔ امروز (بدونِ lane)، «در حال انجام» را پایین نمی‌آورد
        res = self.client.patch('/personal/api/board/', dict(id=doing.id, version=r['tasks'][0]['version'],
                                date=today.isoformat(), time='10:00', minutes=90), content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual((res.json()['status'], res.json()['time'], res.json()['minutes']), ('doing', '10:00', 90))
        # انداختن روی «برای انجام» برش می‌گرداند
        res = self.client.patch('/personal/api/board/', dict(id=doing.id, version=res.json()['version'], lane='todo'),
                                content_type='application/json')
        self.assertEqual(res.json()['status'], 'todo')

    def test_order_and_unschedule(self):
        a = Task.objects.create(title='a', project=self.private, assignee=self.me)
        b = Task.objects.create(title='b', project=self.private, assignee=self.me)
        foreign = Task.objects.create(title='x', project=self.private, assignee=self.other)
        v = Task.objects.get(pk=a.pk).updated_at
        r = self.client.post('/personal/api/board/order/', dict(ids=[b.id, a.id, foreign.id]), content_type='application/json')
        self.assertEqual(r.json()['n'], 2)   # کارِ دیگری مرتب نمی‌شود
        self.assertEqual([Task.objects.get(pk=i).personal_order for i in (b.id, a.id)], [0, 1])
        self.assertIsNone(Task.objects.get(pk=foreign.pk).personal_order)
        self.assertEqual(Task.objects.get(pk=a.pk).updated_at, v)   # version ثابت می‌ماند
        a.estimate_minutes = 30; a.save()
        a = Task.objects.get(pk=a.pk)
        res = self.client.patch('/personal/api/board/', dict(id=a.id, version=a.updated_at.isoformat(),
                                date=date.today().isoformat(), unschedule=True), content_type='application/json').json()
        self.assertEqual((res['time'], res['minutes']), ('08:00', 0))

    def test_stars_and_templates(self):
        t = Task.objects.create(title='a', project=self.private, assignee=self.me, personal_order=3)
        r = self.client.patch(f'/tasks/api/{t.id}/', dict(stars=4), content_type='application/json')
        self.assertEqual(r.status_code, 200)
        t.refresh_from_db()
        self.assertEqual((t.stars, t.personal_order), (4, None))   # اولویتِ تازه = جای تازه
        self.client.patch(f'/tasks/api/{t.id}/', dict(stars=9), content_type='application/json')
        self.assertIsNone(Task.objects.get(pk=t.pk).stars)
        self.assertEqual(self.client.get('/personal/api/board/').json()['tasks'][0]['stars'], 0)
        r = self.client.post('/tasks/api/templates/', dict(name='x', data=dict(title='t', stars=2, planned_date='1405/01/01',
                             description='<script>a</script><b>b</b>')), content_type='application/json')
        self.assertEqual(r.status_code, 201)
        d = r.json()['data']
        self.assertNotIn('planned_date', d)
        self.assertNotIn('script', d['description'])
        tid = r.json()['id']
        self.client.patch(f'/tasks/api/templates/{tid}/', dict(name='y'), content_type='application/json')
        self.assertEqual(self.client.get('/tasks/api/templates/').json()['templates'][0]['name'], 'y')
        self.assertEqual(self.client.get('/settings/task-templates/').status_code, 200)
        self.assertEqual(self.client.delete(f'/tasks/api/templates/{tid}/').status_code, 200)

    def test_layout_and_legacy_perms(self):
        r = self.client.patch('/personal/api/columns/', dict(layout=dict(order=['idea', 'todo', 'x'],
                              fixed=dict(todo=dict(title='کارها', hidden=True), idea=dict(hidden=True, color='bad')))),
                              content_type='application/json').json()
        self.assertEqual(r, dict(order=['idea', 'todo'], fixed=dict(todo=dict(title='کارها'), idea=dict(hidden=True))))
        self.assertEqual(self.client.get('/personal/api/board/').json()['layout'], r)
        from accounts.permissions import expand_legacy
        self.assertTrue({'view_all_projects', 'view_other_tasks'} <= expand_legacy(['manage_projects']))

    def test_private_timers(self):
        from django.utils import timezone
        from tasks.queries import running_timers_payload
        Task.objects.create(title='secret', project=Project.objects.get(personal_owner=self.other), assignee=self.other,
                            timer_started_at=timezone.now())
        req = RequestFactory().get('/'); req.user, req.membership = self.user, self.membership
        self.assertEqual(running_timers_payload(req), [])   # حتی مالک کارِ شخصیِ دیگری را نمی‌بیند

    def test_mcp(self):
        args = dict(items=[dict(board=True, lane='future', title='x', time='10:30')])
        self.assertTrue(tasks_save(self.gate, args)['dry_run'])
        self.assertFalse(Task.objects.exists())
        result = tasks_save(self.gate, dict(args, dry_run=False))
        self.assertEqual(result['counts'], {'create': 1}, result)
        result = tasks_query(self.gate, dict(board=True, lane='future', project='personal'))
        self.assertEqual(result['rows'][0][result['cols'].index('time')], '10:30')
        self.gate.user = None
        with self.assertRaises(ToolError):
            tasks_query(self.gate, dict(board=True))

    def test_series_undo(self):
        from mcpgate.journal import undo
        from mcpgate.models import MCPBatch
        from tasks.recurrence import start_series, numbered
        rule = RecurrenceRule.objects.create(start_date=date.today(), freq='daily', skip_holidays=False, count=3)
        t = Task.objects.create(title='x', project=self.private, assignee=self.me, task_type='other',
                                planned_date=date.today(), recurrence=rule)
        start_series(t)
        args = dict(items=[dict(board=True, id=t.pk, status='done')], dry_run=False)
        result = tasks_save(self.gate, args)
        self.assertNotIn('errors', result, result)
        self.assertEqual(Task.objects.filter(status='todo').count(), 1)
        self.assertEqual(numbered(Task.objects.filter(status='todo'))[0].occurrence, 2)
        self.assertFalse(undo(MCPBatch.objects.get(pk=result['batch']), self.user)['skipped'])
        self.assertEqual(Task.objects.get().pk, t.pk)
        tasks_save(self.gate, args)
        self.assertEqual(numbered(Task.objects.with_placeholders().filter(is_placeholder=True))[0].occurrence, 3)

    def test_recurrence(self):
        day = date.today()
        req = RequestFactory().get('/', {'assignee': self.me.pk})
        req.user, req.membership = self.user, self.membership
        for person in [self.me, self.other, self.me]:
            rule = RecurrenceRule.objects.create(start_date=day, freq='daily', skip_holidays=False, count=2)
            Task.objects.create(title='x', project=Project.objects.get(personal_owner=person),
                                assignee=person, planned_date=day, recurrence=rule)
        with self.assertNumQueries(7):
            days = _virtual_recurrence(req, day, day + timedelta(days=4))
        lbl = occurrence_label(SimpleNamespace(occurrence=2, planned_date=day + timedelta(days=1)))
        self.assertTrue(lbl.endswith('#۲'))
        self.assertEqual([x['title'] for x in days[day + timedelta(days=1)]], ['x ' + lbl] * 2)
        self.assertEqual(len(days), 1)
