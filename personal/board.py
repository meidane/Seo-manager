"""بوردِ کانبانِ فضای شخصی (`/personal/` بالای صفحه) — API.

بورد = برنامهٔ ساعتیِ روز (planned_date/planned_time/estimate_minutes) + ستون‌های در حال انجام / برای انجام /
عقب‌افتاده / آینده / ایده (از status و personal_lane؛ «عقب‌افتاده» = برای انجام/آینده با تاریخِ گذشته).
فرانت: `static/js/personal-board.js`. این‌جا فقط داده و جابه‌جایی است:
- GET  `api/board/`       → کارهای بازِ من (همهٔ پروژه‌های در دسترس)، بدونِ رویدادها + `done` (۴۰ انجام‌شدهٔ آخر).
- PATCH `api/board/`      → جابه‌جاییِ یک کارت {id, version, date?(ISO|null), lane?, minutes?, time?}.
- POST/PATCH/DELETE `api/columns/` → ستون‌های سفارشیِ کاربر (`PersonalColumn`؛ تسک: `personal_lane='c<id>'`).
- POST `api/board/order/` → ترتیبِ دستیِ کارت‌های یک ستون (`personal_order`).
- POST `api/capture/`     → ثبتِ سریع (idempotent با `key`) از نوارِ افزودنِ بورد.
«رویداد» (تولد/یادآورِ سالانه) = `personal_lane='event'` یا عنوانی که با 🎂 شروع شود → در بورد نیست، فقط تقویم. `LANES/lane/set_lane/clock` را MCP هم می‌خواند (`mcpgate/panel/tasks.py`).
"""
from datetime import time
from uuid import UUID

from django.db import transaction
from django.http import JsonResponse, Http404
from django.middleware.csrf import get_token
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from core.jalali import format_jalali
from projects.access import accessible_project_ids
from projects.models import Project
from tasks import history
from tasks.api import _custom_fields_error, _publish_url_error
from tasks.models import Task, TaskTypeDef
from tasks.recurrence import numbered
from .access import member_only
from .api import _body, _pdate, personal_context
from .models import BoardLayout, CaptureReceipt, PersonalColumn

LANES = ('doing', 'todo', 'future', 'idea', 'event')
EVENT_PREFIX = '🎂'


def lane(t):
    if t.personal_lane == 'event' or (t.title or '').startswith(EVENT_PREFIX):
        return 'event'
    return 'doing' if t.status == Task.DOING else t.personal_lane or 'todo'


def is_custom(value):
    return isinstance(value, str) and value[:1] == 'c' and value[1:].isdigit()


def set_lane(t, value):
    if (value not in LANES and not is_custom(value)) or t.status not in (Task.TODO, Task.DOING):
        raise ValueError('ستون یا وضعیت نامعتبر است')
    t.status = Task.DOING if value == 'doing' else Task.TODO
    t.personal_lane = value if value in ('future', 'idea', 'event') or is_custom(value) else None


def move_lane(t, value):
    """جابه‌جاییِ بورد = set_lane (انداختن روی «برای انجام» کارِ در حال انجام را هم برمی‌گرداند؛
    برای برنامهٔ ساعتی فرانت lane نمی‌فرستد، پس «در حال انجام» آن‌جا پایین نمی‌آید)."""
    set_lane(t, value)


def clock(value):
    try:
        h, m = str(value).split(':')
        return time(int(h), int(m))
    except (ValueError, TypeError):
        raise ValueError('ساعت نامعتبر است')


def _rgb(t):
    return t._project_color_rgb() if t.project_id else ''


def card(t, private_id=None):
    done = t.status in (Task.DONE, Task.PENDING)
    return dict(
        id=t.pk, title=getattr(t, 'display_title', t.title), status=t.status, lane=lane(t), done=done,
        project=t.project_id, project_name='' if t.project_id == private_id else t.project.name,
        logo=t.project.logo.url if t.project_id and t.project.logo else '',
        color=_rgb(t), date=t.planned_date.isoformat() if t.planned_date else None,
        label=format_jalali(t.planned_date, fa_digits=True) if t.planned_date else '',
        time=t.planned_time.strftime('%H:%M') if hasattr(t.planned_time, 'strftime') else '',
        minutes=t.estimate_minutes or 0, spent=t.spent_minutes if hasattr(t, 'spent_minutes') else 0,
        deadline=t.deadline.isoformat() if t.deadline else None,
        deadline_label=format_jalali(t.deadline, fa_digits=True) if t.deadline else '',
        late=t.deadline_passed, recurring=bool(t.recurrence_id), order=t.personal_order, stars=t.stars or 0,
        version=t.updated_at.isoformat())


def context(request):
    me, private, kind = personal_context(request)
    org = getattr(request, 'organization', None)
    if not org or not me or me.organization_id != org.pk or not request.membership:
        raise Http404
    return me, private, kind, accessible_project_ids(request)


def options(request, ctx):
    me, private, _, ids = ctx
    projects = Project.objects.filter(pk__in=ids).order_by('name')
    return dict(owner=f'{request.user.pk}.{request.organization.pk}.{me.pk}',
                projects=[[p.pk, p.name, p.status == Project.ACTIVE or p == private, p.domain or '', p.color or '']
                          for p in projects],
                personal=private.pk if private and private.pk in ids else None,
                csrf=get_token(request), today=timezone.localdate())


def change(t, data, move=False):
    if 'lane' in data:
        (move_lane if move else set_lane)(t, data['lane'])
    if 'date' in data:
        if t.recurrence_id and not data['date']:
            raise ValueError('کارِ تکرارشونده باید تاریخ داشته باشد')
        if data['date'] and not isinstance(data['date'], str):
            raise ValueError('تاریخ نامعتبر است')
        t.planned_date = _pdate(data['date'])
        if data['date'] and not t.planned_date:
            raise ValueError('تاریخ نامعتبر است')
    if data.get('unschedule'):   # «بدون ساعتِ» امروز: ساعتِ پیش‌فرض و بی‌مدت (فرانت: unscheduled)
        t.planned_time, t.estimate_minutes = time(8, 0), None
        return
    if data.get('time'):
        t.planned_time = clock(data['time'])
    if 'minutes' in data and data['minutes'] not in (None, 0):
        n = data['minutes']
        if type(n) is not int or not 1 <= n <= 1440:
            raise ValueError('مدت نامعتبر است')
        t.estimate_minutes = n


def error(message, status=400):
    return JsonResponse({'detail': message}, status=status)


_FIELDS = ['personal_lane', 'status', 'planned_date', 'planned_time', 'estimate_minutes', 'updated_at']


def _open(me, ids):
    return (Task.objects.filter(assignee=me, project_id__in=ids, status__in=[Task.TODO, Task.DOING])
            .select_related('project'))


DONE_LIMIT = 40


def _done(me, ids):
    """ستونِ «انجام‌شده»: آخرین انجام‌شده‌ها اول (تاریخِ انجام، بعد آخرین تغییر)."""
    return list(Task.objects.filter(assignee=me, project_id__in=ids, status__in=[Task.DONE, Task.PENDING])
                .select_related('project').order_by('-done_date', '-updated_at')[:DONE_LIMIT])


def payload(request, ctx=None):
    """دادهٔ کاملِ بورد — هم API (GET) هم صفحهٔ فضای شخصی (داخلِ HTML، تا بورد بدونِ رفت‌وبرگشتِ
    دوم فوراً رسم شود؛ `personal-board.js` اولین بار از `#pk-initial` می‌خواند)."""
    ctx = ctx or context(request)
    me, private, _, ids = ctx
    pid = private.pk if private else None
    qs = _open(me, ids)
    rows = numbered(qs.order_by('planned_date', '-id'))
    cols = [dict(id=c.pk, lane=c.lane, title=c.title, color=c.color)
            for c in PersonalColumn.objects.filter(user=request.user)]
    lanes = {c['lane'] for c in cols}
    tasks = []
    for t in rows:
        if lane(t) == 'event':
            continue
        c = card(t, pid)
        if is_custom(c['lane']) and c['lane'] not in lanes:   # ستونِ حذف‌شده → «برای انجام»
            c['lane'] = 'todo'
        tasks.append(c)
    done = [dict(card(t, pid), done_label=format_jalali(t.done_date, fa_digits=True) if t.done_date else '')
            for t in numbered(_done(me, ids)) if lane(t) != 'event']
    lay = BoardLayout.objects.filter(user=request.user).first()
    return dict(**options(request, ctx), tasks=tasks, done=done, columns=cols, colors=PersonalColumn.COLORS,
                layout=lay.data if lay else {})


@member_only
@never_cache
@require_http_methods(['GET', 'PATCH'])
def board(request):
    ctx = context(request)
    me, private, _, ids = ctx
    pid = private.pk if private else None
    qs = _open(me, ids)
    if request.method == 'GET':
        return JsonResponse(payload(request, ctx))
    data = _body(request)
    if not isinstance(data, dict) or type(data.get('id')) is not int:
        return error('شناسه نامعتبر است')
    with transaction.atomic():
        t = qs.select_for_update().filter(pk=data['id']).first()
        if not t or data.get('version') != t.updated_at.isoformat():
            return error('این کار جای دیگری تغییر کرده؛ بورد تازه شد.', 409)
        before = history.snapshot(t)
        if is_custom(data.get('lane')) and not PersonalColumn.objects.filter(
                user=request.user, pk=int(data['lane'][1:])).exists():
            return error('ستون پیدا نشد', 404)
        try:
            change(t, data, move=True)
        except ValueError as exc:
            return error(str(exc))
        t.save(update_fields=_FIELDS)
        history.record(t, history.TaskHistory.UPDATED, request.user, history.diff(t, before))
        return JsonResponse(card(numbered([t])[0], pid))


FIXED_COLS = ('day', 'doing', 'todo', 'future', 'idea')   # «عقب‌افتاده» ستون نیست؛ بالای «در حال انجام» است
UNHIDEABLE = ('day', 'todo')   # امروز و «برای انجام» (مقصدِ کارهای ستونِ پنهان) پنهان نمی‌شوند


def _save_layout(user, raw):
    order = [k for k in raw.get('order') or [] if isinstance(k, str) and (k in FIXED_COLS or is_custom(k))][:60]
    fixed = {}
    for k, v in (raw.get('fixed') or {}).items():
        if k not in FIXED_COLS or not isinstance(v, dict):
            continue
        d = {}
        if isinstance(v.get('title'), str) and 0 < len(v['title'].strip()) <= 60:
            d['title'] = v['title'].strip()
        if v.get('color') in PersonalColumn.COLORS:
            d['color'] = v['color']
        if v.get('hidden') and k not in UNHIDEABLE:
            d['hidden'] = True
        if d:
            fixed[k] = d
    data = dict(order=list(dict.fromkeys(order)), fixed=fixed)
    BoardLayout.objects.update_or_create(user=user, defaults=dict(data=data))
    return data


@member_only
@require_http_methods(['POST', 'PATCH', 'DELETE'])
def columns(request):
    """ستون‌های سفارشیِ بورد: POST {title,color} · PATCH {id,title?,color?,order?: [ids]} · DELETE {id}.
    حذفِ ستون کارهایش را به «برای انجام» برمی‌گرداند."""
    context(request)
    data = _body(request)
    if not isinstance(data, dict):
        return error('دادهٔ نامعتبر')
    mine = PersonalColumn.objects.filter(user=request.user)
    if request.method == 'PATCH' and isinstance(data.get('layout'), dict):   # چیدمان: ترتیب + نام/رنگ/پنهانِ ستون‌های ثابت
        return JsonResponse(_save_layout(request.user, data['layout']))
    if request.method == 'PATCH' and isinstance(data.get('order'), list):
        for i, cid in enumerate(data['order']):
            if type(cid) is int:
                mine.filter(pk=cid).update(order=i)
        return JsonResponse({'ok': True})
    color = data.get('color')
    if color is not None and color not in PersonalColumn.COLORS:
        return error('رنگ نامعتبر است')
    title = data.get('title')
    if title is not None and (not isinstance(title, str) or not 0 < len(title.strip()) <= 60):
        return error('عنوانِ ستون باید ۱ تا ۶۰ نویسه باشد')
    if request.method == 'POST':
        if not title:
            return error('عنوان لازم است')
        c = PersonalColumn.objects.create(user=request.user, title=title.strip(), color=color or 'violet',
                                          order=mine.count())
        return JsonResponse(dict(id=c.pk, lane=c.lane, title=c.title, color=c.color), status=201)
    c = mine.filter(pk=data.get('id') if type(data.get('id')) is int else 0).first()
    if not c:
        return error('ستون پیدا نشد', 404)
    if request.method == 'DELETE':
        Task.objects.filter(assignee__user=request.user, personal_lane=c.lane).update(personal_lane=None)
        c.delete()
        return JsonResponse({'ok': True})
    if title:
        c.title = title.strip()
    if color:
        c.color = color
    c.save()
    return JsonResponse(dict(id=c.pk, lane=c.lane, title=c.title, color=c.color))


@member_only
@require_http_methods(['POST'])
def order(request):
    """ترتیبِ دستیِ یک ستون: {ids: [...]} به همان ترتیب → personal_order = 0..n.
    با `update()` (بدونِ دست‌زدن به updated_at) تا version ِ کارت‌ها عوض نشود و جابه‌جاییِ بعدی ۴۰۹ نگیرد."""
    me, _, _, ids = context(request)
    data = _body(request)
    order_ids = data.get('ids') if isinstance(data, dict) else None
    if not isinstance(order_ids, list) or not order_ids or len(order_ids) > 500 or any(type(i) is not int for i in order_ids):
        return error('ترتیب نامعتبر است')
    mine = set(_open(me, ids).filter(pk__in=order_ids).values_list('pk', flat=True))
    with transaction.atomic():
        for n, pk in enumerate(order_ids):
            if pk in mine:
                Task.objects.filter(pk=pk).update(personal_order=n)
    return JsonResponse({'ok': True, 'n': len(mine)})


@member_only
@never_cache
@require_http_methods(['GET', 'POST'])
def capture(request):
    ctx = context(request)
    if request.method == 'GET':
        return JsonResponse(options(request, ctx))
    me, private, kind, ids = ctx
    data = _body(request)
    if not isinstance(data, dict) or data.get('owner') != f'{request.user.pk}.{request.organization.pk}.{me.pk}':
        return error('حساب یا سازمان تغییر کرده است', 409)
    try:
        key = UUID(str(data.get('key')))
        project_id = int(data.get('project') or (private.pk if private else 0))
    except (TypeError, ValueError):
        return error('شناسه ثبت یا پروژه نامعتبر است')
    title = data.get('title')
    if not isinstance(title, str) or not 0 < len(title.strip()) <= 255:
        return error('عنوان باید بین ۱ تا ۲۵۵ نویسه باشد')
    if is_custom(data.get('lane')) and not PersonalColumn.objects.filter(
            user=request.user, pk=int(data['lane'][1:])).exists():
        return error('ستون پیدا نشد', 404)
    project = Project.objects.filter(pk=project_id, pk__in=ids).first()
    if not project or (project != private and project.status != Project.ACTIVE):
        return error('پروژه در دسترس نیست', 403)
    if project != private:
        kind = TaskTypeDef.objects.filter(is_active=True, builtin_key='other').first()
    if project == private and not kind:
        return error('نوع تسک شخصی تعریف نشده است')
    t = Task(project=project, assignee=me, created_by=request.user, title=title.strip(),
             type_def=kind, task_type=(kind and kind.builtin_key) or Task.OTHER,
             needs_review=bool(me.needs_review or (kind and kind.requires_review)))
    try:
        change(t, data)
    except ValueError as exc:
        return error(str(exc))
    problem = _custom_fields_error(t) or _publish_url_error(t)
    if problem:
        return error(problem)
    with transaction.atomic():
        receipt, created = CaptureReceipt.objects.get_or_create(
            key=key, defaults=dict(user=request.user, organization=request.organization))
        if not created:
            if receipt.user_id != request.user.pk or receipt.organization_id != request.organization.pk:
                return error('شناسه تکراری', 409)
            return JsonResponse({'id': receipt.task_id, 'repeat': True})
        t.save()
        history.record(t, history.TaskHistory.CREATED, request.user)
        receipt.task_id = t.pk
        receipt.save(update_fields=['task_id'])
    t = Task.objects.select_related('project').get(pk=t.pk)
    return JsonResponse({'id': t.pk, 'task': card(t, private.pk if private else None)}, status=201)
