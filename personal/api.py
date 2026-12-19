"""API‌های JSON فضای شخصی — همه با `member_only`.

تسک‌های شخصی همان `tasks.Task`اند؛ ساخت/جابه‌جایی اینجا (با دیفالت‌های شخصی که
سرورساید تحمیل می‌شوند)، ولی done/حذف/تغییرِ تاریخ/تایمر/ویرایش از همان `tasks/api.py`
(reuse، بدونِ منطقِ موازی — دسترسی هم چون پروژهٔ شخصی فقط برای خودِ admin است امن می‌ماند).
عادت/هدف مدلِ اختصاصیِ همین اپ‌اند و کاملاً اینجا مدیریت می‌شوند.
"""
import json

from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods

from datetime import date as _date

from core.jalali import parse_jalali, to_en_digits

from .access import member_only
from .models import Goal, Habit, HabitLog

PERSONAL_TYPE_NAME = 'شخصی'


def personal_context(request):
    """(همکارِ کاربر، پروژهٔ شخصیِ او، نوعِ تسکِ «شخصی») — منبعِ واحدِ دیفالت‌های شخصی."""
    from projects.models import Project
    from tasks.models import TaskTypeDef
    me = getattr(request.user, 'colleague', None)
    pproject = Project.objects.filter(personal_owner=me).first() if me else None
    ptype = TaskTypeDef.objects.filter(name=PERSONAL_TYPE_NAME).first()
    return me, pproject, ptype


def _personal_qs(request):
    from tasks.models import Task
    me, pproject, ptype = personal_context(request)
    if not (me and pproject and ptype):
        return Task.objects.none()
    return Task.objects.filter(project=pproject, assignee=me, type_def=ptype)


def _body(request):
    try:
        return json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return {}


def _pdate(value):
    """تاریخِ ورودی را به میلادی برمی‌گرداند. دو منبع دارد:
    - دیت‌پیکرِ inline → شمسی «۱۴۰۵/۰۶/۰۲» (سالِ ~۱۴۰۰).
    - شبکهٔ هفته (درگ/کوییک‌ادد/«» بعد») → ISOِ میلادی «2026-09-05» (سالِ >۱۵۰۰).
    سالِ چهاررقمیِ بزرگ‌تر از ۱۵۰۰ = میلادی است (نه شمسی) و مستقیم خوانده می‌شود؛
    وگرنه شمسی فرض و با parse_jalali تبدیل می‌شود. (باگِ قبلی: ISO میلادی را شمسی
    می‌خواند و تاریخ را ۶۰۰ سال به آینده می‌بُرد.)"""
    if not value:
        return None
    try:
        s = to_en_digits(str(value).strip()).replace('-', '/')
        parts = s.split('/')
        if len(parts) == 3 and int(parts[0]) > 1500:
            return _date(int(parts[0]), int(parts[1]), int(parts[2]))
        return parse_jalali(value)
    except (ValueError, TypeError):
        return None


# ── تسک‌های شخصی (Task با نوعِ «شخصی») ───────────────────────────────────
def _create_personal_task(request, title):
    """ساختِ یک تسکِ شخصیِ بی‌تاریخ (ایدهٔ اینباکس). خطا→(None, پیام)."""
    from tasks import history as taskhistory
    from tasks.models import Task
    me, pproject, ptype = personal_context(request)
    if not (me and pproject):
        return None, 'پروفایل یا پروژهٔ شخصی یافت نشد'
    if not ptype:
        return None, f'اول نوعِ تسکِ «{PERSONAL_TYPE_NAME}» را در تنظیمات بساز'
    title = (title or '').strip()
    if not title:
        return None, 'عنوان لازم است'
    t = Task(created_by=request.user, project=pproject, assignee=me, type_def=ptype,
             task_type=ptype.builtin_key or Task.OTHER, title=title[:255], planned_date=None)
    t.save()
    taskhistory.record(t, taskhistory.TaskHistory.CREATED, request.user)
    return t, None


@member_only
@require_http_methods(['POST'])
def ptask_add(request):
    """ثبتِ سریعِ اینباکس — بدونِ تاریخ (ایده)؛ دیفالت‌ها سرورساید تحمیل می‌شوند."""
    t, err = _create_personal_task(request, _body(request).get('title'))
    if err:
        return JsonResponse({'detail': err}, status=400)
    return JsonResponse({'id': t.id, 'title': t.title})


@member_only
@require_http_methods(['PATCH'])
def task_goal(request, pk):
    """وصل/قطعِ یک تسکِ شخصی به یک هدف ({goal: id} یا {goal: null})."""
    from .models import Goal, GoalLink
    task = get_object_or_404(_personal_qs(request), pk=pk)
    gid = _body(request).get('goal')
    GoalLink.objects.filter(task=task).delete()
    if gid:
        g = get_object_or_404(Goal, pk=gid, user=request.user)
        nxt = (GoalLink.objects.filter(goal=g).count())
        GoalLink.objects.create(goal=g, task=task, order=nxt)
        return JsonResponse({'ok': True, 'goal': g.id, 'color': g.color})
    return JsonResponse({'ok': True, 'goal': None})


def _ensure_plan(task, d, user):
    """رکوردِ DailyPlan برای (تسک، روز) را تضمین کن (idempotent)."""
    from .models import DailyPlan
    DailyPlan.objects.get_or_create(task=task, date=d, defaults={'user': user})


@member_only
@require_http_methods(['PATCH'])
def ptask_plan(request, pk):
    """تعیینِ تاریخِ برنامهٔ یک تسکِ شخصی (از اینباکسِ inline) + ثبتِ تاریخچهٔ روز."""
    task = get_object_or_404(_personal_qs(request), pk=pk)
    d = _pdate(_body(request).get('date'))
    task.planned_date = d
    task.save(update_fields=['planned_date', 'updated_at'])
    if d:
        _ensure_plan(task, d, request.user)
    from core.jalali import format_jalali
    return JsonResponse({'ok': True, 'planned_date': d.isoformat() if d else None,
                         'planned_jalali': format_jalali(d) if d else ''})


@member_only
@require_http_methods(['POST'])
def ptask_move(request, pk):
    """انتقال به فردا — تاریخچهٔ روزِ فعلی حفظ می‌شود (رکوردِ DailyPlanِ روزِ قبل می‌ماند)."""
    from datetime import date, timedelta
    task = get_object_or_404(_personal_qs(request), pk=pk)
    cur = task.planned_date or date.today()
    _ensure_plan(task, cur, request.user)          # روزِ فعلی در تاریخچه بماند
    nxt = cur + timedelta(days=1)
    task.planned_date = nxt
    task.save(update_fields=['planned_date', 'updated_at'])
    _ensure_plan(task, nxt, request.user)
    return JsonResponse({'ok': True, 'planned_date': nxt.isoformat()})


@member_only
@require_http_methods(['POST'])
def ptask_next_week(request, pk):
    """«» بعد» در اینباکس — ایده را به اینباکسِ هفتهٔ بعد می‌بَرد.

    اینباکس بر اساسِ `created_at` (شنبه تا جمعهٔ همان هفته) گروه‌بندی می‌شود، پس برای
    اینکه تسک واقعاً از اینباکسِ این هفته **خارج** و در هفتهٔ بعد ظاهر شود، `created_at`
    را به شنبهٔ هفتهٔ بعدِ همان هفته‌اش می‌بَریم (نه فقط planned_date؛ باگِ قبلی: فقط
    planned_date ست می‌شد و تسک در اینباکسِ همین هفته کم‌رنگ می‌ماند و «نمی‌رفت»)."""
    from datetime import timedelta

    from django.utils import timezone

    from .models import week_saturday
    task = get_object_or_404(_personal_qs(request), pk=pk)
    cur_local = timezone.localtime(task.created_at)
    nxt_sat = week_saturday(cur_local.date()) + timedelta(days=7)
    # ساعت/دقیقهٔ ثبت را نگه می‌داریم، فقط تاریخ را به شنبهٔ هفتهٔ بعد می‌بریم
    new_dt = cur_local.replace(year=nxt_sat.year, month=nxt_sat.month, day=nxt_sat.day)
    task.created_at = new_dt
    task.save(update_fields=['created_at', 'updated_at'])
    return JsonResponse({'ok': True, 'created_at': new_dt.date().isoformat()})


@member_only
@require_http_methods(['PATCH'])
def ptask_done(request, pk):
    """تیک/برداشتنِ انجام — هم وضعیتِ تسک، هم `DailyPlan.done`ِ روزِ برنامه‌اش را هم‌گام می‌کند."""
    from datetime import date

    from tasks.api import _stop_timer
    from tasks.models import Task

    from .models import DailyPlan
    task = get_object_or_404(_personal_qs(request), pk=pk)
    done = bool(_body(request).get('done'))
    if done:
        task.status = Task.DONE
        if not task.done_date:
            task.done_date = date.today()
        _stop_timer(task)
    else:
        task.status = Task.TODO
        task.done_date = None
    task.save()
    if task.planned_date:
        _ensure_plan(task, task.planned_date, request.user)
        DailyPlan.objects.filter(task=task, date=task.planned_date).update(done=done)
    return JsonResponse({'ok': True, 'done': done})


@member_only
@require_http_methods(['POST'])
def ptask_reorder(request):
    ids = _body(request).get('ids') or []
    qs = _personal_qs(request)
    for i, pk in enumerate(ids):
        qs.filter(pk=pk).update(board_order=i)
    return JsonResponse({'ok': True})


# ── عادت‌ها ──────────────────────────────────────────────────────────────
def _weekdays_str(value):
    if not isinstance(value, list):
        return ''
    return ','.join(str(int(x)) for x in value if str(x).isdigit() and 0 <= int(x) <= 6)


@member_only
@require_http_methods(['POST'])
def habit_add(request):
    data = _body(request)
    title = (data.get('title') or '').strip()
    if not title:
        return JsonResponse({'detail': 'عنوان لازم است'}, status=400)
    pol = data.get('polarity') if data.get('polarity') in (Habit.GOOD, Habit.BAD) else Habit.GOOD
    h = Habit.objects.create(user=request.user, title=title[:120],
                             weekdays=_weekdays_str(data.get('weekdays')), polarity=pol)
    return JsonResponse({'id': h.id}, status=201)


@member_only
@require_http_methods(['PATCH', 'DELETE'])
def habit_detail(request, pk):
    h = get_object_or_404(Habit, pk=pk, user=request.user)
    if request.method == 'DELETE':
        h.delete()
        return JsonResponse({'ok': True})
    data = _body(request)
    if 'title' in data:
        h.title = (data['title'] or '').strip()[:120]
    if 'weekdays' in data:
        h.weekdays = _weekdays_str(data['weekdays'])
    if 'polarity' in data and data['polarity'] in (Habit.GOOD, Habit.BAD):
        h.polarity = data['polarity']
    if 'active' in data:
        h.active = bool(data['active'])
    if not h.title:
        return JsonResponse({'detail': 'عنوان لازم است'}, status=400)
    h.save()
    return JsonResponse({'ok': True})


@member_only
@require_http_methods(['POST'])
def habit_toggle(request):
    data = _body(request)
    h = get_object_or_404(Habit, pk=data.get('habit'), user=request.user)
    try:
        d = __import__('datetime').date.fromisoformat(data.get('date'))
    except (ValueError, TypeError):
        return JsonResponse({'detail': 'تاریخ نامعتبر'}, status=400)
    log = HabitLog.objects.filter(habit=h, date=d).first()
    if log:
        log.delete()
        return JsonResponse({'done': False})
    HabitLog.objects.create(habit=h, date=d, done=True)
    return JsonResponse({'done': True})


# ── اهداف ────────────────────────────────────────────────────────────────
def _clean(html):
    from core.htmlsan import clean_html
    return clean_html(html or '')


@member_only
@require_http_methods(['POST'])
def goal_add(request):
    data = _body(request)
    title = (data.get('title') or '').strip()
    start, end = _pdate(data.get('start_date')), _pdate(data.get('end_date'))
    if not title or not start or not end:
        return JsonResponse({'detail': 'عنوان، شروع و پایان لازم است'}, status=400)
    if end < start:
        return JsonResponse({'detail': 'پایان نباید قبل از شروع باشد'}, status=400)
    Goal.objects.create(user=request.user, title=title[:200], description=_clean(data.get('description')),
                        color=(data.get('color') or '#6366F1')[:7], start_date=start, end_date=end)
    return JsonResponse({'ok': True}, status=201)


@member_only
@require_http_methods(['GET', 'PATCH', 'DELETE'])
def goal_detail(request, pk):
    g = get_object_or_404(Goal, pk=pk, user=request.user)
    if request.method == 'DELETE':
        g.delete()
        return JsonResponse({'ok': True})
    if request.method == 'GET':  # جزئیاتِ مودالِ هدف + تسک‌های مرتبط
        from core.jalali import format_jalali, jalali_long
        links = g.links.select_related('task').filter(task__deleted_at__isnull=True).order_by('order', 'id')
        tasks = [{'id': l.task_id, 'title': l.task.title, 'done': l.task.is_done,
                  'planned': l.task.planned_date.isoformat() if l.task.planned_date else None} for l in links]
        return JsonResponse({'id': g.id, 'title': g.title, 'description': g.description, 'color': g.color,
                             'start_fa': jalali_long(g.start_date), 'end_fa': jalali_long(g.end_date),
                             'start_num': format_jalali(g.start_date, fa_digits=True),
                             'end_num': format_jalali(g.end_date, fa_digits=True), 'tasks': tasks})
    data = _body(request)
    if 'title' in data:
        g.title = (data['title'] or '').strip()[:200]
    if 'description' in data:
        g.description = _clean(data['description'])
    if 'color' in data and data['color']:
        g.color = data['color'][:7]
    if 'start_date' in data and _pdate(data['start_date']):
        g.start_date = _pdate(data['start_date'])
    if 'end_date' in data and _pdate(data['end_date']):
        g.end_date = _pdate(data['end_date'])
    if not g.title:
        return JsonResponse({'detail': 'عنوان لازم است'}, status=400)
    if g.end_date < g.start_date:
        return JsonResponse({'detail': 'پایان نباید قبل از شروع باشد'}, status=400)
    g.save()
    return JsonResponse({'ok': True})


@member_only
@require_http_methods(['POST'])
def goal_add_task(request, pk):
    """افزودنِ تسکِ جدید (به اینباکس) که مستقیم به این هدف وصل است."""
    from .models import GoalLink
    g = get_object_or_404(Goal, pk=pk, user=request.user)
    t, err = _create_personal_task(request, _body(request).get('title'))
    if err:
        return JsonResponse({'detail': err}, status=400)
    GoalLink.objects.create(goal=g, task=t, order=GoalLink.objects.filter(goal=g).count())
    return JsonResponse({'id': t.id, 'title': t.title})


@member_only
@require_http_methods(['POST'])
def goal_reorder(request, pk):
    from .models import GoalLink
    g = get_object_or_404(Goal, pk=pk, user=request.user)
    for i, tid in enumerate(_body(request).get('ids') or []):
        GoalLink.objects.filter(goal=g, task_id=tid).update(order=i)
    return JsonResponse({'ok': True})


# ── یادداشت‌های شخصی (چندتایی، TinyMCE) ──────────────────────────────────
@member_only
@require_http_methods(['POST'])
def note_add(request):
    from core.htmlsan import clean_html

    from .models import PersonalNote
    d = _body(request)
    n = PersonalNote.objects.create(
        user=request.user, title=(d.get('title') or '')[:200],
        body=clean_html(d.get('body', '')))
    return JsonResponse({'id': n.id})


@member_only
@require_http_methods(['PATCH', 'DELETE'])
def note_edit(request, pk):
    from core.htmlsan import clean_html

    from .models import PersonalNote
    n = get_object_or_404(PersonalNote, pk=pk, user=request.user)
    if request.method == 'DELETE':
        n.delete()
        return JsonResponse({'ok': True})
    d = _body(request)
    if 'title' in d:
        n.title = (d['title'] or '')[:200]
    if 'body' in d:
        n.body = clean_html(d['body'])
    n.save()
    return JsonResponse({'ok': True})
