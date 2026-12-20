"""هشدارهای مدیریتیِ داشبورد — منبعِ واحد (داشبورد + گزارشِ MCP از همین می‌خوانند).

دو سطح:
- **تیم** (مالک/`manage_people`/کسی که زیرمجموعه دارد — `colleagues.access.attendance_visible_ids`): همهٔ کارِ تیم در
  پروژه‌های قابل‌دیدن، به‌اضافهٔ هشدارهای افراد (بی‌کار امروز) و پروژه‌ها (بدونِ برنامه).
- **خودم** (بقیه): فقط تسک‌های خودِ فرد، جزئی‌تر (سررسیدِ امروز، تخمینِ ردشده، …).

خروجی: فهرستِ «جعبه» — هر جعبه `{key, title, tone, hint, total, items:[{title, meta, task_id|url}]}`؛
فقط جعبه‌های غیرخالی. کارِ پروژهٔ شخصی هیچ‌جا حساب نمی‌شود (خصوصی است).
"""
from datetime import date, timedelta

from django.db.models import F, Q
from django.utils import timezone

from tasks.models import Task

MAX_ITEMS = 100     # سقفِ آیتمِ هر جعبه (نمایش ۵تا + «مشاهدهٔ همه»)
OVERDUE_DAYS = 3
TIMER_HOURS = 4
REVIEW_HOURS = 24
STALL_DAYS = 5

OPEN = [Task.TODO, Task.DOING]


def _task_item(t, meta, team):
    who = t.assignee.full_name if (team and t.assignee_id) else ''
    proj = t.project.name if t.project_id else ''
    return {'title': t.title, 'task_id': t.id,
            'meta': ' · '.join(x for x in (meta, who, proj) if x)}


def _box(key, title, tone, hint, qs, meta_fn, team, order):
    total = qs.count()
    if not total:
        return None
    rows = qs.select_related('assignee', 'project').order_by(*order)[:MAX_ITEMS]
    return {'key': key, 'title': title, 'tone': tone, 'hint': hint, 'total': total,
            'items': [_task_item(t, meta_fn(t), team) for t in rows]}


def _days(d, today):
    return (today - d).days if d else 0


def management_boxes(request, task_qs, team=None, today=None):
    """جعبه‌های هشدار برای کاربرِ جاری. `task_qs` = تسک‌های قابل‌دیدن (از قبل به
    `accessible_project_ids` محدود). `team=None` یعنی خودکار از نقشِ کاربر."""
    from colleagues.access import attendance_visible_ids
    from tasks.queries import reviewable_q

    today = today or date.today()
    now = timezone.now()
    if team is None:     # تیم = مالک/`manage_people` یا کسی که زیرمجموعه دارد
        vis = attendance_visible_ids(request)
        team = vis is None or len(vis) > 1
    me = getattr(request.user, 'colleague', None)

    base = task_qs.filter(project__personal_owner__isnull=True)
    if not team:
        if not me:
            return []
        base = base.filter(assignee=me)
    else:
        ids = attendance_visible_ids(request)
        if ids is not None:      # سرپرستِ scoped: تیمِ خودش (+ تسک‌های بی‌مسئولِ پروژه‌هایش)
            base = base.filter(Q(assignee_id__in=ids) | Q(assignee__isnull=True))

    fa = lambda n: str(n)  # noqa: E731 — ارقام لاتین (قاعدهٔ نمایشِ پروژه)
    boxes = [
        _box('overdue', 'عقب‌افتادهٔ طولانی', 'bad',
             f'بیش از {OVERDUE_DAYS} روز از تاریخِ برنامه گذشته',
             base.filter(status__in=OPEN, planned_date__lte=today - timedelta(days=OVERDUE_DAYS)),
             lambda t: f'{fa(_days(t.planned_date, today))} روز عقب', team, ['planned_date', 'id']),
        _box('timer', 'تایمرِ روشنِ طولانی', 'bad',
             f'تایمر بیش از {TIMER_HOURS} ساعت روشن مانده (احتمالاً یادش رفته خاموش کند)',
             base.filter(timer_started_at__lte=now - timedelta(hours=TIMER_HOURS)),
             lambda t: f'{fa(int((now - t.timer_started_at).total_seconds() // 3600))} ساعت روشن',
             team, ['timer_started_at']),
    ]
    if team:
        boxes += [
            _box('review', 'بازبینیِ معطل', 'warn', f'بیش از {REVIEW_HOURS} ساعت منتظرِ بازبینی',
                 base.filter(status__in=[Task.DONE, Task.PENDING], review_status=Task.UNREVIEWED,
                             updated_at__lte=now - timedelta(hours=REVIEW_HOURS)).filter(reviewable_q(request)),
                 lambda t: f'{fa(max((now - t.updated_at).days, 1))} روز منتظر', team, ['updated_at']),
            _box('no_assignee', 'تسکِ بی‌مسئول', 'warn', 'کارِ باز که به کسی سپرده نشده',
                 base.filter(status__in=OPEN, assignee__isnull=True),
                 lambda t: t.planned_date and 'برنامه دارد' or 'بی‌تاریخ', team, ['planned_date', 'id']),
        ]
    else:
        boxes.append(_box('due_today', 'سررسیدِ امروز', 'info', 'کارهای برنامه‌ریزی‌شدهٔ امروزت',
                          base.filter(status__in=OPEN, planned_date=today),
                          lambda t: 'در حال انجام' if t.status == Task.DOING else '', team, ['-stars', 'id']))
    boxes += [
        _box('no_date', 'تسکِ بی‌تاریخ', 'warn', 'کارِ باز بدونِ تاریخِ برنامه — در گزارش‌ها دیده نمی‌شود',
             base.filter(status__in=OPEN, planned_date__isnull=True), lambda t: '', team, ['-created_at']),
        _box('stalled', 'در حال انجامِ بی‌حرکت', 'warn', f'«در حال انجام» ولی {STALL_DAYS} روز بدونِ تغییر',
             base.filter(status=Task.DOING, updated_at__lte=now - timedelta(days=STALL_DAYS)),
             lambda t: f'{fa((now - t.updated_at).days)} روز بی‌تغییر', team, ['updated_at']),
        _box('no_time', 'انجام‌شده بدونِ زمان', 'info', 'در ۷ روزِ اخیر تمام شده ولی تایمر نخورده',
             base.filter(status__in=[Task.DONE, Task.PENDING], done_date__gte=today - timedelta(days=6),
                         spent_minutes=0),
             lambda t: '', team, ['-done_date', '-id']),
        _box('over_estimate', 'بیشتر از تخمین', 'info', 'زمانِ صرف‌شده بیش از ۱٫۵ برابرِ تخمین',
             base.filter(Q(status__in=OPEN) | Q(done_date__gte=today - timedelta(days=6)),
                         estimate_minutes__gt=0, spent_minutes__gt=F('estimate_minutes') * 3 / 2),
             lambda t: f'{t.spent_minutes} از {t.estimate_minutes} دقیقه', team, ['-spent_minutes']),
    ]
    boxes = [b for b in boxes if b]
    if team:
        boxes += [b for b in (_idle_people_box(request, today), _no_plan_box(request, task_qs, today)) if b]
    return boxes


def _idle_people_box(request, today):
    """افرادِ دارای دسترسی که امروز هیچ کاری ندارند (نه برنامهٔ امروز، نه در حال انجام، نه انجام‌شده)."""
    from colleagues.access import attendance_visible_ids
    from colleagues.models import Colleague
    qs = Colleague.objects.filter(status=Colleague.ACTIVE, user__isnull=False)
    ids = attendance_visible_ids(request)
    if ids is not None:
        qs = qs.filter(id__in=ids)
    me = getattr(request.user, 'colleague', None)
    if me:
        qs = qs.exclude(id=me.id)
    busy = set(Task.objects.filter(
        Q(planned_date=today) | Q(status=Task.DOING) | Q(done_date=today),
        project__personal_owner__isnull=True, assignee_id__in=qs.values('id'),
    ).values_list('assignee_id', flat=True))
    idle = [c for c in qs.order_by('full_name') if c.id not in busy]
    if not idle:
        return None
    return {'key': 'idle', 'title': 'بدونِ کار برای امروز', 'tone': 'warn',
            'hint': 'نه تسکِ امروز دارد، نه در حال انجام، نه انجام‌شده', 'total': len(idle),
            'items': [{'title': c.full_name, 'url': c.get_absolute_url(), 'meta': ''} for c in idle]}


def _no_plan_box(request, task_qs, today):
    """پروژه‌های فعالی که ۷ روزِ آینده/اخیر هیچ تسکی ندارند."""
    from projects.access import accessible_project_ids
    from projects.models import Project
    ids = accessible_project_ids(request)
    qs = Project.objects.filter(status=Project.ACTIVE, personal_owner__isnull=True)
    if ids is not None:
        qs = qs.filter(id__in=ids)
    rng = (today - timedelta(days=7), today + timedelta(days=7))
    busy = set(task_qs.filter(Q(planned_date__range=rng) | Q(done_date__range=rng))
               .values_list('project_id', flat=True))
    idle = [p for p in qs.order_by('name') if p.id not in busy]
    if not idle:
        return None
    return {'key': 'no_plan', 'title': 'پروژهٔ بدونِ برنامه', 'tone': 'info',
            'hint': 'پروژهٔ فعال که یک هفتهٔ قبل و بعد هیچ تسکی ندارد', 'total': len(idle),
            'items': [{'title': p.name, 'url': p.get_absolute_url(), 'meta': ''} for p in idle]}
