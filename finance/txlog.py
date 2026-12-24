"""تاریخچهٔ سبکِ تراکنش‌ها — منبعِ واحدِ ثبت و برگرداندن.

هر جا پروژه/بابت/توضیح/تفکیکِ تراکنش عوض می‌شود، داخلِ `with track(txs, action, user):` انجام شود؛ فقط
تراکنش‌هایی که واقعاً عوض شده‌اند یک ردیفِ `TxLog` می‌گیرند (ورودِ اکسل ثبت نمی‌شود). حذفِ بابت/پروژه با
سیگنال (`finance/signals.py`) ثبت می‌شود، چون بی‌صدا از همهٔ تراکنش‌ها برداشته می‌شود.
"""
import uuid
from contextlib import contextmanager

from django.db import transaction as db

from .models import Category, Transaction, TransactionSplit, TxLog

FIELDS = ('project', 'categories', 'note', 'splits')


def _ref(o):
    return [o.id, o.name] if o else None


def snap(ids):
    """{tx_id: state} — تازه از دیتابیس؛ نام‌ها هم ذخیره می‌شوند تا بعد از حذفِ بابت/پروژه خوانا بماند."""
    qs = (Transaction.all_objects.filter(id__in=list(ids)).select_related('project')
          .prefetch_related('categories', 'splits__project', 'splits__category'))
    return {t.id: {
        'project': _ref(t.project), 'categories': sorted(_ref(c) for c in t.categories.all()), 'note': t.note,
        'splits': [[int(s.amount or 0), _ref(s.project), _ref(s.category), s.note] for s in t.splits.all()]} for t in qs}


def is_empty(state):
    return not (state.get('project') or state.get('categories') or state.get('splits'))


def write(before, after, action, user=None, detail=''):
    changed = [i for i in before if before[i] != after.get(i)]
    if not changed:
        return 0
    group = uuid.uuid4().hex
    orgs = dict(Transaction.all_objects.filter(id__in=changed).values_list('id', 'organization_id'))
    TxLog.all_objects.bulk_create([
        TxLog(transaction_id=i, group=group, action=action, detail=detail[:200], user=user if getattr(user, 'pk', None) else None,
              before={k: before[i][k] for k in FIELDS if before[i][k] != after[i][k]},
              after={k: after[i][k] for k in FIELDS if before[i][k] != after[i][k]},
              emptied=is_empty(after[i]) and not is_empty(before[i]), organization_id=orgs.get(i))
        for i in changed if i in after], batch_size=500)
    return len(changed)


@contextmanager
def track(ids, action, user=None, detail=''):
    ids = [getattr(t, 'pk', t) for t in ids]
    with db.atomic():
        before = snap(ids)
        yield
        write(before, snap(before), action, user, detail)


def _find(model, ref, org_id, create=False):
    """بابت/پروژهٔ ذخیره‌شده → رکوردِ زنده (با id، وگرنه هم‌نام). بابتِ حذف‌شده دوباره ساخته می‌شود."""
    if not ref:
        return None
    qs = model.all_objects.filter(organization_id=org_id)
    o = qs.filter(id=ref[0]).first() or qs.filter(name=ref[1]).first()
    if not o and create:
        o = model.all_objects.create(name=ref[1], organization_id=org_id)
    return o


def _ids(field, v):
    """فقط شناسه‌ها — تا تغییرِ نامِ بابت/پروژه جلوی برگرداندن را نگیرد."""
    if field == 'project':
        return v and v[0]
    if field == 'categories':
        return sorted(c[0] for c in v or [])
    if field == 'splits':
        return [[s[0], s[1] and s[1][0], s[2] and s[2][0], s[3]] for s in v or []]
    return v or ''


def restore(logs, user=None):
    """برگرداندنِ ردیف‌های لاگ به «قبل». هر فیلدی که بعد از آن دوباره دستی عوض شده دست نمی‌خورد.
    خروجی: (برگشته، ردشده، پروژه‌های حذف‌شده)."""
    from projects.models import Project
    logs = list(logs)
    done, skipped, gone = 0, 0, set()
    with track([x.transaction_id for x in logs], TxLog.RESTORE, user):
        now = snap([x.transaction_id for x in logs])
        for x in logs:
            t, hit = x.transaction, False
            for f, old in x.before.items():
                if _ids(f, now[t.id][f]) != _ids(f, x.after.get(f)):
                    continue
                if f == 'note':
                    Transaction.all_objects.filter(pk=t.pk).update(note=old or '')
                elif f == 'project':
                    p = _find(Project, old, t.organization_id)
                    if old and not p:
                        gone.add(old[1])
                        continue
                    Transaction.all_objects.filter(pk=t.pk).update(project=p)
                elif f == 'categories':
                    t.categories.set([_find(Category, c, t.organization_id, create=True) for c in old or []])
                else:
                    t.splits.all().delete()
                    TransactionSplit.objects.bulk_create([
                        TransactionSplit(transaction=t, amount=a, order=i, note=n or '', project=_find(Project, p, t.organization_id),
                                         category=_find(Category, c, t.organization_id, create=True))
                        for i, (a, p, c, n) in enumerate(old or [])])
                hit = True
            done += hit
            skipped += not hit
    return done, skipped, sorted(gone)


def _txt(field, v):
    if field == 'project':
        return v[1] if v else 'خالی'
    if field == 'categories':
        return '، '.join(c[1] for c in v) if v else 'خالی'
    if field == 'splits':
        return ' + '.join(f'{(s[2] or s[1] or [0, "نامشخص"])[1]} {s[0]:,}' for s in v) if v else 'بدون تفکیک'
    return v or 'خالی'


LABELS = {'project': 'پروژه', 'categories': 'بابت', 'note': 'توضیح', 'splits': 'تفکیک'}


def describe(log):
    """[{label, old, new}] برای نمایش."""
    return [{'label': LABELS[f], 'old': _txt(f, log.before[f]), 'new': _txt(f, log.after.get(f))} for f in FIELDS if f in log.before]


def lost():
    """تراکنش‌های الان‌خالی که **ردی** از پر بودنشان هست (برای «مغایرت‌ها»).
    ردها: لاگِ خالی‌شدن · پیشنهادِ تأییدشده · ویرایشِ دستی بعد از ورودِ اکسل (فقط هشدار؛ مقدارش معلوم نیست).
    خروجی: [{tx, why, fix}] — fix = {'log': id} یا {'project': id|None, 'categories': [ids]} یا None."""
    from datetime import timedelta

    from .models import TxSuggestion
    txs = list(Transaction.objects.filter(project__isnull=True, categories__isnull=True, splits__isnull=True))
    if not txs:
        return []
    ids = [t.id for t in txs]
    logs = {x.transaction_id: x for x in TxLog.objects.filter(transaction_id__in=ids, emptied=True).order_by('id')}
    sug = {s.transaction_id: s for s in TxSuggestion.objects.filter(transaction_id__in=ids, status=TxSuggestion.ACCEPTED)
           .select_related('project')}
    names = dict(Category.objects.values_list('id', 'name'))
    out = []
    for t in txs:
        x, s = logs.get(t.id), sug.get(t.id)
        if x:
            was = '، '.join(d['old'] for d in describe(x) if d['label'] != 'توضیح')
            out.append({'tx': t, 'why': f'قبلاً «{was}» بود ({x.get_action_display()}{": " + x.detail if x.detail else ""})', 'fix': {'log': x.id}})
        elif s and (s.project_id or s.categories):
            cats = [c for c in s.categories or [] if c in names]
            missing = [c for c in s.categories or [] if c not in names]
            what = [s.project.name] if s.project_id else []
            what += [names[c] for c in cats]
            why = 'پیشنهادِ تأییدشده‌اش: ' + ('، '.join(what) or '—')
            if missing:
                why += f' + بابتی که دیگر وجود ندارد (شمارهٔ {"، ".join(map(str, missing))})'
            out.append({'tx': t, 'why': why, 'fix': {'project': s.project_id, 'categories': cats} if what else None})
        elif t.updated_at - t.created_at > timedelta(minutes=2):
            out.append({'tx': t, 'why': 'بعد از ورودِ اکسل دستی ویرایش شده ولی الان خالی است؛ مقدارِ قبلی‌اش جایی ثبت نشده.', 'fix': None})
    return out
