"""ابزارهای مالیِ MCPِ پنل — **فقط پیشنهاد** (به خواستِ کاربر ثبتِ مستقیم نداریم): `tx_suggest` یک `TxSuggestion`
با منبعِ «MCP» می‌سازد که در جدولِ تراکنش‌ها کنارِ پیشنهادِ حافظه دیده و با یک کلیک تأیید/رد می‌شود.
پیشنهاد می‌تواند **تفکیک** باشد (`splits`) — تأییدش TransactionSplitها را می‌سازد.

صرفه‌جویی در توکن: خروجی‌ها جدولیِ فشرده‌اند؛ `tx_queue(group=true)` صف را بر اساسِ طرفِ حساب (شبا/کارت) گروه می‌کند
و `tx_suggest(rules=[...])` یک قاعده را روی همهٔ تراکنش‌های بی‌تخصیصِ منطبق می‌زند (بدونِ فرستادنِ تک‌تکِ id).
همهٔ جمع‌ها تفکیک‌آگاه‌اند (`finance.alloc`)."""
import re
from collections import Counter, defaultdict
from itertools import combinations

from django.db.models import Q, Sum
from django.utils import timezone

from finance.accounts import invoice_rows as _invoice_rows
from mcpgate import journal
from mcpgate.panel.ctx import Resolver, ToolError, jd, pdate, table


def _dir(t):
    return 'in' if (t.deposit or 0) > 0 else 'out'


def _amt(t):
    return int((t.deposit or 0) + (t.withdrawal or 0))


def _bank_q(v):
    return Q(bank_account_id=v) if str(v).isdigit() else Q(bank_account__name__icontains=v)


def _splits_cell(t, R):
    sp = list(t.splits.all())
    if not sp:
        return None
    return [[int(s.amount or 0), R.name('project', s.project_id), R.name('category', s.category_id), s.note or None] for s in sp]


_ACCT = re.compile(r'(?<![\d.])\d{3}\.\d{3,4}\.\d{5,}\.\d{1,2}(?![\d.])|(?<!\d)\d{13,20}(?!\d)')


def _party(t, own):
    """کلیدِ طرفِ حساب: شبا/کارت (غیر از حساب‌های خودمان) → شمارهٔ سپرده (۸۵۶.۸۰۰.۵۳۰۵۵۶۶.۱ یا ۱۳ تا ۲۰ رقم)
    → نامِ انتهای شرح («… - رضا اسدی»)."""
    from core.jalali import to_en_digits
    from finance.tx_suggest import signatures
    sg = sorted(signatures(t.description, exclude=own))
    if sg:
        return sg[0]
    d = to_en_digits(t.description or '').strip()
    own_raw = {x[3:] for x in own}
    for m in _ACCT.findall(d):
        if m not in own_raw:
            return 'ac:' + m
    tail = d.rsplit(' - ', 1)[-1] if ' - ' in d else ''
    return ('nm:' + tail[:40]) if tail and not any(ch.isdigit() for ch in tail) else None


# ───────────── صفِ بی‌تخصیص ─────────────
def tx_queue(gate, a):
    from finance.models import Transaction, TxSuggestion
    from finance.tx_suggest import _own_signatures, unassigned_qs
    qs = unassigned_qs().select_related('bank_account')
    if not a.get('include_suggested'):
        qs = qs.exclude(suggestion__status=TxSuggestion.PENDING)
    if a.get('bank'):
        qs = qs.filter(_bank_q(a['bank']))
    if a.get('kind') == 'in':
        qs = qs.filter(deposit__gt=0)
    elif a.get('kind') == 'out':
        qs = qs.filter(withdrawal__gt=0)
    if a.get('group'):
        return _queue_grouped(qs, a, _own_signatures())
    total = qs.count()
    lim, off = min(int(a.get('limit') or 30), 100), int(a.get('offset') or 0)
    rows = [[t.id, jd(t.date), t.bank_account.name, _dir(t), _amt(t), (t.description or '')[:140], t.note or None]
            for t in qs.order_by('-date', '-id')[off:off + lim]]
    out = table(['id', 'date', 'bank', 'dir', 'amount', 'desc', 'note'], rows, total=total,
                next_offset=off + lim if off + lim < total else None)
    if off == 0:   # فقط بارِ اول: نمونهٔ تخصیص‌های قبلی تا الگو دستِ هوش مصنوعی بیاید
        ex = (Transaction.objects.filter(Q(project__isnull=False) | Q(categories__isnull=False)).distinct()
              .select_related('project').prefetch_related('categories').order_by('-date')[:40])
        out['examples'] = table(['dir', 'amount', 'desc', 'project', 'categories', 'note'],
                                [[_dir(t), _amt(t), (t.description or '')[:70], t.project.name if t.project_id else None,
                                  [c.name for c in t.categories.all()] or None, t.note or None] for t in ex])
        out['next'] = ('برای هر تراکنش با tx_suggest پیشنهاد بده (project/categories با نام؛ note کوتاه؛ why یک خط). '
                       'مطمئن نبودی، رد شو. صفِ بزرگ: group=true.')
    return out


def _queue_grouped(qs, a, own):
    """صف بر اساسِ طرفِ حساب: یک ردیف برای هر شبا/کارت/نام + سابقهٔ تخصیصِ همان طرف (از حافظه)."""
    from finance.models import Transaction
    from finance.tx_suggest import _assignment, signatures
    groups = defaultdict(list)
    for t in qs.order_by('-date', '-id'):
        groups[(_party(t, own) or f'tx:{t.id}', _dir(t), t.bank_account.name)].append(t)
    # سابقه: تخصیص‌های قبلیِ همان امضا (یک عبور روی تراکنش‌های تخصیص‌دار)
    keys = {k[0] for k in groups if not k[0].startswith('tx:')}
    hist = defaultdict(Counter)
    if keys:
        R = Resolver()
        assigned = (Transaction.objects.filter(Q(project__isnull=False) | Q(categories__isnull=False) | Q(splits__isnull=False))
                    .distinct().prefetch_related('categories', 'splits'))
        for t in assigned:
            sg = signatures(t.description, exclude=own)
            p = _party(t, own)
            hit = (sg & keys) or ({p} & keys)
            if not hit:
                continue
            pids, cids = _assignment(t)
            label = ' / '.join(filter(None, [', '.join(filter(None, (R.name('project', x) for x in pids))),
                                             ', '.join(filter(None, (R.name('category', x) for x in cids)))]))
            if label:
                for k in hit:
                    hist[(k, _dir(t))][label] += 1
    rows = []
    for (key, d, bank), txs in groups.items():
        amts = [_amt(t) for t in txs]
        h = hist.get((key, d))
        rows.append([key if not key.startswith('tx:') else None, d, bank, len(txs), sum(amts), min(amts), max(amts),
                     jd(txs[-1].date), jd(txs[0].date), (txs[0].description or '')[:90],
                     [f'{lbl} ×{n}' for lbl, n in h.most_common(2)] if h else None,
                     [t.id for t in txs][:200]])
    rows.sort(key=lambda r: -r[4])
    lim, off = min(int(a.get('limit') or 40), 150), int(a.get('offset') or 0)
    return table(['party', 'dir', 'bank', 'n', 'sum', 'min', 'max', 'from', 'to', 'sample', 'history', 'ids'],
                 rows[off:off + lim], groups=len(rows), next_offset=off + lim if off + lim < len(rows) else None,
                 next='history = تخصیص‌های قبلیِ همین طرف. گروهِ یکدست → tx_suggest با ids یا rules.')


# ───────────── پیشنهاد ─────────────
def _parse_splits(R, raw, total):
    out = []
    for x in raw or []:
        amt = abs(int(x.get('amount') or 0))
        if not amt:
            continue
        out.append({'amount': amt,
                    'project': R.get('project', x.get('project')) if x.get('project') else None,
                    'category': R.get('category', x.get('category')) if x.get('category') else None,
                    'note': str(x.get('note') or '')[:255]})
    if not out:
        raise ToolError('splits خالی است')
    if total and sum(x['amount'] for x in out) > total:
        raise ToolError(f'جمعِ تفکیک ({sum(x["amount"] for x in out):,}) از مبلغِ تراکنش ({total:,}) بیشتر است')
    return out


def _rule_ids(R, rule):
    """قاعده → idهای تراکنش‌های بی‌تخصیص (بدونِ پیشنهادِ در انتظار) که با آن منطبق‌اند."""
    from finance.models import TxSuggestion
    from finance.tx_suggest import unassigned_qs
    qs = unassigned_qs().exclude(suggestion__status=TxSuggestion.PENDING)
    if not any(rule.get(k) for k in ('q', 'party', 'bank', 'ids')):
        raise ToolError('قاعده باید حداقل یکی از q/party/bank/ids داشته باشد')
    if rule.get('ids'):
        qs = qs.filter(pk__in=rule['ids'])
    for k in ('q', 'party'):
        if rule.get(k):
            v = str(rule[k])
            v = v.split(':', 1)[1] if v[:3] in ('ib:', 'cd:', 'nm:', 'ac:') else v
            qs = qs.filter(description__icontains=v)
    if rule.get('bank'):
        qs = qs.filter(_bank_q(rule['bank']))
    if rule.get('kind') == 'in':
        qs = qs.filter(deposit__gt=0)
    elif rule.get('kind') == 'out':
        qs = qs.filter(withdrawal__gt=0)
    if rule.get('min'):
        qs = qs.filter(Q(deposit__gte=rule['min']) | Q(withdrawal__gte=rule['min']))
    if rule.get('max'):
        qs = qs.filter(deposit__lte=rule['max'], withdrawal__lte=rule['max'])
    if rule.get('from'):
        qs = qs.filter(date__gte=pdate(rule['from']))
    if rule.get('to'):
        qs = qs.filter(date__lte=pdate(rule['to']))
    return list(qs.values_list('id', flat=True)[:1000])


def tx_suggest(gate, a):
    from finance.models import Transaction, TxSuggestion
    from mcpgate.panel.ctx import fake_request
    items = list(a.get('items') or [])
    R = Resolver()
    rule_hits = []
    for rule in a.get('rules') or []:
        ids = _rule_ids(R, rule)
        rule_hits.append([rule.get('q') or rule.get('party') or rule.get('bank'), len(ids)])
        base = {k: rule.get(k) for k in ('project', 'categories', 'category', 'note', 'why')}
        items += [dict(base, id=i) for i in ids]
    if not items:
        raise ToolError('items/rules خالی است (یا قاعده با هیچ تراکنشِ بی‌تخصیصی منطبق نشد)')
    if a.get('dry_run'):
        return {'would_suggest': len(items), 'rules': table(['rule', 'matched'], rule_hits) if rule_hits else None,
                'ids': [it.get('id') for it in items][:300]}
    made, errors = 0, []
    with journal.Batch(gate.organization, fake_request(gate).user, 'tx_suggest', f'{len(items)} پیشنهاد') as b:
        for it in items[:1000]:
            try:
                t = Transaction.objects.filter(pk=it.get('id')).first()
                if not t:
                    raise ToolError('تراکنش نیست')
                splits = _parse_splits(R, it['splits'], _amt(t)) if it.get('splits') else []
                if not splits and t.splits.exists():
                    raise ToolError('از قبل تفکیک شده (برای اصلاح، splitsِ کاملِ تازه بده)')
                # پیشنهادِ تفکیک روی تراکنشِ تخصیص‌دار هم مجاز است (اصلاحِ یک تخصیصِ تک‌پروژه به چند فاکتور)
                if not splits and (t.project_id or t.categories.exists()):
                    raise ToolError('از قبل تخصیص دارد')
                pid = R.get('project', it.get('project')) if it.get('project') and not splits else None
                cats = [] if splits else [R.get('category', c) for c in (it.get('categories') or ([it['category']] if it.get('category') else []))]
                if not pid and not cats and not splits and not it.get('note'):
                    raise ToolError('پیشنهادِ خالی')
                s = TxSuggestion.objects.filter(transaction=t).first()
                before = journal.snap(s) if s else None
                s = s or TxSuggestion(transaction=t)
                s.source, s.project_id, s.categories, s.splits = TxSuggestion.MCP, pid, cats, splits
                s.note, s.why, s.refs = str(it.get('note') or '')[:255], str(it.get('why') or '')[:500], []
                s.status, s.decided_at, s.decided_by = TxSuggestion.PENDING, None, None
                s.created_at = timezone.now()   # مبنای «بعد از پیشنهاد دستی عوض شده؟» (`can_apply`)
                s.save()
                journal.note_update(s, before) if before else journal.note_create(s)
                made += 1
            except ToolError as e:
                errors.append([it.get('id'), str(e)])
    out = {'suggested': made, 'batch': b.id, 'note': 'در جدولِ تراکنش‌های پنل با برچسبِ MCP منتظرِ تأییدِ کاربر است.'}
    if rule_hits:
        out['rules'] = table(['rule', 'matched'], rule_hits)
    if errors:
        out['errors'] = table(['id', 'error'], errors[:30])
    return out


# ───────────── جستجو و آمار ─────────────
def _pending(s, R):
    """پیشنهادِ در انتظار، فشرده (هنوز ثبت نشده)."""
    if not s or s.status != s.PENDING:
        return None
    return {k: v for k, v in {
        'project': R.name('project', s.project_id), 'categories': [R.name('category', c) for c in s.categories or []], 'note': s.note,
        'splits': [[x['amount'], R.name('project', x.get('project')), R.name('category', x.get('category')), x.get('note') or None]
                   for x in s.splits or []], 'why': s.why, 'source': s.source}.items() if v}


_TERM = re.compile(r'(?:پایانه|ترمینال)\D{0,12}(\d{6,10})')


def tx_get(gate, a):
    """همه‌چیزِ یک یا چند تراکنش: شرحِ کامل، تخصیصِ ثبت‌شده، پیشنهادِ در انتظار، تاریخچه، سابقهٔ همان طرف/پایانه."""
    from core.jalali import to_en_digits
    from finance.models import Transaction
    from finance.tx_suggest import _own_signatures
    from finance.txlog import describe
    R, own = Resolver(), _own_signatures()
    ids = [int(i) for i in (a.get('ids') or [a.get('id')]) if i][:10]
    if not ids:
        raise ToolError('id یا ids لازم است')
    base = Transaction.objects.select_related('bank_account', 'project', 'suggestion').prefetch_related('categories', 'splits')
    term = lambda t: (_TERM.search(to_en_digits(t.description or '')) or [None, None])[1]
    alloc = lambda t: [t.project.name if t.project_id else None, [c.name for c in t.categories.all()] or None, t.note or None, _splits_cell(t, R)]
    everyone, out, lim = None, [], min(int(a.get('history') or 10), 40)
    for t in base.filter(pk__in=ids):
        party, tm = _party(t, own), term(t)
        same = []
        if lim and (party or tm):
            everyone = everyone if everyone is not None else [(x, _party(x, own), term(x)) for x in base.order_by('-date', '-id')]
            for x, p, m in everyone:
                hit = 'party' if party and p == party else 'terminal' if tm and m == tm else None
                if hit and x.id != t.id:
                    same.append([x.id, hit, jd(x.date), _dir(x), _amt(x), *alloc(x)])
        d = dict(zip(('project', 'categories', 'note', 'splits'), alloc(t)))
        out.append({'id': t.id, 'date': jd(t.date), 'bank': t.bank_account.name, 'dir': _dir(t), 'amount': _amt(t),
                    'balance': None if t.balance is None else int(t.balance), 'desc': t.description, **d,
                    'unsplit': (_amt(t) - sum(int(x.amount) for x in t.splits.all())) if d['splits'] else None,
                    'pending': _pending(getattr(t, 'suggestion', None), R), 'party': party, 'terminal': tm,
                    'log': [[jd(timezone.localtime(x.created_at).date()), str(x.user) if x.user else None, x.get_action_display(), describe(x)]
                            for x in t.logs.select_related('user')[:10]] or None,
                    'same': table(['id', 'by', 'date', 'dir', 'amount', 'project', 'categories', 'note', 'splits'], same[:lim],
                                  total=len(same)) if same else None})
    if not out:
        raise ToolError('تراکنش نیست')
    return {'items': out, 'splits_cols': ['amount', 'project', 'category', 'note'],
            'note': 'project/categories/splits = ثبت‌شده؛ pending = پیشنهادِ منتظرِ تأیید. by=terminal فقط نشانه است، رفرنسِ قطعیِ پیشنهاد نیست.'}


def tx_query(gate, a):
    from finance.models import Transaction
    R = Resolver()
    qs = Transaction.objects.select_related('bank_account', 'project', 'suggestion').prefetch_related('categories', 'splits')
    if a.get('q'):
        qs = qs.filter(Q(description__icontains=a['q']) | Q(note__icontains=a['q']) | Q(splits__note__icontains=a['q']))
    if a.get('ids'):
        qs = qs.filter(pk__in=a['ids'])
    if a.get('project'):
        pid = R.get('project', a['project'])
        qs = qs.filter(Q(project_id=pid) | Q(splits__project_id=pid))
    if a.get('category'):
        cid = R.get('category', a['category'])
        qs = qs.filter(Q(categories__id=cid) | Q(splits__category_id=cid))
    if a.get('bank'):
        qs = qs.filter(_bank_q(a['bank']))
    if a.get('from'):
        qs = qs.filter(date__gte=pdate(a['from']))
    if a.get('to'):
        qs = qs.filter(date__lte=pdate(a['to']))
    if a.get('kind') == 'in':
        qs = qs.filter(deposit__gt=0)
    elif a.get('kind') == 'out':
        qs = qs.filter(withdrawal__gt=0)
    if a.get('unassigned'):
        qs = qs.filter(project__isnull=True, categories__isnull=True, splits__isnull=True)
    if a.get('split'):
        qs = qs.filter(splits__isnull=False)
    if a.get('min'):
        qs = qs.filter(Q(deposit__gte=a['min']) | Q(withdrawal__gte=a['min']))
    if a.get('max'):
        qs = qs.filter(deposit__lte=a['max'], withdrawal__lte=a['max'])
    qs = qs.distinct()
    agg = Transaction.objects.filter(pk__in=qs.values('pk')).aggregate(dep=Sum('deposit'), wd=Sum('withdrawal'))
    total = qs.count()
    lim, off = min(int(a.get('limit') or 30), 200), int(a.get('offset') or 0)
    dl = int(a.get('desc_len') or 100)
    rows = [[t.id, jd(t.date), t.bank_account.name, _dir(t), _amt(t), (t.description or '')[:dl],
             t.project.name if t.project_id else None, [c.name for c in t.categories.all()] or None, t.note or None,
             _splits_cell(t, R), _pending(getattr(t, 'suggestion', None), R)]
            for t in qs.order_by('-date', '-id')[off:off + lim]]
    return table(['id', 'date', 'bank', 'dir', 'amount', 'desc', 'project', 'categories', 'note', 'splits', 'pending'], rows, total=total,
                 sum_in=int(agg['dep'] or 0), sum_out=int(agg['wd'] or 0), next_offset=off + lim if off + lim < total else None,
                 splits_cols=['amount', 'project', 'category', 'note'],
                 note='project/categories/splits = ثبت‌شده؛ pending = فقط پیشنهاد، منتظرِ تأییدِ کاربر.')


def _month(d):
    from core.jalali import g2j
    j = g2j(d)
    return f'{j.year}-{j.month:02d}'


def finance_stats(gate, a):
    """جمعِ واریز/برداشت — تفکیک‌آگاه. by: category|project|month|bank یا دوبعدی مثلِ «category,month».
    ستونِ invoiced = جمعِ ردیف‌های فاکتور (فقط وقتی بعدِ اول category/project/month است)."""
    from finance.alloc import shares
    from finance.models import InvoiceLine, Transaction
    R = Resolver()
    dims = [x.strip() for x in str(a.get('by') or 'category').split(',') if x.strip()][:2]
    for d in dims:
        if d not in ('category', 'project', 'month', 'bank'):
            raise ToolError('by: category|project|month|bank (یا دوتا با کاما)')
    qs = Transaction.objects.select_related('bank_account').prefetch_related('categories', 'splits')
    if a.get('from'):
        qs = qs.filter(date__gte=pdate(a['from']))
    if a.get('to'):
        qs = qs.filter(date__lte=pdate(a['to']))
    if a.get('bank'):
        qs = qs.filter(_bank_q(a['bank']))
    fp = R.get('project', a['project']) if a.get('project') else None
    fc = R.get('category', a['category']) if a.get('category') else None
    g = defaultdict(lambda: [0, 0, 0])   # [in, out, invoice]

    def keyvals(dim, t, p, cats):
        if dim == 'category':
            return [R.name('category', c) or '—' for c in cats] or ['—']
        if dim == 'project':
            return [R.name('project', p) or '—']
        if dim == 'bank':
            return [t.bank_account.name]
        return [_month(t.date)]

    for t, p, cats, dep, wd in shares(qs):
        if fp and p != fp:
            continue
        if fc and fc not in cats:
            continue
        k1s = keyvals(dims[0], t, p, cats)
        k2s = keyvals(dims[1], t, p, cats) if len(dims) > 1 else [None]
        for k1 in k1s:
            for k2 in k2s:
                v = g[(k1, k2)]
                v[0] += dep
                v[1] += wd
    if dims[0] in ('category', 'project', 'month') and (len(dims) == 1 or dims[1] in ('category', 'project', 'month')):
        lq = InvoiceLine.objects.select_related('category', 'invoice__project')
        if a.get('from'):
            lq = lq.filter(invoice__issue_date__gte=pdate(a['from']))
        if a.get('to'):
            lq = lq.filter(invoice__issue_date__lte=pdate(a['to']))
        if fp:
            lq = lq.filter(invoice__project_id=fp)
        if fc:
            lq = lq.filter(category_id=fc)
        for li in lq:
            def iv(dim):
                if dim == 'category':
                    return li.category.name if li.category_id else '—'
                if dim == 'project':
                    return li.invoice.project.name if li.invoice.project_id else '—'
                return _month(li.invoice.issue_date)
            g[(iv(dims[0]), iv(dims[1]) if len(dims) > 1 else None)][2] += int(li.total or 0)
    rows = []
    for (k1, k2), v in g.items():
        rows.append(([k1, k2] if len(dims) > 1 else [k1]) + [*v, v[0] - v[1]])
    if dims[0] == 'month':
        rows.sort(key=lambda r: (r[0], -(r[-4] + r[-2])))
    else:
        rows.sort(key=lambda r: (-(r[-4] + r[-3] + r[-2]) if len(dims) == 1 else (r[0], r[1] or '')))
    if a.get('min_total'):
        rows = [r for r in rows if r[-4] + r[-3] + r[-2] >= int(a['min_total'])]
    return table(dims + ['in', 'out', 'invoiced', 'net'], rows[:int(a.get('limit') or 300)], rows_total=len(rows))


# ───────────── فاکتورها و طلب‌ها ─────────────
def invoices_query(gate, a):
    """فهرستِ فاکتورها + ریزِ ردیف‌ها (بابت:مبلغ) + ماندهٔ باز (FIFO روی دریافتی‌های پروژه)."""
    R = Resolver()
    pids = [R.get('project', p) for p in (a.get('projects') or ([a['project']] if a.get('project') else []))]
    rows, _ = _invoice_rows(pids or None, pdate(a.get('from')), pdate(a.get('to')))
    if a.get('open'):
        rows = [r for r in rows if r['open'] > 0]
    if a.get('q'):
        q = str(a['q'])
        rows = [r for r in rows if q in (r['inv'].description or '') or any(q in (li.description or '') for li in r['inv'].lines.all())]
    rows.sort(key=lambda r: r['inv'].issue_date, reverse=True)
    lim, off = min(int(a.get('limit') or 40), 200), int(a.get('offset') or 0)
    full = a.get('lines') != False   # noqa: E712
    out = []
    for r in rows[off:off + lim]:
        i = r['inv']
        lines = [[li.category.name if li.category_id else None, li.description[:60] or None, int(li.total)] for li in i.lines.all()] if full else None
        out.append([i.id, i.number, jd(i.issue_date), i.project.name if i.project_id else None, r['total'], r['open'],
                    (i.description or '')[:80] or None, lines])
    return table(['id', 'number', 'date', 'project', 'total', 'open', 'desc', 'lines'], out, total=len(rows),
                 sum_total=sum(r['total'] for r in rows), sum_open=sum(r['open'] for r in rows),
                 lines_cols=['category', 'desc', 'amount'], next_offset=off + lim if off + lim < len(rows) else None)


def receivables(gate, a):
    """طلب از هر پروژه: فاکتورشده، دریافتی (تفکیک‌آگاه)، مانده، قدیمی‌ترین فاکتورِ باز."""
    from finance.balances import project_balances
    R = Resolver()
    pids = [R.get('project', p) for p in (a.get('projects') or ([a['project']] if a.get('project') else []))]
    rows, received = _invoice_rows(pids or None)
    agg = defaultdict(lambda: {'inv': 0, 'open': 0, 'n_open': 0, 'oldest': None})
    for r in rows:
        p = r['inv'].project_id
        x = agg[p]
        x['inv'] += r['total']
        if r['open'] > 0:
            x['open'] += r['open']
            x['n_open'] += 1
            x['oldest'] = x['oldest'] or r['inv'].issue_date
    bal = project_balances([p for p in agg if p])
    out = [[R.name('project', p) or '—', x['inv'], received.get(p, 0), x['open'], x['n_open'], jd(x['oldest']), bal.get(p)]
           for p, x in agg.items() if x['open'] > 0 or a.get('all')]
    out.sort(key=lambda r: -r[3])
    return table(['project', 'invoiced', 'received', 'open', 'open_invoices', 'oldest_open', 'balance'], out,
                 sum_open=sum(r[3] for r in out),
                 note='open = FIFO؛ balance = ماندهٔ گردش‌حسابِ پنل (دریافتی − فاکتور − هزینه‌های پروژه).')


def tx_match(gate, a):
    """تطبیقِ یک واریز با فاکتورهای باز: پروژه‌های محتمل (ورودی یا سابقهٔ همین طرفِ حساب) → فاکتورهای باز →
    ترکیب‌هایی (تا ۴ فاکتور) که جمعشان به مبلغ نزدیک است + پیشنهادِ splits آماده برای tx_suggest."""
    from finance.models import Transaction
    from finance.tx_suggest import _assignment, _own_signatures, signatures
    R = Resolver()
    t = Transaction.objects.filter(pk=a.get('id')).prefetch_related('splits', 'categories').first()
    if not t:
        raise ToolError('تراکنش نیست')
    amount = _amt(t)
    pids = [R.get('project', p) for p in (a.get('projects') or [])]
    why = 'ورودی'
    if not pids:
        own = _own_signatures()
        keys = {x[3:] for x in signatures(t.description, exclude=own)}
        p = _party(t, own)
        if p:
            keys.add(p[3:])
        cnt = Counter()
        if keys:
            q = Q()
            for k in keys:
                q |= Q(description__icontains=k)
            for o in (Transaction.objects.filter(q).exclude(pk=t.pk)
                      .filter(Q(project__isnull=False) | Q(splits__project__isnull=False)).distinct()
                      .prefetch_related('categories', 'splits')):
                for p in _assignment(o)[0]:
                    cnt[p] += 1
        pids = [p for p, _ in cnt.most_common(4)]
        why = 'سابقهٔ همین طرفِ حساب' if pids else 'سابقه‌ای نیست — projects را بده'
    if not pids:
        return {'amount': amount, 'candidates': None, 'why': why}
    rows, _ = _invoice_rows(pids)
    tol = max(int(amount * float(a.get('tolerance') or 0.01)), 1000)
    opens = [r for r in rows if r['open'] > 0][-12:]
    pool = opens or rows[-12:]
    combos = []
    for n in range(1, min(4, len(pool)) + 1):
        for c in combinations(pool, n):
            for field in ('open', 'total'):
                s = sum(r[field] for r in c)
                if abs(s - amount) <= tol:
                    combos.append(([r['inv'].number for r in c], field, s, amount - s, c))
        if len(combos) > 10:
            break
    combos.sort(key=lambda x: (abs(x[3]), len(x[0])))
    best = None
    if combos:
        _, field, _s, _d, c = combos[0]
        best = []
        for r in c:
            i = r['inv']
            cats = Counter()
            for li in i.lines.all():
                cats[li.category_id] += int(li.total)
            top = cats.most_common(1)[0][0] if cats else None
            best.append({'amount': r[field], 'project': i.project.name if i.project_id else None,
                         'category': R.name('category', top), 'note': f'فاکتور #{i.number}'})
    inv_tbl = [[r['inv'].number, jd(r['inv'].issue_date), r['inv'].project.name if r['inv'].project_id else None,
                r['total'], r['open'],
                [[li.category.name if li.category_id else None, int(li.total)] for li in r['inv'].lines.all()]]
               for r in pool]
    return {'amount': amount, 'date': jd(t.date), 'projects': [R.name('project', p) for p in pids], 'why': why,
            'invoices': table(['number', 'date', 'project', 'total', 'open', 'lines'], inv_tbl),
            'matches': table(['invoices', 'by', 'sum', 'diff'], [[x[0], x[1], x[2], x[3]] for x in combos[:5]]),
            'suggest_splits': best,
            'next': 'اگر درست است: tx_suggest(items=[{id, splits: suggest_splits, why}]).' if best else
                    'ترکیبِ دقیقی پیدا نشد — invoices را ببین یا از کاربر بپرس.'}


# ───────────── حساب‌ها (فقط خواندنی؛ همان محاسبهٔ صفحه‌های حقوق / حساب پروژه‌ها / مغایرت‌ها) ─────────────
def _month_arg(v):
    """«1405-08» / «1405/08» → (1405, 8)."""
    if not v:
        return None
    from core.jalali import to_en_digits
    m = re.fullmatch(r'(1[34]\d\d)[-/](\d{1,2})', to_en_digits(str(v)).strip())
    if not m or not 1 <= int(m[2]) <= 12:
        raise ToolError('ماه را مثل 1405-08 بده')
    return int(m[1]), int(m[2])


def _mk(key):
    return f'{key[0]}-{key[1]:02d}'


def salaries(gate, a):
    """ماندهٔ حقوق: بدونِ colleague → یک ردیف برای هر نفر؛ با colleague → ماه‌به‌ماه + پرداخت‌ها."""
    from colleagues.models import Colleague
    from finance.accounts import salary_accounts, salary_month
    R = Resolver()
    key = _month_arg(a.get('month'))
    if a.get('colleague'):
        cid = R.get('colleague', a['colleague'])
        acc = salary_accounts([cid]).get(cid)
        if not acc:
            return {'colleague': R.name('colleague', cid), 'note': 'حقوق یا پرداختی ثبت نشده'}
        pays = acc['payments'][-(a.get('limit') or 30):]
        return {
            'colleague': R.name('colleague', cid), 'owed': acc['owed'], 'paid': acc['paid'], 'open': acc['open'],
            'advance': acc['advance'],
            'months': table(['month', 'owed', 'paid', 'open', 'items', 'payments'],
                            [[_mk(m['key']), m['owed'], m['paid'], m['open'],
                              [[it['title'], int(it['amount'])] for it in (m['items'] or [])],
                              [[x['pay']['tx'], jd(x['pay']['date']), x['used']] for x in m['pays'] if x['pay']] or None] for m in acc['months']]),
            'payments': table(['tx', 'date', 'amount', 'split', 'bank', 'desc'],
                              [[p['tx'], jd(p['date']), p['amount'], p['split'] or None, p['bank'], (p['desc'] or '')[:60]]
                               for p in reversed(pays)], total=len(acc['payments'])),
            'note': 'months.payments = [tx, date, مبلغی که روی این ماه نشسته]. پرداختِ دقیقاً برابرِ حقوقِ یک ماه مالِ همان ماه است، بقیه از قدیمی‌ترین ماه. advance = بیشتر از حقوق‌های ثبت‌شده.'}
    accs = salary_accounts()
    people = {c.id: c for c in Colleague.objects.filter(pk__in=accs)}
    rows = []
    for cid, acc in accs.items():
        c = people.get(cid)
        if not c or (not c.is_active and not acc['open'] and not acc['advance'] and not a.get('all')):
            continue
        last = _mk(acc['months'][-1]['key']) if acc['months'] else None
        row = [c.full_name, acc['owed'], acc['paid'], acc['open'], acc['advance'], last]
        if key:
            sm = salary_month(acc, key)
            m = sm['row']
            row += [m['owed'] if m else None, m['paid'] if m else None, sm['open_to']]
        rows.append(row)
    rows.sort(key=lambda r: -r[3])
    cols = ['colleague', 'owed', 'paid', 'open', 'advance', 'last_payroll'] + (['month_owed', 'month_paid', 'open_until_month'] if key else [])
    return table(cols, rows, sum_open=sum(r[3] for r in rows), sum_advance=sum(r[4] for r in rows),
                 note='open = بدهیِ ما به او؛ advance = بیشتر از کلِ حقوق‌های ثبت‌شده پرداخت شده (پیش‌پرداخت، یا حقوقِ ماهِ بعد ثبت نشده).')


def payroll_save(gate, a):
    """ثبت/اصلاحِ فیشِ حقوقِ یک یا چند نفر/ماه. items = کلِ ردیف‌های فیش (جایگزین). پیش‌فرض dry_run."""
    from finance.models import Payroll, PayrollItem
    from finance.utils import parse_amount
    from mcpgate.panel.ctx import fake_request
    R, plan = Resolver(), []
    for x in (a.get('rows') or [])[:100]:
        key = _month_arg(x.get('month'))
        if not x.get('colleague') or not key:
            raise ToolError('هر ردیف colleague و month («1405-08») می‌خواهد')
        cid = R.get('colleague', x['colleague'])
        items = [(str(i.get('title') or '').strip()[:80], int(parse_amount(i.get('amount') or 0))) for i in x.get('items') or []]
        if not items or any(not t or not v for t, v in items):
            raise ToolError(f'{R.name("colleague", cid)} {_mk(key)}: items=[{{title, amount}}] کامل نیست')
        plan.append((cid, key, items, Payroll.objects.filter(colleague_id=cid, year=key[0], month=key[1]).first()))
    if not plan:
        raise ToolError('rows خالی است')
    if len({(c, k) for c, k, _, _ in plan}) < len(plan):
        raise ToolError('یک نفر/ماه دو بار آمده')
    prev = table(['colleague', 'month', 'before', 'after', 'items'],
                 [[R.name('colleague', c), _mk(k), int(p.total) if p else None, sum(v for _, v in its), [list(i) for i in its]] for c, k, its, p in plan])
    if a.get('dry_run', True):
        return {'dry_run': True, 'plan': prev, 'next': 'به کاربر نشان بده؛ با تأییدش dry_run=false.'}
    with journal.Batch(gate.organization, fake_request(gate).user, 'payroll_save', f'{len(plan)} فیشِ حقوق') as b:
        for cid, key, items, p in plan:
            if not p:
                p = Payroll.objects.create(colleague_id=cid, year=key[0], month=key[1])
                p.refresh_from_db()   # مبلغ‌ها Decimal شوند؛ وگرنه undo رکورد را «دستی‌عوض‌شده» می‌بیند
                journal.note_create(p)
            old = list(p.items.all())
            if [(o.title, int(o.amount)) for o in old] == items:
                continue
            for o in old:
                journal.note_hard_delete(o)
                o.delete()
            for title, v in items:
                it = PayrollItem.objects.create(payroll=p, title=title, amount=v)
                it.refresh_from_db()
                journal.note_create(it)
    return {'saved': prev, 'batch': b.id}


def project_account(gate, a):
    """حسابِ پروژه‌ها: بدونِ project → جدولِ همه؛ با project → فاکتورها + گردشِ حساب."""
    from finance.accounts import project_accounts
    R = Resolver()
    start, end = pdate(a.get('from')), pdate(a.get('to'))
    if a.get('project'):
        from finance.ledger_data import project_ledger
        pid = R.get('project', a['project'])
        x = project_accounts([pid]).get(pid)
        if not x:
            return {'project': R.name('project', pid), 'note': 'فاکتور یا تراکنشی ندارد'}
        invs, _ = _invoice_rows([pid])
        led = project_ledger(pid)['rows']
        lim = min(int(a.get('limit') or 40), 200)
        return {
            'project': R.name('project', pid), 'invoiced': x['inv_all'], 'received': x['rec_all'], 'due': x['due'],
            'advance': x['advance'], 'spent': x['spent'], 'profit': x['profit'], 'balance': x['balance'],
            'invoices': table(['number', 'date', 'total', 'open'],
                              [[r['inv'].number, jd(r['inv'].issue_date), r['total'], r['open']] for r in invs]),
            'ledger': table(['kind', 'id', 'date', 'title', 'in', 'out', 'balance'],
                            [[r['kind'], r['ref_id'], jd(r['date']), (r['title'] or '')[:60], int(r['deposit']) or None,
                              int(r['withdrawal']) or None, int(r['balance'])] for r in led[:lim]], total=len(led)),
            'note': 'due = طلبِ ما؛ advance = بیشتر از فاکتور گرفته‌ایم؛ balance = دریافتی − فاکتور − هزینه.'}
    accs = project_accounts(None, start, end)
    rows = [[R.name('project', p) or '—', x['invoiced'], x['received'], x['spent'], x['profit'], x['due'], x['advance'],
             x['open_n'] or None, jd(x['oldest']), jd(x['last_invoice'])]
            for p, x in accs.items() if a.get('all') or x['invoiced'] or x['received'] or x['spent'] or x['due'] or x['advance']]
    rows.sort(key=lambda r: (-r[5], -r[1]))
    return table(['project', 'invoiced', 'received', 'spent', 'profit', 'due', 'advance', 'open_invoices', 'oldest_open', 'last_invoice'],
                 rows, sum_due=sum(r[5] for r in rows), sum_advance=sum(r[6] for r in rows),
                 note='invoiced/received/spent/profit در بازه؛ due و advance همیشه کل.')


def finance_check(gate, a):
    """مغایرت‌ها با متنِ آمادهٔ توضیح (همان صفحهٔ «مغایرت‌ها»)."""
    from finance.checks import run_checks
    lim = min(int(a.get('limit') or 25), 100)
    groups = [g for g in run_checks() if not a.get('kind') or g['key'] == a['kind']]
    return {'total': sum(len(g['rows']) for g in groups),
            'groups': [{'kind': g['key'], 'title': g['title'], 'hint': g['hint'], 'level': g['level'],
                        **table(['text', 'detail', 'amount', 'tx'],
                                [[r['text'], r.get('sub') or None, r.get('amount'), r.get('tx')] for r in g['rows'][:lim]],
                                total=len(g['rows']))} for g in groups]}


def finance_months(gate, a):
    """خلاصهٔ ماه‌به‌ماه: فاکتور، دریافتی از پروژه‌ها، حقوق، کلِ واریز/برداشت."""
    from finance.accounts import months_summary
    ms = months_summary(limit=min(int(a.get('months') or 12), 36))
    return table(['month', 'invoiced', 'received', 'salary', 'in', 'out', 'net'],
                 [[_mk((m['year'], m['month'])), m['invoiced'], m['received'], m['salary'], m['in'], m['out'], m['net']] for m in ms],
                 note='in/out شاملِ جابه‌جاییِ بینِ حساب‌های خودی هم هست.')
