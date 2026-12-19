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
from .access import admin_only
from .api import _body, _pdate, personal_context
from .models import CaptureReceipt

LANES = ('doing', 'todo', 'future', 'idea')


def lane(t):
    return 'doing' if t.status == Task.DOING else t.personal_lane or 'todo'


def set_lane(t, value):
    if value not in LANES or t.status not in (Task.TODO, Task.DOING):
        raise ValueError('ستون یا وضعیت نامعتبر است')
    t.status = Task.DOING if value == 'doing' else Task.TODO
    t.personal_lane = value if value in ('future', 'idea') else None


def clock(value):
    try:
        h, m = str(value).split(':')
        return time(int(h), int(m))
    except (ValueError, TypeError):
        raise ValueError('ساعت نامعتبر است')


def card(t):
    return dict(id=t.pk, title=getattr(t, 'display_title', t.title), project=t.project_id,
                date=t.planned_date, label=format_jalali(t.planned_date) if t.planned_date else '',
                time=t.planned_time.strftime('%H:%M'), minutes=t.estimate_minutes,
                lane=lane(t), version=t.updated_at.isoformat(), late=t.deadline_passed)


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
                projects=[[p.pk, p.name, p.status == Project.ACTIVE or p == private] for p in projects],
                personal=private.pk if private and private.pk in ids else None,
                csrf=get_token(request), today=timezone.localdate())


def change(t, data):
    if 'lane' in data:
        set_lane(t, data['lane'])
    if 'date' in data:
        if t.recurrence_id and not data['date']:
            raise ValueError('برای تکرار، تاریخ جایگزین انتخاب کنید')
        if data['date'] and not isinstance(data['date'], str):
            raise ValueError('تاریخ نامعتبر است')
        t.planned_date = _pdate(data['date'])
        if data['date'] and not t.planned_date:
            raise ValueError('تاریخ نامعتبر است')
    if 'time' in data:
        t.planned_time = clock(data['time'])
    if 'minutes' in data:
        n = data['minutes']
        if type(n) is not int or not 1 <= n <= 1440:
            raise ValueError('مدت نامعتبر است')
        t.estimate_minutes = n


def error(message, status=400):
    return JsonResponse({'detail': message}, status=status)


@admin_only
@never_cache
@require_http_methods(['GET', 'PATCH'])
def board(request):
    ctx = context(request)
    me, _, _, ids = ctx
    qs = Task.objects.filter(assignee=me, project_id__in=ids, status__in=[Task.TODO, Task.DOING])
    if request.method == 'GET':
        return JsonResponse(dict(**options(request, ctx), tasks=[card(t) for t in numbered(qs.order_by('-id'))]))
    data = _body(request)
    if not isinstance(data, dict) or type(data.get('id')) is not int:
        return error('شناسه نامعتبر است')
    with transaction.atomic():
        t = qs.select_for_update().filter(pk=data['id']).first()
        if not t or data.get('version') != t.updated_at.isoformat():
            return error('تسک تغییر کرده است. دوباره بررسی کنید.', 409)
        before = history.snapshot(t)
        try:
            change(t, data)
        except ValueError as exc:
            return error(str(exc))
        t.save(update_fields=['personal_lane', 'status', 'planned_date', 'planned_time', 'estimate_minutes', 'updated_at'])
        history.record(t, history.TaskHistory.UPDATED, request.user, history.diff(t, before))
        return JsonResponse(card(numbered([t])[0]))


@admin_only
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
    return JsonResponse({'id': t.pk, 'task': card(t)}, status=201)
