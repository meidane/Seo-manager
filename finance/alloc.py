"""تخصیصِ تراکنش‌ها با درنظرگرفتنِ تفکیک — منبعِ واحدِ هر جمع‌زدنِ «بر اساسِ بابت/پروژه».

تراکنشِ تفکیک‌شده تخصیصش در `TransactionSplit` است، نه خودش: هر اسپلیت یک سهم با پروژه/بابتِ
خودش و جهتِ (واریز/برداشتِ) تراکنشِ والد؛ باقیِ تفکیک‌نشده (اگر جمعِ اسپلیت‌ها کمتر از اصل باشد)
سهمِ بی‌تخصیص است. تراکنشِ عادی = یک سهم با پروژه/بابت‌های خودش (چندبابتی = مبلغ در هر بابت
نمایش داده می‌شود، مثلِ قبل).
"""


def shares(qs):
    """برای هر تراکنشِ qs: (t, project_id, [category_id...], deposit, withdrawal).
    qs بهتر است `prefetch_related('categories', 'splits')` داشته باشد."""
    for t in qs:
        dep, wd = int(t.deposit or 0), int(t.withdrawal or 0)
        splits = list(t.splits.all())
        if not splits:
            yield t, t.project_id, [c.id for c in t.categories.all()], dep, wd
            continue
        used = 0
        for s in splits:
            amt = abs(int(s.amount or 0))
            used += amt
            yield t, s.project_id, ([s.category_id] if s.category_id else []), (amt if dep else 0), (amt if not dep else 0)
        rest = (dep or wd) - used
        if rest > 0:
            yield t, None, [], (rest if dep else 0), (rest if not dep else 0)


def by_category(qs):
    """{category_id|None: [deposit, withdrawal]} — None = بدونِ بابت."""
    out = {}
    for _t, _p, cats, d, w in shares(qs.prefetch_related('categories', 'splits')):
        for c in (cats or [None]):
            v = out.setdefault(c, [0, 0])
            v[0] += d
            v[1] += w
    return out


def by_project(qs):
    """{project_id|None: [deposit, withdrawal]}."""
    out = {}
    for _t, p, _c, d, w in shares(qs.prefetch_related('categories', 'splits')):
        v = out.setdefault(p, [0, 0])
        v[0] += d
        v[1] += w
    return out
