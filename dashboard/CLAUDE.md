# dashboard/ — ویو تجمیعی

`DashboardView(LoginRequiredMixin, DateRangeMixin, TemplateView)` در `views.py`.

## اصل
همه‌ی آمار با **یک کوئری `annotate(filter=Q(...))`** یا `aggregate` — هرگز حلقه‌ی پایتونی
روی پروژه‌ها/همکاران. الگو را از همین‌جا کپی کن.

## بخش‌ها (context)
- `cards` — انجام/باقی/عقب/کلمات/مالی + درصد مقایسه با بازه‌ی قبل (`get_previous_range`)
- `manage_boxes` — **جعبه‌های مدیریتی** از `dashboard/manage_alerts.py: management_boxes` (منبعِ واحد؛ MCP هم
  می‌خواند): تیم (مالک/`manage_people`/دارای زیرمجموعه) = عقب‌افتادهٔ ۳روزه، تایمرِ ۴ساعته، بازبینیِ معطلِ ۲۴ساعته،
  بی‌مسئول، بی‌تاریخ، در حال انجامِ بی‌حرکت، انجام‌شده بدونِ زمان، بیشتر از تخمین، افرادِ بی‌کارِ امروز، پروژهٔ بدونِ
  برنامه؛ بقیه = همین‌ها فقط برای خودش + «سررسیدِ امروز». هر جعبه ۵ مورد + «مشاهدهٔ همه (N)»؛ کلیک = مودالِ تسک.
  (نوارِ قدیمیِ `alerts` حذف شد.)
- `projects` + `project_columns` — annotate شرطی + مرتب‌سازی بدترین‌بالا (state)؛ ستون‌های
  جدول از `core.columns.get_columns('projects','dashboard')` می‌آیند، رندر با `{% column_cell %}`
  (تمپلیت `templates/dashboard/index.html`). تنظیم در `/settings/columns/`.
- `colleagues` + `colleague_columns` — annotate planned/done/words/minutes/overdue؛ همان
  الگوی ستونِ سفارشی‌سازی‌شده (جدول `colleagues`، محل `dashboard`).
- `review_feed` — از `tasks.queries.reviewable_q(request)` می‌آیند
  (همان معیارِ `TaskReviewView`)، **نه** `published_url` خالی/پر (باگِ قبلی: فیلترِ
  `.exclude(published_url='')` مالِ سئوی هارد‌کدِ قدیمی بود؛ چون انواعِ سفارشیِ جدید اصلاً
  `published_url` پر نمی‌کنند، همیشه خالی می‌ماند — فیدِ بازبینی هیچ‌وقت چیزی نشان نمی‌داد).
- `daily_groups` — **جدول، نه نمودار** (نمودارِ میله‌ایِ قبلی طبقِ درخواستِ کاربر حذف شد).
  از `tasks.queries.group_done_by_day(task_qs, today-6d, today)` می‌آید (همان تابعِ
  گروه‌بندیِ `?group=day`ِ صفحه‌ی تسک‌ها — منبعِ واحد، `tasks/CLAUDE.md`)، ثابت روی
  **۷ روز اخیر** (مستقل از بازه‌ی سراسری). **هر روز با پارشالِ واحدِ
  `templates/tasks/_day_group.html` رندر می‌شود** (هم اینجا هم `/tasks/?group=day`) —
  تیترِ روز = برچسبِ نسبیِ بزرگ (`grp.rel`، «امروز/۳ روز قبل») + تاریخِ خامِ کوچک کنارش
  (`grp.date_fa`)، و جدول = **همان ماژولِ جدولِ تسک** (`_task_thead`+`_rows`، فقط‌خواندنی)
  تا با بقیهٔ جدول‌ها یکسان باشد (دیگر جدولِ دستیِ جدا نیست). کلیک روی ردیف مودال را باز
  می‌کند. دکمه‌ی «همه» می‌برد به `tasks:list?group=day` (بازه‌ی سراسری).

## TODO
- تب‌های امروز/دیروز/۷روز جدول همکاران (AJAX) · کشوی جزئیات همکار · دونات/هیت‌مپ · کش ۶۰ثانیه
