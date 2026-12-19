"""فرم افزودن/ویرایش همکار."""
from django import forms

from accounts.tenancy import get_current_org
from core.jalali import format_jalali, parse_jalali

from .models import Colleague


class ColleagueForm(forms.ModelForm):
    # یک نقشِ واحد = همان نقشِ دسترسی به سیستم (Membership.role). فردِ بدونِ حساب: پیش‌فرضِ دادنِ دسترسی.
    roles = forms.ChoiceField(label='نقش', required=False)
    join_date = forms.CharField(
        label='تاریخ عضویت (شمسی)',
        required=False,
        widget=forms.TextInput(attrs={'placeholder': '۱۴۰۴/۰۵/۱۵', 'dir': 'ltr', 'class': 'input jdate'}),
    )
    birth_date = forms.CharField(
        label='تاریخ تولد (شمسی)',
        required=False,
        widget=forms.TextInput(attrs={'placeholder': '۱۳۷۰/۰۵/۱۵', 'dir': 'ltr', 'class': 'input jdate'}),
    )

    class Meta:
        model = Colleague
        fields = [
            'full_name', 'avatar', 'color', 'phone', 'email',
            'status', 'description', 'manager', 'needs_review',
            'hide_in_task_manager', 'worktracker_username',
        ]

    def __init__(self, *args, role_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        # نقش‌ها از کاتالوگِ نقش‌های سازمان می‌آید (تنظیمات → تیم‌ها و نقش‌ها)، نه فهرستِ
        # ثابتِ قدیمی — همان نقش‌هایی که برای دسترسی هم استفاده می‌شوند.
        org = get_current_org()
        self.fields['roles'].choices = role_choices if role_choices is not None else (
            [(r.key, r.name) for r in org.roles.all()] if org else [])
        self.membership = None
        managers = Colleague.objects.filter(status=Colleague.ACTIVE)
        if self.instance and self.instance.pk:
            managers = managers.exclude(pk=self.instance.pk)
            self.membership = self.instance.membership
            self.fields['roles'].initial = (self.membership.role if self.membership
                                            else (self.instance.roles_list or ['member'])[0])
            if self.instance.join_date:
                self.fields['join_date'].initial = format_jalali(
                    self.instance.join_date, fa_digits=False
                )
            if self.instance.birth_date:
                self.fields['birth_date'].initial = format_jalali(
                    self.instance.birth_date, fa_digits=False
                )
        self.fields['manager'].queryset = managers
        self.fields['manager'].required = False
        self.fields['needs_review'].required = False
        self.fields['hide_in_task_manager'].required = False
        self.fields['description'].widget.attrs.update({'class': 'rich-editor'})

    def clean_description(self):
        from core.htmlsan import clean_html
        return clean_html(self.cleaned_data.get('description', ''))

    def _clean_jdate(self, field):
        value = (self.cleaned_data.get(field) or '').strip()
        if not value:
            return None
        try:
            return parse_jalali(value)
        except (ValueError, TypeError):
            raise forms.ValidationError('تاریخ نامعتبر است. نمونه: ۱۴۰۴/۰۵/۱۵')

    def clean_join_date(self):
        return self._clean_jdate('join_date')

    def clean_birth_date(self):
        return self._clean_jdate('birth_date')

    def save(self, commit=True):
        obj = super().save(commit=False)
        role = self.cleaned_data.get('roles') or ''
        obj.roles = role
        if role and self.membership and self.membership.role != 'owner' and self.membership.role != role:
            self.membership.role = role
            self.membership.save(update_fields=['role'])
        obj.join_date = self.cleaned_data.get('join_date')
        obj.birth_date = self.cleaned_data.get('birth_date')
        if commit:
            obj.save()
        return obj
