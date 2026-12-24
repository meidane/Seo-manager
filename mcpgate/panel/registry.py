"""تعریفِ ابزارهای MCPِ پنل (`/mcp/<token>/panel/`) + اجرا. توضیحِ ابزارها عمداً کوتاه است (هر گفتگو کلِ این
فهرست را می‌خواند)؛ جزئیاتِ قالب در `INSTRUCTIONS` یک‌جا آمده."""
from mcpgate.panel import finance as F
from mcpgate.panel import importer as I
from mcpgate.panel import reports as RP
from mcpgate.panel import tasks as T
from mcpgate.panel.ctx import MONTHS, Resolver, ToolError, jd, table

S = lambda t, d='', **x: {'type': t, **({'description': d} if d else {}), **x}  # noqa: E731
ANY = {}
ARR = lambda d='': S('array', d)  # noqa: E731


def obj(props, req=()):
    return {'type': 'object', 'properties': props, 'required': list(req)}


FILTER = S('object', 'project, assignee, type, status, from/to (برنامه), done_from/done_to, report_month («1403-07»|none), q, ids, overdue, no_date')

TOOLS = [
    {'name': 'panel_info', 'description': 'اولِ هر گفتگو یک بار: انواعِ تسک و فیلدهایشان، افراد، پروژه‌ها، بابت‌ها، ماه‌های گزارش.', 'inputSchema': obj({})},
    {'name': 'find', 'description': 'جستجوی سریع در پروژه/فرد/تسک/گزارش با نام، دامنه یا بخشی از عنوان.',
     'inputSchema': obj({'q': S('string'), 'kind': S('string', 'project|colleague|task|report (اختیاری)')}, ['q'])},
    {'name': 'tasks_query', 'description': 'board=true بورد باز شخصی با time, occurrence, estimate, lane و فیلتر پروژه (personal یا نام) و lane=doing|todo|future|idea. فهرستِ تسک‌ها (جدولِ فشرده). fields اضافه: description, estimate, spent, deadline, review, words, fields, link.',
     'inputSchema': obj({'project': ANY, 'assignee': ANY, 'type': ANY, 'status': ANY, 'from': S('string'),
                         'to': S('string'), 'done_from': S('string'), 'done_to': S('string'), 'report_month': S('string'),
                         'q': S('string'), 'ids': ARR(), 'overdue': S('boolean'), 'no_date': S('boolean'), 'board': S('boolean'), 'lane': S('string'), 'deleted': S('boolean'),
                         'fields': ARR(), 'order': S('string', 'planned|-planned|done|-done|id'), 'limit': S('integer'),
                         'offset': S('integer'), 'count_only': S('boolean')})},
    {'name': 'task_get', 'description': 'جزئیاتِ یک تسک. include: history, comments.',
     'inputSchema': obj({'id': S('integer'), 'include': ARR()}, ['id'])},
    {'name': 'tasks_save', 'description': 'ساخت/ویرایشِ گروهیِ تسک (با id = ویرایش). در هر ردیف board=true برای خودم، پروژه پیش‌فرض personal، lane=todo|doing|future|idea، time=HH:MM، planned شمسی یا رشته خالی برای حذف برنامه، estimate=H:MM. اول dry_run=true.',
     'inputSchema': obj({'items': ARR('ردیف‌ها (قالب در راهنما)'), 'defaults': S('object', 'مقادیرِ پیش‌فرضِ همهٔ ردیف‌ها'),
                         'dry_run': S('boolean')}, ['items'])},
    {'name': 'tasks_update_where', 'description': 'تغییرِ گروهی با فیلتر (مثلاً همهٔ تسک‌های X را done کن). پیش‌فرض dry_run.',
     'inputSchema': obj({'filter': FILTER, 'set': S('object', 'همان فیلدهای ردیفِ tasks_save'), 'dry_run': S('boolean')}, ['filter', 'set'])},
    {'name': 'tasks_delete', 'description': 'حذفِ نرم (سطلِ زباله) با ids یا filter. پیش‌فرض dry_run.',
     'inputSchema': obj({'ids': ARR(), 'filter': FILTER, 'dry_run': S('boolean')})},
    {'name': 'tasks_restore', 'description': 'بازیابیِ تسک‌های حذف‌شده.', 'inputSchema': obj({'ids': ARR()}, ['ids'])},
    {'name': 'task_comment', 'description': 'افزودنِ «گزارشِ کار» به تسک.', 'inputSchema': obj({'id': S('integer'), 'text': S('string')}, ['id', 'text'])},
    {'name': 'task_review', 'description': 'بازبینی: approved یا needs_fix (+ note).',
     'inputSchema': obj({'id': S('integer'), 'result': S('string'), 'note': S('string')}, ['id', 'result'])},
    {'name': 'projects_query', 'description': 'فهرستِ پروژه‌ها + تعدادِ تسکِ باز/انجام‌شده.',
     'inputSchema': obj({'q': S('string'), 'status': S('string'), 'limit': S('integer')})},
    {'name': 'project_get', 'description': 'مشخصاتِ پروژه.', 'inputSchema': obj({'project': ANY}, ['project'])},
    {'name': 'project_save', 'description': 'ساخت/ویرایشِ پروژه. fields: name, domain, status, color, types, amount, contract_start, ...',
     'inputSchema': obj({'project': ANY, 'fields': S('object'), 'dry_run': S('boolean')}, ['fields'])},
    {'name': 'import_inspect', 'description': 'خواندنِ اکسل/CSV از بخشِ «فایل‌ها»ی پنل (نام یا id یا لینک) روی سرور → ردیف‌های فشرده.',
     'inputSchema': obj({'file': S('string'), 'sheet': S('string'), 'offset': S('integer'), 'max_rows': S('integer')}, ['file'])},
    {'name': 'import_tasks', 'description': 'ورودِ ردیف‌های تمیزشده به تسک + تشخیصِ تکراری (لینکِ صفحه/رپورتاژ یا عنوان+تاریخ). پیش‌فرض dry_run.',
     'inputSchema': obj({'rows': ARR(), 'defaults': S('object', 'مثلاً {"type":"رپورتاژ","status":"done"}'),
                         'dedupe': S('string', 'link|title_date|none'), 'on_duplicate': S('string', 'skip|update'),
                         'source': S('string', 'نامِ فایل (برای لاگ)'), 'dry_run': S('boolean')}, ['rows'])},
    {'name': 'stats', 'description': 'آمارِ سمتِ سرور. metric: count|hours|estimate|words|cost|review، by: assignee|project|type|status|month|week|none.',
     'inputSchema': obj({'metric': S('string'), 'by': S('string'), 'filter': FILTER,
                         'period': S('string', 'this_month|last_month|last_30|this_year'),
                         'month_by': S('string', 'done (پیش‌فرض) | report'), 'limit': S('integer')})},
    {'name': 'team_report', 'description': 'گزارشِ مدیریتیِ تیم برای یک روز/بازه (پیش‌فرض دیروز): هر فرد حضورغیاب + تسک‌های انجام‌شده (زمان/تخمین/کلمه/بازبینی/KPI) + کارهای باز، و هشدارهای مدیریتی (عقب‌افتاده، تایمرِ جامانده، بازبینیِ معطل، بی‌مسئول، …).',
     'inputSchema': obj({'from': S('string'), 'to': S('string'), 'people': ANY,
                         'tasks': S('boolean', 'فهرستِ تسک‌های هر فرد (پیش‌فرض true)'), 'attendance': S('boolean')})},
    {'name': 'project_health', 'description': 'خلاصهٔ وضعیتِ یک پروژه (باز/عقب‌افتاده/کارِ ماه‌ها/ساعت/مانده/آخرین گزارش/کلمات).',
     'inputSchema': obj({'project': ANY, 'months': S('integer')}, ['project'])},
    {'name': 'reports_query', 'description': 'فهرستِ گزارش‌های مشتری.', 'inputSchema': obj({'project': ANY, 'status': S('string'), 'limit': S('integer')})},
    {'name': 'report_get', 'description': 'جزئیاتِ گزارش. include: items, keywords, sections.',
     'inputSchema': obj({'id': S('integer'), 'include': ARR()}, ['id'])},
    {'name': 'report_create', 'description': 'ساختِ گزارش برای ماه («1403-07») یا from/to؛ add_tasks: done (پیش‌فرض) | all | none | [ids]. کلماتِ مهمِ پروژه با جایگاهِ خودکار می‌آیند (keywords=false: نه).',
     'inputSchema': obj({'project': ANY, 'month': S('string'), 'from': S('string'), 'to': S('string'), 'title': S('string'),
                         'description': S('string'), 'add_tasks': ANY, 'keywords': S('boolean'), 'dry_run': S('boolean')}, ['project'])},
    {'name': 'report_update', 'description': 'ویرایشِ گزارش: title, description, status (draft|final = لینکِ عمومی), add_tasks, remove_items, keywords[{id?,keyword,position,change,note,delete}] (دستی)، track_keywords (starred | [کلمه‌ها] از ردیابیِ رتبه، جایگاهِ خودکار)، sections[{id?,title,description,delete}].',
     'inputSchema': obj({'id': S('integer'), 'title': S('string'), 'description': S('string'), 'status': S('string'),
                         'is_public': S('boolean'), 'add_tasks': ARR(), 'remove_items': ARR(), 'keywords': ARR(),
                         'track_keywords': ANY, 'sections': ARR()}, ['id'])},
    {'name': 'tx_queue', 'description': 'صفِ تراکنش‌های بی‌تخصیص. group=true: یک ردیف برای هر طرفِ حساب (شبا/کارت/نام) با تعداد، جمع، سابقهٔ تخصیص و ids — کم‌مصرف‌تر.',
     'inputSchema': obj({'group': S('boolean'), 'limit': S('integer'), 'offset': S('integer'), 'bank': ANY, 'kind': S('string', 'in|out'),
                         'include_suggested': S('boolean')})},
    {'name': 'tx_suggest', 'description': 'پیشنهادِ پروژه/بابت/توضیح یا تفکیک (فقط پیشنهاد؛ تأیید با کاربر). items=[{id, project, categories, note, why} یا {id, splits:[{amount, project, category, note}], why} (splits روی تراکنشِ تفکیک‌شده = جایگزینیِ کلِ تفکیک)]؛ rules=[{q|party|bank|ids, kind, min, max, from, to, project, categories, note, why}] روی همهٔ بی‌تخصیص‌های منطبق. dry_run برای rules.',
     'inputSchema': obj({'items': ARR(), 'rules': ARR(), 'dry_run': S('boolean')})},
    {'name': 'tx_get', 'description': 'همه‌چیزِ یک تراکنش: شرحِ کامل، تخصیصِ ثبت‌شده، پیشنهادِ در انتظار، تاریخچه، و تراکنش‌های دیگرِ همان طرفِ حساب/پایانه با تخصیصشان.',
     'inputSchema': obj({'id': S('integer'), 'ids': ARR(), 'history': S('integer', 'تعدادِ سابقه، پیش‌فرض 10')})},
    {'name': 'tx_query', 'description': 'جستجوی تراکنش‌ها (project/categories/splits = ثبت‌شده؛ pending = پیشنهادِ تأییدنشده). split=true فقط تفکیک‌شده‌ها.',
     'inputSchema': obj({'q': S('string'), 'ids': ARR(), 'project': ANY, 'category': ANY, 'bank': ANY, 'from': S('string'), 'to': S('string'),
                         'kind': S('string', 'in|out'), 'unassigned': S('boolean'), 'split': S('boolean'), 'min': S('integer'), 'max': S('integer'),
                         'desc_len': S('integer'), 'limit': S('integer'), 'offset': S('integer')})},
    {'name': 'finance_stats', 'description': 'جمعِ واریز/برداشت/فاکتور — تفکیک‌آگاه. by: category|project|month|bank یا دوبعدی «category,month». فیلتر: from,to,project,category,bank,min_total.',
     'inputSchema': obj({'by': S('string'), 'from': S('string'), 'to': S('string'), 'project': ANY, 'category': ANY, 'bank': ANY,
                         'min_total': S('integer'), 'limit': S('integer')})},
    {'name': 'invoices_query', 'description': 'فاکتورها با ردیف‌ها (بابت، شرح، مبلغ) و ماندهٔ باز (FIFO). فیلتر: project/projects, from, to, open, q؛ lines=false فقط سرجمع.',
     'inputSchema': obj({'project': ANY, 'projects': ARR(), 'from': S('string'), 'to': S('string'), 'open': S('boolean'), 'q': S('string'),
                         'lines': S('boolean'), 'limit': S('integer'), 'offset': S('integer')})},
    {'name': 'receivables', 'description': 'طلب از پروژه‌ها: فاکتورشده، دریافتی، باز، تعداد و قدیمی‌ترین فاکتورِ باز، ماندهٔ گردش‌حساب. all=true با تسویه‌شده‌ها.',
     'inputSchema': obj({'project': ANY, 'projects': ARR(), 'all': S('boolean')})},
    {'name': 'tx_match', 'description': 'تطبیقِ یک واریز با فاکتورهای باز (پروژه‌ها از ورودی یا سابقهٔ همان طرفِ حساب) + splitsِ آماده برای tx_suggest.',
     'inputSchema': obj({'id': S('integer'), 'projects': ARR(), 'tolerance': S('number', 'نسبت، پیش‌فرض 0.01')}, ['id'])},
    {'name': 'salaries', 'description': 'ماندهٔ حقوقِ همکاران بدونِ colleague = همه؛ با colleague = ماه‌به‌ماه با فیش و پرداخت‌های هر ماه. month «1405-08» وضعیتِ همان ماه.',
     'inputSchema': obj({'colleague': ANY, 'month': S('string'), 'all': S('boolean', 'غیرفعال‌های تسویه‌شده هم'), 'limit': S('integer')})},
    {'name': 'payroll_save', 'description': 'ثبت/اصلاحِ فیشِ حقوق. rows=[{colleague, month «1405-08», items:[{title, amount}]}]؛ items کلِ فیش را جایگزین می‌کند (کسورات منفی). پیش‌فرض dry_run؛ با undo برمی‌گردد.',
     'inputSchema': obj({'rows': ARR(), 'dry_run': S('boolean', 'پیش‌فرض true')}, ['rows'])},
    {'name': 'project_account', 'description': 'حسابِ پروژه: فاکتور، دریافتی، هزینه، سود، طلب/پیش‌دریافت. بدونِ project = جدولِ همه (from/to)؛ با project = فاکتورها + گردشِ حساب.',
     'inputSchema': obj({'project': ANY, 'from': S('string'), 'to': S('string'), 'all': S('boolean'), 'limit': S('integer')})},
    {'name': 'finance_check', 'description': 'مغایرت‌های حسابداری: ماندهٔ بانک، تراکنشِ نامشخص، تفکیکِ ناقص، حقوقِ بیشتر/ثبت‌نشده/تکراری، پروژه، فاکتورِ بی‌پروژه.',
     'inputSchema': obj({'kind': S('string', 'bank|unassigned|splits|salary_over|salary_missing|salary_double|project_over|invoice_noproject'), 'limit': S('integer')})},
    {'name': 'finance_months', 'description': 'خلاصهٔ مالیِ ماه‌به‌ماه: فاکتور، دریافتی، حقوق، واریز، برداشت.',
     'inputSchema': obj({'months': S('integer')})},
    {'name': 'gsc_page', 'description': 'سرچ کنسولِ یک صفحه (url یا task): کلماتِ ۳ ماهِ اخیر با کلیک/ایمپرشن/CTR/جایگاه + جمعِ ۲۸ روز.',
     'inputSchema': obj({'url': S('string'), 'task': S('integer'), 'days': S('integer')})},
    {'name': 'gsc_project', 'description': 'تحلیلِ سرچ کنسولِ پروژه: افت، نزدیکِ صفحهٔ اول، CTR پایین، رقابتِ صفحه‌ها، اثرِ کارها و مقایسهٔ انواع.',
     'inputSchema': obj({'project': ANY, 'limit': S('integer')}, ['project'])},
    {'name': 'gsc_unseen', 'description': 'صفحه‌های منتشرشدهٔ وردپرس که ۹۰ روز هیچ نمایشی در گوگل نداشته‌اند. kind: post|page|product|category|product_cat، q.',
     'inputSchema': obj({'project': ANY, 'kind': S('string'), 'q': S('string'), 'offset': S('integer'), 'include_new': S('boolean')}, ['project'])},
    {'name': 'actions_list', 'description': 'لاگِ تغییراتِ MCP (دسته‌ها، قابلِ بازگردانی).', 'inputSchema': obj({'limit': S('integer')})},
    {'name': 'undo', 'description': 'بازگردانیِ یک دسته (batch). force=true حتی اگر بعداً دستی تغییر کرده.',
     'inputSchema': obj({'batch': S('integer'), 'force': S('boolean')}, ['batch'])},
]

INSTRUCTIONS = (
    'پنلِ مدیریتِ پروژه‌های سئو (فارسی، تاریخ شمسی). شروع: panel_info. پروژه/فرد/نوع را با نام یا دامنه بده — سرور خودش پیدا می‌کند. '
    'ردیفِ تسک: {id?, title, project, assignee, type, status(todo|doing|pending|done), planned, done, deadline (شمسی 1403/07/15 یا ISO), '
    'estimate («1:30»), report_month («1403-07»|none), description, checklist, needs_review, link (لینکِ صفحه/رپورتاژ), fields {برچسبِ فیلدِ نوع: مقدار}}. '
    'نوشتن‌ها: اول dry_run=true، خلاصه را به کاربر بگو، بعد اجرا. هر نوشتن یک batch دارد و با undo برمی‌گردد. '
    'کارها را گروهی بفرست (items/rows تا ۵۰۰)، نه یکی‌یکی. برای آمار از stats/project_health استفاده کن، نه دریافتِ همهٔ ردیف‌ها. گزارشِ روزانهٔ تیم/مدیریتی: team_report. '
    'اکسل: کاربر فایل را در «فایل‌ها»ی پنل آپلود می‌کند → import_inspect → ردیف‌های تمیز → import_tasks(dry_run) → import_tasks. '
    'رپورتاژ: type=رپورتاژ، status=done، done=تاریخِ انتشار، link=لینکِ رپورتاژ، fields: {انکر, لینک (لینکِ هدف؛ چندتا با خطِ جدید), رسانه, هزینه}. '
    'تراکنش‌ها: فقط پیشنهاد (tx_queue → tx_suggest)؛ ثبتِ مستقیم نداریم. صفِ بزرگ: tx_queue(group=true) و tx_suggest(rules). '
    'واریزِ چندفاکتوری: tx_match → tx_suggest با splits. گزارش: finance_stats (تفکیک‌آگاه)، invoices_query، receivables، finance_months. '
    'یک تراکنش با همهٔ جزئیات: tx_get. حساب‌ها: salaries (ماندهٔ حقوق)، payroll_save (فیشِ حقوق)، project_account (حسابِ پروژه)، finance_check (مغایرت‌ها — اول این را ببین).'
)


# ───────────── ابزارهای عمومی ─────────────
def panel_info(gate, a):
    from colleagues.models import Colleague
    from finance.models import Category
    from projects.models import Project
    from tasks.models import ReportPeriod, TaskTypeDef
    types = []
    for td in TaskTypeDef.objects.filter(is_active=True).prefetch_related('fields').order_by('order'):
        types.append([td.id, td.name, [f'{f.label}:{f.kind}' for f in td.fields.all()] or None])
    rp = [f'{p.year}-{p.month:02d}' for p in ReportPeriod.objects.order_by('-year', '-month')[:8]]
    return {
        'today': jd(__import__('datetime').date.today()),
        'types': table(['id', 'name', 'fields'], types),
        'projects': table(['id', 'name', 'domain'], [[p.id, p.name, p.domain or None] for p in
                                                       Project.objects.filter(personal_owner__isnull=True, status='active').order_by('name')]),
        'people': table(['id', 'name'], [[c.id, c.full_name] for c in Colleague.objects.filter(status='active')]),
        'categories': table(['id', 'name'], [[c.id, c.name] for c in Category.objects.all()]),
        'report_months': rp, 'months': MONTHS,
    }


def find(gate, a):
    from django.db.models import Q
    from colleagues.models import Colleague
    from projects.models import Project
    from reports.models import Report
    from tasks.models import Task
    q, kind, out = str(a.get('q') or '').strip(), a.get('kind'), {}
    if not q:
        raise ToolError('q لازم است')
    if kind in (None, 'project'):
        out['projects'] = [[p.id, p.name, p.domain or None] for p in
                           Project.objects.filter(Q(name__icontains=q) | Q(domain__icontains=q))[:10]]
    if kind in (None, 'colleague'):
        out['people'] = [[c.id, c.full_name] for c in Colleague.objects.filter(full_name__icontains=q)[:10]]
    if kind in (None, 'task'):
        out['tasks'] = [[t.id, t.title, t.project.name if t.project_id else None, t.status, jd(t.done_date or t.planned_date)]
                        for t in Task.objects.filter(title__icontains=q).select_related('project').order_by('-id')[:15]]
    if kind in (None, 'report'):
        out['reports'] = [[r.id, r.title, r.project.name] for r in Report.objects.filter(title__icontains=q).select_related('project')[:10]]
    if not any(out.values()):
        try:
            pid = Resolver().get('project', q)
            out['projects'] = [[pid, Resolver().name('project', pid), None]]
        except ToolError as e:
            return {'none': str(e)}
    return {k: v for k, v in out.items() if v}


def gsc_page(gate, a):
    from gsc.analysis import briefs_for, page_brief
    from tasks.models import Task
    if a.get('task'):
        t = Task.all_objects.filter(organization=gate.organization, pk=a['task']).select_related('type_def').prefetch_related('type_def__fields').first()
        if not t:
            raise ToolError('تسک پیدا نشد')
        out = briefs_for(gate.organization, '', t)
    elif a.get('url'):
        b = page_brief(gate.organization, a['url'], days=int(a.get('days') or 90))
        out = [b] if b else []
    else:
        raise ToolError('url یا task لازم است')
    return out or {'none': 'برای این صفحه داده‌ای در سرچ کنسول نیست (سایت وصل نیست یا هنوز همگام نشده)'}


def gsc_project(gate, a):
    from gsc.analysis import project_brief
    from projects.models import Project
    p = Project.objects.get(pk=Resolver().get('project', a['project']))
    return project_brief(p, int(a.get('limit') or 10)) or {'none': 'این پروژه به سرچ کنسول وصل نیست یا هنوز همگام نشده'}


def gsc_unseen(gate, a):
    from gsc.analysis import unseen_pages
    from projects.models import Project
    p = Project.objects.get(pk=Resolver().get('project', a['project']))
    r = unseen_pages(p, kind=a.get('kind') or '', q=a.get('q') or '', include_new=bool(a.get('include_new')),
                     offset=int(a.get('offset') or 0), limit=50)
    return {'total': r['total'], **table(['url', 'title', 'kind', 'published', 'indexed'],
                                         [[x['url'], x['title'], x['kind'], x['published'],
                                           (x['index']['indexed'] if x['index'] else None)] for x in r['rows']]),
            'next_offset': r.get('offset', 0) + 50 if r['total'] > r.get('offset', 0) + 50 else None}


def actions_list(gate, a):
    from mcpgate.models import MCPBatch
    rows = [[b.id, jd(b.created_at), b.created_at.strftime('%H:%M'), b.tool, b.summary, b.counts or None,
             bool(b.undone_at)] for b in MCPBatch.objects.filter(organization=gate.organization)[:int(a.get('limit') or 15)]]
    return table(['batch', 'date', 'time', 'tool', 'summary', 'counts', 'undone'], rows)


def undo(gate, a):
    from mcpgate import journal
    from mcpgate.models import MCPBatch
    from mcpgate.panel.ctx import fake_request
    b = MCPBatch.objects.filter(organization=gate.organization, pk=a.get('batch')).first()
    if not b:
        raise ToolError('دسته پیدا نشد')
    return journal.undo(b, fake_request(gate).user, force=bool(a.get('force')))


HANDLERS = {
    'panel_info': panel_info, 'find': find, 'gsc_page': gsc_page, 'gsc_project': gsc_project, 'gsc_unseen': gsc_unseen, 'actions_list': actions_list, 'undo': undo,
    'tasks_query': T.tasks_query, 'task_get': T.task_get, 'tasks_save': T.tasks_save,
    'tasks_update_where': T.tasks_update_where, 'tasks_delete': T.tasks_delete, 'tasks_restore': T.tasks_restore,
    'task_comment': T.task_comment, 'task_review': T.task_review,
    'projects_query': T.projects_query, 'project_get': T.project_get, 'project_save': T.project_save,
    'import_inspect': I.import_inspect, 'import_tasks': I.import_tasks,
    'stats': RP.stats, 'project_health': RP.project_health, 'team_report': RP.team_report,
    'reports_query': RP.reports_query, 'report_get': RP.report_get, 'report_create': RP.report_create,
    'report_update': RP.report_update,
    'tx_queue': F.tx_queue, 'tx_suggest': F.tx_suggest, 'tx_query': F.tx_query, 'tx_get': F.tx_get, 'finance_stats': F.finance_stats,
    'invoices_query': F.invoices_query, 'receivables': F.receivables, 'tx_match': F.tx_match,
    'salaries': F.salaries, 'payroll_save': F.payroll_save, 'project_account': F.project_account, 'finance_check': F.finance_check,
    'finance_months': F.finance_months,
}


def run(gate, name, args, log):
    fn = HANDLERS.get(name)
    if not fn:
        raise ToolError(f'ابزارِ ناشناخته: {name}')
    log['site'] = 'panel'
    from accounts.tenancy import clear_current_org, set_current_org
    set_current_org(gate.organization)
    try:
        return fn(gate, args or {})
    finally:
        clear_current_org()
