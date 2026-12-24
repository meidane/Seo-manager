"""بستهٔ آمادهٔ افزونهٔ رتبه — نشانیِ پنل و کلیدِ سازمان از قبل داخلش است؛ همکار فقط نصب می‌کند، هیچ توکنی وارد نمی‌شود.

- کلید = `APIToken(scope='rank')`، یکی برای هر سازمان. این کلید فقط اندپوینت‌های افزونه (`seo.api.ext_token_required`) را باز
  می‌کند، نه بقیهٔ API را (مثلاً `connector` که رمزِ سایت‌ها را دارد)؛ پس پخش‌شدنِ فایل خطرِ جدی ندارد.
- خودِ کلید در دیتابیس نیست (مثلِ همهٔ توکن‌ها فقط هش)؛ هر بار از `SECRET_KEY` + پیشوندِ تصادفیِ همان رکورد ساخته می‌شود تا
  دانلودِ دوباره همان کلید را بدهد و نصب‌های قبلی از کار نیفتند. `reset_key` کلیدِ تازه می‌سازد و همهٔ نصب‌های قبلی را قطع می‌کند.
"""
import hashlib
import io
import json
import secrets
import zipfile

from django.conf import settings
from django.utils.crypto import salted_hmac

from accounts.models import APIToken

SRC = settings.BASE_DIR / 'rank-tracker-extension'
FILES = ('background.js', 'content.js', 'content.css', 'popup.html', 'popup.css', 'popup.js',
         'icon16.png', 'icon48.png', 'icon128.png')
GOOGLE = ['https://www.google.com/*', 'https://google.com/*']


def _derive(prefix, org_id):
    return prefix + salted_hmac('seo.rank-ext', f'{org_id}:{prefix}', algorithm='sha256').hexdigest()[:48]


def org_key(org):
    """کلیدِ خامِ سازمان؛ اگر نبود یا با `SECRET_KEY` فعلی جور نبود، می‌سازد."""
    tok = APIToken.objects.filter(organization=org, scope='rank', is_active=True).first()
    if tok:
        raw = _derive(tok.key_prefix, org.id)
        if hashlib.sha256(raw.encode()).hexdigest() == tok.key_hash:
            return raw
    return reset_key(org)


def reset_key(org):
    from accounts.models import Membership
    APIToken.objects.filter(organization=org, scope='rank').delete()
    owner = Membership.objects.filter(organization=org).order_by('id')
    owner = owner.filter(role='owner').first() or owner.first()
    prefix = 'rk' + secrets.token_hex(4)
    raw = _derive(prefix, org.id)
    APIToken.objects.create(organization=org, user=owner.user, name='افزونهٔ رتبهٔ گوگل', scope='rank',
                            key_prefix=prefix, key_hash=hashlib.sha256(raw.encode()).hexdigest())
    return raw


def source_version():
    return json.loads((SRC / 'manifest.json').read_text('utf-8'))['version']


def panel_origin(request):
    """نشانیِ پنل برای داخلِ بسته. پشتِ پراکسی `request.scheme` ممکن است http باشد و ریدایرکتِ https بدنهٔ POST را می‌اندازد."""
    host = request.get_host()
    local = host.split(':')[0] in ('localhost', '127.0.0.1')
    return f"{request.scheme if local else 'https'}://{host}"


def build_zip(org, origin):
    manifest = json.loads((SRC / 'manifest.json').read_text('utf-8'))
    manifest['host_permissions'] = GOOGLE + [origin + '/*']
    cfg = {'panel': origin, 'key': org_key(org), 'org': org.name}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('rank-tracker/manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2))
        z.writestr('rank-tracker/config.js', 'const RT_CONFIG = ' + json.dumps(cfg, ensure_ascii=False) + ';\n')
        for name in FILES:
            z.write(SRC / name, 'rank-tracker/' + name)
    return buf.getvalue()
