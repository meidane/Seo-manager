"""گزارشِ «پول از کجا آمده، کجا خرج شده» — منبعِ واحدِ سود و زیان (داشبورد + تبِ گزارش + جزئیاتِ ماه/بابت).

هر سهمِ تراکنش (تفکیک‌آگاه، `alloc.shares`) دقیقاً در **یک** گروه می‌نشیند:
  work     = بابتِ کاری یا حقوق، یا پروژه‌دارِ بدونِ بابت → تنها گروهی که واردِ سود می‌شود
  personal = بابتِ شخصی · move = قرض/سرمایه‌گذاری/جابه‌جایی (`Category.kind`) · none = نه پروژه دارد نه بابت
درآمد دو حالت دارد (`?income=`): «فاکتور» (پیش‌فرض) = فاکتورها + واریزهایی که اصلاً فاکتور ندارند (`_Direct`؛ مثلِ درآمدِ
سایتِ خودمان، وگرنه از سود جا می‌ماند) · «واریز» = فقط پولِ رسیده. هزینه همیشه از برداشت است.
واریزِ بابتِ حقوق (پولِ رسیده به حسابِ شخصی) درآمد نیست و جابه‌جایی حساب می‌شود.
تراکنشِ چندبابتی در ردیفِ هر بابت نشان داده می‌شود ولی در جمع‌ها یک بار حساب می‌شود.
"""
from urllib.parse import urlencode

from django.urls import reverse

from core.jalali import format_jalali

from .alloc import shares
from .models import Category, Invoice, InvoiceLine, Transaction

SALARY, NOCAT, NOPROJ = 'salary', 'nocat', 'noproj'


def _txs(start, end, banks=None):
    qs = Transaction.objects.select_related('bank_account', 'project').prefetch_related('categories', 'splits')
    if start and end:
        qs = qs.filter(date__range=(start, end))
    return qs.filter(bank_account_id__in=banks) if banks else qs


class _Direct:
    """این واریز درآمدِ بی‌فاکتور است؟ پروژه‌دار: پروژه هیچ فاکتوری ندارد. بی‌پروژه: هیچ‌کدام از بابت‌هایش
    فاکتوری نیست (وگرنه پولِ همان فاکتورهاست و دوبار حساب می‌شد)."""

    def __init__(self):
        self.projects = set(Invoice.objects.values_list('project_id', flat=True))
        self.cats = set(InvoiceLine.objects.filter(invoice__in=Invoice.objects.all(), unit_price__gt=0).values_list('category_id', flat=True))

    def __call__(self, project, cats):
        return project not in self.projects if project else bool(cats) and not self.cats.intersection(cats)


def classify(cats, project, catmap, dep=0):
    """گروهِ یک سهم؛ بابتِ کاری بر بقیه مقدم است."""
    if dep and any(catmap[c].is_salary for c in cats if c in catmap):
        return 'move'
    kinds = {('work' if catmap[c].is_salary else catmap[c].kind) for c in cats if c in catmap}
    for k in ('work', 'personal', 'move'):
        if k in kinds:
            return k
    return 'work' if project else 'none'


def keys_for(by, cats, project, catmap):
    """کلیدِ ردیف‌هایی که این سهم در آن‌ها دیده می‌شود."""
    sal = any(catmap[c].is_salary for c in cats if c in catmap)
    if by == 'project':
        return [str(project)] if project else [SALARY if sal else NOPROJ]
    out = [str(c) for c in cats if c in catmap and not catmap[c].is_salary]
    return ([SALARY] if sal else []) + out or [NOCAT]


def _url(start, end, banks, **kw):
    q = {k: v for k, v in kw.items() if v}
    if start and end:
        q.update({'from': format_jalali(start), 'to': format_jalali(end)})
    return reverse('finance:report_detail') + '?' + urlencode(list(q.items()) + [('bank', b) for b in banks or []])


def pnl(start=None, end=None, income='invoice', by='category', banks=None):
    from projects.models import Project
    if banks:
        income = 'transaction'   # فاکتور بانک ندارد
    catmap = {c.id: c for c in Category.objects.all()}
    proj = {p.id: p for p in Project.all_objects.filter(id__in=set(Transaction.objects.values_list('project_id', flat=True))
                                                       | set(Transaction.objects.values_list('splits__project_id', flat=True))
                                                       | set(Invoice.objects.values_list('project_id', flat=True)))}
    inc, exp = {}, {}
    side = {k: {'in': 0, 'out': 0} for k in ('personal', 'move', 'none')}
    tot_in = tot_out = dep_work = direct_in = 0
    direct = _Direct()

    def add(box, keys, amt):
        if amt:
            for k in keys:
                box[k] = box.get(k, 0) + amt

    for _t, p, cats, dep, wd in shares(_txs(start, end, banks)):
        g = classify(cats, p, catmap, dep)
        if g != 'work':
            side[g]['in'] += dep
            side[g]['out'] += wd
            continue
        dep_work += dep
        tot_out += wd
        ks = keys_for(by, cats, p, catmap)
        add(exp, ks, wd)
        no_inv = dep and direct(p, cats)
        if no_inv:
            direct_in += dep
        if income == 'transaction' or no_inv:
            tot_in += dep
            add(inc, ks, dep)
    if income == 'invoice':
        inv = Invoice.objects.prefetch_related('lines')
        if start and end:
            inv = inv.filter(issue_date__range=(start, end))
        for i in inv:
            for li in i.lines.all():
                tot_in += int(li.total)
                add(inc, [str(i.project_id) if i.project_id else NOPROJ] if by == 'project'
                    else [str(li.category_id) if li.category_id in catmap else NOCAT], int(li.total))

    def rows(box, total, side_):
        out = []
        for k, v in sorted(box.items(), key=lambda x: -x[1]):
            if k in (SALARY, NOCAT, NOPROJ):
                name = {SALARY: 'حقوقِ همکاران', NOCAT: 'بدونِ بابت (فقط پروژه دارد)' if side_ == 'out' or income == 'transaction' else 'ردیفِ فاکتورِ بدونِ بابت',
                        NOPROJ: 'بدونِ پروژه (هزینهٔ عمومی)' if side_ == 'out' else 'بدونِ پروژه'}[k]
                color = ''
            else:
                o = (proj if by == 'project' else catmap).get(int(k))
                name, color = (o.name, o.color) if o else ('حذف‌شده', '')
            out.append({'key': k, 'name': name, 'color': color, 'amount': v, 'pct': round(v * 100 / total) if total else 0,
                        'bar': max(1, round(v * 100 / max(box.values()))) if v > 0 else 0,
                        'url': _url(start, end, banks, by=by, key=k, dir=side_, income='' if income == 'invoice' else income)})
        return out

    labels = {'personal': 'شخصی', 'move': 'جابه‌جایی و سرمایه', 'none': 'نامشخص'}
    return {
        'by': by, 'income_mode': income, 'income': tot_in, 'expense': tot_out, 'net': tot_in - tot_out,
        'margin': round((tot_in - tot_out) * 100 / tot_in) if tot_in > 0 else None, 'dep_work': dep_work, 'direct': direct_in,
        'in_rows': rows(inc, tot_in, 'in'), 'out_rows': rows(exp, tot_out, 'out'),
        'side': [dict(side[k], key=k, name=labels[k], url=_url(start, end, banks, group=k)) for k in ('personal', 'move', 'none')
                 if side[k]['in'] or side[k]['out']],
    }


def detail(start, end, g):
    """ردیف‌های پشتِ یک ماه / یک ردیفِ گزارش. g: by, key, dir(in|out), group, income, bank[]."""
    catmap = {c.id: c for c in Category.objects.all()}
    by, key, d, group = g.get('by') or 'category', g.get('key'), g.get('dir'), g.get('group')
    banks = [b for b in g.getlist('bank') if b.isdigit()]
    inv_mode = bool(key and d == 'in' and g.get('income') != 'transaction' and not banks)
    direct = _Direct() if inv_mode else None
    rows, people = [], {}
    for t, p, cats, dep, wd in shares(_txs(start, end, banks)):
        kind = classify(cats, p, catmap, dep)
        if (group and kind != group) or (d == 'in' and not dep) or (d == 'out' and not wd):
            continue
        if key and (kind != 'work' or key not in keys_for(by, cats, p, catmap)):
            continue
        if inv_mode and not direct(p, cats):
            continue
        rows.append({'t': t, 'date': t.date, 'project_id': p, 'dep': dep, 'wd': wd, 'cats': [catmap[c] for c in cats if c in catmap],
                     'split': dep + wd != int((t.deposit or 0) + (t.withdrawal or 0))})
        if key == SALARY:
            for c in cats:
                if c in catmap and catmap[c].is_salary:
                    people[catmap[c].name] = people.get(catmap[c].name, 0) + wd
    from projects.models import Project
    names = dict(Project.all_objects.filter(id__in={r['project_id'] for r in rows if r['project_id']}).values_list('id', 'name'))
    for r in rows:
        r['project'] = names.get(r['project_id'], '')
    if inv_mode:
        rows = sorted(rows + _invoice_rows(start, end, by, key, catmap), key=lambda r: r['date'], reverse=True)
    top = max(people.values(), default=0) or 1
    return {'rows': rows, 'dep': sum(r['dep'] for r in rows), 'wd': sum(r['wd'] for r in rows),
            'people': [{'name': n, 'amount': v, 'bar': max(1, round(v * 100 / top))} for n, v in sorted(people.items(), key=lambda x: -x[1])]}


def _invoice_rows(start, end, by, key, catmap):
    qs = Invoice.objects.select_related('project').prefetch_related('lines')
    if start and end:
        qs = qs.filter(issue_date__range=(start, end))
    rows = []
    for i in qs:
        if by == 'project' and key != (str(i.project_id) if i.project_id else NOPROJ):
            continue
        for li in i.lines.all():
            if by != 'project' and key != (str(li.category_id) if li.category_id in catmap else NOCAT):
                continue
            rows.append({'inv': i, 'date': i.issue_date, 'desc': li.description, 'dep': int(li.total), 'wd': 0,
                         'cats': [catmap[li.category_id]] if li.category_id in catmap else [], 'project': i.project.name if i.project_id else ''})
    return rows
