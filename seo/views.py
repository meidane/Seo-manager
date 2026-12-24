"""ویوهای HTML بستهٔ سئو: تبِ «کلمات کلیدی»ِ پروژه (پارشالِ تنبل)، جزئیاتِ زیرِ ردیف، صفحهٔ نصبِ افزونه."""
from datetime import date

from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.views.decorators.http import require_GET, require_POST

from accounts.access import has_perm, require_perm
from projects.access import accessible_project_ids
from projects.models import Project

from . import ext, rank
from .models import TrackedKeyword


def _project(request, pk):
    if pk not in accessible_project_ids(request):
        raise Http404
    return get_object_or_404(Project, pk=pk)


@login_required
@require_GET
def keywords_tab(request, pk):
    p = _project(request, pk)
    period = rank.resolve_period(request)
    rows = rank.keyword_rows(p, period)
    return render(request, 'seo/_keywords_tab.html', {
        'project': p, 'period': period, 'periods': rank.PERIOD_CHOICES, 'rows': rows,
        'has_star': any(r['is_starred'] for r in rows),
        'page_rows': rank.page_rows(p, period), 'scheduled': rank.scheduled_rows(p),
        'reports': p.reports.order_by('-date_to', '-id')[:15],
    })


@login_required
@require_GET
def keyword_detail(request, pk):
    tk = get_object_or_404(TrackedKeyword.objects.select_related('project'), pk=pk)
    _project(request, tk.project_id)
    snaps = list(tk.snapshots.order_by('-date')[:90])
    return render(request, 'seo/_kw_detail.html', {
        'tk': tk, 'snaps': snaps[:14], 'today': date.today(),
        'chart': rank.sparkline_svg([(s.date, s.position) for s in reversed(snaps)], 600, 90),
        'best': min((s.position for s in snaps), default=None),
        'tasks': rank.tasks_for_keyword(tk.project, tk.keyword),
    })


@login_required
@require_GET
def page_detail(request, pk):
    p = _project(request, pk)
    url = request.GET.get('url', '')
    return render(request, 'seo/_kw_detail.html', {'page_url': url, 'project': p, 'tasks': rank.tasks_for_page(p, url)})


@login_required
def extension_page(request):
    return render(request, 'seo/extension.html', {
        'page_title': 'افزونهٔ رتبهٔ گوگل', 'version': ext.source_version(),
        'can_reset': has_perm(request, 'manage_api_tokens'),
        'projects': Project.objects.filter(track_keyword_rank=True).exclude(domain='')
                           .filter(id__in=accessible_project_ids(request)),
    })


@login_required
@require_GET
def extension_download(request):
    data = ext.build_zip(request.membership.organization, ext.panel_origin(request))
    r = HttpResponse(data, content_type='application/zip')
    r['Content-Disposition'] = 'attachment; filename="rank-tracker.zip"'
    r['Cache-Control'] = 'no-store'
    return r


@login_required
@require_POST
def extension_reset(request):
    ext.reset_key(require_perm(request, 'manage_api_tokens'))
    return JsonResponse({'ok': True})
