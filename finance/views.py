"""ویوهای حسابداری (پایه) — داشبورد، بانک‌ها، بابت‌ها، تراکنش‌ها، ورود اکسل، حقوق."""
import json

from collections import defaultdict
from datetime import date

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Max, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_http_methods
from django.views.generic import TemplateView

from accounts.access import has_perm
from core.daterange import DateRangeMixin, optional_range
from core.jalali import format_jalali, parse_jalali
from projects.models import Project

from .access import (FinancePermMixin, InvoiceViewPermMixin,
                     require_finance, require_invoice_view)
from .models import (BankAccount, Category, FinanceNote, Invoice, InvoiceLine,
                     Payroll, PayrollItem, Transaction)
from .utils import parse_amount, parse_excel_date


def _pj(value):
    """تاریخ شمسی → میلادی؛ خالی/نامعتبر → None."""
    if not value:
        return None
    try:
        return parse_jalali(value)
    except (ValueError, TypeError):
        return None


def _body(request):
    try:
        return json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return {}


def _pnl_ctx(request, start, end):
    """گزارشِ سود و زیان (`report.pnl`) از پارامترهای صفحه: `?income=` · `?by=category|project` · `?bank=`."""
    from .report import pnl
    g = request.GET
    return {'pnl': pnl(start, end, 'transaction' if g.get('income') == 'transaction' else 'invoice',
                       'project' if g.get('by') == 'project' else 'category', [b for b in g.getlist('bank') if b.isdigit()])}


@login_required
@require_finance
@require_http_methods(['GET'])
def report_detail(request):
    """جزئیاتِ زیرِ یک ماه یا یک ردیفِ گزارش (HTMLِ جزئی؛ `finance_quick.js` زیرِ همان ردیف باز می‌کند)."""
    from .report import detail
    start, end, _ = optional_range(request)
    g = request.GET
    ctx = detail(start, end, g)
    n = len(ctx['rows'])
    limit = 1000 if g.get('all') else 60
    q = g.copy()
    q['all'] = '1'
    ctx.update(n=n, more=n - limit if n > limit else 0, more_url=f'{request.path}?{q.urlencode()}')
    ctx['rows'] = ctx['rows'][:limit]
    if g.get('month') and not g.get('all'):
        ctx.update(_pnl_ctx(request, start, end))
    return render(request, 'finance/_report_detail.html', ctx)


# ── صفحات ────────────────────────────────────────────────────────────────

class FinanceDashboardView(LoginRequiredMixin, FinancePermMixin, DateRangeMixin, TemplateView):
    template_name = 'finance/dashboard.html'

    def get_template_names(self):
        if self.request.GET.get('partial'):
            return ['finance/_dashboard_results.html']
        return [self.template_name]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        # بازه‌ی اختیاری — پیش‌فرض «همه‌ی تاریخ‌ها» (نه «این ماه»)، تا گزارشِ بابت‌ها از اول
        # خالی/صفر به‌نظر نرسد؛ کاربر با نوار بازه محدودش می‌کند. (خواستِ کاربر: #گزارش)
        start, end, rctx = optional_range(self.request)
        ctx.update(rctx)
        tx = Transaction.objects.all()
        if start and end:
            tx = tx.filter(date__range=(start, end))

        income = tx.aggregate(s=Sum('deposit'))['s'] or 0
        expense = tx.aggregate(s=Sum('withdrawal'))['s'] or 0
        banks = list(BankAccount.objects.filter(is_active=True))
        bank_total = sum(b.balance for b in banks)

        # گزارشِ سود و زیان بر اساس بابت — منبعِ واحد (هم اینجا، هم تبِ گزارش/گردش‌حساب).
        ctx.update(_pnl_ctx(self.request, start, end))

        # ── حقوق: هزینه از بخشِ حقوق (تعهد)، «پرداخت‌شده» از تراکنش‌ها ──
        salary_rows = []
        owed_by_col = {r['payroll__colleague_id']: r['s'] or 0 for r in PayrollItem.objects
                       .values('payroll__colleague_id').annotate(s=Sum('amount'))}
        from .alloc import by_category
        cat_agg = by_category(tx)
        for c in Category.objects.filter(is_salary=True, colleague__isnull=False):
            paid = cat_agg.get(c.id, (0, 0))[1]
            owed = owed_by_col.get(c.colleague_id, 0)
            salary_rows.append({'name': c.name, 'color': c.color,
                                'expense': int(owed), 'paid': int(paid)})
        salary_total = {
            'expense': sum(r['expense'] for r in salary_rows),
            'paid': sum(r['paid'] for r in salary_rows),
        }

        # «کارهای مانده» — همیشه کلی (نه بازه‌ای)
        from .accounts import project_accounts, salary_accounts
        from .checks import count, run_checks
        sal = salary_accounts().values()
        prj = project_accounts().values()
        todo = {
            'unassigned': Transaction.objects.filter(project__isnull=True, categories__isnull=True, splits__isnull=True).count(),
            'salary_open': sum(a['open'] for a in sal), 'salary_n': sum(1 for a in sal if a['open']),
            'due': sum(a['due'] for a in prj), 'due_n': sum(1 for a in prj if a['due']),
            'checks': count(g for g in run_checks() if g['key'] != 'unassigned'),
        }
        ctx.update({
            'income': income, 'expense': expense, 'net': income - expense,
            'banks': banks, 'bank_total': bank_total,
            'salary_rows': salary_rows, 'salary_total': salary_total,
            # تفکیک‌شده = تخصیص‌یافته (پروژه/بابت در اسپلیت‌هاست)، نه «بدونِ پروژه/بابت»
            'unassigned': tx.filter(project__isnull=True, categories__isnull=True, splits__isnull=True).distinct().count(),
            'todo': todo,
            'page_title': 'حسابداری',
        })
        return ctx


class TransactionListView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    template_name = 'finance/transactions.html'

    def get_template_names(self):
        # فیلترِ اجاکسی: فقط بدنهٔ نتیجه (بنر AI + جدول + صفحه‌بندی) رندر می‌شود، بدونِ رفرشِ صفحه
        if self.request.GET.get('partial'):
            return ['finance/_tx_results.html']
        return [self.template_name]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        g = self.request.GET
        qs = Transaction.objects.select_related('bank_account', 'project').prefetch_related(
            'categories', 'splits__project', 'splits__category')

        # بازه‌ی تاریخ اختیاری (پیش‌فرض: همه‌ی تراکنش‌ها) — نوارِ بازه‌ی واحد
        start, end, range_ctx = optional_range(self.request)
        if start and end:
            qs = qs.filter(date__range=(start, end))

        bank_ids = [b for b in g.getlist('bank') if b]   # بانک چندانتخابی
        if bank_ids:
            qs = qs.filter(bank_account_id__in=bank_ids)
        if g.get('project'):
            # تراکنشِ split‌شده پروژه‌اش را از دست می‌دهد (تخصیص در اسپلیت‌هاست) — پس
            # تراکنش‌هایی که یک اسپلیتِ همان پروژه دارند هم باید بیایند.
            qs = qs.filter(Q(project_id=g['project']) | Q(splits__project_id=g['project'])).distinct()
        # بابت: چندانتخابی
        cat_ids = [c for c in g.getlist('category') if c]
        if cat_ids:
            qs = qs.filter(Q(categories__in=cat_ids) | Q(splits__category_id__in=cat_ids)).distinct()
        if g.get('unassigned') == '1':
            # تراکنشِ تفکیک‌شده (اسپلیت دارد) بی‌تخصیص نیست — پروژه/بابتش در ردیف‌های تفکیک است
            qs = qs.filter(project__isnull=True, categories__isnull=True, splits__isnull=True).distinct()
        # یک یا چند تراکنشِ مشخص (لینک از گزارش/مغایرت‌ها)
        ids = [i for i in (g.get('ids') or '').split(',') if i.isdigit()]
        if ids:
            qs = qs.filter(pk__in=ids)
        # جستجو روی شرح سند + توضیحات
        q = (g.get('q') or '').strip()
        if q:
            qs = qs.filter(Q(description__icontains=q) | Q(note__icontains=q))

        # نوع: فقط واریز / فقط برداشت
        flow = g.get('flow') or ''
        if flow == 'deposit':
            qs = qs.filter(deposit__gt=0)
        elif flow == 'withdrawal':
            qs = qs.filter(withdrawal__gt=0)
        # بازه‌ی مبلغ روی مبلغِ مؤثر (هر تراکنش یا واریز دارد یا برداشت، نه هردو)
        amt_min = parse_amount(g.get('amt_min')) if (g.get('amt_min') or '').strip() else None
        amt_max = parse_amount(g.get('amt_max')) if (g.get('amt_max') or '').strip() else None
        if amt_min or amt_max:
            from django.db.models import F
            qs = qs.annotate(_amt=F('deposit') + F('withdrawal'))
            if amt_min:
                qs = qs.filter(_amt__gte=amt_min)
            if amt_max:
                qs = qs.filter(_amt__lte=amt_max)

        paginator = Paginator(qs, 100)
        page_obj = paginator.get_page(g.get('page'))

        # پارامترهای فیلتر برای لینک‌های صفحه‌بندی (بدون page)
        params = g.copy()
        params.pop('page', None)
        ctx['qs_params'] = params.urlencode()

        ctx['page_obj'] = page_obj
        transactions = list(page_obj.object_list)
        # ── پیشنهادِ ماندگار (حافظه/MCP): برای بی‌تخصیص‌های این صفحه حافظه ذخیره می‌شود، بعد پیشنهادهای
        #    در انتظار در ستونِ خودشان (پروژه/بابت/توضیح) با یک گروه دکمهٔ تأیید/رد نشان داده می‌شوند ──
        from .models import TxSuggestion
        from .tx_suggest import can_apply, payload, persist_memory
        persist_memory(transactions)
        pend = {s.transaction_id: s for s in TxSuggestion.objects.filter(
            transaction__in=transactions, status=TxSuggestion.PENDING).select_related('project')}
        for t in transactions:
            s = pend.get(t.id)
            t.ai_suggestion = payload(s) if s and can_apply(s, t) else None
        ctx['ai_suggest_count'] = sum(1 for t in transactions if t.ai_suggestion)
        ctx['ai_pending_total'] = TxSuggestion.objects.filter(status=TxSuggestion.PENDING).count()
        ctx['transactions'] = transactions
        ctx['total_count'] = paginator.count
        ctx['banks'] = BankAccount.objects.filter(is_active=True)
        ctx['projects'] = Project.objects.filter(status=Project.ACTIVE, personal_owner__isnull=True)
        ctx['categories'] = Category.objects.all()
        ctx['selected_categories'] = cat_ids
        ctx['selected_banks'] = bank_ids
        ctx.update(range_ctx)
        ctx['q'] = q
        ctx['filters'] = g
        ctx['page_title'] = 'تراکنش‌ها'
        return ctx


class BankListView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    template_name = 'finance/banks.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['banks'] = BankAccount.objects.all()
        # شمارِ استفاده برای پنجرهٔ حذفِ بابت
        cats = list(Category.objects.all())
        tx = {c: set() for c in (x.id for x in cats)}
        for c, t in Transaction.objects.filter(categories__isnull=False).values_list('categories', 'id'):
            tx.setdefault(c, set()).add(t)
        for c, t in Transaction.objects.filter(splits__category__isnull=False).values_list('splits__category', 'id'):
            tx.setdefault(c, set()).add(t)
        lines = dict(InvoiceLine.objects.filter(category__in=cats).values('category').annotate(n=Count('id')).values_list('category', 'n'))
        for c in cats:
            c.n_tx, c.n_lines = len(tx[c.id]), lines.get(c.id, 0)
        ctx['categories'] = cats
        ctx['page_title'] = 'بانک‌ها'
        return ctx


class ImportView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    template_name = 'finance/import.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['banks'] = BankAccount.objects.filter(is_active=True)
        ctx['page_title'] = 'ورود اکسل'
        return ctx


def _month_key(value):
    """`1405-08` → (1405, 8)؛ نامعتبر → None."""
    try:
        y, m = (int(x) for x in str(value or '').split('-'))
        return (y, m) if 1 <= m <= 12 and y > 1300 else None
    except ValueError:
        return None


def _month_nav(key):
    """ماهِ انتخابی + قبل/بعد برای نوارِ ماه."""
    from core.jalali import MONTH_NAMES

    def one(y, m):
        return {'key': f'{y}-{m:02d}', 'y': y, 'm': m, 'name': MONTH_NAMES[m - 1], 'label': f'{MONTH_NAMES[m - 1]} {y}'}
    y, m = key
    return {'cur': one(y, m), 'prev': one(y - (m == 1), (m - 2) % 12 + 1), 'next': one(y + (m == 12), m % 12 + 1)}


class PayrollMonthView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """صفحهٔ «حقوق»: یک ماه، یک ردیف برای هر همکار — ثبت‌شده/پرداخت‌شده/مانده + پرداختِ اضافه.
    محاسبه: `accounts.salary_accounts` (FIFO). کلیکِ ردیف = ثبت/ویرایش و گردشِ همان نفر، همان‌جا."""

    template_name = 'finance/payroll_month.html'

    def get_context_data(self, **kwargs):
        from colleagues.models import Colleague
        from core.jalali import today_jalali

        from .accounts import last_payroll_before, salary_accounts, salary_month
        ctx = super().get_context_data(**kwargs)
        accs = salary_accounts()
        keys = sorted({m['key'] for a in accs.values() for m in a['months']})
        jt = today_jalali()
        key = _month_key(self.request.GET.get('m')) or (keys[-1] if keys else (jt.year, jt.month))
        rows, total = [], defaultdict(int)
        for c in Colleague.objects.all():
            a = accs.get(c.id)
            active = c.status == Colleague.ACTIVE
            st = salary_month(a, key)
            if not st['row'] and not (a and (a['balance'] or active)):
                continue   # بدونِ سابقهٔ حقوق، یا غیرفعالِ تسویه‌شده
            r = {'c': c, 'acc': a, 'active': active, **st, 'month': st['row'], 'advance': a['advance'], 'balance': a['balance']}
            if not st['row'] and active:
                prev = last_payroll_before(c.id, key)
                r['copy_total'] = int(prev.total) if prev else 0
            rows.append(r)
            total['owed'] += st['row']['owed'] if st['row'] else 0
            total['paid'] += st['row']['paid'] if st['row'] else 0
            total['open'] += st['row']['open'] if st['row'] else 0
            total['prior'] += st['prior_open']
            total['open_to'] += st['open_to']
            total['advance'] += a['advance']
        rows.sort(key=lambda r: (r['month'] is None and not r['balance'], -r['open_to'], r['c'].full_name))
        missing = [r for r in rows if r.get('copy_total')]
        ctx.update({
            'rows': rows, 'total': dict(total), 'nav': _month_nav(key),
            'month_opts': [_month_nav(k)['cur'] for k in sorted({*keys, key, (jt.year, jt.month)}, reverse=True)],
            'missing': missing, 'missing_total': sum(r['copy_total'] for r in missing),
            'page_title': 'حقوق',
        })
        return ctx


class PayrollPersonView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """حسابِ حقوقِ یک همکار: فرمِ همان ماه + وضعیتِ ماه‌ها + گردشِ حساب. `?partial=1` = همان محتوا زیرِ ردیفِ صفحهٔ حقوق."""

    def get_template_names(self):
        part = self.request.GET.get('partial')
        return ['finance/_payroll_slip.html' if part == 'month' else 'finance/_payroll_person.html' if part else 'finance/payroll_person.html']

    def get_context_data(self, **kwargs):
        from colleagues.models import Colleague
        from core.jalali import today_jalali

        from .accounts import last_payroll_before, salary_accounts, salary_month
        from .ledger_data import salary_ledger
        ctx = super().get_context_data(**kwargs)
        c = get_object_or_404(Colleague, pk=kwargs['pk'])
        acc = salary_accounts([c.id]).get(c.id) or {'months': [], 'owed': 0, 'paid': 0, 'balance': 0, 'open': 0,
                                                    'advance': 0, 'payments': []}
        jt = today_jalali()
        key = _month_key(self.request.GET.get('m')) or (acc['months'][-1]['key'] if acc['months'] else (jt.year, jt.month))
        st = salary_month(acc, key)
        items, copied = (st['row']['items'] if st['row'] else []), None
        if not st['row']:
            prev = last_payroll_before(c.id, key)
            if prev:
                items, copied = [{'title': i.title, 'amount': int(i.amount)} for i in prev.items.all()], prev
        if self.request.GET.get('partial') == 'month':   # زیرِ ردیفِ یک ماه: فیشِ همان ماه + پرداخت‌هایش
            m = st['row']
            rows = [{'t': x['pay']['t'], 'date': x['pay']['date'], 'dep': 0, 'wd': x['pay']['amount'], 'cats': [x['pay']['cat']],
                     'project': x['pay']['t'].project.name if x['pay']['t'].project_id else '', 'split': x['pay']['split'], 'note': x['pay']['note'],
                     'used': x['used'] if x['used'] != x['pay']['amount'] else 0} for x in (m or {}).get('pays', []) if x['pay']]
            ctx.update({'c': c, 'm': m, 'rows': rows[::-1], 'credit': sum(x['used'] for x in (m or {}).get('pays', []) if not x['pay'])})
            return ctx
        ctx.update({'c': c, 'acc': acc, 'nav': _month_nav(key), 'month': st['row'], 'st': st, 'items': items,
                    'copied': copied, 'months_desc': acc['months'][::-1], 'ledger': salary_ledger(c.id),
                    'page_title': f'حقوقِ {c.full_name}'})
        return ctx


class ProjectAccountsView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """«حساب پروژه‌ها»: یک ردیف برای هر پروژه (`accounts.project_accounts`) + ریزِ همان پروژه زیرِ ردیف."""

    template_name = 'finance/projects.html'

    def get_context_data(self, **kwargs):
        from .accounts import project_accounts
        ctx = super().get_context_data(**kwargs)
        start, end, rctx = optional_range(self.request)
        ctx.update(rctx)
        accs = project_accounts(None, start, end)
        rows, total = [], defaultdict(int)
        for p in Project.objects.filter(id__in=accs):
            a = accs[p.id]
            if start and end and not (a['invoiced'] or a['received'] or a['spent'] or a['due'] or a['advance']):
                continue
            state = 'due' if a['due'] else 'over' if a['advance'] else 'ok'
            rows.append(dict(a, p=p, state=state))
            for k in ('invoiced', 'received', 'spent', 'profit', 'due', 'advance'):
                total[k] += a[k]
            total['n_' + state] += 1
        rows.sort(key=lambda r: (-r['due'], -r['advance'], r['p'].name))
        ctx.update({'rows': rows, 'total': dict(total), 'page_title': 'حساب پروژه‌ها'})
        return ctx


class ProjectAccountView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """حسابِ یک پروژه: فاکتورها با وضعیتِ پرداخت + گردشِ حساب. `?partial=1` = زیرِ ردیفِ «حساب پروژه‌ها»."""

    def get_template_names(self):
        return ['finance/_project_account.html' if self.request.GET.get('partial') else 'finance/project_account.html']

    def get_context_data(self, **kwargs):
        from .accounts import invoice_rows, project_accounts
        from .ledger_data import project_ledger
        ctx = super().get_context_data(**kwargs)
        p = get_object_or_404(Project, pk=kwargs['pk'])
        invs, _ = invoice_rows([p.id])
        acc = project_accounts([p.id]).get(p.id)
        ctx.update({'p': p, 'acc': acc, 'invs': invs[::-1], 'ledger': project_ledger(p.id),
                    'page_title': f'حسابِ {p.name}'})
        return ctx


class ChecksView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """«مغایرت‌ها» — `checks.run_checks`."""

    template_name = 'finance/checks.html'

    def get_context_data(self, **kwargs):
        from .checks import count, run_checks
        ctx = super().get_context_data(**kwargs)
        groups = run_checks()
        ctx.update({'groups': groups, 'total': count(groups), 'page_title': 'مغایرت‌ها'})
        return ctx


class PayrollListView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """همهٔ صورت‌حساب‌های حقوق (فهرستِ خام با فیلتر) — صفحهٔ اصلی `PayrollMonthView` است."""

    template_name = 'finance/payroll.html'

    def get_context_data(self, **kwargs):
        from colleagues.models import Colleague
        from core.jalali import MONTH_NAMES

        from .balances import salary_balances
        ctx = super().get_context_data(**kwargs)
        g = self.request.GET
        pq = Payroll.objects.select_related('colleague').prefetch_related('items')
        # فیلترها: همکار + ماه (مثلِ فاکتور، ساختارِ مشترک)
        if g.get('colleague'):
            pq = pq.filter(colleague_id=g['colleague'])
        if g.get('month'):
            try:
                pq = pq.filter(month=int(g['month']))
            except (ValueError, TypeError):
                pass
        payrolls = list(pq)
        cids = {p.colleague_id for p in payrolls}

        # مانده‌ی «کل حساب با همکار» (منبع واحد: balances.salary_balances)
        balances = salary_balances(cids)
        # نگاشتِ همکار → id بابتِ حقوقِ او، برای لینکِ مانده به تبِ گزارش
        salary_cat = {c.colleague_id: c.id for c in Category.objects.filter(colleague_id__in=cids)}

        ctx['payrolls'] = payrolls
        ctx['balances'] = balances
        ctx['salary_cat'] = salary_cat
        ctx['colleagues'] = Colleague.objects.filter(status=Colleague.ACTIVE)
        ctx['months'] = list(enumerate(MONTH_NAMES, start=1))  # [(1,'فروردین'),...]
        ctx['filters'] = g
        ctx['page_title'] = 'حقوق'
        return ctx


class PayrollFormView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """صفحه‌ی صدور/ویرایشِ حقوق (فرمِ کاملِ صفحه‌ای مثلِ فاکتور، نه مودال).

    هر ردیف دو فیلد دارد (عنوان + مبلغ) و جمع پایین می‌آید؛ زیرِ فرم «گزارشِ حسابِ
    حقوقِ همکار» (گردشِ حساب بابتِ حقوق) — مثلِ گزارشِ مالیِ پروژه زیرِ فاکتور.
    """

    template_name = 'finance/payroll_form.html'

    def get_context_data(self, **kwargs):
        from colleagues.models import Colleague
        from core.jalali import MONTH_NAMES, today_jalali

        from .balances import salary_balance
        from .ledger_data import salary_ledger
        ctx = super().get_context_data(**kwargs)
        pk = kwargs.get('pk')
        payroll = None
        if pk:
            payroll = get_object_or_404(Payroll.objects.prefetch_related('items').select_related('colleague'), pk=pk)
        ctx['payroll'] = payroll
        ctx['items'] = payroll.items.all() if payroll else []
        ctx['colleagues'] = Colleague.objects.filter(status=Colleague.ACTIVE)
        ctx['months'] = list(enumerate(MONTH_NAMES, start=1))
        cy = today_jalali()
        ctx['cur_year'] = payroll.year if payroll else cy.year
        ctx['cur_month'] = payroll.month if payroll else cy.month
        ctx['prefill_colleague'] = self.request.GET.get('colleague') or ''
        # گزارشِ حسابِ حقوقِ همکار (زیرِ فرم) — فقط برای حقوقِ موجود
        if payroll:
            ctx['sal_ledger'] = salary_ledger(payroll.colleague_id)
            ctx['sal_balance'] = salary_balance(payroll.colleague_id)
        ctx['page_title'] = 'صدور حقوق'
        return ctx


class InvoiceListView(LoginRequiredMixin, InvoiceViewPermMixin, TemplateView):
    template_name = 'finance/invoices.html'

    def get_template_names(self):
        if self.request.GET.get('partial'):
            return ['finance/_invoices_results.html']
        return [self.template_name]

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        g = self.request.GET
        qs = (Invoice.objects.select_related('project').prefetch_related('lines'))
        # پیش‌فرض: همه‌ی فاکتورها (بدونِ فیلترِ تاریخ)؛ فقط اگر کاربر صریح بازه بدهد — نوارِ واحد
        start, end, range_ctx = optional_range(self.request)
        ctx.update(range_ctx)
        if start and end:
            qs = qs.filter(issue_date__range=(start, end))
        if g.get('project'):
            qs = qs.filter(project_id=g['project'])
        paginator = Paginator(qs, 100)
        page_obj = paginator.get_page(g.get('page'))
        invoices = list(page_obj.object_list)
        params = g.copy(); params.pop('page', None)
        ctx['qs_params'] = params.urlencode()
        ctx['page_obj'] = page_obj
        # مانده‌ی «گردش حساب» هر پروژه (کلِ تاریخ) برای ستونِ مانده — منبع واحد balances
        from .balances import project_balances
        ctx['project_bal'] = project_balances({inv.project_id for inv in invoices})
        ctx['invoices'] = invoices
        ctx['projects'] = Project.objects.filter(status=Project.ACTIVE, personal_owner__isnull=True)
        ctx['filters'] = g
        ctx['page_title'] = 'فاکتورها'
        return ctx


class InvoiceFormView(LoginRequiredMixin, InvoiceViewPermMixin, TemplateView):
    """صفحه‌ی ساخت/ویرایشِ فاکتور (فرمِ کامل با ردیف‌های پویا).

    کاربرِ فقط-بیننده (`view_invoices` بدونِ `manage_finance`) صفحه را read-only می‌بیند
    (دکمه‌های ذخیره پنهان، اینپوت‌ها غیرفعال) و فقط روی فاکتورِ موجود؛ ساختِ جدید نیاز به
    `manage_finance` دارد."""

    template_name = 'finance/invoice_form.html'

    def dispatch(self, request, *args, **kwargs):
        # ساختِ فاکتورِ جدید فقط با manage_finance
        if not kwargs.get('pk') and not has_perm(request, 'manage_finance'):
            raise PermissionDenied('برای ساختِ فاکتور به دسترسیِ حسابداری نیاز است')
        return super().dispatch(request, *args, **kwargs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        pk = kwargs.get('pk')
        invoice = None
        if pk:
            invoice = get_object_or_404(
                Invoice.objects.prefetch_related('lines__category'), pk=pk)
        ctx['invoice'] = invoice
        ctx['lines'] = invoice.lines.all() if invoice else []
        # پیش‌نمایشِ شماره‌ی بعدی برای فاکتورِ جدید
        if not invoice:
            last = Invoice.objects.aggregate(m=Max('number'))['m']
            ctx['next_number'] = (last or 0) + 1
        ctx['projects'] = Project.objects.filter(status=Project.ACTIVE, personal_owner__isnull=True)
        ctx['categories'] = Category.objects.all()
        # پیش‌انتخابِ پروژه برای فاکتورِ جدید که از دکمه‌ی «＋ فاکتور جدید»ِ گزارش آمده
        if not invoice:
            ctx['prefill_project_id'] = self.request.GET.get('project') or ''
            # «کپی از فاکتور»: فهرستِ فاکتورهای قبلی برای دراپ‌داون + پیش‌انتخاب از ?copy=<id>
            ctx['copy_sources'] = (Invoice.objects.select_related('project')
                                   .order_by('-number')[:300])
            ctx['copy_from'] = self.request.GET.get('copy') or ''
        # گزارشِ مالیِ پروژه (۳ ماهِ اخیر) — فقط برای فاکتورِ موجود
        if invoice and invoice.project_id:
            from .balances import project_balance
            ctx['ledger_project_id'] = invoice.project_id
            ctx['ledger_project_balance'] = project_balance(invoice.project_id)
        # رسیدِ پرداختِ مشتری — از گزارشِ متصل به این فاکتور (اگر آپلود شده)
        if invoice:
            rep_receipt = invoice.reports.exclude(receipt='').exclude(receipt__isnull=True).first()
            if rep_receipt and rep_receipt.receipt:
                ctx['invoice_receipt_url'] = rep_receipt.receipt.url
        ctx['page_title'] = f'فاکتور #{invoice.number}' if invoice else 'فاکتور جدید'
        return ctx


class LedgerView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """گردشِ حساب (مثلِ صورت‌حسابِ بانکی) — فیلترِ **یا** پروژه **یا** بابت (نه هر دو، نه هیچ‌کدام).

    - پروژه: فاکتورهای پروژه = برداشت؛ تراکنش‌های پروژه (واریز/برداشت) = واریز/برداشت.
    - بابت: تراکنش‌های آن بابت (واریز/برداشت)؛ اگر بابتِ حقوقِ یک همکار بود، حقوق‌های او
      در بازه (تاریخِ آخرین روزِ ماه) هم به‌عنوان واریز اضافه می‌شود.
    مانده به‌صورت تجمعی (Σواریز − Σبرداشت) در هر ردیف، و جمعِ نهایی در ردیفِ آخر.
    """

    template_name = 'finance/ledger.html'

    def get_template_names(self):
        # فیلتر/تاریخِ اجاکسی: فقط ناحیهٔ نتیجه رندر می‌شود
        if self.request.GET.get('partial'):
            return ['finance/_ledger_results.html']
        return [self.template_name]

    def get_context_data(self, **kwargs):
        from core.jalali import format_jalali, month_end
        ctx = super().get_context_data(**kwargs)
        g = self.request.GET
        # تاریخ اختیاری است — پیش‌فرض کلِ گردشِ حساب (بدونِ فیلترِ بازه)؛ فقط اگر کاربر
        # صریح from/to/range بدهد اعمال می‌شود (مثلِ تراکنش‌ها) — نوارِ بازه‌ی واحد.
        start, end, range_ctx = optional_range(self.request)
        ctx.update(range_ctx)

        project_id = g.get('project') or ''
        category_id = g.get('category') or ''
        bank_ids = [b for b in g.getlist('bank') if b]   # بانک چندانتخابی

        ctx['banks'] = BankAccount.objects.filter(is_active=True)
        ctx['selected_banks'] = bank_ids
        ctx['projects'] = Project.objects.filter(status=Project.ACTIVE, personal_owner__isnull=True)
        ctx['categories'] = Category.objects.all()
        ctx['filters'] = g
        ctx['page_title'] = 'گزارش (گردش حساب)'

        # شرطِ طلایی: دقیقاً یکی از پروژه/بابت انتخاب شده باشد
        if bool(project_id) == bool(category_id):
            from .accounts import months_summary
            ctx['months_sum'] = months_summary()
            ctx.update(_pnl_ctx(self.request, start, end))
            ctx['rows'] = None
            ctx['invalid_filter'] = True
            return ctx

        rows = []

        if project_id:
            ctx['mode'] = 'project'
            ctx['selected_project'] = Project.objects.filter(id=project_id).first()
            # ردیف‌های پروژه از منبعِ واحد (`ledger_data.project_ledger`) — بانک هم فیلترِ
            # اختیاری است، ولی برای هم‌راستایی با API این‌جا بعد از ساخت اعمال می‌شود.
            from .ledger_data import project_ledger
            data = project_ledger(project_id, start if (start and end) else None,
                                  end if (start and end) else None)
            rows = data['rows']  # مانده/جمع در tailِ مشترکِ پایین دوباره حساب می‌شود
            if bank_ids:
                bank_names = set(BankAccount.objects.filter(id__in=bank_ids)
                                 .values_list('name', flat=True))
                rows = [r for r in rows if r['kind'] != 'tx' or r['bank'] in bank_names]

        else:  # category_id
            ctx['mode'] = 'category'
            cat = Category.objects.filter(id=category_id).select_related('colleague').first()
            ctx['selected_category'] = cat
            cat_name = cat.name if cat else ''
            # بابتِ حقوق: همان منبعِ واحدِ صفحهٔ حقوق (ledger_data.salary_ledger)
            is_sal = bool(cat and cat.colleague_id and cat.is_salary)
            if is_sal:
                from .ledger_data import salary_ledger
                data = salary_ledger(cat.colleague_id, start, end)
                rows = data['rows']
                if bank_ids:
                    bank_names = set(BankAccount.objects.filter(id__in=bank_ids).values_list('name', flat=True))
                    rows = [r for r in rows if r['kind'] != 'tx' or r['bank'] in bank_names]
            # تراکنش‌های این بابت یا اسپلیت‌های همین بابت → واریز/برداشت
            tx = Transaction.objects.none() if is_sal else (Transaction.objects.select_related('bank_account')
                  .prefetch_related('categories', 'splits')
                  .filter(Q(categories__id=category_id) | Q(splits__category_id=category_id)).distinct())
            if start and end:
                tx = tx.filter(date__range=(start, end))
            if bank_ids:
                tx = tx.filter(bank_account_id__in=bank_ids)
            for t in tx:
                splits = list(t.splits.all())
                if splits:
                    # تراکنشِ تفکیک‌شده: فقط اسپلیت‌های همین بابت (بابتِ خودِ تراکنش غیرفعال است)
                    for s in splits:
                        if str(s.category_id) != str(category_id):
                            continue
                        amt = int(s.amount or 0)
                        rows.append({
                            'date': t.date, 'title': s.title + ' — تفکیک',
                            'kind': 'tx', 'ref_id': t.id, 'split': True,
                            'deposit': amt if t.deposit else 0,
                            'withdrawal': amt if t.withdrawal else 0,
                            'bank': t.bank_account.name if t.bank_account_id else '',
                            'cat': cat_name,
                        })
                else:
                    rows.append({
                        'date': t.date, 'title': t.description or '—', 'note': t.note,
                        'kind': 'tx', 'ref_id': t.id,
                        'deposit': t.deposit or 0, 'withdrawal': t.withdrawal or 0,
                        'bank': t.bank_account.name if t.bank_account_id else '',
                        'cat': cat_name,
                    })
            # بابتِ حقوق → حقوق‌های همکار (تاریخ = آخرین روزِ ماه) به‌عنوان واریز؛ اجزای هر
            # حقوق به‌صورتِ ردیف‌های فرزند (children) نمایش داده می‌شوند (گزارشِ بااجزا).
            if cat and cat.colleague_id and not is_sal:
                for p in Payroll.objects.filter(colleague_id=cat.colleague_id).prefetch_related('items'):
                    try:
                        d = month_end(p.year, p.month)
                    except (ValueError, TypeError):
                        continue
                    if (not start) or (start <= d <= end):
                        rows.append({
                            'date': d, 'title': f'حقوق {p.month_name} {p.year}',
                            'kind': 'payroll', 'ref_id': p.id,
                            'deposit': p.total, 'withdrawal': 0, 'bank': '', 'cat': cat_name,
                            'children': [{'title': it.title, 'amount': it.amount} for it in p.items.all()],
                        })

        # مانده‌ی تجمعی به ترتیبِ تاریخِ صعودی محاسبه می‌شود (پایدار)، سپس نمایش نزول (جدید→قدیم)
        # پروژه/حقوق: مانده روی کلِ تاریخ است؛ در نمای بازه‌ای «مانده از قبل» جدا نشان داده می‌شود
        ctx['opening'] = 0
        if project_id or is_sal:
            rows = rows[::-1]   # منبعِ واحد جدید→قدیم می‌دهد؛ ترتیبِ داخلِ یک روز حفظ شود
            if rows and start and end and not bank_ids:
                ctx['opening'] = rows[0]['balance'] - rows[0]['deposit'] + rows[0]['withdrawal']
        rows.sort(key=lambda r: r['date'])
        bal = ctx['opening']
        tot_d = tot_w = 0
        for r in rows:
            bal += r['deposit'] - r['withdrawal']
            r['balance'] = bal
            r['date_fa'] = format_jalali(r['date'])
            tot_d += r['deposit']
            tot_w += r['withdrawal']
        rows.reverse()  # جدید به قدیم (مانده‌ی تجمعیِ هر ردیف حفظ می‌شود)

        ctx['rows'] = rows
        ctx['total_deposit'] = tot_d
        ctx['total_withdrawal'] = tot_w
        ctx['final_balance'] = bal

        # بنرِ هشدارِ متنی برای موردِ در حالِ مشاهده (بر پایه‌ی مانده‌ی کلِ تاریخ، نه فقط بازه)
        from .balances import project_balance, salary_balance
        ctx['ledger_alert'] = None
        if project_id:
            pb = project_balance(project_id)
            ctx['account_url'] = reverse('finance:project_account', args=[project_id])
            if pb > 0:
                ctx['ledger_alert'] = 'مانده‌ی این پروژه مثبت است (واریزی بیش از فاکتورها) — شاید فاکتوری ثبت نشده باشد.'
        elif ctx.get('selected_category') and ctx['selected_category'].colleague_id:
            sb = salary_balance(ctx['selected_category'].colleague_id)
            ctx['account_url'] = reverse('finance:payroll_person', args=[ctx['selected_category'].colleague_id])
            if sb < 0:
                ctx['ledger_alert'] = 'پرداختِ حقوق بیش از تعهد است (اضافه‌پرداخت).'
        return ctx


class FinanceNotesView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """یادداشت‌های سریعِ حسابداری — عنوان + تاریخ + توضیح، برای یادداشتِ سریعِ پرداخت‌ها/
    توضیحاتِ لازم برای حسابدار."""

    template_name = 'finance/notes.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['notes'] = FinanceNote.objects.all()
        ctx['today_fa'] = format_jalali(date.today())
        ctx['page_title'] = 'یادداشت‌های حسابداری'
        return ctx


@login_required
@require_finance
@require_http_methods(['POST'])
def note_create(request):
    d = _body(request)
    title = (d.get('title') or '').strip()
    if not title:
        return JsonResponse({'detail': 'عنوان لازم است'}, status=400)
    dt = _pj(d.get('date')) or date.today()
    n = FinanceNote.objects.create(
        title=title[:200], date=dt, body=(d.get('body') or '').strip(),
        created_by=request.user)
    return JsonResponse({'id': n.id})


@login_required
@require_finance
@require_http_methods(['PATCH', 'DELETE'])
def note_edit(request, pk):
    n = get_object_or_404(FinanceNote, pk=pk)
    if request.method == 'DELETE':
        n.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
    if 'title' in d:
        n.title = (d['title'] or '').strip()[:200]
    if 'date' in d:
        dt = _pj(d['date'])
        if dt:
            n.date = dt
    if 'body' in d:
        n.body = (d['body'] or '').strip()
    if 'done' in d:
        n.done = bool(d['done'])
    n.save()
    return JsonResponse({'ok': True})


# ── API: گزارشِ مالیِ پروژه (فقط-خواندن) ────────────────────────────────────

@login_required
@require_invoice_view
@require_http_methods(['GET'])
def project_ledger_api(request):
    """گردشِ حسابِ یک پروژه به‌صورتِ JSON — منبعِ بخشِ «گزارشِ مالیِ پروژه» (زیرِ فاکتور و
    در صفحه‌ی گزارش). بازه اختیاری (`?from=&to=` شمسی)؛ پیش‌فرض **۳ ماهِ اخیر**.
    گیت: `manage_finance` یا `view_invoices` (فقط دیدن)."""
    from core.jalali import format_jalali

    from .balances import project_balance
    from .ledger_data import last_3_months_range, project_ledger
    project_id = request.GET.get('project')
    if not project_id:
        return JsonResponse({'detail': 'project لازم است'}, status=400)
    proj = Project.objects.filter(id=project_id).first()
    if not proj:
        return JsonResponse({'detail': 'پروژه یافت نشد'}, status=404)
    start = _pj(request.GET.get('from'))
    end = _pj(request.GET.get('to'))
    show_all = request.GET.get('all') == '1'
    default_range = not (start and end) and not show_all
    if show_all:
        start = end = None            # کلِ تاریخ
    elif default_range:
        start, end = last_3_months_range()
    data = project_ledger(project_id, start, end)
    rows = [{
        'date': r['date_fa'], 'title': r['title'], 'kind': r['kind'], 'ref_id': r['ref_id'],
        'cat': r.get('cat', ''), 'bank': r.get('bank', ''),
        'deposit': r['deposit'], 'withdrawal': r['withdrawal'], 'balance': r['balance'],
        'split': r.get('split', False), 'lines': r.get('lines'),
    } for r in data['rows']]
    return JsonResponse({
        'project': proj.name,
        'from': format_jalali(start) if start else 'ابتدا',
        'to': format_jalali(end) if end else 'اکنون',
        'default_range': default_range, 'show_all': show_all,
        'can_edit': has_perm(request, 'manage_finance'),   # ویرایشِ تراکنش از روی ردیف
        'rows': rows,
        'total_deposit': data['total_deposit'],
        'total_withdrawal': data['total_withdrawal'],
        'final_balance': data['final_balance'],
        'project_balance': project_balance(project_id),
    })


# ── API: بانک ─────────────────────────────────────────────────────────────

@login_required
@require_finance
@require_http_methods(['POST'])
def bank_create(request):
    d = _body(request)
    if not d.get('name'):
        return JsonResponse({'detail': 'نام لازم است'}, status=400)
    b = BankAccount.objects.create(
        name=d['name'], bank=d.get('bank', ''), color=d.get('color', '#4183F2'),
        card_number=d.get('card_number', ''),
        initial_balance=parse_amount(d.get('initial_balance', 0)),
        created_by=request.user)
    return JsonResponse({'id': b.id}, status=201)


@login_required
@require_finance
@require_http_methods(['PATCH', 'DELETE'])
def bank_edit(request, pk):
    b = get_object_or_404(BankAccount, pk=pk)
    if request.method == 'DELETE':
        b.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
    for f in ('name', 'bank', 'color', 'card_number'):
        if f in d:
            setattr(b, f, d[f])
    if 'initial_balance' in d:
        b.initial_balance = parse_amount(d['initial_balance'])
    if 'is_active' in d:
        b.is_active = bool(d['is_active'])
    b.save()
    return JsonResponse({'ok': True})


# ── API: بابت ─────────────────────────────────────────────────────────────

@login_required
@require_finance
@require_http_methods(['POST'])
def category_create(request):
    d = _body(request)
    name = (d.get('name') or '').strip()
    if not name:
        return JsonResponse({'detail': 'عنوان لازم است'}, status=400)
    if Category.objects.filter(name=name).exists():
        return JsonResponse({'detail': 'تکراری است'}, status=400)
    src = d.get('income_source')
    c = Category.objects.create(
        name=name, color=d.get('color', '#8FA0B8'),
        is_salary=bool(d.get('is_salary')), kind=d['kind'] if d.get('kind') in dict(Category.KINDS) else Category.WORK,
        income_source=src if src in (Category.INCOME_TX, Category.INCOME_INVOICE) else Category.INCOME_TX,
        order=Category.objects.count())
    return JsonResponse({'id': c.id, 'name': c.name}, status=201)


@login_required
@require_finance
@require_http_methods(['PATCH', 'DELETE'])
def category_edit(request, pk):
    c = get_object_or_404(Category, pk=pk)
    if request.method == 'DELETE':
        # بابتِ استفاده‌شده بی‌صدا از تراکنش‌ها پاک می‌شد؛ حالا اول باید جایگزین انتخاب شود
        from .models import TransactionSplit, TxLog
        from .txlog import track
        tx = Transaction.objects.filter(Q(categories=c) | Q(splits__category=c)).distinct()
        lines = InvoiceLine.objects.filter(category=c)
        used = {'tx': tx.count(), 'lines': lines.count()}
        target = Category.objects.filter(pk=_body(request).get('move_to') or 0).exclude(pk=c.pk).first()
        if any(used.values()) and not target:
            return JsonResponse({'detail': f'«{c.name}» روی {used["tx"]} تراکنش و {used["lines"]} ردیفِ فاکتور نشسته؛ اول بگو به کدام بابت منتقل شوند.',
                                 'used': used}, status=409)
        if target:
            with track(list(tx.values_list('id', flat=True)), TxLog.CATEGORY, request.user, f'{c.name} → {target.name}'):
                for t in Transaction.objects.filter(categories=c):
                    t.categories.add(target)
                    t.categories.remove(c)
                TransactionSplit.objects.filter(category=c).update(category=target)
                lines.update(category=target)
        c._log_user = request.user
        c.delete()
        return JsonResponse({'ok': True, 'moved': used})
    d = _body(request)
    if d.get('kind') in dict(Category.KINDS):
        c.kind = d['kind']
    if d.get('name'):
        c.name = d['name'].strip()
    if 'color' in d:
        c.color = d['color'] or c.color
    if 'is_salary' in d:
        c.is_salary = bool(d['is_salary'])
    if d.get('income_source') in (Category.INCOME_TX, Category.INCOME_INVOICE):
        c.income_source = d['income_source']
    c.save()
    return JsonResponse({'ok': True})


# ── API: تراکنش (ویرایش inline سه ستون + گروهی) ───────────────────────────

@login_required
@require_finance
@require_http_methods(['PATCH'])
def tx_edit(request, pk):
    t = get_object_or_404(Transaction, pk=pk)
    d = _body(request)
    from .models import TxLog
    from .txlog import track
    with track([t], TxLog.EDIT, request.user):
        # فقط فیلدِ فرستاده‌شده ذخیره می‌شود؛ وگرنه دو ویرایشِ هم‌زمان مقدارِ هم را برمی‌گرداندند
        fields = ['updated_at']
        if 'project' in d:
            t.project_id = d['project'] or None
            fields.append('project')
        if 'note' in d:
            t.note = d['note']
            fields.append('note')
        t.save(update_fields=fields)
        # بابتِ چندانتخابی (لیستِ id)؛ سازگاری با کلیدِ قدیمیِ تکیِ `category`
        if 'categories' in d:
            ids = [int(x) for x in (d.get('categories') or []) if x]
            t.categories.set(Category.objects.filter(id__in=ids))
        elif 'category' in d:
            t.categories.set([int(d['category'])] if d['category'] else [])

    # هشدارِ نرم (بدونِ بلاک) اگر این نسبت‌دهی ناسازگاریِ حسابداری ساخت
    warning = _tx_anomaly_warning(t)
    return JsonResponse({'ok': True, 'warning': warning})


@login_required
@require_finance
@require_http_methods(['GET'])
def tx_info(request, pk):
    """یک تراکنش + گزینه‌های پروژه/بابت — برای پنجرهٔ ویرایشِ سریع (`finance_quick.js`) از هر گزارشی."""
    t = get_object_or_404(Transaction.objects.select_related('bank_account', 'project'), pk=pk)
    from .txlog import describe
    splits = list(t.splits.select_related('project'))
    projects = {p.id: p for p in Project.objects.filter(status=Project.ACTIVE, personal_owner__isnull=True)}
    for p in [t.project, *(s.project for s in splits)]:   # پروژهٔ غیرفعالِ فعلی هم باید در فهرست بماند
        if p:
            projects.setdefault(p.id, p)
    return JsonResponse({
        'id': t.id, 'date': format_jalali(t.date), 'bank': t.bank_account.name, 'description': t.description,
        'amount': int((t.deposit or 0) + (t.withdrawal or 0)), 'dir': 'in' if t.deposit else 'out',
        'balance': None if t.balance is None else int(t.balance),
        'project': t.project_id, 'categories': [c.id for c in t.categories.all()], 'note': t.note,
        'splits': [{'amount': int(s.amount), 'project': s.project_id, 'category': s.category_id, 'note': s.note} for s in splits],
        'logs': [{'who': str(x.user) if x.user else 'سیستم', 'when': f'{format_jalali(timezone.localtime(x.created_at).date())} {timezone.localtime(x.created_at):%H:%M}',
                  'action': x.get_action_display(), 'detail': x.detail, 'changes': describe(x)} for x in t.logs.select_related('user')[:10]],
        'opts': {'projects': [{'id': p.id, 'name': p.name, 'color': p.color, 'domain': p.domain} for p in projects.values()],
                 'categories': [{'id': c.id, 'name': c.name, 'color': c.color} for c in Category.objects.all()]},
    })


@login_required
@require_finance
@require_http_methods(['POST'])
def tx_apply_suggestions(request):
    """تأیید/رد پیشنهادها. بدنه: `{ids: [txid...], action: accept|reject}` — فقط پیشنهادهای «در انتظار»؛
    تأیید = پروژه + بابت + توضیح با هم (`tx_suggest.apply_suggestion`)."""
    from .models import TxSuggestion
    from .tx_suggest import apply_suggestion, reject_suggestion
    d = _body(request)
    ids = [int(x) for x in (d.get('ids') or []) if str(x).isdigit()]
    action = d.get('action') or 'accept'
    done, rows = 0, []
    for sg in TxSuggestion.objects.filter(transaction_id__in=ids, status=TxSuggestion.PENDING).select_related('transaction'):
        if action == 'reject':
            reject_suggestion(sg, request.user)
        else:
            try:
                t = apply_suggestion(sg, request.user)
            except ValueError as e:
                return JsonResponse({'detail': str(e)}, status=400)
            rows.append({'id': t.id, 'project': t.project_id or '', 'categories': sg.categories, 'note': t.note,
                         'split': bool(sg.splits)})
        done += 1
    return JsonResponse({'ok': True, 'applied': done, 'rows': rows})


@login_required
@require_finance
@require_http_methods(['POST'])
def tx_rereview(request):
    """دکمهٔ «بازبینیِ مجدد با AI»: حافظه روی همهٔ تراکنش‌های بی‌تخصیص + شمارشِ صفِ MCP."""
    from .tx_suggest import rereview_all
    made, queue = rereview_all()
    return JsonResponse({'ok': True, 'made': made, 'queue': queue})


@login_required
@require_finance
@require_http_methods(['GET', 'POST'])
def tx_split(request, pk):
    """تفکیکِ یک تراکنش. GET = فهرستِ اسپلیت‌های فعلی؛ POST = بازساخت از آرایه‌ی
    `splits=[{amount, project, category, note}]` (حذف و ساختِ دوباره، مثلِ ردیف‌های فاکتور)."""
    from .models import TransactionSplit
    t = get_object_or_404(Transaction, pk=pk)
    if request.method == 'GET':
        return JsonResponse({'splits': [
            {'amount': str(s.amount), 'project': s.project_id, 'category': s.category_id, 'note': s.note}
            for s in t.splits.all()]})
    d = _body(request)
    # مبلغِ مؤثرِ تراکنش (یا واریز یا برداشت) — سقفِ مجازِ جمعِ اسپلیت‌ها
    tx_total = int(t.deposit or 0) + int(t.withdrawal or 0)
    incoming = []
    for s in d.get('splits', []):
        amt = parse_amount(s.get('amount', 0))
        if not amt and not (s.get('project') or s.get('category') or s.get('note')):
            continue
        incoming.append((amt, s))
    # جمعِ اسپلیت‌ها نباید از مبلغِ اصلیِ تراکنش بیشتر باشد
    split_sum = sum(abs(int(a)) for a, _ in incoming)
    if tx_total and split_sum > tx_total:
        return JsonResponse({'detail': 'جمعِ تفکیک‌ها از مبلغِ اصلیِ تراکنش بیشتر است.'}, status=400)
    from .models import TxLog
    from .txlog import track
    with track([t], TxLog.SPLIT, request.user):
        t.splits.all().delete()
        for i, (amt, s) in enumerate(incoming):
            TransactionSplit.objects.create(
                transaction=t, amount=amt, order=i,
                project_id=s.get('project') or None, category_id=s.get('category') or None,
                note=(s.get('note') or '').strip()[:255])
    remaining = tx_total - split_sum if tx_total else 0
    return JsonResponse({'ok': True, 'count': t.splits.count(), 'remaining': remaining, 'tx_total': tx_total})


class TxHistoryView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    """تاریخچهٔ تغییرِ تراکنش‌ها، دسته‌دسته (هر ذخیره = یک دسته) با دکمهٔ «برگردان»."""
    template_name = 'finance/history.html'

    def get_context_data(self, **kwargs):
        from .models import TxLog
        from .txlog import describe
        ctx = super().get_context_data(**kwargs)
        qs = TxLog.objects.all()
        kind = self.request.GET.get('kind') or ''
        if kind == 'emptied':
            qs = qs.filter(emptied=True)
        elif kind in dict(TxLog.ACTIONS):
            qs = qs.filter(action=kind)
        page = Paginator(qs.values('group').annotate(last=Max('id')).order_by('-last'), 40).get_page(self.request.GET.get('page'))
        order = [g['group'] for g in page]
        groups = {}
        for x in TxLog.objects.filter(group__in=order).select_related('user', 'transaction__bank_account'):
            g = groups.setdefault(x.group, {'id': x.group, 'head': x, 'rows': [], 'n': 0, 'emptied': 0})
            g['n'] += 1
            g['emptied'] += x.emptied
            if len(g['rows']) < 5:
                g['rows'].append({'t': x.transaction, 'changes': describe(x)})
        for g in groups.values():
            g['more'] = g['n'] - len(g['rows'])
        ctx.update(groups=[groups[k] for k in order if k in groups], page_obj=page, kind=kind,
                   kinds=[('', 'همه'), ('emptied', 'خالی‌شده‌ها')] + TxLog.ACTIONS, page_title='تاریخچهٔ تراکنش‌ها')
        return ctx


@login_required
@require_finance
@require_http_methods(['POST'])
def tx_restore(request):
    """بدنه: `{group}` = برگرداندنِ یک دستهٔ تاریخچه · `{lost: [txid…]|"all"}` = برگرداندنِ تراکنش‌های
    خالی‌شده از روی ردِ ثبت‌شده (`txlog.lost`؛ فقط آن‌هایی که مقدارشان معلوم است)."""
    from .models import TxLog
    from .txlog import lost, restore, track
    d = _body(request)
    if d.get('group'):
        logs = TxLog.objects.filter(group=d['group']).select_related('transaction')
        if not logs:
            return JsonResponse({'detail': 'پیدا نشد'}, status=404)
        done, skipped, gone = restore(logs, request.user)
        return JsonResponse({'ok': True, 'done': done, 'skipped': skipped, 'gone': gone})
    want, done = d.get('lost'), 0
    for r in lost():
        t, fix = r['tx'], r['fix']
        if not fix or not (want == 'all' or t.id in (want or [])):
            continue
        if 'log' in fix:
            done += restore(TxLog.objects.filter(pk=fix['log']).select_related('transaction'), request.user)[0]
        else:
            with track([t], TxLog.RESTORE, request.user, 'از پیشنهادِ تأییدشده'):
                if fix['project']:
                    Transaction.objects.filter(pk=t.pk).update(project_id=fix['project'])
                t.categories.add(*fix['categories'])
            done += 1
    return JsonResponse({'ok': True, 'done': done})


def _tx_anomaly_warning(t):
    """اگر نسبت‌دهیِ پروژه/بابت به این تراکنش ناسازگاری ساخت، پیامِ هشدار برگردان (وگرنه None)."""
    from .balances import project_balance, salary_balance
    if t.project_id:
        if project_balance(t.project_id) > 0:
            return 'مانده‌ی این پروژه مثبت شد (واریزی بیش از فاکتورها) — شاید فاکتوری ثبت نشده باشد.'
    for col_id in t.categories.filter(colleague__isnull=False).values_list('colleague_id', flat=True):
        if salary_balance(col_id) < 0:
            return 'پرداختِ حقوق این همکار از تعهدش بیشتر شد (اضافه‌پرداخت).'
    if t.bank_account_id and t.bank_account.balance < 0:
        return f'مانده‌ی بانکِ «{t.bank_account.name}» منفی شد.'
    return None


@login_required
@require_finance
@require_http_methods(['POST'])
def tx_bulk(request):
    d = _body(request)
    ids = d.get('ids', [])
    action = d.get('action')
    from .models import TxLog
    from .txlog import track
    qs = Transaction.objects.filter(id__in=ids)
    if action == 'delete':
        qs.delete()
    elif action in ('set_project', 'set_category', 'clear_categories', 'set_note'):
        with track(list(qs.values_list('id', flat=True)), TxLog.BULK, request.user):
            if action == 'set_project':
                qs.update(project_id=d.get('project') or None)
            elif action == 'set_note':
                qs.update(note=d.get('note', ''))
            else:
                # بابتِ چندانتخابی: به همه‌ی انتخاب‌شده‌ها بابت را **اضافه** می‌کند (نه جایگزین)
                for t in qs:
                    if action == 'clear_categories':
                        t.categories.clear()
                    elif d.get('category'):
                        t.categories.add(int(d['category']))
    else:
        return JsonResponse({'detail': 'action نامعتبر'}, status=400)
    return JsonResponse({'ok': True, 'count': len(ids)})


# ── API: ورود اکسل (پیش‌نمایش + تایید) ────────────────────────────────────

def _cell(r, i):
    return r[i] if i < len(r) else None


def _num(v):
    """عددِ خامِ اکسل (float) یا رشته‌ی فارسی → int با حفظِ علامت."""
    if isinstance(v, (int, float)):
        return int(round(v))
    return parse_amount(v)


def _row_text(r):
    return ' '.join('' if c is None else str(c) for c in r)


# امضای هدرِ هر قالب — برای تشخیصِ خودکار و برای یافتنِ ردیفِ هدر وقتی قالب دستی انتخاب شده
_FMT_SIGNATURE = {
    'mehr': lambda t: 'زمان تراکنش' in t and 'مبلغ' in t,
    'tejarat': lambda t: 'موجودی حساب' in t and ('شرح تراکنش' in t or 'RRN' in t),
    'saman': lambda t: 'شرح سند' in t and 'واریز' in t,
}


def _detect_format(rows):
    """(format, header_index) با اسکنِ ۲۵ ردیفِ اول. ترتیب مهم است: هدرِ تجارت هم
    «شرح سند/واریز» دارد، پس مهر (با «زمان تراکنش») و تجارت (با «موجودی حساب») که
    یکتا هستند اول چک می‌شوند؛ سامان/موبایلت (قالبِ کلاسیک) fallback است."""
    for i, r in enumerate(rows[:25]):
        t = _row_text(r)
        if _FMT_SIGNATURE['mehr'](t):
            return 'mehr', i
        if _FMT_SIGNATURE['tejarat'](t):
            return 'tejarat', i
        if _FMT_SIGNATURE['saman'](t):
            return 'saman', i
    return 'saman', -1  # قالبِ کلاسیک بدونِ هدرِ شناخته‌شده (هدر با تاریخِ نامعتبر رد می‌شود)


def _find_header(rows, fmt):
    """ردیفِ هدرِ همان قالبِ **دستی‌انتخاب‌شده** را پیدا می‌کند؛ اگر نبود ‎-1‎ (از ابتدا)."""
    sig = _FMT_SIGNATURE.get(fmt)
    if sig:
        for i, r in enumerate(rows[:40]):
            if sig(_row_text(r)):
                return i
    return -1


# ── نگاشتِ ستون‌ها بر اساسِ نامِ هدر (مقاوم به تغییر جای ستون‌ها / قالبِ متفاوتِ هر بانک) ──
def _hmap(row):
    """{برچسبِ هدر → ایندکسِ ستون} از یک ردیفِ هدر."""
    return {str(c).strip(): i for i, c in enumerate(row) if c is not None and str(c).strip()}


def _col(hmap, *needles):
    """ایندکسِ ستونی که برچسبش یکی از needleها را دارد. سه لایه به ترتیبِ دقت: تطبیقِ
    دقیق → آغازشونده‌با → شامل. لایه‌ی «آغازشونده» ابهامِ «شناسه واریز» با «واریز (ریال)»
    را حل می‌کند (فقط دومی با «واریز» شروع می‌شود)."""
    for lbl, i in hmap.items():
        if lbl in needles:
            return i
    for lbl, i in hmap.items():
        if any(lbl.startswith(n) for n in needles):
            return i
    for lbl, i in hmap.items():
        if any(n in lbl for n in needles):
            return i
    return None


def _at(r, i):
    return r[i] if (i is not None and i < len(r)) else None


def _parse_saman(rows, h):
    """سامان (و موبایلت/کلاسیک). نگاشت با نامِ هدر — پس هم قالبِ ۷ستونیِ موبایلت و هم
    قالبِ کاملِ سامان (۱۱ ستون: ردیف/تاریخ/شرح سند/شماره سند/شماره برگه/شناسه واریز/شعبه/
    واریز/برداشت/مانده/توضیحات کاربر) کار می‌کند. توضیحات ← «توضیحات کاربر»."""
    if h < 0:
        h = 0
    hm = _hmap(rows[h])
    ci_date, ci_desc = _col(hm, 'تاریخ'), _col(hm, 'شرح سند', 'شرح')
    ci_dep, ci_wd = _col(hm, 'واریز'), _col(hm, 'برداشت')
    ci_bal, ci_note = _col(hm, 'مانده'), _col(hm, 'توضیحات')
    out = []
    for r in rows[h + 1:]:
        d, tm = parse_excel_date(_at(r, ci_date))
        if d is None:
            continue
        bal = _at(r, ci_bal)
        out.append({
            'date': d.isoformat(), 'time': tm,
            'description': str(_at(r, ci_desc) or '').strip(),
            'deposit': parse_amount(_at(r, ci_dep)),
            'withdrawal': parse_amount(_at(r, ci_wd)),
            'balance': parse_amount(bal) if bal not in (None, '') else None,
            'user_note': str(_at(r, ci_note) or '').strip(),
        })
    return out


def _parse_mehr(rows, h):
    """بانک مهر (سلول‌های مرج‌شده؛ هر تراکنش ۲ ردیفِ اکسل، ردیفِ دوم خالی). نگاشت با نامِ
    هدر: توضیح / مبلغ(علامت‌دار: +واریز −برداشت) / نوع / زمان تراکنش / مانده. ردیف‌های
    خالیِ بینابین با تاریخِ نامعتبر رد می‌شوند."""
    if h < 0:
        return []
    hm = _hmap(rows[h])
    ci_desc, ci_amt = _col(hm, 'توضیح'), _col(hm, 'مبلغ')
    ci_type, ci_dt = _col(hm, 'نوع'), _col(hm, 'زمان')
    ci_bal = _col(hm, 'مانده')
    out = []
    for r in rows[h + 1:]:
        d, tm = parse_excel_date(_at(r, ci_dt))
        if d is None:
            continue
        amount = _num(_at(r, ci_amt))
        typ = str(_at(r, ci_type) or '')
        if amount < 0 or 'برداشت' in typ:
            deposit, withdrawal = 0, abs(amount)
        else:
            deposit, withdrawal = abs(amount), 0
        bal = _at(r, ci_bal)
        out.append({
            'date': d.isoformat(), 'time': tm,
            'description': str(_at(r, ci_desc) or '').strip(),
            'deposit': deposit, 'withdrawal': withdrawal,
            'balance': _num(bal) if bal not in (None, '') else None,
            'user_note': '',
        })
    return out


def _parse_tejarat(rows, h):
    """بانک تجارت (هدر پایینِ «جزئیاتِ دوره»، ستونِ اولِ خالی). نگاشت با نامِ هدر:
    شرح سند → **توضیحات**؛ شرح تراکنش (یا شرح عملیات) → **شرح سندِ خروجی**؛
    واریز/برداشت/موجودی حساب/زمان/تاریخ."""
    if h < 0:
        return []
    hm = _hmap(rows[h])
    ci_date, ci_time = _col(hm, 'تاریخ'), _col(hm, 'زمان')
    ci_dep, ci_wd = _col(hm, 'واریز'), _col(hm, 'برداشت')
    ci_bal = _col(hm, 'موجودی')
    ci_snd = _col(hm, 'شرح سند')      # → توضیحات
    ci_trx = _col(hm, 'شرح تراکنش')   # → شرح سندِ خروجی (توضیحِ اصلی)
    ci_op = _col(hm, 'شرح عملیات')
    out = []
    for r in rows[h + 1:]:
        d, tm = parse_excel_date(f"{_at(r, ci_date)} {_at(r, ci_time)}")
        if d is None:
            continue
        desc = (str(_at(r, ci_trx) or '').strip()
                or str(_at(r, ci_op) or '').strip()
                or str(_at(r, ci_snd) or '').strip())
        bal = _at(r, ci_bal)
        out.append({
            'date': d.isoformat(), 'time': tm,
            'description': desc,
            'deposit': parse_amount(_at(r, ci_dep)),
            'withdrawal': parse_amount(_at(r, ci_wd)),
            'balance': parse_amount(bal) if bal not in (None, '') else None,
            'user_note': str(_at(r, ci_snd) or '').strip(),
        })
    return out


# «سایر» = قالبِ استانداردِ فعلی (همان پارسرِ سامان/کلاسیک)
_PARSERS = {'saman': _parse_saman, 'mehr': _parse_mehr,
            'tejarat': _parse_tejarat, 'other': _parse_saman}
_FORMAT_LABEL = {'saman': 'سامان', 'mehr': 'مهر',
                 'tejarat': 'تجارت', 'other': 'قالبِ استاندارد'}


def _parse_workbook(f, fmt=None):
    """اکسلِ بانک را می‌خواند. اگر `fmt` (مهر/سامان/تجارت/سایر) داده شود همان قالب
    استفاده می‌شود؛ وگرنه از روی ساختار **خودکار تشخیص** می‌دهد. خروجی: (format_key, rows)."""
    from openpyxl import load_workbook

    from core.jalali import to_en_digits
    wb = load_workbook(f, read_only=True, data_only=True)
    ws = wb.active
    rows = [list(r) for r in ws.iter_rows(values_only=True)]
    if fmt in _PARSERS:
        real = 'saman' if fmt == 'other' else fmt
        parsed = _PARSERS[fmt](rows, _find_header(rows, real))
    else:
        fmt, h = _detect_format(rows)
        parsed = _PARSERS[fmt](rows, h)
    # اعداد را همیشه لاتین ذخیره کن (شرحِ بانکی معمولاً ارقامِ فارسی دارد)
    for r in parsed:
        r['description'] = to_en_digits(r.get('description', ''))
        r['user_note'] = to_en_digits(r.get('user_note', ''))
    return fmt, parsed


@login_required
@require_finance
@require_http_methods(['POST'])
def import_preview(request):
    import datetime as _dt
    bank_id = request.POST.get('bank')
    fmt_sel = (request.POST.get('format') or '').strip() or None  # مهر/سامان/تجارت/سایر یا None=خودکار
    f = request.FILES.get('file')
    if not bank_id or not f:
        return JsonResponse({'detail': 'حساب و فایل لازم است'}, status=400)
    try:
        fmt, rows = _parse_workbook(f, fmt_sel)
    except Exception as e:  # noqa: BLE001
        return JsonResponse({'detail': f'خطا در خواندن فایل: {e}'}, status=400)
    if not rows:
        return JsonResponse({'detail': 'ردیفِ معتبری در فایل پیدا نشد — شاید قالبِ انتخابی '
                                       'با فایل نمی‌خواند.'}, status=400)
    existing = set(Transaction.objects.filter(bank_account_id=bank_id).values_list('import_hash', flat=True))
    new, dup = 0, 0
    for row in rows:
        h = Transaction.make_hash(bank_id, row['date'], row['description'],
                                  row['deposit'], row['withdrawal'], row['balance'])
        row['hash'] = h
        row['dup'] = h in existing
        row['date_fa'] = _fa_date(row['date'])
        dup += row['dup']
        new += not row['dup']
    return JsonResponse({'rows': rows, 'new': new, 'dup': dup,
                         'format': _FORMAT_LABEL.get(fmt, fmt)})


def _fa_date(iso):
    from core.jalali import format_jalali
    import datetime as _dt
    try:
        return format_jalali(_dt.date.fromisoformat(iso))
    except Exception:  # noqa: BLE001
        return iso


@login_required
@require_finance
@require_http_methods(['POST'])
def import_confirm(request):
    import datetime as _dt
    d = _body(request)
    bank_id = d.get('bank')
    rows = d.get('rows', [])
    bank = get_object_or_404(BankAccount, pk=bank_id)
    existing = set(Transaction.objects.filter(bank_account=bank).values_list('import_hash', flat=True))
    created = 0
    for row in rows:
        h = row.get('hash')
        if not h or h in existing:
            continue
        note = row.get('user_note', '')
        Transaction.objects.create(
            bank_account=bank, date=_dt.date.fromisoformat(row['date']), time=row.get('time', ''),
            description=row.get('description', ''), deposit=row.get('deposit', 0),
            withdrawal=row.get('withdrawal', 0),
            balance=row.get('balance'), user_note=note,
            # ستون «توضیحات کاربر» اکسل مستقیم در فیلد قابل‌ویرایشِ «توضیحات» می‌نشیند
            note=note,
            import_hash=h, created_by=request.user)
        existing.add(h)
        created += 1
    return JsonResponse({'ok': True, 'created': created})


# ── API: حقوق ─────────────────────────────────────────────────────────────

def _save_payroll_items(payroll, items):
    """اجزای حقوق را از نو می‌سازد (منبع واحد). محافظِ ضدِ نابودیِ داده مثلِ `_save_lines`:
    اگر ورودی هیچ ردیفِ معتبری (عنوان‌دار) ندارد ولی حقوق از قبل جزء دارد، دست نمی‌زند."""
    valid = [it for it in (items or []) if (it.get('title') or '').strip()]
    if not valid and payroll.items.exists():
        return False
    payroll.items.all().delete()
    for it in valid:
        PayrollItem.objects.create(payroll=payroll, title=it['title'].strip()[:80],
                                   amount=parse_amount(it.get('amount', 0)))
    return True


@login_required
@require_finance
@require_http_methods(['POST'])
def payroll_create(request):
    d = _body(request)
    try:
        p, _ = Payroll.objects.get_or_create(
            colleague_id=d['colleague'], year=int(d['year']), month=int(d['month']))
    except (KeyError, ValueError):
        return JsonResponse({'detail': 'همکار/سال/ماه لازم است'}, status=400)
    _save_payroll_items(p, d.get('items', []))
    return JsonResponse({'id': p.id}, status=201)


@login_required
@require_finance
@require_http_methods(['PATCH', 'DELETE'])
def payroll_edit(request, pk):
    p = get_object_or_404(Payroll, pk=pk)
    if request.method == 'DELETE':
        p.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
    if 'paid_amount' in d:
        p.paid_amount = parse_amount(d['paid_amount'])
    if 'note' in d:
        p.note = d['note']
    if 'colleague' in d and d['colleague']:
        p.colleague_id = d['colleague']
    if 'year' in d:
        try:
            p.year = int(d['year'])
        except (ValueError, TypeError):
            pass
    if 'month' in d:
        try:
            p.month = int(d['month'])
        except (ValueError, TypeError):
            pass
    from django.db import IntegrityError
    try:
        p.save()
    except IntegrityError:
        return JsonResponse({'detail': 'برای این همکار در این ماه از قبل حقوق ثبت شده'}, status=400)
    if 'items' in d:
        _save_payroll_items(p, d['items'])
    return JsonResponse({'ok': True, 'id': p.id, 'total': p.total})


@login_required
@require_finance
@require_http_methods(['POST'])
def payroll_copy_month(request):
    """ثبتِ یک‌جای حقوقِ یک ماه از روی آخرین حقوقِ هر نفر. بدنه: `{m: '1405-09', colleagues: [id]}`.
    کسی که همان ماه حقوقِ ثبت‌شده دارد دست نمی‌خورد."""
    from django.db import transaction

    from colleagues.models import Colleague

    from .accounts import last_payroll_before
    d = _body(request)
    key = _month_key(d.get('m'))
    ids = [int(x) for x in (d.get('colleagues') or []) if str(x).isdigit()]
    if not key or not ids:
        return JsonResponse({'detail': 'ماه و همکار لازم است'}, status=400)
    made = 0
    with transaction.atomic():
        for c in Colleague.objects.filter(id__in=ids, status=Colleague.ACTIVE):
            prev = last_payroll_before(c.id, key)
            if not prev:
                continue
            p, new = Payroll.objects.get_or_create(colleague_id=c.id, year=key[0], month=key[1])
            if new:
                PayrollItem.objects.bulk_create([PayrollItem(payroll=p, title=i.title, amount=i.amount) for i in prev.items.all()])
                made += 1
    return JsonResponse({'ok': True, 'made': made})


# ── API: فاکتور ───────────────────────────────────────────────────────────

def _parse_qty(value):
    """تعداد را با حفظِ اعشار پارس می‌کند (برخلافِ parse_amount که گرد می‌کند)."""
    from core.jalali import to_en_digits
    import re as _re
    if value in (None, ''):
        return 1
    s = _re.sub(r'[^\d.]', '', to_en_digits(str(value)))
    try:
        return round(float(s), 2) or 1
    except ValueError:
        return 1


def _save_lines(invoice, lines):
    """ردیف‌های فاکتور را از نو می‌سازد (منبع واحد = آرایه‌ی ورودی).

    محافظِ ضدِ نابودیِ داده: اگر ورودی **هیچ ردیفِ معتبری** ندارد ولی فاکتور از قبل
    ردیف دارد، حذف‌وبازساخت انجام **نمی‌شود** (به‌جای پاک‌کردنِ همه‌چیز). این جلوی
    باگِ فرانت/سابمیتِ خالی را می‌گیرد که کلِ ردیف‌های یک فاکتورِ واقعی را نابود کند
    (خواستِ کاربر: «به هیچ عنوان اطلاعات نپرد»). حذفِ آگاهانه‌ی همه‌ی ردیف‌ها از راهِ
    حذفِ خودِ فاکتور انجام می‌شود، نه ذخیره‌ی خالی."""
    def _valid(li):
        return bool(li.get('description') or li.get('category') or
                    parse_amount(li.get('unit_price', 0)))
    incoming_valid = [li for li in (lines or []) if _valid(li)]
    if not incoming_valid and invoice.lines.exists():
        return False   # هیچ ردیفِ معتبری نیامد ولی فاکتور ردیف دارد → دست نزن
    invoice.lines.all().delete()
    for i, li in enumerate(lines):
        # ردیفِ کاملاً خالی را رد کن
        if not (li.get('description') or li.get('category') or
                parse_amount(li.get('unit_price', 0))):
            continue
        InvoiceLine.objects.create(
            invoice=invoice, order=i,
            category_id=li.get('category') or None,
            description=(li.get('description') or '')[:255],
            qty=_parse_qty(li.get('qty', 1)),
            unit_price=parse_amount(li.get('unit_price', 0)),
            tax=parse_amount(li.get('tax', 0)),
            discount=parse_amount(li.get('discount', 0)),
        )


def invoice_payload(inv):
    """دادهٔ کاملِ یک فاکتور برای «کپی از فاکتور» (پروژه + توضیحات + ردیف‌ها؛ تاریخ‌ها کپی نمی‌شوند)."""
    return {
        'id': inv.id, 'number': inv.number, 'project': inv.project_id, 'description': inv.description,
        'lines': [{'category': li.category_id or '', 'description': li.description,
                   'qty': float(li.qty), 'unit_price': int(li.unit_price or 0),
                   'tax': int(li.tax or 0), 'discount': int(li.discount or 0)} for li in inv.lines.all()],
    }


@login_required
@require_invoice_view
@require_http_methods(['GET'])
def invoice_data(request, pk):
    return JsonResponse(invoice_payload(get_object_or_404(Invoice.objects.prefetch_related('lines'), pk=pk)))


def _invoice_totals(inv):
    return {'subtotal': inv.subtotal, 'tax_total': inv.tax_total,
            'discount_total': inv.discount_total, 'grand_total': inv.grand_total}


@login_required
@require_finance
@require_http_methods(['POST'])
def invoice_create(request):
    d = _body(request)
    issue = _pj(d.get('issue_date'))
    if not issue:
        return JsonResponse({'detail': 'تاریخ ثبت لازم است'}, status=400)
    if not (d.get('project') or None):
        return JsonResponse({'detail': 'پروژه لازم است'}, status=400)
    inv = Invoice.objects.create(
        issue_date=issue, project_id=d.get('project') or None,
        description=(d.get('description') or '').strip(),
        due_date=_pj(d.get('due_date')), created_by=request.user)
    _save_lines(inv, d.get('lines', []))
    # اتصالِ خودکار به گزارش (اگر از دکمه‌ی «＋ فاکتور جدید»ِ صفحه‌ی گزارش آمده‌ایم)
    if d.get('report'):
        from reports.content_cost import ensure_content_invoice_line
        from reports.models import Report
        rep = Report.objects.filter(id=d['report']).first()
        if rep:
            rep.invoice = inv
            rep.save(update_fields=['invoice', 'updated_at'])
            ensure_content_invoice_line(rep)  # ردیفِ خودکارِ تولید محتوا (اگر هزینه > ۰)
    return JsonResponse({'id': inv.id, 'number': inv.number}, status=201)


@login_required
@require_finance
@require_http_methods(['PATCH', 'DELETE'])
def invoice_edit(request, pk):
    inv = get_object_or_404(Invoice, pk=pk)
    if request.method == 'DELETE':
        inv.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
    if 'issue_date' in d:
        issue = _pj(d['issue_date'])
        if issue:
            inv.issue_date = issue
    if 'project' in d:
        if not d['project']:
            return JsonResponse({'detail': 'پروژه لازم است'}, status=400)
        inv.project_id = d['project']
    if 'description' in d:
        inv.description = (d['description'] or '').strip()
    if 'due_date' in d:
        inv.due_date = _pj(d['due_date'])
    inv.save()
    if 'lines' in d:
        _save_lines(inv, d['lines'])
    return JsonResponse({'ok': True, **_invoice_totals(inv)})
