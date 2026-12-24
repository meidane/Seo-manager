"""API‌های JSON بستهٔ سئو — بدون DRF. دو دسته:
۱) مدیریتِ کلمات/صفحاتِ ردیابی‌شده (از تبِ «کلمات کلیدی» پروژه، سشنِ کاربرِ لاگین‌شده).
۲) **افزونهٔ مرورگر** (`tracked_domains`, `ext_queue`, `rank_ingest`) با `ext_token_required`: کلیدِ محدودی که از
   قبل داخلِ بستهٔ افزونه است (`seo/ext.py`). سشن به‌کار نمی‌آید چون SameSite=Lax کوکی را در fetchِ کراس‌سایت نمی‌فرستد.
`token_required` = توکنِ کاملِ API (`/settings/api-tokens/`)، برای اتصال‌های دیگر (`connector`)."""
import json
from datetime import date
from functools import wraps
from urllib.parse import urlparse

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from accounts.models import APIToken
from accounts.tenancy import set_current_org
from core.jalali import parse_jalali
from projects.models import Project

from projects.access import accessible_project_ids

from .match import find_tracked, norm_kw
from .models import KeywordRankSnapshot, TrackedKeyword


def _body(request):
    try:
        return json.loads(request.body or '{}')
    except json.JSONDecodeError:
        return {}


def _authenticate_token(request, scope=''):
    auth = request.META.get('HTTP_AUTHORIZATION', '')
    if not auth.startswith('Token '):
        return None
    token = APIToken.authenticate(auth[len('Token '):].strip(), scope)
    if token:
        set_current_org(token.organization)
        request.user = token.user
        token.touch()
    return token


def token_required(view):
    """برای ویوهایی که داده می‌نویسند و افزونه صداشان می‌زند: **فقط توکن**، بدونِ
    مسیرِ جایگزینِ سشن. این‌طور نیازی به معاف‌کردنِ CSRF نیست — توکن اصلاً کوکیِ سشن
    نیست که CSRF رویش معنا داشته باشد (مثلِ همه‌ی auth‌های Bearer-token)."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not _authenticate_token(request):
            return JsonResponse({'detail': 'توکنِ API نامعتبر یا غایب است'}, status=401)
        return view(request, *args, **kwargs)
    return wrapper


def _normalize_host(value):
    """میزبان را برای مقایسه یکدست می‌کند: بدون www.، حروفِ کوچک."""
    host = (value or '').strip().lower()
    if '//' in host:
        host = urlparse(host).hostname or ''
    host = host.split('/')[0].split(':')[0]
    return host[4:] if host.startswith('www.') else host


# ── مدیریتِ کلمات/صفحات (تبِ کلمات‌کلیدیِ پروژه) ──────────────────────────

@login_required
@require_http_methods(['POST'])
def keyword_add(request):
    """افزودنِ «صفحهٔ مهم» + چند کلمهٔ کلیدی با آن، به‌صورتِ دستی.
    بدنه: {project, page_url, keywords: [str | {keyword, starred}, ...]} — ستاره = «کلمهٔ اصلی»
    (از مودال برای هر کلمه جدا؛ رشتهٔ خالی = سازگاری با قبل = ستاره‌دار)."""
    data = _body(request)
    project = get_object_or_404(Project, pk=data.get('project'))
    page_url = (data.get('page_url') or '').strip()
    keywords = []
    for k in (data.get('keywords') or []):
        kw, star = (k.get('keyword'), bool(k.get('starred'))) if isinstance(k, dict) else (k, True)
        if kw and str(kw).strip():
            keywords.append((str(kw).strip(), star))
    if not page_url or not keywords:
        return JsonResponse({'detail': 'لینک صفحه و حداقل یک کلمه کلیدی لازم است'}, status=400)
    created = []
    for kw, star in keywords:
        tk, _ = TrackedKeyword.objects.update_or_create(
            project=project, page_url=page_url, keyword=kw,
            defaults={'is_manual': True, 'is_starred': star})
        created.append(tk.id)
    return JsonResponse({'ok': True, 'ids': created}, status=201)


@login_required
@require_http_methods(['PATCH', 'DELETE'])
def keyword_edit(request, pk):
    tk = get_object_or_404(TrackedKeyword, pk=pk)
    if request.method == 'DELETE':
        tk.delete()
        return JsonResponse({'ok': True})
    data = _body(request)
    if 'keyword' in data:
        tk.keyword = (data['keyword'] or '').strip() or tk.keyword
    if 'page_url' in data:
        tk.page_url = (data['page_url'] or '').strip() or tk.page_url
    if 'is_starred' in data:
        tk.is_starred = bool(data['is_starred'])
    tk.save()
    return JsonResponse({'ok': True, 'id': tk.id, 'is_starred': tk.is_starred})


@login_required
@require_http_methods(['PATCH'])
def page_rename(request):
    """تغییرِ نامِ یک «صفحه» = تغییرِ `page_url` روی همهٔ کلماتِ زیرِ آن، یک‌جا.
    بدنه: {project, old_url, new_url}"""
    data = _body(request)
    project = get_object_or_404(Project, pk=data.get('project'))
    old_url, new_url = (data.get('old_url') or '').strip(), (data.get('new_url') or '').strip()
    if not old_url or not new_url:
        return JsonResponse({'detail': 'لینکِ قدیم و جدید لازم است'}, status=400)
    n = TrackedKeyword.objects.filter(project=project, page_url=old_url).update(page_url=new_url)
    return JsonResponse({'ok': True, 'updated': n})


@login_required
@require_http_methods(['PATCH'])
def page_star(request):
    """ستاره‌دار/بی‌ستاره‌کردنِ یک «صفحه» = روی همهٔ کلماتِ زیرِ آن یک‌جا.
    بدنه: {project, page_url, is_starred}"""
    data = _body(request)
    project = get_object_or_404(Project, pk=data.get('project'))
    page_url = (data.get('page_url') or '').strip()
    n = TrackedKeyword.objects.filter(project=project, page_url=page_url).update(
        is_starred=bool(data.get('is_starred')))
    return JsonResponse({'ok': True, 'updated': n})


@login_required
@require_http_methods(['GET', 'POST'])
def keyword_history(request, pk):
    """تاریخچهٔ روزانهٔ یک کلمه (۹۰ روزِ اخیر) + امکانِ ثبتِ/اصلاحِ دستیِ یک روز.
    POST بدنه: {date: 'YYYY-MM-DD', position: int}"""
    tk = get_object_or_404(TrackedKeyword, pk=pk)
    if request.method == 'POST':
        data = _body(request)
        try:
            d = parse_jalali(data.get('date', ''))   # شمسی
            if not d:
                raise ValueError
            pos = int(data.get('position'))
        except (ValueError, TypeError):
            return JsonResponse({'detail': 'تاریخ/جایگاهِ نامعتبر'}, status=400)
        if pos < 1:
            return JsonResponse({'detail': 'جایگاه باید حداقل ۱ باشد'}, status=400)
        snap, _ = KeywordRankSnapshot.objects.update_or_create(
            keyword=tk, date=d, defaults={'position': pos, 'source': 'ext'})   # دستی = قطعی؛ سرچ کنسول رویش ننویسد
        return JsonResponse({'ok': True, 'date': str(snap.date), 'position': snap.position})
    snaps = tk.snapshots.order_by('-date')[:90]
    return JsonResponse({'snapshots': [{'date': str(s.date), 'position': s.position} for s in snaps]})


@login_required
@require_http_methods(['POST'])
def keyword_bulk(request):
    """کارِ گروهی روی ردیف‌های انتخاب‌شده. بدنه: {ids, action: star|unstar|delete}"""
    data = _body(request)
    ids = [int(i) for i in data.get('ids') or [] if str(i).isdigit()]
    qs = TrackedKeyword.objects.filter(pk__in=ids, project_id__in=accessible_project_ids(request))
    action = data.get('action')
    if action in ('star', 'unstar'):
        n = qs.update(is_starred=action == 'star')
    elif action == 'delete':
        n = qs.count()
        qs.delete()
    else:
        return JsonResponse({'detail': 'کارِ نامعتبر'}, status=400)
    return JsonResponse({'ok': True, 'count': n})


# ── افزونهٔ مرورگر (کلیدِ محدودِ `scope='rank'` داخلِ خودِ بسته؛ `seo/ext.py`) ──────

def ext_token_required(view):
    """توکنِ کامل یا کلیدِ محدودِ افزونه. فقط روی اندپوینت‌های همین بخش بگذار."""
    @csrf_exempt
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not _authenticate_token(request, 'rank'):
            return JsonResponse({'detail': 'کلیدِ افزونه دیگر معتبر نیست؛ نسخهٔ تازه را از پنل بگیر'}, status=401)
        return view(request, *args, **kwargs)
    return wrapper


def _tracked_projects():
    return list(Project.objects.filter(track_keyword_rank=True).exclude(domain=''))


@ext_token_required
@require_http_methods(['GET'])
def tracked_domains(request):
    """دامنه‌هایی که افزونه باید در نتایجِ گوگل زیر نظر بگیرد + نسخهٔ تازهٔ افزونه (برای پیامِ «به‌روزرسانی»)."""
    from .ext import source_version
    return JsonResponse({
        'domains': [{'project': p.id, 'name': p.name, 'domain': _normalize_host(p.domain)} for p in _tracked_projects()],
        'version': source_version(),
    })


@ext_token_required
@require_http_methods(['GET'])
def ext_queue(request):
    """کلماتِ مهم (ستاره‌دار) برای بررسیِ امروز — اول آن‌ها که امروز با افزونه دیده نشده‌اند، قدیمی‌ترین بررسی اول."""
    from django.db.models import Max, Q
    today = date.today()
    pids = {p.id: p for p in _tracked_projects()}
    tks = list(TrackedKeyword.objects.filter(is_starred=True, project_id__in=pids)
               .annotate(seen=Max('snapshots__date', filter=Q(snapshots__source='ext'))))
    tks.sort(key=lambda t: (t.seen == today, t.seen or date.min, t.project_id, t.keyword))
    out, dup = [], set()
    for t in tks:
        k = (t.project_id, norm_kw(t.keyword))
        if k in dup:
            continue
        dup.add(k)
        out.append({'id': t.id, 'keyword': t.keyword, 'project': pids[t.project_id].name,
                    'domain': _normalize_host(pids[t.project_id].domain), 'today': t.seen == today,
                    'days': (today - t.seen).days if t.seen else None})
    return JsonResponse({'items': out})


def _save_rank(projects, tracked, keyword, url, position, d):
    """یک مشاهده → {project, keyword_id, position, prev, change, starred} یا None اگر دامنه مالِ ما نیست."""
    host = _normalize_host(url)
    project = next((p for p in projects if host == _normalize_host(p.domain)
                    or host.endswith('.' + _normalize_host(p.domain))), None)
    if not project:
        return None
    if project.id not in tracked:
        tracked[project.id] = list(TrackedKeyword.all_objects.filter(project=project))
    tk = find_tracked(project, keyword, url, tracked[project.id])   # نشانی/کلمهٔ نرمال‌شده → همان کلمهٔ تسک، نه رکوردِ تکراری
    if tk is None:
        tk = TrackedKeyword.objects.create(project=project, page_url=url[:500], keyword=keyword[:255], is_manual=False, is_starred=False)
        tracked[project.id].append(tk)
    prev = tk.snapshots.filter(date__lt=d).order_by('-date').values_list('position', flat=True).first()
    snap = KeywordRankSnapshot.objects.filter(keyword=tk, date=d).first()
    if snap and snap.source == 'ext' and snap.position <= position:
        position = snap.position   # همان روز: بهترین جایگاهِ افزونه می‌ماند (چند نتیجه از یک سایت در یک صفحه)
    else:
        KeywordRankSnapshot.objects.update_or_create(
            keyword=tk, date=d, defaults={'position': position, 'seen_url': url[:500], 'source': 'ext'})
    return {'project': project.id, 'keyword_id': tk.id, 'position': position, 'prev': prev,
            'change': prev - position if prev else None, 'starred': tk.is_starred}


@ext_token_required
@require_http_methods(['POST'])
def rank_ingest(request):
    """ثبتِ مشاهدهٔ افزونه. بدنه: {keyword, results: [{url, position}]} (یک درخواست برای هر صفحهٔ نتایج)
    یا قالبِ نسخهٔ قدیمی {url, keyword, position}. دامنهٔ ناآشنا بی‌سروصدا نادیده گرفته می‌شود."""
    data = _body(request)
    keyword = str(data.get('keyword') or '').strip()
    single = 'results' not in data
    rows = [data] if single else data['results']
    if not keyword or not isinstance(rows, list):
        return JsonResponse({'detail': 'url، keyword و position لازم است'}, status=400)
    clean = []
    for r in rows[:50]:
        try:
            url, pos = str(r.get('url') or '').strip(), int(r.get('position'))
        except (TypeError, ValueError, AttributeError):
            return JsonResponse({'detail': 'جایگاهِ نامعتبر'}, status=400)
        if not url or not 1 <= pos <= 1000:
            return JsonResponse({'detail': 'url، keyword و position لازم است'}, status=400)
        clean.append((url, pos))
    projects, tracked, today = _tracked_projects(), {}, date.today()
    out = [_save_rank(projects, tracked, keyword, url, pos, today) for url, pos in clean]
    if single:
        return JsonResponse({'matched': bool(out[0]), **(out[0] or {})})
    return JsonResponse({'results': out})
