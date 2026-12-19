"""گیتِ دسترسیِ فضای شخصی — هر کاربرِ واردشده، فقط دادهٔ خودش.

هر کوئری به `user=request.user` (عادت/هدف/یادداشت/ستون) یا همکارِ خودش (`assignee=me`، پروژهٔ شخصیِ
`personal_owner=me` که `projects/access.py` از بقیه پنهان می‌کند) اسکوپ است؛ پس کسی دادهٔ شخصیِ دیگری را نمی‌بیند.
ناشناس → ۴۰۴.
"""
from functools import wraps

from django.http import Http404


def _can_use(user):
    return bool(user and user.is_authenticated and user.is_active)


def member_only(view):
    """دکوریتورِ ویو/API — ناشناس/غیرفعال → ۴۰۴."""
    @wraps(view)
    def _wrapped(request, *args, **kwargs):
        if not _can_use(request.user):
            raise Http404
        return view(request, *args, **kwargs)
    return _wrapped
