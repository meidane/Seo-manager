"""جایگاهِ کلماتِ کلیدی در گزارش، وصل به ردیابیِ رتبه (`seo/`). منبعِ واحدِ «انتخاب، افزودن، تازه‌سازی» برای UI و MCP.

ردیفِ `auto` با هر تازه‌سازی از `seo.rank.report_positions` پر می‌شود؛ ردیفِ دستی هیچ‌وقت دست نمی‌خورد."""
from seo.match import norm_kw
from seo.models import TrackedKeyword
from seo.rank import report_positions

from .models import ReportKeyword


def _rank_order(r):
    return (not r['tk'].is_starred, r['pos'] is None, r['pos']['position'] if r['pos'] else 0, r['tk'].keyword)


def candidates(report):
    """همهٔ کلماتِ ردیابی‌شدهٔ پروژه با جایگاهِ همین بازه — مهم‌ها اول، بعد آن‌ها که داده دارند."""
    tks = list(TrackedKeyword.objects.filter(project_id=report.project_id))
    pos = report_positions([t.id for t in tks], report.date_from, report.date_to)
    used = {norm_kw(k) for k in report.keywords.values_list('keyword', flat=True)}
    rows = [{'tk': t, 'pos': pos.get(t.id), 'used': norm_kw(t.keyword) in used} for t in tks]
    rows.sort(key=_rank_order)
    seen, out = set(), []
    for r in rows:   # یک کلمه روی چند صفحه → فقط بهترینش
        k = norm_kw(r['tk'].keyword)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def _fill(kw, p):
    if p:
        kw.position, kw.change, kw.as_of = str(p['position']), p['change'], p['date']


def add_tracked(report, ids=None):
    """`ids=None` = همهٔ کلماتِ مهم (ستاره‌دار). کلمهٔ تکراری دوباره اضافه نمی‌شود. خروجی: ردیف‌های ساخته‌شده."""
    want = None if ids is None else {int(i) for i in ids}
    n, made = report.keywords.count(), []
    if want is None:
        rows = [r for r in candidates(report) if r['tk'].is_starred]
    else:   # انتخابِ صریح: همان رکوردی که کاربر تیک زده، حتی اگر همان کلمه روی صفحهٔ دیگری بهتر باشد
        tks = list(TrackedKeyword.objects.filter(project_id=report.project_id, pk__in=want))
        pos = report_positions([t.id for t in tks], report.date_from, report.date_to)
        used = {norm_kw(k) for k in report.keywords.values_list('keyword', flat=True)}
        rows = [{'tk': t, 'pos': pos.get(t.id), 'used': norm_kw(t.keyword) in used} for t in tks]
        rows.sort(key=_rank_order)
    taken = set()
    for r in rows:
        k = norm_kw(r['tk'].keyword)
        if r['used'] or k in taken:
            continue
        taken.add(k)
        kw = ReportKeyword(report=report, order=n + len(made), keyword=r['tk'].keyword[:200], tracked=r['tk'], auto=True)
        _fill(kw, r['pos'])
        kw.save()
        made.append(kw)
    return made


def refresh(report, only=None):
    """ردیف‌های خودکار را با تازه‌ترین دادهٔ بازه پر می‌کند. `only=id` = همان ردیف به حالتِ خودکار برگردد."""
    qs = report.keywords.filter(tracked__isnull=False)
    rows = list(qs.filter(pk=only) if only else qs.filter(auto=True))
    pos = report_positions([k.tracked_id for k in rows], report.date_from, report.date_to)
    changed = []
    for k in rows:
        before = (k.position, k.change, k.as_of, k.auto)
        k.auto = True
        _fill(k, pos.get(k.tracked_id))
        if (k.position, k.change, k.as_of, k.auto) != before:
            changed.append(k)
    ReportKeyword.objects.bulk_update(changed, ['position', 'change', 'as_of', 'auto'])
    return rows
