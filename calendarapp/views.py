"""ویوهای تقویم — رندر اولیه سمت سرور، سپس ناوبری ماه با AJAX."""
from collections import defaultdict
from datetime import date

import jdatetime
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import JsonResponse
from django.views.generic import TemplateView

from colleagues.models import Colleague
from core.models import Holiday
from core.jalali import format_jalali
from tasks.recurrence import numbered, series_members
from projects.access import accessible_project_ids
from projects.models import Project
from tasks.models import Task, TaskTypeDef

from types import SimpleNamespace

from tasks.recurrence import occurrence_label
from .calendar_logic import build_month, month_bounds_gregorian, month_title


def _filtered_tasks(request, start=None, end=None):
    # تقویم پیش‌نماهای تکرار را هم نشان می‌دهد (کم‌رنگ)
    qs = Task.objects.with_placeholders().select_related('project', 'assignee', 'type_def')
    if start:
        qs = qs.filter(planned_date__range=(start, end))
    ids = accessible_project_ids(request)
    if ids is not None:
        qs = qs.filter(project_id__in=ids)
    m = getattr(request, 'membership', None)
    if m and not m.can('view_other_tasks'):
        colleague = getattr(request.user, 'colleague', None)
        qs = qs.filter(assignee_id=colleague.id if colleague else -1)
    if request.GET.get('project'):
        qs = qs.filter(project_id=request.GET['project'])
    if request.GET.get('assignee'):
        qs = qs.filter(assignee_id=request.GET['assignee'])
    if request.GET.get('type_def'):
        qs = qs.filter(type_def_id=request.GET['type_def'])
    elif request.GET.get('type'):  # سازگاری با لینک‌های قدیمی
        qs = qs.filter(task_type=request.GET['type'])
    if request.GET.get('status'):
        qs = qs.filter(status=request.GET['status'])
    return qs


def _undated_tasks(request):
    """تسک‌های بدونِ تاریخِ برنامه (ایده‌ها) — همان فیلتر/گیتِ دسترسیِ تقویم. انجام‌شده‌ها نه."""
    qs = (Task.objects.select_related('project', 'assignee', 'type_def')
          .filter(planned_date__isnull=True).exclude(status=Task.DONE))
    ids = accessible_project_ids(request)
    if ids is not None:
        qs = qs.filter(project_id__in=ids)
    m = getattr(request, 'membership', None)
    if m and not m.can('view_other_tasks'):
        colleague = getattr(request.user, 'colleague', None)
        qs = qs.filter(assignee_id=colleague.id if colleague else -1)
    if request.GET.get('project'):
        qs = qs.filter(project_id=request.GET['project'])
    if request.GET.get('assignee'):
        qs = qs.filter(assignee_id=request.GET['assignee'])
    if request.GET.get('type_def'):
        qs = qs.filter(type_def_id=request.GET['type_def'])
    return [t.to_dict() for t in numbered(qs.order_by('board_order', '-id')[:300])]


def _tasks_by_date(qs):
    grouped = defaultdict(list)
    for t in numbered(qs):
        grouped[t.planned_date].append(t.to_dict())
    # انجام‌شده‌ها ته سلول (طوسی)، بقیه بر اساس ساعت
    for day in grouped.values():
        day.sort(key=lambda d: (d['done'], d['time']))
    return grouped


def _holiday_map(start, end):
    return {h.date: h.title for h in Holiday.objects.filter(is_off=True, date__range=(start, end))}


def _virtual_recurrence(request, start, end):
    from datetime import timedelta
    from django.db.models import Q
    from tasks.models import RecurrenceRule
    out = defaultdict(list)
    visible = _filtered_tasks(request)
    rules = RecurrenceRule.objects.filter(
        active=True, start_date__lte=end, pk__in=visible.order_by().values('recurrence_id')
    ).filter(Q(end_date__isnull=True) | Q(end_date__gte=start))
    rules = {r.pk: r for r in rules}
    if not rules:
        return out
    # Only use the latest occurrence if it is visible under the same filters as real tasks.
    latest, counts = {}, defaultdict(int)
    for rid, pk in series_members().filter(recurrence_id__in=rules).order_by('id').values_list('recurrence_id', 'pk'):
        latest[rid] = pk
        counts[rid] += 1
    reps = dict(visible.filter(recurrence_id__in=rules).exclude(status='done').order_by('-id').values_list('recurrence_id', 'id'))
    holidays = set(Holiday.objects.filter(is_off=True, date__lte=end).values_list('date', flat=True))
    for tmpl in visible.filter(pk__in=latest.values()):
        rule = rules[tmpl.recurrence_id]
        rep = reps.get(rule.pk, tmpl.pk)
        d, n = tmpl.planned_date, counts[rule.pk]
        while d and d < end and (not rule.count or n < rule.count):
            nxt = rule.raw_next_date(d)
            if nxt <= d:
                break
            if rule.skip_holidays:
                for _ in range(14):
                    if rule._jwd(nxt) != 6 and nxt not in holidays:
                        break
                    nxt += timedelta(days=1)
            d, n = nxt, n + 1
            if d > end or (rule.end_date and d > rule.end_date):
                break
            if d >= start:
                vd = tmpl.to_dict()
                vd.update(id=None, virtual=True, is_placeholder=True, done=False,
                          title=f'{tmpl.title} {occurrence_label(SimpleNamespace(occurrence=n, planned_date=d))}', planned_date_iso=d.isoformat(),
                          planned_date_fa=format_jalali(d), overdue=False, series_task_id=rep)
                out[d].append(vd)
    return out


def _merge_virtual(request, tbd, start, end):
    """رخدادهای مجازی تکرار را ته سلولِ هر روز اضافه می‌کند."""
    for d, items in _virtual_recurrence(request, start, end).items():
        tbd.setdefault(d, []).extend(items)
    return tbd


def _resolve_ym(request):
    today = jdatetime.date.today()
    try:
        jyear = int(request.GET.get('year', today.year))
        jmonth = int(request.GET.get('month', today.month))
    except (ValueError, TypeError):
        jyear, jmonth = today.year, today.month
    return jyear, jmonth


def calendar_base_context(request):
    """context مشترکِ پارشالِ `calendarapp/_calendar.html` (ماه/سال + فیلترها).
    هم `CalendarView` هم **فضای شخصی** از همین می‌خوانند (دوبار کد نزن). سلول‌ها SSR
    نمی‌شوند؛ `calendar.js` موقعِ mount از `calendar_api` می‌گیردشان."""
    from core.jalali import MONTH_NAMES
    jyear, jmonth = _resolve_ym(request)
    ids = accessible_project_ids(request)
    visible = Project.objects.filter(id__in=ids) if ids is not None else Project.objects.all()
    return {
        'jyear': jyear,
        'jmonth': jmonth,
        'months': list(enumerate(MONTH_NAMES, 1)),   # [(1,'فروردین'),…]
        'years': list(range(jyear - 3, jyear + 4)),   # بازهٔ انتخابِ سال
        'projects': visible.filter(status=Project.ACTIVE),
        'colleagues': Colleague.task_manager_qs(),  # غیرفعال‌شده‌های تسک‌منیجر حذف
        'task_types': TaskTypeDef.objects.filter(is_active=True),
    }


class CalendarView(LoginRequiredMixin, TemplateView):
    template_name = 'calendarapp/index.html'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx.update(calendar_base_context(self.request))
        ctx['cal_initial'] = initial_month(self.request)
        ctx['page_title'] = 'تقویم'
        return ctx


def initial_month(request, assignee=None, undated=False):
    """دادهٔ ماهِ اولِ تقویم داخلِ HTML (همان خروجیِ `calendar_api`) تا `calendar.js` بدونِ درخواستِ
    دوم فوراً رسم کند. `q` = پارامترهایی که این داده با آن‌ها ساخته شده (JS فقط وقتی برابر بود استفاده می‌کند)."""
    import copy
    from django.http import QueryDict
    jyear, jmonth = _resolve_ym(request)
    q = QueryDict(mutable=True)
    q['year'], q['month'] = str(jyear), str(jmonth)
    if assignee:
        q['assignee'] = str(assignee)
    if undated:
        q['undated'] = '1'
    r = copy.copy(request)
    r.GET = q
    return {'q': q.dict(), 'data': _month_data(r)}


@login_required
def calendar_api(request):
    """داده‌ی ماه برای ناوبری AJAX. GET ?year=&month=&project=&assignee=&type_def="""
    return JsonResponse(_month_data(request))


def _month_data(request):
    jyear, jmonth = _resolve_ym(request)
    start, end = month_bounds_gregorian(jyear, jmonth)
    qs = _filtered_tasks(request, start, end)
    cells = build_month(jyear, jmonth, _merge_virtual(request, _tasks_by_date(qs), start, end), _holiday_map(start, end))
    resp = {'year': jyear, 'month': jmonth, 'title': month_title(jyear, jmonth), 'days': cells}
    if request.GET.get('undated'):
        resp['undated'] = _undated_tasks(request)
    return resp


@login_required
def calendar_quick_add(request):
    """ثبتِ سریعِ تسکِ بدونِ تاریخ از پنلِ «تسک‌های بدون تاریخ».
    POST {title, project?, assignee?, personal?} → {ok, id, task}.
    - `personal=1` → تسکِ شخصی (پروژهٔ شخصی، فقط adminِ فضای شخصی).
    - وگرنه `project` لازم است (در دسترسِ کاربر)؛ مسئول = `assignee`(اگر edit_task) وگرنه خودِ کاربر."""
    import json

    from tasks import history as taskhistory
    try:
        d = json.loads(request.body or '{}')
    except json.JSONDecodeError:
        d = {}
    title = (d.get('title') or '').strip()
    if not title:
        return JsonResponse({'detail': 'عنوان لازم است'}, status=400)

    if d.get('personal'):
        from personal.api import _create_personal_task
        t, err = _create_personal_task(request, title)
        if err:
            return JsonResponse({'detail': err}, status=400)
        return JsonResponse({'ok': True, 'id': t.id, 'task': t.to_dict()})

    my_c = getattr(request.user, 'colleague', None)
    m = getattr(request, 'membership', None)
    if not my_c:
        return JsonResponse({'detail': 'پروفایلِ همکار نداری'}, status=403)
    project_id = d.get('project')
    if not project_id:
        return JsonResponse({'detail': 'پروژه لازم است', 'need_project': True}, status=400)
    ids = accessible_project_ids(request)
    if ids is not None and int(project_id) not in ids:
        return JsonResponse({'detail': 'به این پروژه دسترسی نداری'}, status=403)
    # مسئول: فقط با edit_task می‌توان به دیگران داد، وگرنه خودِ کاربر
    assignee_id = d.get('assignee') or my_c.id
    if not (m and m.can('edit_task')):
        assignee_id = my_c.id
    gen = (TaskTypeDef.objects.filter(is_active=True, builtin_key='other').first()
           or TaskTypeDef.objects.filter(is_active=True).first())
    t = Task(created_by=request.user, project_id=project_id, assignee_id=assignee_id,
             type_def=gen, task_type=(gen.builtin_key if gen else Task.OTHER) or Task.OTHER,
             title=title[:255], planned_date=None)
    t.save()
    taskhistory.record(t, taskhistory.TaskHistory.CREATED, request.user)
    return JsonResponse({'ok': True, 'id': t.id, 'task': t.to_dict()})


@login_required
def picker_api(request):
    """شبکه‌ی ماه فقط با پرچم تعطیلی/امروز — برای دیت‌پیکر فیلدهای تاریخ."""
    jyear, jmonth = _resolve_ym(request)
    start, end = month_bounds_gregorian(jyear, jmonth)
    cells = build_month(jyear, jmonth, {}, _holiday_map(start, end))
    days = [{
        'jday_fa': c['jday_fa'], 'jdate': c['jdate'], 'gdate': c['gdate'],
        'dim': c['dim'], 'is_today': c['is_today'], 'is_holiday': c['is_holiday'],
        'holiday_title': c['holiday_title'],
    } for c in cells]
    return JsonResponse({'year': jyear, 'month': jmonth, 'title': month_title(jyear, jmonth), 'days': days})


@login_required
def day_api(request):
    """تسک‌های یک روز — برای پیش‌نمایشِ سلولِ تقویم روی هاورِ دیت‌پیکر.
    GET ?date=<میلادیِ ISO یا شمسیِ «۱۴۰۵/۰۶/۰۱»> → {date, tasks:[to_dict,...]}"""
    from core.jalali import parse_jalali
    raw = (request.GET.get('date') or '').strip()
    try:
        d = date.fromisoformat(raw) if '-' in raw else parse_jalali(raw)
    except (ValueError, TypeError):
        return JsonResponse({'tasks': []})
    qs = _filtered_tasks(request, d, d)
    tasks = [t.to_dict() for t in numbered(qs)]
    tasks.sort(key=lambda x: (x['done'], x['time']))
    return JsonResponse({'date': d.isoformat(), 'tasks': tasks})


@login_required
def workload_api(request):
    """بار کاری یک همکار در یک ماه — برای انتخابگر تاریخ داخل مودال تسک.
    GET ?assignee=&year=&month=  →  {date: count}"""
    jyear, jmonth = _resolve_ym(request)
    start, end = month_bounds_gregorian(jyear, jmonth)
    qs = Task.objects.filter(planned_date__range=(start, end))
    if request.GET.get('assignee'):
        qs = qs.filter(assignee_id=request.GET['assignee'])
    counts = defaultdict(int)
    for d in qs.values_list('planned_date', flat=True):
        counts[d.isoformat()] += 1
    return JsonResponse({'workload': counts, 'total': sum(counts.values())})
