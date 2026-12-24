"""مغایرت‌گیری — هر چیزی که در حسابداری با هم نمی‌خواند، در یک فهرست، با راهِ اصلاح. فقط-خواندنی.

منبعِ واحدِ صفحهٔ «مغایرت‌ها»، شمارنده‌های داشبورد و ابزارِ MCPِ `finance_check`.
هر گروه: {key, title, hint, level: bad|warn, rows}؛ هر ردیف: {text, sub, amount, tx, url, url_label}.
"""
from django.db.models import Q, Sum
from django.urls import reverse

from core.jalali import format_jalali, g2j

from .accounts import project_accounts, salary_accounts
from .models import BankAccount, Category, Invoice, Transaction


def _row(text, sub='', amount=None, tx=None, url='', label=''):
    return {'text': text, 'sub': sub, 'amount': amount, 'tx': tx, 'url': url, 'url_label': label}


def bank_mismatch(bank):
    """ماندهٔ محاسبه‌شدهٔ پنل در برابرِ ماندهٔ خودِ بانک (ستونِ مانده در اکسل)، روزبه‌روز. سالم/بی‌داده → None؛
    وگرنه {diff, day, last_ok, constant}. یک روز سالم است اگر ماندهٔ پایانِ روزِ پنل بینِ مانده‌های بانکِ همان روز باشد
    (ترتیبِ ردیف‌ها در اکسلِ بانک‌ها یکی نیست)."""
    days, run = [], int(bank.initial_balance or 0)
    for d, dep, wd, b in bank.transactions.order_by('date', 'id').values_list('date', 'deposit', 'withdrawal', 'balance'):
        run += int(dep or 0) - int(wd or 0)
        if not days or days[-1][0] != d:
            days.append([d, 0, set()])
        days[-1][1] = run
        if b is not None:
            days[-1][2].add(int(b))
    days = [x for x in days if x[2]]
    if not days or days[-1][1] in days[-1][2]:
        return None
    day, mine, theirs = days[-1]
    offs = {b - mine for b in theirs}
    first = {b - days[0][1] for b in days[0][2]}
    same = offs & first
    ok = [x[0] for x in days if x[1] in x[2]]
    diff = min(same or offs, key=abs)
    return {'diff': diff, 'day': day, 'last_ok': ok[-1] if ok else None, 'constant': bool(same) and not ok}


def run_checks():
    out = []

    def group(key, title, hint, level, rows):
        if rows:
            out.append({'key': key, 'title': title, 'hint': hint, 'level': level, 'rows': rows})

    tx_url, led = reverse('finance:transactions'), reverse('finance:ledger')

    # ۱) مانده‌ی بانک
    rows = []
    for b in BankAccount.objects.filter(is_active=True):
        m = bank_mismatch(b)
        if m:
            if m['constant']:
                sub = 'اختلاف از روزِ اول ثابت است؛ احتمالاً «مانده‌ی اولیه»ی این حساب باید اصلاح شود.'
                url, label = reverse('finance:banks'), 'اصلاحِ مانده‌ی اولیه'
            else:
                since = f'تا {format_jalali(m["last_ok"])} درست بوده؛ بعد از آن ' if m['last_ok'] else ''
                sub = since + 'تراکنشی جا افتاده یا دوبار وارد شده.'
                url, label = tx_url + f'?bank={b.id}', 'تراکنش‌ها'
                if m['last_ok']:
                    url += f'&from={format_jalali(m["last_ok"])}&to={format_jalali(m["day"])}'
            rows.append(_row(f'«{b.name}» با مانده‌ی بانک نمی‌خواند', sub, m['diff'], url=url, label=label))
        elif b.balance < 0:
            rows.append(_row(f'مانده‌ی «{b.name}» منفی است', 'احتمالاً تراکنشی جا افتاده.', int(b.balance),
                             url=tx_url + f'?bank={b.id}', label='تراکنش‌ها'))
    group('bank', 'بانک‌ها', 'مانده‌ی پنل با مانده‌ای که خودِ بانک در اکسل نوشته فرق دارد.', 'bad', rows)

    # ۲) بی‌تخصیص
    un = Transaction.objects.filter(project__isnull=True, categories__isnull=True, splits__isnull=True)
    n = un.count()
    if n:
        s = un.aggregate(d=Sum('deposit'), w=Sum('withdrawal'))
        rows = [_row(f'{n} تراکنش نه پروژه دارد نه بابت', 'تا مشخص نشوند در هیچ گزارشی نمی‌آیند.',
                     int((s['d'] or 0) + (s['w'] or 0)), url=tx_url + '?unassigned=1', label='مشخص کردن')]
        group('unassigned', 'تراکنش‌های نامشخص', '', 'warn', rows)

    # ۲ب) خالی‌هایی که ردِ پر بودنشان هست
    from .txlog import lost
    rows = []
    for r in lost():
        t = r['tx']
        x = _row(f'{format_jalali(t.date)} · {t.bank_account.name} · {(t.note or t.description or "—")[:80]}', r['why'],
                 int((t.deposit or 0) + (t.withdrawal or 0)), tx=t.id)
        x['fix'] = bool(r['fix'])
        rows.append(x)
    rows.sort(key=lambda r: not r['fix'])
    group('lost', 'تراکنش‌هایی که قبلاً پر بوده‌اند و الان خالی‌اند',
          'آن‌هایی که مقدارِ قبلی‌شان ثبت شده با یک دکمه برمی‌گردند؛ بقیه را باید دستی مشخص کنی.', 'bad', rows)

    # ۳) تفکیک‌های ناقص
    rows = []
    for t in Transaction.objects.filter(splits__isnull=False).distinct().prefetch_related('splits'):
        sp = list(t.splits.all())
        rest = int((t.deposit or 0) + (t.withdrawal or 0)) - sum(abs(int(x.amount or 0)) for x in sp)
        blank = sum(1 for x in sp if not x.project_id and not x.category_id)
        why = [w for w in ('بخشی از مبلغ تفکیک نشده' if rest else '',
                           f'{blank} ردیفِ بدونِ پروژه و بابت' if blank else '') if w]
        if why:
            rows.append(_row(f'{format_jalali(t.date)} · {(t.note or t.description or "—")[:90]}', '، '.join(why),
                             rest or None, tx=t.id))
    group('splits', 'تفکیک‌های ناقص', 'جمعِ بخش‌ها با مبلغِ تراکنش یکی نیست یا بخشی مشخص نشده.', 'warn', rows)

    # ۴) حقوق
    from colleagues.models import Colleague
    accs = salary_accounts()
    cols = {c.id: c for c in Colleague.objects.filter(id__in=accs)}
    page = reverse('finance:payroll')
    rows = []
    for cid, a in accs.items():
        c = cols.get(cid)
        if not c or not a['advance']:
            continue
        last = a['months'][-1] if a['months'] else None
        sub = (f'آخرین حقوقِ ثبت‌شده {last["name"]} {last["key"][0]} است. اگر این پول حقوقِ ماهِ بعد است، همان ماه را ثبت کن.'
               if last else 'هیچ حقوقی برایش ثبت نشده.')
        rows.append(_row(f'به {c.full_name} بیشتر از حقوقِ ثبت‌شده پرداخت شده', sub, a['advance'],
                         url=reverse('finance:payroll_person', args=[cid]), label='دیدن و اصلاح'))
    rows.sort(key=lambda r: -r['amount'])
    group('salary_over', 'حقوق: پرداختِ بیشتر از ثبت‌شده', 'یا حقوقِ ماهِ بعد ثبت نشده، یا تراکنشی اشتباه «حقوق» خورده.', 'warn', rows)

    # ماهِ تمام‌شده‌ای که برای بقیه ثبت شده ولی برای یک همکارِ فعال نه
    from datetime import date
    jt = g2j(date.today())
    done = sorted({m['key'] for a in accs.values() for m in a['months'] if m['key'] < (jt.year, jt.month)})
    rows = []
    if done:
        key = done[-1]
        for cid, a in accs.items():
            c, ks = cols.get(cid), {m['key'] for m in a['months']}
            if c and c.status == Colleague.ACTIVE and ks and key not in ks and max(ks) < key:
                rows.append(_row(f'حقوقِ {c.full_name} برای {key[0]}/{key[1]:02d} ثبت نشده', '',
                                 url=f'{page}?m={key[0]}-{key[1]:02d}', label='ثبتِ حقوق'))
    group('salary_missing', 'حقوقِ ثبت‌نشده', 'برای بقیه ثبت شده ولی برای این‌ها نه.', 'warn', rows)

    # تراکنشی که حقوقِ دو نفر خورده (مبلغ برای هر دو کامل حساب می‌شود)
    rows = []
    sal = set(Category.objects.filter(colleague__isnull=False).values_list('id', flat=True))
    for t in (Transaction.objects.filter(categories__in=sal, splits__isnull=True, withdrawal__gt=0).distinct()
              .prefetch_related('categories')):
        names = [c.name for c in t.categories.all() if c.id in sal]
        if len(names) > 1:
            rows.append(_row(f'{format_jalali(t.date)} · {" + ".join(names)}', 'کلِ مبلغ برای هر دو نفر حساب شده؛ باید تفکیک شود.',
                             int(t.withdrawal), tx=t.id))
    group('salary_double', 'یک پرداخت برای حقوقِ چند نفر', '', 'bad', rows)

    # ۵) پروژه‌ها
    from projects.models import Project
    names = dict(Project.objects.values_list('id', 'name'))
    rows = [_row(f'«{names.get(p, "—")}» بیشتر از فاکتورهایش پرداخت کرده',
                 'احتمالاً فاکتوری ثبت نشده یا واریز مالِ پروژه‌ی دیگری است.'
                 + (f' {int(a["spent"]):,} هم برداشت دارد؛ اگر برگشتِ پول به مشتری بوده، این مبلغ کمتر است.' if a['spent'] else ''),
                 a['advance'], url=reverse('finance:project_account', args=[p]), label='حسابِ پروژه')
            for p, a in project_accounts().items() if a['advance'] and p in names]
    rows.sort(key=lambda r: -r['amount'])
    group('project_over', 'پروژه‌ها: دریافتیِ بیشتر از فاکتور', '', 'warn', rows)

    rows = [_row(f'فاکتور #{i.number}', (i.description or '')[:80], int(i.grand_total),
                 url=reverse('finance:invoice_edit_page', args=[i.id]), label='ویرایشِ فاکتور')
            for i in Invoice.objects.filter(project__isnull=True).prefetch_related('lines')]
    group('invoice_noproject', 'فاکتورِ بدونِ پروژه', 'تا پروژه نداشته باشد در طلب‌ها حساب نمی‌شود.', 'warn', rows)
    return out


def count(groups):
    return sum(len(g['rows']) for g in groups)
