"""ویوهای گزارش‌دهی — صفحه‌ی ساخت (login) + نسخه‌ی عمومی مشتری (بدون login)."""
import json
import re

import bleach
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.contenttypes.models import ContentType
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from django.views.generic import DetailView, ListView, View

from core.jalali import parse_jalali
from core.models import Attachment
from projects.models import Project
from tasks.models import Task

from .keywords import add_tracked, candidates, refresh as refresh_keywords
from .models import (BUCKETS, CLIENT_FIELDS, Report, ReportItem,
                     ReportKeyword, ReportSection)

# پاکسازی HTML ادیتور توضیحات
ALLOWED_TAGS = ['p', 'br', 'b', 'strong', 'i', 'em', 'u', 'h2', 'h3', 'ul', 'ol',
                'li', 'a', 'img', 'blockquote', 'span', 'div']
ALLOWED_ATTRS = {'a': ['href', 'target', 'rel'], 'img': ['src', 'alt', 'style'],
                 'span': ['style'], 'div': ['style'], 'p': ['style']}


def clean_html(html):
    html = html or ''
    # URLهای نسبیِ عکسِ ادیتور (../media, ../../media) را به مطلق (/media/) نرمال کن،
    # وگرنه در پیش‌نمایش/عمومیِ گزارش (عمقِ متفاوت) 404 می‌دهند.
    html = re.sub(r'(?:\.\./)+media/', '/media/', html)
    return bleach.clean(html, tags=ALLOWED_TAGS, attributes=ALLOWED_ATTRS, strip=True)


def _body(request):
    try:
        return json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return {}


# ── صفحات ────────────────────────────────────────────────────────────────

class ReportListView(LoginRequiredMixin, ListView):
    model = Report
    template_name = 'reports/list.html'
    context_object_name = 'reports'
    paginate_by = 30

    def get_queryset(self):
        return super().get_queryset().select_related('project')

    def get_context_data(self, **kwargs):
        from finance.models import Invoice
        ctx = super().get_context_data(**kwargs)
        # پروژه‌های شخصی هرگز در مودالِ گزارش نمی‌آیند (مثلِ بقیهٔ اپ)
        ctx['projects'] = Project.objects.filter(status=Project.ACTIVE, personal_owner__isnull=True)
        ctx['invoices'] = Invoice.objects.select_related('project')
        ctx['page_title'] = 'گزارش‌ها'
        return ctx


class ReportCreateView(LoginRequiredMixin, View):
    """ساخت سریع گزارش با پروژه + بازه، سپس هدایت به صفحه‌ی ساخت."""

    def post(self, request):
        data = request.POST
        try:
            report = Report.objects.create(
                project_id=data['project'],
                invoice_id=data.get('invoice') or None,
                title=data.get('title') or 'گزارش جدید',
                date_from=parse_jalali(data['date_from']),
                date_to=parse_jalali(data['date_to']),
                created_by=request.user,
            )
        except (KeyError, ValueError):
            return redirect('reports:list')
        if report.project.track_keyword_rank:   # کلماتِ مهم (ستاره‌دار) خودکار با جایگاهِ همین بازه
            add_tracked(report)
        return redirect(report.get_absolute_url())


@login_required
@require_http_methods(['DELETE'])
def report_delete(request, pk):
    """حذفِ گزارش (از لیست)."""
    report = get_object_or_404(Report, pk=pk)
    report.delete()
    return JsonResponse({'ok': True})


def _invoice_ctx(report):
    """جزئیاتِ فاکتورِ متصل (اگر هست) — منبعِ واحد برای هم صفحه‌ی ادیت هم نسخه‌ی
    عمومی/پیش‌نمایش، تا جمع‌ها دو جا حساب نشوند (`finance.Invoice` خودش property دارد)."""
    if not report.invoice_id:
        return None
    return {
        'invoice': report.invoice,
        'lines': list(report.invoice.lines.select_related('category').all()),
    }


class ReportDetailView(LoginRequiredMixin, DetailView):
    model = Report
    template_name = 'reports/detail.html'
    context_object_name = 'report'

    def get_context_data(self, **kwargs):
        from finance.balances import project_balance
        from finance.models import Invoice
        ctx = super().get_context_data(**kwargs)
        # صفحهٔ ویرایش: سکشن‌های پیش‌فرضِ انتشار/آپدیت/فنی همیشه دیده شوند (حتی خالی)
        ctx['groups'] = self.object.grouped_items(include_defaults=True)
        ctx['stats'] = self.object.stats()   # نوارِ خلاصهٔ بالای صفحه
        ctx['client_fields'] = CLIENT_FIELDS
        ctx['visible_fields'] = self.object.visible_fields
        ctx['invoices'] = Invoice.objects.select_related('project')
        ctx['invoice_ctx'] = _invoice_ctx(self.object)
        ctx['client_balance'] = project_balance(self.object.project_id)
        ctx['sections'] = list(self.object.sections.all())
        # پیش‌نویس: جایگاه‌های خودکار با هر بازشدن تازه می‌شوند؛ گزارشِ نهایی فقط با دکمه
        if self.object.status == Report.DRAFT:
            refresh_keywords(self.object)
        ctx['keywords'] = list(self.object.keywords.select_related('tracked'))
        ctx['stats'] = self.object.stats()
        from colleagues.models import Colleague
        ctx['colleagues'] = Colleague.task_manager_qs()  # مسئولِ آیتم — بدونِ غیرفعال‌های تسک‌منیجر
        # ویجتِ گزارشِ مالی: پروژهٔ فاکتورِ متصل (اگر هست) وگرنه پروژهٔ گزارش — تا آنچه در
        # کارتِ فاکتور می‌بیند با گردشِ حساب یکی باشد (فاکتورِ cross-projectـ متصل هم دیده شود).
        ctx['ledger_project_id'] = (self.object.invoice.project_id
                                    if self.object.invoice_id else self.object.project_id)
        # ماه‌های گزارشِ تعریف‌شده (برای فیلترِ «ایمپورت بر اساسِ ماهِ گزارش»)
        from core.jalali import MONTH_NAMES
        from tasks.models import ReportPeriod
        ctx['report_periods'] = [
            {'value': f'{p.year}-{p.month}', 'label': f'{MONTH_NAMES[p.month - 1]} {p.year}'}
            for p in ReportPeriod.objects.all().order_by('-year', '-month')
        ]
        ctx['page_title'] = self.object.title
        return ctx


# اطلاعاتِ حسابِ واریز — **هاردکد، مستقل از حسابداری** (خواستِ کاربر). برای تغییر فقط همین‌جا.
PAYMENT_INFO = {
    'bank': 'بانک سامان',
    'holder': 'امیر گودرزی',
    'card': '6219861055890247',
    'sheba': 'IR930560084570002252677001',
}


def _public_report_ctx(report, ctx):
    """context مشترکِ نسخه‌ی عمومی/پیش‌نمایش (گروه‌ها، فیلدهای مجاز، سکشن‌ها، کلماتِ
    کلیدی، آمار، فاکتور، اطلاعاتِ حسابِ هاردکد، رسیدِ مشتری)."""
    ctx['groups'] = report.grouped_items()
    ctx['visible'] = report.visible_fields or []
    ctx['fields'] = [(k, lbl) for k, lbl in CLIENT_FIELDS if report.sees(k)]
    ctx['sections'] = list(report.sections.all())
    # فقط کلماتِ دارای متن به مشتری نشان داده شوند — ردیفِ خالی/بی‌کلمه تیبل را الکی نشان
    # ندهد (خواستِ کاربر: «تیبل خالی را به مشتری نمایش نده»). `{% if keywords %}` بقیه را می‌بندد.
    kws = [k for k in report.keywords.all() if (k.keyword or '').strip()]
    ctx['keywords'] = kws
    # ستونِ «تغییر»/«یادداشت» فقط وقتی نشان داده شود که حداقل یک کلمه پُرش کرده باشد (خواستِ کاربر)
    ctx['kw_any_change'] = any(k.change is not None for k in kws)
    ctx['kw_any_note'] = any(k.note for k in kws)
    ctx['stats'] = report.stats()
    ctx['invoice_ctx'] = _invoice_ctx(report)
    ctx['pay_info'] = PAYMENT_INFO   # هاردکد — به حسابداری وصل نیست
    # «مانده از قبل» + «جمعِ نهایی» برای جدولِ فاکتورِ مشتری.
    # project_balance = Σواریز − Σفاکتور − Σبرداشت (منفی=مشتری بدهکار). بدهیِ قبل از این
    # فاکتور = −(balance + جمعِ این فاکتور)؛ جمعِ نهاییِ قابل‌پرداخت = این فاکتور + مانده از قبل = −balance.
    if ctx['invoice_ctx'] and report.project_id:
        from finance.balances import project_balance
        bal = int(project_balance(report.project_id))
        grand = int(ctx['invoice_ctx']['invoice'].grand_total)
        ctx['prev_debt'] = -(bal + grand)
        ctx['final_due'] = grand + ctx['prev_debt']   # = −bal
    return ctx


class PublicReportView(DetailView):
    """نسخه‌ی عمومی مشتری — بدون login، فقط فیلدهای مجاز.

    آدرس با کدِ کوتاهِ `public_code` (مرتب) یا `public_token`ِ UUID (سازگاریِ قدیمی)."""

    model = Report
    template_name = 'reports/public.html'
    context_object_name = 'report'

    def get_object(self, queryset=None):
        import uuid as _uuid

        from django.http import Http404
        token = self.kwargs.get('token')

        def _lookup(mgr):
            try:
                return mgr.filter(public_token=_uuid.UUID(str(token))).first()
            except (ValueError, TypeError):
                return mgr.filter(public_code=token).first()

        self._can_edit = False
        self._preview = False
        # لینکِ واحد: همان لینکِ عمومی هم برای مشتری کار می‌کند هم — اگر مالکِ لاگین‌کرده
        # بازش کند — به‌عنوانِ پیش‌نمایش، حتی قبل از عمومی‌شدن (خواستِ کاربر: یک لینک، نه دو).
        obj = _lookup(Report.all_objects.filter(is_public=True))
        if obj:
            self._can_edit = self._owner(obj)
            return obj
        obj = _lookup(Report.all_objects)
        if obj and self._owner(obj):
            self._can_edit = True
            self._preview = True   # هنوز عمومی نشده، ولی مالک می‌بیندش
            return obj
        raise Http404('گزارش پیدا نشد')

    def _owner(self, report):
        """کاربرِ لاگین‌کرده‌ای که عضوِ همان سازمانِ گزارش است (می‌تواند ویرایش کند)."""
        u = self.request.user
        m = getattr(self.request, 'membership', None)
        return bool(u.is_authenticated and m and report.organization_id == m.organization_id)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        _public_report_ctx(self.object, ctx)
        ctx['can_edit'] = self._can_edit
        ctx['is_preview'] = self._preview
        return ctx


class ReportPreviewView(LoginRequiredMixin, DetailView):
    """پیش‌نمایش دقیقِ آنچه مشتری می‌بیند — برای صاحب گزارش، بدون نیاز به عمومی‌کردن."""

    model = Report
    template_name = 'reports/public.html'
    context_object_name = 'report'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        _public_report_ctx(self.object, ctx)
        ctx['is_preview'] = True
        ctx['can_edit'] = True   # پیش‌نمایش را فقط مالک می‌بیند
        return ctx


# ── API ──────────────────────────────────────────────────────────────────

@login_required
@require_http_methods(['GET'])
def pull_tasks(request, pk):
    """تسک‌های بازه، گروه‌بندی‌شده بر اساس نوع، برای انتخاب و افزودن.
    تسک‌های قبلاً افزوده‌شده کنار گذاشته می‌شوند. GET ?from=&to=

    **تسکِ انجام‌نشده هم قابلِ‌واکشی است** (قبلاً فقط `done` بود) — چون هنوز `done_date`
    ندارد، با `planned_date` در بازه پیدا می‌شود، نه `done_date`. پاسخ `done:false`/
    `status_label` می‌فرستد تا در UIِ انتخاب («واکشی») مشخص باشد کدام‌ها هنوز تمام
    نشده‌اند — این برچسب فقط برای خودِ ماست، هیچ‌وقت در گزارشِ نهایی/عمومی چاپ نمی‌شود
    (نمایشِ مشتری از `CLIENT_FIELDS`/`visible_fields` می‌آید، نه از این API)."""
    report = get_object_or_404(Report, pk=pk)
    g = request.GET
    try:
        d_from = parse_jalali(g['from']) if g.get('from') else report.date_from
        d_to = parse_jalali(g['to']) if g.get('to') else report.date_to
    except (ValueError, TypeError):
        d_from, d_to = report.date_from, report.date_to

    added = set(report.items.exclude(task__isnull=True).values_list('task_id', flat=True))
    # ایمپورتِ تسک‌ها: به‌صورتِ پیش‌فرض **همهٔ** تسک‌های پروژه (انجام‌شده و نشده) می‌آیند تا
    # خودمان انتخاب کنیم؛ بازه فقط اگر صریح داده شود فیلتر می‌کند (اختیاری).
    qs = Task.objects.select_related('assignee', 'type_def').filter(project=report.project).exclude(id__in=added)
    if g.get('from') or g.get('to'):
        qs = qs.filter(
            Q(status=Task.DONE, done_date__range=(d_from, d_to))
            | (Q(planned_date__range=(d_from, d_to)) & ~Q(status=Task.DONE))
        )
    # فیلترِ اختیاریِ «ماهِ گزارش» (value = «سال-ماه»، مثلِ مودالِ تسک)
    period = (g.get('period') or '').strip()
    if period == 'none':  # «بدونِ ماهِ گزارش»
        qs = qs.filter(report_month__isnull=True)
    elif period and '-' in period:
        try:
            py, pm = period.split('-')
            qs = qs.filter(report_year=int(py), report_month=int(pm))
        except (ValueError, TypeError):
            pass
    qs = qs.order_by('-done_date', '-planned_date', '-id')

    groups = []
    for key, label, types in BUCKETS:
        rows = [{
            'id': t.id, 'title': t.title, 'type_label': t.type_label,
            'color': t.color_rgb, 'assignee': t.assignee.full_name if t.assignee else '',
            'done_date_fa': _fa(t.done_date), 'done': t.status == Task.DONE,
            'status_label': t.get_status_display(),
        } for t in qs if t.task_type in types]
        if rows:
            groups.append({'key': key, 'label': label, 'tasks': rows})
    return JsonResponse({'groups': groups})


def _fa(d):
    from core.jalali import format_jalali
    return format_jalali(d) if d else ''


def _parse_hmm(val):
    """«H:MM» یا «H» یا دقیقهٔ خام → دقیقه (int) یا None اگر خالی/نامعتبر."""
    s = str(val or '').strip().replace('۰', '0').replace('۱', '1').replace('۲', '2') \
        .replace('۳', '3').replace('۴', '4').replace('۵', '5').replace('۶', '6') \
        .replace('۷', '7').replace('۸', '8').replace('۹', '9')
    if not s:
        return None
    if ':' in s:
        parts = s.split(':')
        try:
            h = int(parts[0] or 0)
            m = int(parts[1] or 0)
            return h * 60 + m
        except (ValueError, TypeError):
            return None
    try:
        # عدد تنها = ساعت (مثلِ «2» یا «2.5») → دقیقه
        return int(round(float(s) * 60))
    except (ValueError, TypeError):
        return None


def _parse_change(val):
    """تغییرِ جایگاهِ کلمهٔ کلیدی: عددِ علامت‌دار (مثبت/منفی) یا None اگر خالی/نامعتبر.
    ارقامِ فارسی و علامتِ «+» را می‌پذیرد (مثلِ «+۲»، «-۱»، «۳»، «۰»)."""
    s = str(val if val is not None else '').strip()
    for fa, en in zip('۰۱۲۳۴۵۶۷۸۹', '0123456789'):
        s = s.replace(fa, en)
    s = s.replace('+', '').strip()
    if s == '' or s == '-':
        return None
    try:
        return int(s)
    except (ValueError, TypeError):
        return None


@login_required
@require_http_methods(['POST'])
def add_items(request, pk):
    report = get_object_or_404(Report, pk=pk)
    ids = _body(request).get('task_ids', [])
    start = report.items.count()
    created = 0
    existing = set(report.items.values_list('task_id', flat=True))
    for i, tid in enumerate(ids):
        if tid in existing:
            continue
        ReportItem.objects.create(report=report, task_id=tid, order=start + i)
        created += 1
    return JsonResponse({'ok': True, 'added': created})


@login_required
@require_http_methods(['POST'])
def add_manual(request, pk):
    from django.template.loader import render_to_string

    from colleagues.models import Colleague
    report = get_object_or_404(Report, pk=pk)
    d = _body(request)
    item = ReportItem.objects.create(
        report=report, order=report.items.count(),
        override_title=d.get('title', 'ردیف دستی'),
        manual_type=d.get('type', 'other'), manual_url=d.get('url', ''),
    )
    # ردیفِ رندرشده را برمی‌گردانیم تا فرانت بدونِ رفرش اضافه‌اش کند (اجاکسی)
    html = render_to_string('reports/_item_row.html', {
        'it': item, 'colleagues': Colleague.task_manager_qs()})
    return JsonResponse({'ok': True, 'id': item.id, 'html': html})


@login_required
@require_http_methods(['PATCH', 'DELETE'])
def item_edit(request, pk):
    item = get_object_or_404(ReportItem, pk=pk)
    if request.method == 'DELETE':
        item.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
    if 'override_title' in d:
        item.override_title = d['override_title'] or ''
    if 'override_description' in d:
        item.override_description = clean_html(d['override_description'])
    if 'override_done_date' in d:
        val = d['override_done_date']
        try:
            item.override_done_date = parse_jalali(val) if val else None
        except (ValueError, TypeError):
            pass
    if 'override_estimate' in d:
        item.override_estimate = _parse_hmm(d['override_estimate'])
    if 'override_word_count' in d:
        wc = str(d['override_word_count'] or '').strip()
        item.override_word_count = int(wc) if wc.isdigit() else None
    if 'override_assignee' in d:
        item.override_assignee_id = d['override_assignee'] or None
    if 'url' in d:  # لینکِ ردیفِ دستی (خواستِ کاربر: هنگامِ افزودنِ دستی جای واردکردنِ لینک)
        item.manual_url = (d['url'] or '')[:200]
    item.save()
    return JsonResponse({'ok': True, 'title': item.eff_title,
                         'done_date': _fa(item.eff_done_date)})


@login_required
@require_http_methods(['POST'])
def save_all(request, pk):
    """ذخیرهٔ یکجای کلِ گزارش (تک‌دکمه) — عنوان/توضیحات + همهٔ آیتم‌ها/کلمات/سکشن‌ها،
    سپس همگام‌سازیِ ردیفِ «تولید محتوا» روی فاکتور. جایگزینِ اتوسیوهای تک‌فیلدی."""
    report = get_object_or_404(Report, pk=pk)
    d = _body(request)
    if 'title' in d and (d['title'] or '').strip():
        report.title = d['title'].strip()
    if 'description' in d:
        report.description = clean_html(d['description'])
    report.save()

    items = {it.id: it for it in report.items.all()}
    for row in d.get('items', []):
        it = items.get(row.get('id'))
        if not it:
            continue
        if 'title' in row:
            it.override_title = (row['title'] or '')[:255]
        if 'description' in row:
            it.override_description = clean_html(row['description'])
        if 'done_date' in row:
            try:
                it.override_done_date = parse_jalali(row['done_date']) if row['done_date'] else None
            except (ValueError, TypeError):
                pass
        if 'estimate' in row:
            it.override_estimate = _parse_hmm(row['estimate'])
        if 'word_count' in row:
            wc = str(row['word_count'] or '').strip()
            it.override_word_count = int(wc) if wc.isdigit() else None
        if 'assignee' in row:
            it.override_assignee_id = row['assignee'] or None
        if 'url' in row:
            it.manual_url = (row['url'] or '')[:200]
        it.save()

    kws = {k.id: k for k in report.keywords.all()}
    for row in d.get('keywords', []):
        kw = kws.get(row.get('id'))
        if kw:
            _apply_keyword(kw, row)

    secs = {s.id: s for s in report.sections.all()}
    for row in d.get('sections', []):
        s = secs.get(row.get('id'))
        if s:
            s.title = (row.get('title') or 'سکشن')[:200]
            s.description = clean_html(row.get('description', ''))
            s.save()

    # همگام‌سازیِ ردیفِ تولید محتوا روی فاکتور (ساخت/آپدیت/حذف اگر ۰)
    from .content_cost import sync_content_invoice_line
    content_total = sync_content_invoice_line(report)
    return JsonResponse({'ok': True, 'content_total': content_total})


@login_required
@require_http_methods(['POST'])
def reorder(request, pk):
    report = get_object_or_404(Report, pk=pk)
    for i, item_id in enumerate(_body(request).get('order', [])):
        report.items.filter(id=item_id).update(order=i)
    return JsonResponse({'ok': True})


# ── سکشن‌های سفارشی (عنوان + توضیحات؛ «افزودن سکشن و نمودار») ──────────────

@login_required
@require_http_methods(['POST'])
def section_add(request, pk):
    report = get_object_or_404(Report, pk=pk)
    d = _body(request)
    s = ReportSection.objects.create(
        report=report, order=report.sections.count(),
        title=(d.get('title') or 'سکشنِ جدید')[:200],
        description=clean_html(d.get('description', '')))
    return JsonResponse({'ok': True, 'id': s.id, 'title': s.title})


@login_required
@require_http_methods(['PATCH', 'DELETE'])
def section_edit(request, pk):
    s = get_object_or_404(ReportSection, pk=pk)
    if request.method == 'DELETE':
        s.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
    if 'title' in d:
        s.title = (d['title'] or '')[:200]
    if 'description' in d:
        s.description = clean_html(d['description'])
    s.save()
    return JsonResponse({'ok': True, 'title': s.title})


# ── جایگاهِ کلماتِ کلیدی (خودکار از ردیابیِ رتبه یا دستی؛ `reports/keywords.py`) ─────────

def _apply_keyword(kw, d):
    """ذخیرهٔ یک ردیف. ویرایشِ دستیِ جایگاه/تغییر ردیف را از حالتِ خودکار درمی‌آورد تا تازه‌سازی رویش ننویسد."""
    before = (kw.position, kw.change)
    if 'keyword' in d:
        kw.keyword = (d['keyword'] or '')[:200]
    if 'position' in d:
        kw.position = (d['position'] or '')[:30]
    if 'change' in d:
        kw.change = _parse_change(d.get('change'))
    if 'note' in d:
        kw.note = (d['note'] or '')[:200]
    if kw.auto and (kw.position, kw.change) != before:
        kw.auto = False
    kw.save()


def _kw_html(rows):
    from django.template.loader import render_to_string
    return ''.join(render_to_string('reports/_kw_row.html', {'kw': k}) for k in rows)


@login_required
@require_http_methods(['GET', 'POST'])
def keyword_pick(request, pk):
    """GET = فهرستِ کلماتِ ردیابی‌شده برای انتخاب (HTML) · POST {ids} = افزودنِ انتخاب‌شده‌ها با جایگاهِ خودکار."""
    report = get_object_or_404(Report.objects.select_related('project'), pk=pk)
    if request.method == 'GET':
        return render(request, 'reports/_kw_pick.html', {'report': report, 'rows': candidates(report)})
    ids = [i for i in _body(request).get('ids') or [] if str(i).isdigit()]
    made = add_tracked(report, ids)
    return JsonResponse({'ok': True, 'added': len(made), 'html': _kw_html(made)})


@login_required
@require_http_methods(['POST'])
def keyword_refresh(request, pk):
    """تازه‌سازیِ ردیف‌های خودکار؛ با {id} همان ردیفِ دستی‌شده دوباره خودکار می‌شود."""
    report = get_object_or_404(Report, pk=pk)
    rows = refresh_keywords(report, _body(request).get('id'))
    return JsonResponse({'ok': True, 'rows': [{'id': k.id, 'html': _kw_html([k])} for k in rows]})


@login_required
@require_http_methods(['POST'])
def keyword_add(request, pk):
    report = get_object_or_404(Report, pk=pk)
    d = _body(request)
    kw = ReportKeyword.objects.create(
        report=report, order=report.keywords.count(),
        keyword=(d.get('keyword') or '')[:200],
        position=(d.get('position') or '')[:30])
    return JsonResponse({'ok': True, 'id': kw.id, 'html': _kw_html([kw])})


@login_required
@require_http_methods(['POST'])
def keyword_reorder(request, pk):
    report = get_object_or_404(Report, pk=pk)
    for i, kid in enumerate(_body(request).get('order', [])):
        report.keywords.filter(id=kid).update(order=i)
    return JsonResponse({'ok': True})


@login_required
@require_http_methods(['PATCH', 'DELETE'])
def keyword_edit(request, pk):
    kw = get_object_or_404(ReportKeyword, pk=pk)
    if request.method == 'DELETE':
        kw.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
    _apply_keyword(kw, d)
    return JsonResponse({'ok': True})


@login_required
@require_http_methods(['PATCH'])
def report_update(request, pk):
    report = get_object_or_404(Report, pk=pk)
    d = _body(request)
    if 'title' in d:
        report.title = d['title']
    if 'description' in d:
        report.description = clean_html(d['description'])
    if 'visible_fields' in d:
        valid = {k for k, _ in CLIENT_FIELDS}
        report.visible_fields = [f for f in d['visible_fields'] if f in valid]
    if 'is_public' in d:
        report.is_public = bool(d['is_public'])
    if 'status' in d:
        report.status = d['status']
        # نهایی‌سازی = لینک عمومیِ مشتری خودکار فعال؛ بازگشت به پیش‌نویس = غیرفعال
        # (خواستِ کاربر: بدونِ آپشنِ جدا؛ منبعِ واحدِ سرورساید تا کلاینت قابلِ دورزدن نباشد).
        report.is_public = (report.status == Report.FINAL)
    invoice_changed = 'invoice' in d and str(d.get('invoice') or '') != str(report.invoice_id or '')
    if 'invoice' in d:
        report.invoice_id = d['invoice'] or None
    report.save()
    # با اتصالِ فاکتورِ جدید، ردیفِ خودکارِ «تولید محتوا» (اگر هزینه > ۰) اضافه شود
    added_content_line = False
    if invoice_changed and report.invoice_id:
        from .content_cost import ensure_content_invoice_line
        added_content_line = bool(ensure_content_invoice_line(report))
    return JsonResponse({'ok': True, 'public_url': report.public_url(),
                         'is_public': report.is_public, 'content_line_added': added_content_line})


@login_required
@require_http_methods(['POST'])
def upload_image(request, pk):
    """آپلود عکس داخل توضیحات؛ به‌عنوان Attachment روی همین گزارش ذخیره می‌شود."""
    report = get_object_or_404(Report, pk=pk)
    f = request.FILES.get('file')
    if not f:
        return JsonResponse({'detail': 'فایلی نیست'}, status=400)
    if f.size > 20 * 1024 * 1024:
        return JsonResponse({'detail': 'حجم بیش از ۲۰ مگابایت'}, status=400)
    att = Attachment.objects.create(
        content_type=ContentType.objects.get_for_model(Report), object_id=report.id,
        file=f, original_name=f.name, size=f.size, mime=f.content_type or '',
        uploaded_by=request.user,
    )
    return JsonResponse({'url': att.file.url})


@require_http_methods(['POST', 'DELETE'])
def report_receipt(request, pk):
    """آپلود/حذفِ رسیدِ پرداختِ **مشتری** روی گزارش (`Report.receipt`).

    مشتری از نسخهٔ عمومی (بدونِ login، فقط اگر گزارش `is_public`) کنارِ اطلاعاتِ حساب
    آپلود می‌کند؛ صاحبِ گزارش هم از پیش‌نمایش (login). فقط تصویر/PDF، حداکثر ۱۰MB.
    """
    report = get_object_or_404(Report, pk=pk)
    # گیت: کاربرِ لاگین‌شده (پنلِ ما) یا گزارشِ عمومی (مشتری، capability = توکنِ لینک) —
    # هم آپلود هم حذف. حذف هم برای مشتری و هم برای ما.
    if not (request.user.is_authenticated or report.is_public):
        return JsonResponse({'detail': 'اجازه نیست'}, status=403)
    if request.method == 'DELETE':
        if report.receipt:
            report.receipt.delete(save=False)
        report.receipt = None
        report.save(update_fields=['receipt', 'updated_at'])
        return JsonResponse({'ok': True})
    f = request.FILES.get('receipt')
    if not f:
        return JsonResponse({'detail': 'فایلی انتخاب نشد'}, status=400)
    if f.size > 10 * 1024 * 1024:
        return JsonResponse({'detail': 'حجم بیش از ۱۰ مگابایت'}, status=400)
    ok_types = ('image/', 'application/pdf')
    if not (f.content_type or '').startswith(ok_types):
        return JsonResponse({'detail': 'فقط تصویر یا PDF'}, status=400)
    report.receipt = f
    report.save(update_fields=['receipt', 'updated_at'])
    return JsonResponse({'ok': True, 'url': report.receipt.url})
