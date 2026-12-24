"""سیگنال‌های حسابداری.

برای هر همکار یک بابتِ «حقوق <نام همکار>» خودکار ساخته/به‌روزرسانی می‌شود تا:
- در بخشِ بابت‌ها دیده شود و تراکنش‌های حقوقِ او به همان بابت خورده شوند،
- مانده‌ی «کل حساب با همکار» در تبِ حقوق از روی همان تراکنش‌ها محاسبه شود.
"""
from django.db.models import Q
from django.db.models.signals import post_delete, post_save, pre_delete
from django.dispatch import receiver


def salary_category_name(colleague):
    return f'حقوق {colleague.full_name}'.strip()


@receiver(post_save, sender='colleagues.Colleague')
def ensure_salary_category(sender, instance, **kwargs):
    from .models import Category
    if not instance.organization_id:
        return
    name = salary_category_name(instance)

    # اگر بابتِ لینک‌شده به این همکار هست، فقط نامش را هم‌گام کن (تغییرِ نامِ همکار)
    cat = Category.all_objects.filter(colleague_id=instance.id).first()
    if cat:
        if cat.name != name:
            # جلوی برخوردِ یکتاییِ (organization, name)
            if not Category.all_objects.filter(
                    organization_id=instance.organization_id, name=name
            ).exclude(pk=cat.pk).exists():
                cat.name = name
                cat.save(update_fields=['name'])
        return

    # وگرنه بساز (یا اگر با همین نام از قبل هست، لینکش کن)
    cat, _ = Category.all_objects.get_or_create(
        organization_id=instance.organization_id, name=name,
        defaults={'is_salary': True, 'color': instance.color or '#FBBF24', 'order': 100})
    if cat.colleague_id != instance.id or not cat.is_salary:
        cat.colleague_id = instance.id
        cat.is_salary = True
        cat.save(update_fields=['colleague', 'is_salary'])


# ── حذفِ بابت/پروژه بی‌صدا از همهٔ تراکنش‌ها برداشته می‌شود → قبل و بعدش در تاریخچه بماند ──
def _before_delete(sender, instance, **kwargs):
    from .models import Transaction
    from .txlog import snap
    q = (Q(categories=instance) | Q(splits__category=instance)) if sender.__name__ == 'Category' else (Q(project=instance) | Q(splits__project=instance))
    instance._tx_before = snap(Transaction.all_objects.filter(q).values_list('id', flat=True).distinct())


def _after_delete(sender, instance, **kwargs):
    from .models import TxLog
    from .txlog import snap, write
    before = getattr(instance, '_tx_before', None)
    if before:
        write(before, snap(before), TxLog.CATEGORY if sender.__name__ == 'Category' else TxLog.PROJECT,
              getattr(instance, '_log_user', None), instance.name)


for _sender in ('finance.Category', 'projects.Project'):
    pre_delete.connect(_before_delete, sender=_sender, dispatch_uid=f'txlog-pre-{_sender}')
    post_delete.connect(_after_delete, sender=_sender, dispatch_uid=f'txlog-post-{_sender}')
