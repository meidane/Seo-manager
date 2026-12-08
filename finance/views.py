"""ویوهای حسابداری (پایه) — داشبورد، بانک‌ها، بابت‌ها، تراکنش‌ها، ورود اکسل، حقوق."""
import json

from datetime import date

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Max, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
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


# ── گزارشِ سود و زیان بر اساس بابت (منبعِ واحد) ──────────────────────────────
def _pnl_by_category(request, start, end):
    """گزارشِ سود و زیان بر اساس بابتِ غیرحقوقی — منبعِ واحدِ داشبورد و تبِ گزارش.
    درآمد طبقِ **توگلِ سراسریِ `?income=`** (پیش‌فرض فاکتور) برای همهٔ بابت‌ها یکجا، نه
    `income_source`ِ هر بابت (که دست‌نخورده می‌ماند و جای دیگری اثر دارد). هزینه همیشه از
    برداشتِ تراکنش. ستونِ فاکتور و واریز هر دو برمی‌گردند تا هیچ درآمدی پنهان نماند.
    خروجی: `(cats, cats_total, income_mode)`."""
    income_mode = 'transaction' if request.GET.get('income') == 'transaction' else 'invoice'
    tx = Transaction.objects.all()
    if start and end:
        tx = tx.filter(date__range=(start, end))
    il = InvoiceLine.objects.filter(category__isnull=False).select_related('category', 'invoice')
    if start and end:
        il = il.filter(invoice__issue_date__range=(start, end))
    inv_income = {}
    for li in il:
        inv_income[li.category_id] = inv_income.get(li.category_id, 0) + int(li.total)
    cats = []
    cats_total = {'invoice': 0, 'deposit': 0, 'income': 0, 'expense': 0, 'net': 0}
    # تفکیک‌ها هم به بابتِ خودشان می‌روند (قبلاً مبلغِ تراکنشِ تفکیک‌شده در هیچ بابتی شمرده نمی‌شد)
    from .alloc import by_category
    agg = by_category(tx)
    for c in Category.objects.filter(is_salary=False):
        dep, exp = agg.get(c.id, (0, 0))
        invc = inv_income.get(c.id, 0)
        income_c = invc if income_mode == 'invoice' else dep
        net = income_c - exp
        cats.append({'id': c.id, 'name': c.name, 'color': c.color,
                     'invoice': invc, 'deposit': dep, 'income': income_c, 'expense': exp, 'net': net})
        cats_total['invoice'] += invc
        cats_total['deposit'] += dep
        cats_total['income'] += income_c
        cats_total['expense'] += exp
        cats_total['net'] += net
    return cats, cats_total, income_mode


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
        cats, cats_total, income_mode = _pnl_by_category(self.request, start, end)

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

        from .alerts import compute_alerts
        ctx.update({
            'income': income, 'expense': expense, 'net': income - expense,
            'banks': banks, 'bank_total': bank_total, 'cats': cats, 'cats_total': cats_total,
            'income_mode': income_mode,
            'salary_rows': salary_rows, 'salary_total': salary_total,
            # تفکیک‌شده = تخصیص‌یافته (پروژه/بابت در اسپلیت‌هاست)، نه «بدونِ پروژه/بابت»
            'unassigned': tx.filter(project__isnull=True, categories__isnull=True, splits__isnull=True).distinct().count(),
            'fin_alerts': compute_alerts(),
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
        from .tx_suggest import payload, persist_memory
        persist_memory(transactions)
        pend = {s.transaction_id: s for s in TxSuggestion.objects.filter(
            transaction__in=transactions, status=TxSuggestion.PENDING).select_related('project')}
        for t in transactions:
            s = pend.get(t.id)
            t.ai_suggestion = payload(s) if s and not t.splits.all() else None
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
        ctx['categories'] = Category.objects.all()
        ctx['page_title'] = 'بانک‌ها'
        return ctx


class ImportView(LoginRequiredMixin, FinancePermMixin, TemplateView):
    template_name = 'finance/import.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['banks'] = BankAccount.objects.filter(is_active=True)
        ctx['page_title'] = 'ورود اکسل'
        return ctx


class PayrollListView(LoginRequiredMixin, FinancePermMixin, TemplateView):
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
      در بازه (تاریخِ اولِ ماهِ ثبت) هم به‌عنوان واریز اضافه می‌شود.
    مانده به‌صورت تجمعی (Σواریز − Σبرداشت) در هر ردیف، و جمعِ نهایی در ردیفِ آخر.
    """

    template_name = 'finance/ledger.html'

    def get_template_names(self):
        # فیلتر/تاریخِ اجاکسی: فقط ناحیهٔ نتیجه رندر می‌شود
        if self.request.GET.get('partial'):
            return ['finance/_ledger_results.html']
        return [self.template_name]

    def get_context_data(self, **kwargs):
        from core.jalali import format_jalali, j2g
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

        # گزارشِ سود و زیان بر اساس بابت (منبعِ واحد) — در حالتِ «بدونِ فیلتر» نمای کلیِ تبِ گزارش.
        cats, cats_total, income_mode = _pnl_by_category(self.request, start, end)
        ctx.update({'cats': cats, 'cats_total': cats_total, 'income_mode': income_mode})

        # شرطِ طلایی: دقیقاً یکی از پروژه/بابت انتخاب شده باشد
        if bool(project_id) == bool(category_id):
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
            # تراکنش‌های این بابت یا اسپلیت‌های همین بابت → واریز/برداشت
            tx = (Transaction.objects.select_related('bank_account')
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
                            'date': t.date, 'title': (s.note or t.description or '—') + ' — تفکیک',
                            'kind': 'tx', 'ref_id': t.id, 'split': True,
                            'deposit': amt if t.deposit else 0,
                            'withdrawal': amt if t.withdrawal else 0,
                            'bank': t.bank_account.name if t.bank_account_id else '',
                            'cat': cat_name,
                        })
                else:
                    rows.append({
                        'date': t.date, 'title': t.description or '—',
                        'kind': 'tx', 'ref_id': t.id,
                        'deposit': t.deposit or 0, 'withdrawal': t.withdrawal or 0,
                        'bank': t.bank_account.name if t.bank_account_id else '',
                        'cat': cat_name,
                    })
            # بابتِ حقوق → حقوق‌های همکار (تاریخ = اولِ ماهِ ثبت) به‌عنوان واریز؛ اجزای هر
            # حقوق به‌صورتِ ردیف‌های فرزند (children) نمایش داده می‌شوند (گزارشِ بااجزا).
            if cat and cat.colleague_id:
                for p in Payroll.objects.filter(colleague_id=cat.colleague_id).prefetch_related('items'):
                    try:
                        d = j2g(p.year, p.month, 1)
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
        rows.sort(key=lambda r: r['date'])
        bal = 0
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
            if pb > 0:
                ctx['ledger_alert'] = 'مانده‌ی این پروژه مثبت است (واریزی بیش از فاکتورها) — شاید فاکتوری ثبت نشده باشد.'
        elif ctx.get('selected_category') and ctx['selected_category'].colleague_id:
            sb = salary_balance(ctx['selected_category'].colleague_id)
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
        'date': r['date_fa'], 'title': r['title'], 'kind': r['kind'],
        'cat': r.get('cat', ''), 'bank': r.get('bank', ''),
        'deposit': r['deposit'], 'withdrawal': r['withdrawal'], 'balance': r['balance'],
        'split': r.get('split', False), 'lines': r.get('lines'),
    } for r in data['rows']]
    return JsonResponse({
        'project': proj.name,
        'from': format_jalali(start) if start else 'ابتدا',
        'to': format_jalali(end) if end else 'اکنون',
        'default_range': default_range, 'show_all': show_all,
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
        is_salary=bool(d.get('is_salary')),
        income_source=src if src in (Category.INCOME_TX, Category.INCOME_INVOICE) else Category.INCOME_TX,
        order=Category.objects.count())
    return JsonResponse({'id': c.id, 'name': c.name}, status=201)


@login_required
@require_finance
@require_http_methods(['PATCH', 'DELETE'])
def category_edit(request, pk):
    c = get_object_or_404(Category, pk=pk)
    if request.method == 'DELETE':
        c.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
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
    if 'project' in d:
        t.project_id = d['project'] or None
    if 'note' in d:
        t.note = d['note']
    t.save(update_fields=['project', 'note', 'updated_at'])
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
    t.splits.all().delete()
    for i, (amt, s) in enumerate(incoming):
        TransactionSplit.objects.create(
            transaction=t, amount=amt, order=i,
            project_id=s.get('project') or None, category_id=s.get('category') or None,
            note=(s.get('note') or '').strip())
    remaining = tx_total - split_sum if tx_total else 0
    return JsonResponse({'ok': True, 'count': t.splits.count(), 'remaining': remaining, 'tx_total': tx_total})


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
    qs = Transaction.objects.filter(id__in=ids)
    if action == 'set_project':
        qs.update(project_id=d.get('project') or None)
    elif action == 'set_category':
        # بابتِ چندانتخابی: به همه‌ی انتخاب‌شده‌ها بابت را **اضافه** می‌کند (نه جایگزین)
        cat = d.get('category')
        if cat:
            for t in qs:
                t.categories.add(int(cat))
    elif action == 'clear_categories':
        for t in qs:
            t.categories.clear()
    elif action == 'set_note':
        qs.update(note=d.get('note', ''))
    elif action == 'delete':
        qs.delete()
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
