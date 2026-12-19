"""تولید تنبلِ تسک‌های تکرارشونده.

اصل: همیشه یک تسکِ واقعیِ فعال + یک پیش‌نما (placeholder) جلوتر. با done شدنِ تسکِ
فعلی، پیش‌نما واقعی می‌شود و یک پیش‌نمای تازه ساخته می‌شود.
"""
from .models import Task

# فیلدهایی که موقعِ ساختِ رخدادِ بعدی از تسکِ مبدأ کپی می‌شوند
_COPY = [
    'project_id', 'assignee_id', 'task_type', 'type_def_id', 'update_type',
    'title', 'description', 'planned_time', 'priority', 'stars', 'estimate_minutes',
    'word_count', 'keywords', 'lsi_keywords', 'seo_title', 'current_rank',
    'published_url', 'source_url', 'media_name', 'media_cost', 'anchor_text',
    'target_url', 'link_type', 'link_count', 'custom', 'organization_id', 'personal_lane',
]


def series_members():
    # An undone, never-activated preview is not a real occurrence.
    return Task.all_objects.exclude(is_placeholder=True, deleted_at__isnull=False)


def occurrence_label(t):
    """«(۱۵ مهر) #۲» — روزِ برنامهٔ همین رخداد + شمارهٔ آن در سری (بی‌تاریخ: فقط «#۲»)."""
    from core.jalali import MONTH_NAMES, g2j, to_fa_digits
    num = '#' + to_fa_digits(t.occurrence)
    if not t.planned_date:
        return num
    jd = g2j(t.planned_date)
    return f'({to_fa_digits(jd.day)} {MONTH_NAMES[jd.month - 1]}) {num}'


def numbered(tasks):
    # Stable creation order, including deleted occurrences so later numbers never shift on soft delete.
    rows = list(tasks or [])
    series = {t.recurrence_id for t in rows if t.recurrence_id}
    if series:
        counts = {}
        ranks = {}
        for rule, pk in series_members().filter(recurrence_id__in=series).order_by('id').values_list('recurrence_id', 'id'):
            counts[rule] = counts.get(rule, 0) + 1
            ranks[pk] = counts[rule]
        for t in rows:
            if t.pk in ranks:
                t.occurrence = ranks[t.pk]
                t.occurrence_label = occurrence_label(t)
                t.display_title = f'{t.title} {t.occurrence_label}'
    return rows


def _clone(src, planned_date, placeholder):
    data = {f: getattr(src, f) for f in _COPY}
    t = Task(**data)
    t.planned_date = planned_date
    t.status = Task.TODO
    t.done_date = None
    t.recurrence_id = src.recurrence_id
    t.is_placeholder = placeholder
    t.save()
    return t


def create_placeholder(src):
    """یک پیش‌نمای بعدی برای سریِ src بساز (با رعایتِ سقفِ count/end_date)."""
    rule = src.recurrence
    if not rule or not rule.active:
        return None
    total = series_members().filter(recurrence=rule).count()
    if rule.count and total >= rule.count:
        return None
    nd = rule.next_date(src.planned_date)
    if rule.end_date and nd > rule.end_date:
        return None
    return _clone(src, nd, placeholder=True)


def start_series(task):
    """پس از ساختِ تسکِ اولِ یک سری، اولین پیش‌نما را بساز."""
    return create_placeholder(task)


def advance(task, journal=None):
    """تسکِ واقعیِ done → پیش‌نمای بعدی را واقعی کن و پیش‌نمای تازه بساز."""
    rule = task.recurrence
    if not rule or task.is_placeholder or not rule.active:
        return
    ph = (series_members().filter(recurrence=rule, is_placeholder=True)
          .order_by('planned_date').first())
    if ph:
        before = journal.snap(ph) if journal else None
        ph.is_placeholder = False
        ph.save(update_fields=['is_placeholder'])
        if journal:
            journal.note_update(ph, before)
        new = create_placeholder(ph)
    else:
        new = create_placeholder(task)
    if new and journal:
        journal.note_create(new)
