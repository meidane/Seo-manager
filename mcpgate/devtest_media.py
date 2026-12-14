"""اجرا: python mcpgate/devtest_media.py — تستِ wp_upload_media(file_path/items/optimize) + endpointِ upload + عکسِ داخلِ متن، روی وردپرسِ ساختگی."""
import io, json, os, sys, threading, tempfile, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.chdir(ROOT)
os.environ['DJANGO_SETTINGS_MODULE'] = 'config.settings'
tmpdir = tempfile.mkdtemp()
os.environ['MCP_LOCAL_ROOTS'] = tmpdir
import django
from django.conf import settings
django.setup()
from django.test.utils import setup_test_environment
setup_test_environment()
from django.test.runner import DiscoverRunner
runner = DiscoverRunner(verbosity=0)
old = runner.setup_databases()
settings.MEDIA_ROOT = os.path.join(tmpdir, 'media')
settings.ALLOWED_HOSTS = ['*']

MEDIA, POSTS = [], {}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, obj):
        b = json.dumps(obj).encode()
        self.send_response(code); self.send_header('Content-Type', 'application/json'); self.end_headers(); self.wfile.write(b)

    def do_POST(self):
        n = int(self.headers.get('Content-Length') or 0); body = self.rfile.read(n)
        p = self.path
        if p.startswith('/wp-json/wp/v2/media/'):
            return self._send(200, {'ok': 1})
        if p.startswith('/wp-json/wp/v2/media'):
            MEDIA.append({'ct': self.headers['Content-Type'], 'cd': self.headers['Content-Disposition'], 'size': len(body), 'body': body})
            i = len(MEDIA)
            return self._send(201, {'id': 100 + i, 'source_url': f'http://wp.test/up/{i}'})
        if p.startswith('/wp-json/wp/v2/posts'):
            d = json.loads(body); POSTS[1] = d
            return self._send(201, {'id': 1, 'status': 'draft', 'link': 'http://wp.test/?p=1'})
        self._send(404, {'code': 'x'})

    def do_GET(self):
        if self.path.startswith('/wp-json/wp/v2/types') or self.path.rstrip('/') == '/wp-json':
            return self._send(200, {'post': {'rest_base': 'posts'}, 'name': 'x', 'namespaces': ['wp/v2']})
        import re as _r
        m = _r.match(r'/wp-json/wp/v2/posts/(\d+)', self.path)
        if m:
            if m.group(1) == '9':
                return self._send(404, {'code': 'rest_post_invalid_id', 'message': 'no'})
            return self._send(200, {'id': int(m.group(1)), 'title': {'raw': 'T' + m.group(1)}, 'content': {'raw': '<p>hi</p>'}, 'status': 'publish'})
        self._send(200, {})


srv = ThreadingHTTPServer(('127.0.0.1', 0), H); port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

from PIL import Image
from django.core.files.base import ContentFile
from django.test import Client
from accounts.models import Organization
from filebox.models import SharedFile, SharedFolder
from mcpgate.models import MCPGate, MCPSite

org = Organization.objects.create(name='T', slug='t')
other = Organization.objects.create(name='O', slug='o')
gate = MCPGate.objects.create(organization=org)
site = MCPSite(organization=org, key='s', url=f'http://127.0.0.1:{port}', wp_user='u'); site.password = 'p'; site.save()


def png(w=2000, h=1000):
    b = io.BytesIO(); Image.new('RGB', (w, h), (200, 30, 30)).save(b, 'PNG'); return b.getvalue()


fold = SharedFolder.all_objects.create(organization=org, name='عکس‌ها')
f = SharedFile(organization=org, folder=fold, name='بنر.png'); f.file.save('b.png', ContentFile(png()), save=False); f.size = 1; f.save()
fo = SharedFolder.all_objects.create(organization=other, name='x')
g = SharedFile(organization=other, folder=fo, name='secret.png'); g.file.save('s.png', ContentFile(png(10, 10)), save=False); g.save()
disk = os.path.join(tmpdir, 'a.jpg'); Image.new('RGB', (50, 50)).save(disk)

c = Client()
url = f'/mcp/{gate.token}/'


def call(name, args):
    r = c.post(url, json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': name, 'arguments': args}}),
               content_type='application/json')
    res = r.json()['result']
    return res.get('isError'), res['content'][0]['text']


def check(label, cond, extra=''):
    print(('OK  ' if cond else 'FAIL') + ' ' + label, extra if not cond else '')


e, t = call('wp_upload_media', {'file_path': 'عکس‌ها/بنر.png', 'alt': 'a'}); check('filebox relative path', not e and '"id":101' in t, t)
e, t = call('wp_upload_media', {'file_path': f'/f/{org.pk}/عکس‌ها/بنر.png', 'max_width': 800, 'format': 'webp'})
check('/f/ link + webp resize', not e and MEDIA[-1]['ct'] == 'image/webp' and '"kb"' in t, t)
check('  width 800', Image.open(io.BytesIO(MEDIA[-1]['body'])).width == 800)
e, t = call('wp_upload_media', {'file_path': 'بنر.png'}); check('bare unique name', not e, t)
e, t = call('wp_upload_media', {'file_path': f'/f/{other.pk}/x/secret.png'}); check('other org blocked', e, t)
e, t = call('wp_upload_media', {'file_path': disk}); check('disk inside MCP_LOCAL_ROOTS', not e, t)
e, t = call('wp_upload_media', {'file_path': os.path.join(settings.BASE_DIR, 'manage.py')}); check('disk outside roots blocked', e and 'curl' in t, t)
e, t = call('wp_upload_media', {'items': ['عکس‌ها/بنر.png', {'file_path': 'nope.png'}, {'file_path': disk, 'alt': 'z'}], 'format': 'webp'})
d = json.loads(t); check('items batch 2 ok + 1 error', not e and len(d['uploaded']) == 2 and len(d['errors']) == 1, t)
n0 = len(MEDIA)
e, t = call('wp_save_post', {'title': 'T', 'content': 'سلام\n\n![بنر](عکس‌ها/بنر.png)\n\n![x](عکس‌ها/بنر.png)\n\n![y](https://other.com/a.jpg)',
                             'featured_image': 'عکس‌ها/بنر.png', 'images': {'max_width': 600}})
html = POSTS[1]['content']
check('content images localized once + featured', not e and len(MEDIA) == n0 + 2 and html.count('http://wp.test/up/') == 2
      and 'https://other.com/a.jpg' in html and POSTS[1].get('featured_media'), t + ' | ' + html)

# endpointِ upload
up = f'/mcp/{gate.token}/upload/'
r = c.post(up + '?site=s&format=webp&max_width=300', {'file': [io.BytesIO(png()), io.BytesIO(png(100, 100))]})
check('upload → wp (2 files)', r.status_code == 200 and len([x for x in r.json()['files'] if 'id' in x]) == 2, r.content)
fobj = io.BytesIO(png(40, 40)); fobj.name = 'shot.png'
r = c.post(up + '?folder=MCP/تست', {'file': fobj}); j = r.json()['files'][0]
check('upload → filebox', r.status_code == 200 and j.get('file_path') == 'MCP/تست/shot.png', r.content)
e, t = call('wp_upload_media', {'file_path': j['file_path']}); check('filebox upload then file_path', not e, t)
e, t = call('wp_upload_media', {'source': j['link']}); check('source = own /f/ link read from disk', not e, t)
r = c.post('/mcp/badtoken/upload/', {'file': io.BytesIO(b'x')}); check('bad token 401', r.status_code == 401)
r = c.get(up); check('GET usage', 'curl' in r.json().get('usage', ''))

e, t = call('wp_get', {'type': 'post', 'ids': [1, 2, 9]}); d = json.loads(t)
check('wp_get ids', not e and len(d) == 3 and d[1]['title'] == 'T2' and 'error' in d[2], t)
srv.shutdown(); runner.teardown_databases(old); shutil.rmtree(tmpdir, ignore_errors=True)
