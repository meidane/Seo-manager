"""ویوهای همکاران — CRUD کامل + غیرفعال/فعال‌سازی + آمار سینگل (گام ۶)."""
import json
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q, Sum
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_http_methods
from django.views.generic import DetailView, ListView, UpdateView, View

from django.core.exceptions import PermissionDenied

from accounts.access import has_perm, is_elevated_role
from core.columns import get_columns
from core.daterange import DateRangeMixin
from core.models import ColumnConfig
from projects.access import accessible_project_ids
from tasks.models import Task

from .access import can_manage_colleague, is_manager_tier
from .forms import ColleagueForm
from .models import Colleague, ensure_colleague_for_user


def _body(request):
    try:
        return json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return {}


def _grantable_roles(org, full_access):
    """نقش‌هایی که این کاربر اجازه دارد موقعِ دادنِ دسترسی انتخاب کند — `manage_people`
    همه‌ی نقش‌ها را می‌بیند؛ مدیرِ scoped (فقط زیرمجموعه‌ی خودش) نقش‌های سطح‌بالا
    (`accounts.access.is_elevated_role`) را نمی‌بیند، تا نتواند برای زیردستش نقشِ
    مدیرِ کل بسازد."""
    from accounts.permissions import access_summary
    roles = list(org.roles.all())
    for r in roles:
        r.summary = access_summary(['*'] if r.key == 'owner' else (r.perms or []))
    if full_access:
        return roles
    return [r for r in roles if not is_elevated_role(org, r.key)]

# رنگ hex هر نوع تسک — برای نمودار دونات
TYPE_HEX = {
    'publish': '#38BDF8', 'update': '#FBBF24', 'tech': '#A78BFA',
    'reportage': '#F472B6', 'linkbuilding': '#2DD4A7', 'other': '#8FA0B8',
}
TYPE_LABEL = dict(Task.TYPE_CHOICES)


def donut_segments(pairs):
    """[(key,count)] → قطعه‌های SVG دونات با dasharray/dashoffset (مبنا ۱۰۰)."""
    total = sum(c for _, c in pairs) or 1
    segs, offset = [], 0.0
    for key, count in pairs:
        if not count:
            continue
        pct = count / total * 100
        segs.append({
            'label': TYPE_LABEL.get(key, key), 'color': TYPE_HEX.get(key, '#8FA0B8'),
            'pct': round(pct), 'dash': round(pct, 2), 'rest': round(100 - pct, 2),
            'offset': round(-offset, 2),
        })
        offset += pct
    return segs


class ColleagueListView(LoginRequiredMixin, DateRangeMixin, ListView):
    def get_template_names(self):
        if self.request.GET.get('partial'):
            return ['colleagues/_results.html']
        return ['colleagues/list.html']

    """لیست جدولی همکاران با آمار بازه‌ای + اسپارک‌لاین روند (مثل داشبورد)."""

    model = Colleague
    template_name = 'colleagues/list.html'
    context_object_name = 'colleagues'
    paginate_by = 50

    def dispatch(self, request, *args, **kwargs):
        # هرکسی که به سازمان دسترسی دارد باید در همین فهرست هم دیده شود (own_tasks_only
        # و پیش‌فرضِ «مسئول = خودم» به Colleagueِ وصل نیاز دارند، نه فقط عضویتِ سازمانی).
        if request.user.is_authenticated and getattr(request, 'organization', None):
            ensure_colleague_for_user(request.user, request.organization)
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        from datetime import date

        start, end = self.get_range(self.request)
        self._start, self._end = start, end
        qs = super().get_queryset()
        query = self.request.GET.get('q', '').strip()
        if query:
            qs = qs.filter(Q(full_name__icontains=query) | Q(email__icontains=query))
        ids = accessible_project_ids(self.request)
        tq = Q(tasks__project_id__in=ids) if ids is not None else Q()
        return qs.annotate(
            planned=Count('tasks', filter=Q(tasks__planned_date__range=(start, end)) & tq),
            done=Count('tasks', filter=Q(tasks__status=Task.DONE, tasks__done_date__range=(start, end)) & tq),
            words=Sum('tasks__word_count', filter=Q(tasks__status=Task.DONE, tasks__done_date__range=(start, end)) & tq),
            minutes=Sum('tasks__spent_minutes', filter=Q(tasks__status=Task.DONE, tasks__done_date__range=(start, end)) & tq),
            overdue=Count('tasks', filter=Q(tasks__status__in=[Task.TODO, Task.DOING], tasks__planned_date__lt=date.today()) & tq),
        # ترتیب صریح برای صفحه‌بندیِ پایدار: فعال‌ها بالا، سپس غیرفعال‌شده‌های تسک‌منیجر پایین‌تر
        ).order_by('status', 'hide_in_task_manager', 'full_name')

    def get_context_data(self, **kwargs):
        from collections import defaultdict
        from datetime import timedelta

        ctx = super().get_context_data(**kwargs)
        ctx.update(self.range_context())
        colleagues = ctx['colleagues']

        # اسپارک‌لاین ۱۴ روزه: یک کوئری برای همه، گروه‌بندی در پایتون
        span_end = self._end
        span_start = span_end - timedelta(days=13)
        rows = Task.objects.filter(
            status=Task.DONE, done_date__range=(span_start, span_end)
        ).values_list('assignee_id', 'done_date')
        series = defaultdict(lambda: [0] * 14)
        for aid, d in rows:
            idx = (d - span_start).days
            if 0 <= idx < 14:
                series[aid][idx] += 1
        for c in colleagues:
            raw = series.get(c.id, [0] * 14)
            mx = max(raw) or 1
            c.spark = [max(round(v / mx * 100), 5) if v else 5 for v in raw]

        # وضعیتِ دسترسی: «دسترسی دارد» (colleague.user ست است) / «در انتظار تایید دعوت»
        # (Invite در انتظار) / «بدون دسترسی» — یک کوئری برای همه‌ی ردیف‌های صفحه.
        from accounts.models import Invite
        pending_ids = set(Invite.objects.filter(
            colleague_id__in=[c.id for c in colleagues], status=Invite.PENDING
        ).values_list('colleague_id', flat=True))
        # حضورغیابِ امروز (worktracker) — به هر همکار طبقِ نام‌کاربریِ متصل ضمیمه می‌شود
        from . import worktracker as wt
        wt_today = wt.today_all()
        for c in colleagues:
            c.access_status = 'has_access' if c.user_id else ('pending' if c.id in pending_ids else 'none')
            c.wt_today = wt_today.get(c.worktracker_username) if c.worktracker_username else None

        ctx['columns'] = get_columns(ColumnConfig.COLLEAGUES, ColumnConfig.PAGE)
        ctx['page_title'] = 'افراد و دسترسی‌ها'
        ctx['q'] = self.request.GET.get('q', '')
        org = getattr(self.request, 'organization', None)
        full_access = has_perm(self.request, 'manage_people')
        ctx['org_roles'] = _grantable_roles(org, full_access) if org else []
        # «＋ کاربر جدید»: دسترسیِ سازمانی (همه) یا سرپرست‌بودن (فقط برای زیرِمجموعه‌ی
        # خودش — colleague_quick_create با manager خودکار محدودش می‌کند).
        ctx['can_manage_colleagues'] = full_access or is_manager_tier(self.request)
        return ctx


class ColleagueDetailView(LoginRequiredMixin, DateRangeMixin, DetailView):
    """سینگل همکار با آمار بازه‌ای، تفکیک نوع/پروژه و تب تقویم شخصی."""

    model = Colleague
    template_name = 'colleagues/detail.html'
    context_object_name = 'colleague'

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        start, end = self.get_range(self.request)
        ctx.update(self.range_context())
        c = self.object

        from datetime import date

        from core.jalali import format_jalali
        from projects.access import accessible_project_ids
        ids = accessible_project_ids(self.request)
        tasks_qs = c.tasks.filter(project_id__in=ids) if ids is not None else c.tasks.all()

        done_q = Q(status=Task.DONE, done_date__range=(start, end))
        done_qs = tasks_qs.filter(done_q)

        done = done_qs.count()
        words = done_qs.aggregate(s=Sum('word_count'))['s'] or 0
        planned = tasks_qs.filter(planned_date__range=(start, end)).count()
        minutes = done_qs.aggregate(s=Sum('spent_minutes'))['s'] or 0
        open_count = tasks_qs.filter(status__in=[Task.TODO, Task.DOING]).count()
        overdue = tasks_qs.filter(status__in=[Task.TODO, Task.DOING], planned_date__lt=date.today()).count()

        # نرخ تحویل به‌موقع: انجام‌شده‌هایی که done_date <= planned_date
        on_time = sum(1 for t in done_qs.only('done_date', 'planned_date') if t.done_date and t.planned_date and t.done_date <= t.planned_date)

        ctx['stats'] = {
            'planned': planned, 'done': done, 'open': open_count, 'overdue': overdue,
            'words': words, 'minutes': minutes, 'avg_words': round(words / done) if done else 0,
            'on_time': round(on_time / done * 100) if done else 0,
        }

        # تفکیک نوع تسک (دونات) بر اساس نوعِ مؤثر (سفارشی یا built-in) و پروژه
        ctx['donut'] = self._donut(done_qs)
        ctx['by_project'] = list(done_qs.values('project__name').annotate(n=Count('id')).order_by('-n'))

        # نمودار میله‌ای روزانه (+ محور برای #۱۵)
        bars, dmax = self._daily(done_qs, start, end)
        ctx['daily_bars'] = bars
        ctx['daily_max'] = dmax
        ctx['daily_from'] = format_jalali(start, '%m/%d')
        ctx['daily_to'] = format_jalali(end, '%m/%d')
        # لیست تسک‌های او در بازه
        ctx['task_rows'] = tasks_qs.select_related('project','type_def').filter(
            Q(planned_date__range=(start, end)) | done_q).order_by('-planned_date')[:40]
        ctx['page_title'] = c.full_name

        # حضورغیاب (worktracker): تبِ اول تنبل از `attendance_fragment` لود می‌شود.

        from accounts.models import Invite, Membership
        org = getattr(self.request, 'organization', None)
        full_access = has_perm(self.request, 'manage_people')
        # ویرایشِ پروفایل/آرشیو/دادنِ دسترسیِ اولیه: scoped (سازمانی یا مدیرِ همین فرد).
        ctx['can_manage_colleagues'] = can_manage_colleague(self.request, c)
        # تغییرِ نقشِ سازمانی/تیمِ کسی که از قبل حساب دارد: عمداً فقط سازمانی می‌ماند —
        # نقشِ فعلاً فعالِ یک نفر را عوض‌کردن ریسکش از ویرایشِ پروفایل بالاتر است.
        ctx['can_manage_org_role'] = full_access
        ctx['pending_invite'] = Invite.objects.filter(colleague=c, status=Invite.PENDING).first()
        ctx['org_roles'] = _grantable_roles(org, full_access) if org else []
        # اگر همکار دسترسی دارد، عضویتِ سازمانی/تیم‌هایش را هم برای ویرایش نشان بده
        # (تبِ «دسترسی به سیستم» — دیگر جدولِ جدا در `/settings/people/` نیست).
        if c.user_id and org:
            ctx['access_membership'] = Membership.objects.filter(user_id=c.user_id, organization=org).first()
            ctx['org_teams'] = list(org.teams.select_related('parent').all())
            ctx['member_team_ids'] = list(
                c.user.team_memberships.filter(team__organization=org).values_list('team_id', flat=True))
        return ctx

    @staticmethod
    def _donut(done_qs):
        """قطعه‌های دونات بر اساس نوعِ مؤثر: نوع سفارشی (نام/رنگِ خودش) وگرنه built-in."""
        from collections import defaultdict
        buckets = defaultdict(lambda: {'n': 0, 'label': '', 'color': ''})
        for t in done_qs.select_related('type_def'):
            if t.type_def_id:
                key, label, color = f'd{t.type_def_id}', t.type_def.name, t.type_def.color
            else:
                key = t.task_type
                label, color = TYPE_LABEL.get(key, key), TYPE_HEX.get(key, '#8FA0B8')
            b = buckets[key]
            b['n'] += 1
            b['label'], b['color'] = label, color
        total = sum(b['n'] for b in buckets.values()) or 1
        segs, offset = [], 0.0
        for b in sorted(buckets.values(), key=lambda x: -x['n']):
            pct = b['n'] / total * 100
            segs.append({'label': b['label'], 'color': b['color'], 'pct': round(pct),
                         'dash': round(pct, 2), 'rest': round(100 - pct, 2), 'offset': round(-offset, 2)})
            offset += pct
        return segs

    @staticmethod
    def _daily(qs, start, end):
        counts = {}
        for d in qs.values_list('done_date', flat=True):
            if d:
                counts[d] = counts.get(d, 0) + 1
        mx = max(counts.values()) if counts else 1
        span = min((end - start).days + 1, 31)
        bars = [{'h': round(counts.get(start + timedelta(days=i), 0) / mx * 100),
                 'n': counts.get(start + timedelta(days=i), 0)} for i in range(span)]
        return bars, mx


class ColleagueUpdateView(LoginRequiredMixin, UpdateView):
    """ویرایشِ پروفایل — دسترسیِ سازمانیِ `manage_people` (همه) یا مدیرِ مستقیم/
    غیرمستقیمِ همین فرد بودن (فقط زیرمجموعه‌ی خودش، `can_manage_colleague`)."""

    model = Colleague
    form_class = ColleagueForm
    template_name = 'colleagues/form.html'

    def get_object(self, queryset=None):
        obj = super().get_object(queryset)
        if not can_manage_colleague(self.request, obj):
            raise PermissionDenied('دسترسیِ ویرایشِ این فرد را نداری')
        return obj

    def get_form_kwargs(self):
        # نقشِ واحد: فقط نقش‌هایی که این ویرایشگر حقِ دادنشان را دارد (+ نقشِ فعلی تا پاک نشود)
        kw = super().get_form_kwargs()
        org = self.request.organization
        roles = _grantable_roles(org, has_perm(self.request, 'manage_people'))
        m = self.object.membership
        if m and all(r.key != m.role for r in roles):
            roles = list(org.roles.filter(key=m.role)) + roles
        self.role_objs = roles
        kw['role_choices'] = [(r.key, r.name) for r in roles]
        return kw

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx['role_objs'] = getattr(self, 'role_objs', [])
        ctx['is_owner_member'] = bool(self.object.membership and self.object.membership.role == 'owner')
        ctx['page_title'] = f'ویرایش {self.object.full_name}'
        ctx['is_edit'] = True
        return ctx


class ColleagueArchiveView(LoginRequiredMixin, View):
    def post(self, request, pk):
        colleague = get_object_or_404(Colleague, pk=pk)
        if not can_manage_colleague(request, colleague):
            raise PermissionDenied('دسترسیِ آرشیوِ این فرد را نداری')
        colleague.archive()
        return redirect(colleague.get_absolute_url())


class ColleagueRestoreView(LoginRequiredMixin, View):
    def post(self, request, pk):
        colleague = get_object_or_404(Colleague, pk=pk)
        if not can_manage_colleague(request, colleague):
            raise PermissionDenied('دسترسیِ بازگردانیِ این فرد را نداری')
        colleague.restore()
        return redirect(colleague.get_absolute_url())


# ── API: دسترسیِ همکار به سیستم (دعوت‌نامه یا رمزِ مستقیم) ──────────────────

def _grant_access(request, org, colleague, d, allow_elevated_roles=True):
    """منطقِ مشترکِ دادنِ دسترسی — هم از `colleague_grant_access` (فردِ موجود) هم از
    `colleague_quick_create` (فردِ تازه) صدا زده می‌شود.
    `mode='invite'`: فقط شماره؛ دعوت‌نامه‌ی در انتظار (خودش بعداً رمز می‌سازد).
    `mode='password'`: مدیر خودش نام‌کاربری/رمز را تعیین می‌کند — دسترسی **فوری**، نه
    در انتظار (برای نسخه‌ی اولیه که خودمان دسترسی‌ها را می‌سازیم).
    `allow_elevated_roles=False`: مدیرِ scoped (بدونِ `manage_people`) نمی‌تواند نقشِ
    سطح‌بالا (`accounts.access.is_elevated_role`) به کسی بدهد — جلوگیری از اینکه
    برای زیردستش نقشِ مدیرِ کل بسازد."""
    from accounts.models import Invite, Membership, User

    mode = d.get('mode') or 'invite'
    role = d.get('role') if org.roles.filter(key=d.get('role')).exists() else 'member'
    if not allow_elevated_roles and is_elevated_role(org, role):
        return JsonResponse({'detail': 'اجازه‌ی تعیینِ این نقش را نداری'}, status=403)

    if mode == 'password':
        username = (d.get('username') or '').strip()
        password = d.get('password') or ''
        if not username or not password:
            return JsonResponse({'detail': 'نام‌کاربری و رمز لازم است'}, status=400)
        if len(password) < 6:
            return JsonResponse({'detail': 'رمز عبور حداقل ۶ کاراکتر باشد'}, status=400)
        if User.objects.filter(username=username).exists():
            return JsonResponse({'detail': 'این نام‌کاربری قبلاً ثبت شده'}, status=400)
        name_parts = colleague.full_name.split(maxsplit=1)
        u = User.objects.create_user(
            username=username, password=password,
            first_name=name_parts[0] if name_parts else '',
            last_name=name_parts[1] if len(name_parts) > 1 else '',
            email=colleague.email, phone=colleague.phone)
        Membership.objects.create(user=u, organization=org, role=role)
        colleague.user = u
        colleague.save(update_fields=['user'])
        return JsonResponse({'ok': True}, status=201)

    phone = (d.get('phone') or '').strip()
    if not phone:
        return JsonResponse({'detail': 'شماره‌ی تماس لازم است'}, status=400)
    u = User.objects.filter(phone=phone).first()
    if u and Membership.objects.filter(user=u, organization=org).exists():
        return JsonResponse({'detail': 'این کاربر قبلاً عضو سازمان است'}, status=400)
    Invite.objects.create(
        organization=org, user=u, phone=phone, role=role,
        colleague=colleague, invited_by=request.user)
    return JsonResponse({'ok': True}, status=201)


@login_required
@require_http_methods(['POST'])
def colleague_grant_access(request, pk):
    """به همکارِ موجود دسترسی می‌دهد — یا با دعوت‌نامه‌ی شماره‌محور (`mode=invite`،
    پیش‌فرض) یا با تعیینِ مستقیمِ نام‌کاربری/رمز توسطِ مدیر (`mode=password`، دسترسیِ
    فوری، بدونِ در انتظار). `_grant_access` منطقِ مشترک را دارد. دسترسیِ سازمانی
    (همه) یا مدیرِ همین فرد بودن (فقط زیرِمجموعه‌ی خودش، با سقفِ نقشِ غیرِسطح‌بالا)."""
    from accounts.models import Invite

    org = getattr(request, 'organization', None)
    colleague = get_object_or_404(Colleague, pk=pk)
    if not org or not can_manage_colleague(request, colleague):
        raise PermissionDenied('دسترسیِ این فرد را نداری')
    if colleague.user_id:
        return JsonResponse({'detail': 'این همکار قبلاً به سیستم دسترسی دارد'}, status=400)
    if Invite.objects.filter(colleague=colleague, status=Invite.PENDING).exists():
        return JsonResponse({'detail': 'قبلاً دعوت‌نامه‌ی در انتظار برای این همکار ثبت شده'}, status=400)
    return _grant_access(request, org, colleague, _body(request),
                          allow_elevated_roles=has_perm(request, 'manage_people'))


@login_required
@require_http_methods(['POST'])
def colleague_quick_create(request):
    """افزودنِ فردِ تازه + دادنِ دسترسی در یک قدم — دکمه‌های «کاربر جدید»/«دعوت با شماره»
    در صفحه‌ی فهرستِ افراد. بدنه: `{full_name, phone, mode, username?, password?, role}`.
    دسترسیِ سازمانی (`manage_people`) یا «سرپرست‌بودن» (`is_manager_tier` — زیرمجموعه
    دارد یا پرمیشنِ ناظر) لازم است؛ در حالتِ دوم فردِ تازه خودکار **زیردستِ خودِ ساینده**
    می‌شود (وگرنه فردی می‌ساخت که خودش دیگر اجازه‌ی مدیریتش را نداشت)."""
    org = getattr(request, 'organization', None)
    full_access = has_perm(request, 'manage_people')
    if not org or not (full_access or is_manager_tier(request)):
        raise PermissionDenied('دسترسیِ افزودنِ فرد را نداری')
    d = _body(request)
    full_name = (d.get('full_name') or '').strip()
    if not full_name:
        return JsonResponse({'detail': 'نام لازم است'}, status=400)
    my_colleague = getattr(request.user, 'colleague', None)
    colleague = Colleague.objects.create(
        full_name=full_name, phone=(d.get('phone') or '').strip(),
        organization=org, created_by=request.user,
        manager=None if full_access else my_colleague)
    resp = _grant_access(request, org, colleague, d, allow_elevated_roles=full_access)
    if resp.status_code >= 400:
        colleague.delete()
        return resp
    return JsonResponse({'ok': True, 'id': colleague.id}, status=201)


@login_required
@require_http_methods(['POST'])
def colleague_revoke_invite(request, pk):
    """دعوت‌نامه‌ی در انتظارِ این همکار را لغو می‌کند (حذف، نه رد — تا بشود دوباره دعوت کرد)."""
    from accounts.models import Invite

    colleague = get_object_or_404(Colleague, pk=pk)
    if not can_manage_colleague(request, colleague):
        raise PermissionDenied('دسترسیِ این فرد را نداری')
    Invite.objects.filter(colleague=colleague, status=Invite.PENDING).delete()
    return JsonResponse({'ok': True})


# ── حضورغیاب (worktracker) — عینِ داشبورد و پروفایلِ خودِ worktracker ──
def _today_task_stats(colleague_ids):
    """برای هر همکار: تسک‌های انجام‌شدهٔ امروز + زمانِ تایمرشان (به‌اضافهٔ تایمرِ در حالِ اجرا)
    تا کنارِ ساعتِ حضور «حاضر بوده ولی کاری ثبت نکرده» دیده شود. کارِ شخصی حساب نمی‌شود."""
    from django.utils import timezone
    today = timezone.localdate()
    now = timezone.now()
    out = {i: {'done': 0, 'minutes': 0, 'running': None} for i in colleague_ids}
    base = Task.objects.filter(assignee_id__in=colleague_ids, project__personal_owner__isnull=True)
    for r in (base.filter(status__in=[Task.DONE, Task.PENDING], done_date=today)
              .values('assignee_id').annotate(n=Count('id'), m=Sum('spent_minutes'))):
        out[r['assignee_id']].update(done=r['n'], minutes=r['m'] or 0)
    for t in base.filter(timer_started_at__isnull=False).only('id', 'title', 'assignee_id', 'timer_started_at'):
        o = out[t.assignee_id]
        o['minutes'] += max(int((now - t.timer_started_at).total_seconds() // 60), 0)
        o['running'] = t.title
    return out


class AttendanceBoardView(LoginRequiredMixin, View):
    """«حضور و غیاب»: کارتِ امروزِ هر فرد (عینِ صفحهٔ اولِ worktracker) + کارِ ثبت‌شده در پنل."""

    def get(self, request):
        from django.shortcuts import render
        from . import worktracker as wt
        from .access import attendance_visible_ids
        ids = attendance_visible_ids(request)
        qs = Colleague.objects.filter(status=Colleague.ACTIVE).exclude(worktracker_username='')
        if ids is not None:
            qs = qs.filter(id__in=ids)
        cols = list(qs.order_by('full_name'))
        today = wt.today_all() if cols else {}
        stats = _today_task_stats([c.id for c in cols])
        items = []
        for c in cols:
            d = today.get(c.worktracker_username)
            s = stats.get(c.id)
            if d and d.get('sum_minutes'):
                s['ratio'] = min(round(s['minutes'] * 100 / d['sum_minutes']), 999)
            items.append({'c': c, 'wt': d, 'tasks': s})
        items.sort(key=lambda x: (not (x['wt'] and x['wt'].get('online')), not x['wt'] or not x['wt'].get('records')))
        return render(request, 'colleagues/attendance.html', {
            'items': items, 'wt_configured': wt.is_configured(), 'page_title': 'حضور و غیاب'})


@login_required
def attendance_fragment(request, pk):
    """تبِ «حضور غیاب»ِ سینگلِ فرد (عینِ پروفایلِ worktracker) — جدا و تنبل لود می‌شود تا
    صفحهٔ فرد منتظرِ سامانهٔ حضورغیاب نماند. `?days=` (۷ تا ۳۱) برای «بیشتر»."""
    from django.shortcuts import render
    from . import worktracker as wt
    from .access import attendance_visible_ids
    c = get_object_or_404(Colleague, pk=pk)
    ids = attendance_visible_ids(request)
    if ids is not None and c.id not in ids:
        raise PermissionDenied
    try:
        days = min(max(int(request.GET.get('days', 7)), 1), 31)
    except ValueError:
        days = 7
    detail = wt.user_detail(c.worktracker_username, days=days) if c.worktracker_username else None
    return render(request, 'colleagues/_attendance_tab.html', {
        'colleague': c, 'wt_username': c.worktracker_username, 'wt_configured': wt.is_configured(),
        'wt_detail': detail, 'days': days, 'more_days': min(days + 7, 31) if days < 31 else None})
