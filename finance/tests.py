"""تاریخچه/برگرداندنِ تراکنش، محافظتِ حذفِ بابت، سود و زیان، تاریخِ حقوق."""
from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone

from accounts.models import Membership, Organization, User
from accounts.tenancy import clear_current_org, set_current_org
from colleagues.models import Colleague
from core.jalali import format_jalali, j2g, month_end
from projects.models import Project

from .ledger_data import salary_ledger
from .models import BankAccount, Category, Invoice, InvoiceLine, Payroll, PayrollItem, Transaction, TransactionSplit, TxLog, TxSuggestion
from .report import pnl
from .txlog import lost


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'], STORAGES={
    'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
    'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'}})
class FinanceTests(TestCase):
    def setUp(self):
        self.org = Organization.objects.create(name='o')
        set_current_org(self.org)
        self.addCleanup(clear_current_org)
        self.user = User.objects.create_user('u', password='p')
        Membership.objects.create(user=self.user, organization=self.org, role='owner')
        self.client.force_login(self.user)
        self.bank = BankAccount.objects.create(name='b')
        self.seo, self.own = Category.objects.create(name='سئو'), Category.objects.create(name='درآمد سایت')
        self.pers = Category.objects.create(name='شخصی', kind='personal')
        self.p = Project.objects.create(name='مشتری')

    def tx(self, dep=0, wd=0, project=None, cats=(), **kw):
        t = Transaction.objects.create(bank_account=self.bank, date=j2g(1405, 8, 10), deposit=dep, withdrawal=wd, project=project, **kw)
        t.categories.set(cats)
        return t

    def js(self, method, url, body=None):
        r = getattr(self.client, method)(url, body or {}, content_type='application/json')
        set_current_org(self.org)   # میدل‌ور بعد از هر درخواست سازمانِ جاری را پاک می‌کند
        return r

    def names(self, t):
        return sorted(t.categories.values_list('name', flat=True))

    def test_used_category_cannot_vanish(self):
        t, other = self.tx(wd=5, cats=[self.seo]), Category.objects.create(name='دیگر')
        s = self.tx(wd=9)
        TransactionSplit.objects.create(transaction=s, amount=9, category=self.seo)
        url = f'/finance/api/categories/{self.seo.id}/'
        r = self.js('delete', url)
        self.assertEqual((r.status_code, r.json()['used']['tx']), (409, 2))
        self.assertEqual(self.names(t), ['سئو'])
        self.assertEqual(self.js('delete', url, {'move_to': other.id}).status_code, 200)
        self.assertEqual(self.names(t), ['دیگر'])
        self.assertEqual(s.splits.get().category, other)
        self.assertEqual(self.js('delete', f'/finance/api/categories/{self.pers.id}/').status_code, 200)

    def test_raw_delete_is_logged_and_restorable(self):
        a, b = self.tx(wd=5, cats=[self.seo]), self.tx(wd=6, cats=[self.seo])
        self.seo.delete()
        logs = TxLog.objects.all()
        self.assertEqual((len(logs), {x.emptied for x in logs}, len({x.group for x in logs})), (2, {True}, 1))
        b.categories.set([self.own])   # بعد از حذف دوباره دستی پر شده → نباید دست بخورد
        r = self.js('post', '/finance/api/tx/restore/', {'group': logs[0].group}).json()
        self.assertEqual((r['done'], r['skipped']), (1, 1))
        self.assertEqual((self.names(a), self.names(b)), (['سئو'], ['درآمد سایت']))

    def test_project_delete_logged(self):
        t = self.tx(dep=5, project=self.p)
        self.p.delete()
        self.assertEqual(TxLog.objects.get().before['project'][1], 'مشتری')
        t.refresh_from_db()
        self.assertIsNone(t.project_id)

    def test_edit_split_bulk_logged_and_undone(self):
        t = self.tx(wd=10, cats=[self.seo], note='n')
        self.js('patch', f'/finance/api/tx/{t.id}/', {'note': 'n'})
        self.assertEqual(TxLog.objects.count(), 0)   # بدونِ تغییر = بدونِ لاگ
        self.js('patch', f'/finance/api/tx/{t.id}/', {'project': self.p.id, 'categories': [self.own.id]})
        self.js('post', f'/finance/api/tx/{t.id}/split/', {'splits': [{'amount': '4', 'category': self.seo.id, 'note': 'بخش'}]})
        self.js('post', '/finance/api/tx/bulk/', {'ids': [t.id], 'action': 'clear_categories'})
        self.assertEqual([x.action for x in TxLog.objects.all()], ['bulk', 'split', 'edit'])
        for x in list(TxLog.objects.all()):
            self.js('post', '/finance/api/tx/restore/', {'group': x.group})
        t.refresh_from_db()
        self.assertEqual((t.project_id, self.names(t), t.splits.count(), t.note), (None, ['سئو'], 0, 'n'))
        self.assertTrue(self.js('get', f'/finance/api/tx/{t.id}/info/').json()['logs'])
        self.assertContains(self.client.get('/finance/history/'), 'برگردان')

    def test_lost(self):
        a, b, c, d = (self.tx(wd=i) for i in (1, 2, 3, 4))
        TxSuggestion.objects.create(transaction=a, categories=[self.seo.id], status='accepted')
        TxSuggestion.objects.create(transaction=b, categories=[99999], status='accepted')
        Transaction.objects.filter(pk=c.pk).update(updated_at=timezone.now() + timedelta(hours=1))
        self.assertEqual({r['tx'].id: bool(r['fix']) for r in lost()}, {a.id: True, b.id: False, c.id: False})
        self.assertContains(self.client.get('/finance/checks/'), 'قبلاً پر بوده‌اند')
        self.assertEqual(self.js('post', '/finance/api/tx/restore/', {'lost': 'all'}).json()['done'], 1)
        self.assertEqual(self.names(a), ['سئو'])

    def test_pnl(self):
        i = Invoice.objects.create(project=self.p, issue_date=j2g(1405, 8, 1))
        InvoiceLine.objects.create(invoice=i, category=self.seo, unit_price=100)
        col = Colleague.objects.create(full_name='ع')
        sal = Category.objects.get(colleague=col)
        self.tx(dep=60, project=self.p, cats=[self.seo])   # پولِ همان فاکتور
        self.tx(dep=40, cats=[self.own])                   # درآمدِ بی‌فاکتور
        self.tx(wd=30, cats=[sal, self.own])               # دو بابت، یک بار در جمع
        self.tx(wd=7, cats=[self.pers])
        self.tx(dep=5, cats=[sal])                         # حقوقِ رسیده به حسابِ شخصی: درآمد نیست
        self.tx(wd=2)
        r = pnl()
        self.assertEqual((r['income'], r['direct'], r['expense'], r['net']), (140, 40, 30, 110))
        self.assertEqual({s['key']: (s['in'], s['out']) for s in r['side']}, {'personal': (0, 7), 'move': (5, 0), 'none': (0, 2)})
        self.assertEqual(pnl(income='transaction')['income'], 100)
        for by in ('category', 'project'):
            for mode in ('invoice', 'transaction'):
                r = pnl(income=mode, by=by)
                for row in r['in_rows'] + r['out_rows']:   # عددِ هر ردیف = جمعِ جزئیاتِ زیرش
                    set_current_org(self.org)
                    c = self.client.get(row['url']).context
                    self.assertEqual(c['dep'] + c['wd'], row['amount'], (by, mode, row['name']))
        self.assertEqual(self.client.get('/finance/report/detail/?month=1&from=1405/08/01&to=1405/08/30').status_code, 200)
        self.assertEqual(self.client.get('/finance/ledger/?by=project').status_code, 200)
        self.assertEqual(self.client.get('/finance/').status_code, 200)

    def test_salary_dated_month_end(self):
        self.assertEqual([format_jalali(month_end(y, m)) for y, m in ((1405, 8), (1405, 6), (1404, 12), (1403, 12))],
                         ['1405/08/30', '1405/06/31', '1404/12/29', '1403/12/30'])
        col = Colleague.objects.create(full_name='ع')
        PayrollItem.objects.create(payroll=Payroll.objects.create(colleague=col, year=1405, month=8), title='پایه', amount=9)
        self.assertEqual(salary_ledger(col.id)['rows'][0]['date_fa'], '1405/08/30')
        self.assertContains(self.client.get(f'/finance/ledger/?category={Category.objects.get(colleague=col).id}'), '1405/08/30')

    def test_split_without_note_does_not_borrow_parent_note(self):
        from .accounts import salary_accounts
        col = Colleague.objects.create(full_name='ع')
        cat = Category.objects.get(colleague=col)
        t = Transaction.objects.create(bank_account=self.bank, date=timezone.localdate(), withdrawal=100, note='خرید سیگار')
        TransactionSplit.objects.create(transaction=t, amount=30, category=cat)
        TransactionSplit.objects.create(transaction=t, amount=70, category=cat, note='علی‌الحساب')
        want = {'بدونِ توضیح (کلِ تراکنش: خرید سیگار)', 'علی‌الحساب'}
        self.assertEqual({r['title'] for r in salary_ledger(col.id)['rows']}, want)
        self.assertEqual({p['desc'] for p in salary_accounts([col.id])[col.id]['payments']}, want)
        self.assertEqual(self.client.get(f'/finance/ledger/?category={cat.id}').status_code, 200)

    def person(self, months):
        c = Colleague.objects.create(full_name='نازی')
        for m, v in months:
            PayrollItem.objects.create(payroll=Payroll.objects.create(colleague=c, year=1405, month=m), title='حقوق', amount=v)
        return c, Category.objects.get(colleague=c)

    def test_shortage_stays_on_its_own_month(self):
        """پرداختِ دقیقاً برابرِ یک ماه مالِ همان ماه است؛ کسریِ شهریور نباید روی آذر دیده شود."""
        from .accounts import salary_accounts
        from .balances import salary_balance
        c, cat = self.person([(6, 450), (7, 480), (8, 550), (9, 200)])
        for m, d, v in ((7, 2, 262), (8, 3, 480), (9, 5, 300), (9, 20, 250), (10, 1, 200)):
            t = self.tx(wd=v, cats=[cat])
            t.date = j2g(1405, m, d)
            t.save()
        a = salary_accounts([c.id])[c.id]
        self.assertEqual([m['open'] for m in a['months']], [188, 0, 0, 0])
        self.assertEqual([[x['used'] for x in m['pays']] for m in a['months']], [[262], [480], [300, 250], [200]])
        self.assertEqual((a['open'], a['advance'], a['balance']), (188, 0, salary_balance(c.id)))
        html = self.client.get(f'/finance/payroll/person/{c.id}/?partial=month&m=1405-08').content.decode()
        self.assertEqual(html.count('data-tx-edit'), 2)
        set_current_org(self.org)

    def test_overpay_and_negative_month(self):
        from .accounts import salary_accounts
        c, cat = self.person([(6, 100), (7, -30), (8, 100)])
        self.tx(wd=190, cats=[cat])
        a = salary_accounts([c.id])[c.id]
        self.assertEqual((a['open'], a['advance'], a['balance']), (0, 20, -20))

    def test_mcp(self):
        from mcpgate.models import MCPGate
        from mcpgate.panel import registry
        from .tx_suggest import apply_suggestion
        gate = MCPGate.objects.create(organization=self.org, user=self.user, token='x')

        def call(name, **a):
            out = registry.run(gate, name, a, {})
            set_current_org(self.org)
            return out
        c, cat = self.person([(8, 100)])
        self.assertTrue(call('payroll_save', rows=[{'colleague': c.id, 'month': '1405-08', 'items': [{'title': 'پایه', 'amount': 120}]}])['dry_run'])
        self.assertEqual(Payroll.objects.get().total, 100)
        rows = [{'colleague': c.id, 'month': f'1405-0{m}', 'items': [{'title': 'پایه', 'amount': 120}]} for m in (8, 9)]
        b = call('payroll_save', rows=rows, dry_run=False)['batch']
        self.assertEqual([int(p.total) for p in Payroll.objects.order_by('month')], [120, 120])
        call('undo', batch=b)
        self.assertEqual([(int(p.total), p.items.count()) for p in Payroll.objects.all()], [(100, 1)])

        t = self.tx(wd=100, description='خرید از پایانه فروش 62034694')
        old = self.tx(wd=5, cats=[self.pers], description='خرید از پایانه فروش 62034694')
        TransactionSplit.objects.create(transaction=t, amount=100, category=cat)
        new = [{'amount': 40, 'category': cat.id}, {'amount': 60, 'category': self.pers.id}]
        self.assertEqual(call('tx_suggest', items=[{'id': t.id, 'note': 'x'}])['suggested'], 0)
        self.assertEqual(call('tx_suggest', items=[{'id': t.id, 'splits': new}])['suggested'], 1)
        g = call('tx_get', id=t.id)['items'][0]
        self.assertEqual((g['splits'][0][0], len(g['pending']['splits']), g['same']['rows'][0][0]), (100, 2, old.id))
        self.assertEqual(call('tx_query', ids=[t.id])['rows'][0][-1]['splits'][0][0], 40)
        self.assertContains(self.client.get('/finance/transactions/'), 'ai-sug"')
        set_current_org(self.org)
        apply_suggestion(TxSuggestion.objects.get(transaction=t), self.user)
        self.assertEqual([int(s.amount) for s in t.splits.all()], [40, 60])
        # بعد از پیشنهاد دستی عوض شد → تأییدِ پیشنهاد دستِ کاربر را خراب نمی‌کند
        call('tx_suggest', items=[{'id': t.id, 'splits': new[::-1]}])
        self.js('post', f'/finance/api/tx/{t.id}/split/', {'splits': [{'amount': 100, 'category': cat.id}]})
        apply_suggestion(TxSuggestion.objects.get(transaction=t), self.user)
        self.assertEqual([int(s.amount) for s in t.splits.all()], [100])
