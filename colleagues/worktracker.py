"""کلاینتِ خواندنِ داده‌ی حضورغیاب از پروژه‌ی worktracker (مجزا).

seo-manager با نام‌کاربریِ worktrackerِ هر همکار (`Colleague.worktracker_username`)
داده‌ی حضورش را از APIِ آن پروژه می‌خواند. سرور-به-سرور، توکنِ ثابت.

تنظیمات (env، در `config/settings.py` خوانده می‌شوند):
    WORKTRACKER_BASE_URL   مثل https://team.lomin.co
    WORKTRACKER_API_TOKEN  همان توکنِ سرویسِ سمتِ worktracker

اگر تنظیم نشده یا در دسترس نبود، توابع «خالی/None» برمی‌گردانند (بدونِ خطا) تا UI فقط
بخشِ حضورغیاب را نشان ندهد، نه اینکه صفحه بشکند.
"""
from django.conf import settings

TIMEOUT = 5


def is_configured():
    return bool(getattr(settings, 'WORKTRACKER_BASE_URL', '') and
                getattr(settings, 'WORKTRACKER_API_TOKEN', ''))


def _get(path, timeout=TIMEOUT):
    if not is_configured():
        return None
    import requests
    base = settings.WORKTRACKER_BASE_URL.rstrip('/')
    try:
        r = requests.get(base + path, timeout=timeout,
                         headers={'Authorization': f'Token {settings.WORKTRACKER_API_TOKEN}'})
        if r.status_code == 200:
            return r.json()
    except Exception:  # noqa: BLE001 — شبکه/تایم‌اوت: بی‌صدا رد شو
        return None
    return None


def today_all():
    """{username: {online, start, end, sum_minutes, sum_words, records, app_records,…}}
    برای همه‌ی کاربرانِ worktracker (لیستِ همکاران/سایدبار). با کشِ ۶۰ثانیه‌ای — چون در
    سایدبار روی هر ریکوئست خوانده می‌شود، نباید هر بار به API بزند."""
    from django.core.cache import cache
    cached = cache.get('wt_today_all')
    if cached is not None:
        return cached
    # این روی هر صفحه (سایدبار) صدا زده می‌شود → سقفِ ۲ ثانیه تا کندیِ worktracker صفحه را کند نکند
    d = _get('/api/attendance/today/', timeout=2)
    users = (d or {}).get('users', []) if d else []
    result = {u.get('username'): prepare_day(u) for u in users}
    cache.set('wt_today_all', result, 60)
    return result


def user_detail(username, days=5):
    """جزئیاتِ چند روزِ اخیرِ یک کاربر (تبِ حضورِ همکار) + `month` (کارت‌های ماهِ جاری،
    اگر نسخهٔ worktracker آن را بدهد). کشِ ۶۰ثانیه‌ای؛ روزها با `prepare_day` آماده‌اند."""
    if not username:
        return None
    from django.core.cache import cache
    key = f'wt_user_{username}_{days}'
    d = cache.get(key)
    if d is None:
        d = _get(f'/api/attendance/user/{username}/?days={days}') or {}
        for day in d.get('days') or []:
            prepare_day(day)
        m = d.get('month')
        if m:
            m['apps_list'] = _apps_list(m.get('apps'), 'time')
        cache.set(key, d, 60)
    return d or None


WEEKDAYS = ['شنبه', 'یکشنبه', 'دوشنبه', 'سه‌شنبه', 'چهارشنبه', 'پنجشنبه', 'جمعه']


def _apps_list(d, key='total'):
    """{name:{total|time, icon, name}} → فهرستِ مرتب (بیشترین زمان اول)، آیکنِ 'null' → ''."""
    out = []
    for name, a in (d or {}).items():
        if not isinstance(a, dict):
            continue
        icon = a.get('icon') or ''
        out.append({'name': a.get('name') or name, 'icon': '' if icon == 'null' else icon,
                    'sec': int(a.get(key) or 0)})
    out.sort(key=lambda x: -x['sec'])
    return out


def prepare_day(day):
    """دادهٔ خامِ یک روز را برای نمایشِ «عینِ worktracker» آماده می‌کند (درجا):
    برچسبِ روز («شنبه 1405/09/28»)، جمعِ منفی/اعشاری → دقیقهٔ صحیح، برنامه‌ها و سایت‌ها
    در یک فهرستِ مرتب، و متنِ وضعیت («شروع کار از …» / «آخرین فعالیت از … تا …»)."""
    if not day:
        return day
    if day.get('_ready'):
        return day
    date = (day.get('date') or '').replace('-', '/')
    wd = day.get('weekday')
    day['label'] = (f'{WEEKDAYS[wd]} {date}' if isinstance(wd, int) and 0 <= wd < 7 else date).strip()
    for k in ('sum_minutes', 'sum_inactive'):
        try:
            day[k] = max(int(float(day.get(k) or 0)), 0)
        except (TypeError, ValueError):
            day[k] = 0
    for r in day.get('records') or []:
        try:
            r['width'] = max(float(r.get('width') or 0), 0)
        except (TypeError, ValueError):
            r['width'] = 0
    day['apps'] = _apps_list(day.get('app_records')) + _apps_list(day.get('website_records'))
    day['apps'].sort(key=lambda x: -x['sec'])
    recs = day.get('records') or []
    last = recs[-1] if recs else {}
    open_now = bool(recs) and last.get('end') in (None, 'null', '')
    if not recs:
        day['status'] = ''
    elif open_now:
        day['status'] = f"شروع کار از {last.get('start')}"
    elif day.get('date'):        # روزِ پروفایل: از اولین شروع تا آخرین پایان (مثلِ worktracker)
        day['status'] = f"{recs[0].get('start')} تا {last.get('end')}"
    else:                        # کارتِ امروزِ داشبورد
        day['status'] = f"آخرین فعالیت از {last.get('start')} تا {last.get('end')}"
    day['_ready'] = True
    return day
