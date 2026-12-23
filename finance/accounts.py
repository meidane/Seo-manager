"""حسابِ همکاران و پروژه‌ها در یک نگاه — منبعِ واحدِ صفحه‌های «حقوق» و «حساب پروژه‌ها» و ابزارهای MCP.

- **حقوق (FIFO):** پرداخت‌ها به ترتیب روی قدیمی‌ترین ماه می‌نشینند، نه بر اساسِ تاریخِ واریز؛ پس حقوقِ آبان
  که اولِ آذر پرداخت شده، «آبان» را تسویه می‌کند. پرداختِ بیشتر از کلِ حقوق‌های ثبت‌شده = `advance`
  (یا پیش‌پرداخت است یا حقوقِ ماهِ بعد هنوز ثبت نشده). `balance` دقیقاً = `balances.salary_balances`.
- **پروژه:** فاکتورشده/دریافتی/هزینه تفکیک‌آگاه (`alloc`)، فاکتورهای باز با FIFO، `balance` = `balances.project_balances`.
"""
from collections import defaultdict

from django.db.models import Q

from .models import Category, Invoice, Payroll, Transaction, TransactionSplit


# ───────────── حقوق ─────────────
def salary_payments(colleague_ids=None):
    """{colleague_id: [{date, amount, tx, desc, bank, split}]} — فقط برداشت‌ها، قدیمی → جدید."""
    cq = Category.objects.filter(colleague__isnull=False)
    if colleague_ids is not None:
        cq = cq.filter(colleague_id__in=colleague_ids)
    cat_col = dict(cq.values_list('id', 'colleague_id'))
    out = defaultdict(list)
    if not cat_col:
        return out
    seen = set()
    for t in (Transaction.objects.filter(categories__in=cat_col, splits__isnull=True, withdrawal__gt=0)
              .select_related('bank_account').prefetch_related('categories').distinct()):
        for c in t.categories.all():
            if c.id in cat_col and (t.id, c.id) not in seen:
                seen.add((t.id, c.id))
                out[cat_col[c.id]].append({'date': t.date, 'amount': int(t.withdrawal), 'tx': t.id,
                                           'desc': t.note or t.description, 'bank': t.bank_account.name, 'split': False})
    for s in (TransactionSplit.objects.filter(category__in=cat_col, transaction__withdrawal__gt=0,
                                              transaction__in=Transaction.objects.all())
              .select_related('transaction__bank_account')):
        t = s.transaction
        out[cat_col[s.category_id]].append({'date': t.date, 'amount': abs(int(s.amount or 0)), 'tx': t.id,
                                            'desc': s.note or t.note or t.description, 'bank': t.bank_account.name, 'split': True})
    for v in out.values():
        v.sort(key=lambda x: (x['date'], x['tx']))
    return out


def salary_accounts(colleague_ids=None):
    """{colleague_id: {months: [...], owed, paid, balance, open, advance, payments}}؛ هر ماه:
    {key:(y,m), id, items, owed, paid, open}. قدیمی → جدید."""
    pays = salary_payments(colleague_ids)
    pq = Payroll.objects.prefetch_related('items').order_by('year', 'month', 'id')
    if colleague_ids is not None:
        pq = pq.filter(colleague_id__in=colleague_ids)
    by_col = defaultdict(list)
    for p in pq:
        by_col[p.colleague_id].append(p)
    out = {}
    for cid in set(by_col) | set(pays):
        paid = sum(x['amount'] for x in pays.get(cid, []))
        slips = []
        for p in by_col.get(cid, []):
            items = [{'title': i.title, 'amount': int(i.amount)} for i in p.items.all()]
            slips.append((p, items, sum(i['amount'] for i in items)))
        owed = sum(x[2] for x in slips)
        # ماهی که جمعش منفی است (فقط کسورات) مثلِ پرداخت به اعتبار اضافه می‌شود
        pool, months = paid - sum(min(x[2], 0) for x in slips), []
        for p, items, total in slips:
            use = min(total, max(pool, 0))
            if total > 0:
                pool -= use
            months.append({'key': (p.year, p.month), 'id': p.id, 'name': p.month_name, 'items': items,
                           'owed': total, 'paid': use, 'open': total - use})
        bal = owed - paid
        out[cid] = {'months': months, 'owed': owed, 'paid': paid, 'balance': bal,
                    'open': max(bal, 0), 'advance': max(-bal, 0), 'payments': pays.get(cid, [])}
    return out


def salary_month(acc, key):
    """وضعیتِ یک نفر در یک ماه: {row, prior_open, open_to, later_owed}. `open_to` = بدهیِ ما تا پایانِ همان ماه."""
    row, prior, later = None, 0, 0
    for m in (acc or {}).get('months', []):
        if m['key'] == key:
            row = m
        elif m['key'] < key:
            prior += m['open']
        else:
            later += m['owed']
    return {'row': row, 'prior_open': prior, 'open_to': prior + (row['open'] if row else 0), 'later_owed': later}


def last_payroll_before(colleague_id, key):
    y, m = key
    return (Payroll.objects.filter(colleague_id=colleague_id).filter(Q(year__lt=y) | Q(year=y, month__lt=m))
            .prefetch_related('items').order_by('-year', '-month').first())


# ───────────── پروژه‌ها ─────────────
def invoice_rows(project_ids=None, start=None, end=None):
    """(فاکتورها با جمع و ماندهٔ باز, دریافتیِ هر پروژه). FIFO: دریافتی از قدیمی‌ترین فاکتور کم می‌شود."""
    from .alloc import by_project
    iq = Invoice.objects.select_related('project').prefetch_related('lines__category').order_by('issue_date', 'id')
    if project_ids:
        iq = iq.filter(project_id__in=project_ids)
    invs = list(iq)
    pids = {i.project_id for i in invs if i.project_id}
    tx = Transaction.objects.filter(Q(project_id__in=pids) | Q(splits__project_id__in=pids)).distinct()
    received = {p: v[0] for p, v in by_project(tx).items() if p in pids}
    left = dict(received)
    out = []
    for i in invs:
        total = int(i.grand_total)
        pay = min(total, max(0, left.get(i.project_id, 0)))
        left[i.project_id] = left.get(i.project_id, 0) - pay
        if (start and i.issue_date < start) or (end and i.issue_date > end):
            continue
        out.append({'inv': i, 'total': total, 'open': total - pay})
    return out, received


def project_accounts(project_ids=None, start=None, end=None):
    """{project_id: {...}}. بازه فقط روی `invoiced/received/spent` اثر دارد؛ `due/advance/open_n/oldest/balance` همیشه کلی‌اند."""
    from .alloc import by_project
    from .balances import project_balances
    tq = Transaction.objects.filter(Q(project__isnull=False) | Q(splits__project__isnull=False)).distinct()
    if project_ids:
        tq = tq.filter(Q(project_id__in=project_ids) | Q(splits__project_id__in=project_ids))
    all_tx = by_project(tq)
    flow = by_project(tq.filter(date__range=(start, end))) if start and end else all_tx
    rows, _ = invoice_rows(project_ids)
    want = set(project_ids or [])
    pids = {p for p in all_tx if p} | {r['inv'].project_id for r in rows if r['inv'].project_id}
    if want:
        pids &= want
    acc = {p: {'invoiced': 0, 'received': flow.get(p, (0, 0))[0], 'spent': flow.get(p, (0, 0))[1],
               'inv_all': 0, 'rec_all': all_tx.get(p, (0, 0))[0], 'open_n': 0, 'oldest': None, 'last_invoice': None} for p in pids}
    for r in rows:
        a = acc.get(r['inv'].project_id)
        if a is None:
            continue
        d = r['inv'].issue_date
        a['inv_all'] += r['total']
        a['last_invoice'] = d
        if not (start and end) or start <= d <= end:
            a['invoiced'] += r['total']
        if r['open'] > 0:
            a['open_n'] += 1
            a['oldest'] = a['oldest'] or d
    bal = project_balances(list(pids))
    for p, a in acc.items():
        diff = a['inv_all'] - a['rec_all']
        a.update(due=max(diff, 0), advance=max(-diff, 0), profit=a['received'] - a['spent'], balance=bal.get(p, 0))
    return acc


# ───────────── ماه به ماه ─────────────
def months_summary(limit=12):
    """آخرین `limit` ماهِ شمسیِ دارای گردش (جدید → قدیم): فاکتورشده، دریافتی پروژه‌ها، حقوقِ پرداختی، کلِ واریز/برداشت."""
    from datetime import timedelta

    from core.jalali import MONTH_NAMES, g2j, j2g

    from .alloc import shares
    sal = set(Category.objects.filter(is_salary=True).values_list('id', flat=True))
    g = defaultdict(lambda: {'invoiced': 0, 'received': 0, 'salary': 0, 'in': 0, 'out': 0})

    def key(d):
        j = g2j(d)
        return j.year, j.month

    for t, p, cats, dep, wd in shares(Transaction.objects.prefetch_related('categories', 'splits')):
        v = g[key(t.date)]
        v['in'] += dep
        v['out'] += wd
        if p:
            v['received'] += dep
        if sal.intersection(cats):
            v['salary'] += wd
    for i in Invoice.objects.prefetch_related('lines'):
        g[key(i.issue_date)]['invoiced'] += int(i.grand_total)
    out = []
    for (y, m) in sorted(g, reverse=True)[:limit]:
        v = g[(y, m)]
        nxt = j2g(y + (m == 12), m % 12 + 1, 1)
        out.append(dict(v, year=y, month=m, name=MONTH_NAMES[m - 1], net=v['in'] - v['out'],
                        start=j2g(y, m, 1), end=nxt - timedelta(days=1)))
    return out
