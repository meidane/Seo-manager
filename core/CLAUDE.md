# core/ — پایه‌های مشترک

## مدل‌ها (`models.py`)
- **TimeStampedModel** (abstract) · **Attachment** (GenericFK؛ `is_image, size_h`) ·
  **ActivityLog** · **Holiday** (میلادی؛ جمعه محاسباتی است و ذخیره نمی‌شود).
- **ColumnConfig** — سفارشی‌سازیِ ستون‌های جدولِ تسک/پروژه/همکار، per سازمان (tenant عادی:
  `objects`=فیلترشده، `all_objects`=بدون فیلتر). `table`(tasks/projects/colleagues) +
  `scope`(page/dashboard) + `keys`(JSON، فقط فهرستِ کلیدها به ترتیب — برچسب/حالتِ نمایش
  تکرار نمی‌شود، از کاتالوگ می‌آید). `unique_together(organization, table, scope)`.

## ابزارها
- `jalali.py` — تبدیل میلادی↔شمسی، `parse_jalali`, `format_jalali`, `to_fa/en_digits`,
  `MONTH_NAMES`, `WEEKDAY_NAMES`. **فقط لایه‌ی نمایش/ورودی.**
- `daterange.py` — **سیستمِ واحدِ بازه‌ی زمانی** (نوار بالای هر جدول/بخش، **نه در ناو**):
  - **`DateRangeMixin`** (حالت‌مند، پیش‌فرض `this_month`، همیشه فیلتر): `get_range(request)`,
    `get_previous_range()`, `range_context()`. در session ذخیره می‌شود.
  - **`optional_range(request)`** (بدونِ session، پیش‌فرض «همه»، فقط اگر کاربر صریح
    `range`/`from`/`to` بدهد) → `(start, end, ctx)` برای تراکنش/فاکتور/گردش‌حساب.
  - **`bar_context(key, start, end, optional=False)`** = منبعِ واحدِ کلیدهای نمایشِ نوار
    (`range_key/range_start_fa/range_end_fa/range_days/range_label/range_optional`)؛ هم
    `range_context` هم `optional_range` از همین می‌سازند.
  - **UI:** پارشالِ واحد `templates/components/_daterange_bar.html` — هرجا بازه لازم بود
    `{% include %}`اش کن (بالای همان جدول/بخش). لینک‌ها با `{% querystring %}` بقیه‌ی
    پارامترها را حفظ می‌کنند، هرکدام `data-rkey` دارند. حالتِ `range_optional` چیپِ «همه» می‌افزاید.
    CSS: `.range-bar`/`.range`/`.range-note` در `style.css`.
  - **اجاکسی (بدونِ رفرش):** نوار کلیک را می‌گیرد و اگر صفحه پشتیبانی کند بازه را بدونِ رفرش
    اعمال می‌کند. دو راه: (۱) صفحه `[data-range-scope]` دورِ ناحیهٔ وابسته به بازه می‌گذارد و
    ویو با `?partial=1` همان پارشال را رندر می‌کند (`get_template_names`) → `App.rangeReload`
    ناحیه را swap می‌کند؛ (۲) صفحه `window.rangeReload(url)` تعریف می‌کند (برای صفحاتی که
    فیلترِ اجاکسیِ خودشان را دارند، مثلِ تراکنش/فاکتور). هر پارشال یک مارکرِ
    `<span data-range-key data-range-note>` دارد که `App.syncRangeBar` بعدِ swap چیپِ فعال/متنِ
    نوار را از آن به‌روز می‌کند (نوار بیرونِ ناحیه است). `range:swapped` هم dispatch می‌شود.
    **قاعده:** هندلرهای تعاملیِ داخلِ ناحیه باید delegated روی جدِّ ثابتِ بیرون باشند تا بعد از
    swap زنده بمانند. صفحاتِ فعلاً اجاکسی: تراکنش/فاکتور/گردش‌حساب/داشبورد/حسابداری/پروژه‌ها/
    همکاران. تسک‌ها و فضای شخصی هنوز full-nav (JSِ سنگین: لودِ تنبل/درگ/TinyMCE).
- `crypto.py` — Fernet (`encrypt/decrypt`). کلید از `FERNET_KEY` یا مشتق از `SECRET_KEY`.
- `htmlsan.py` — **`clean_html`** (whitelist bleach). خروجی هر ادیتور را پاکسازی کن.
- `columns.py` — **کاتالوگِ ستون‌های قابل‌سفارشی‌سازی** (منبعِ واحدِ برچسب/حالتِ نمایش):
  `PROJECTS/COLLEAGUES` (لیست دیکشنری `{key,label,display,default}`؛ **`TASKS` عمداً خالی
  است** — ستونِ اضافیِ جدولِ تسک از فیلدهای سفارشیِ نوعِ انتخاب‌شده می‌آید، نه کاتالوگ؛ بخشِ
  «تسک‌ها»ی `/settings/columns/` هم برداشته شد. ستونِ `state`ی پروژه‌ها هم حذف شد) + `custom_field_columns()`
  (برای تسک‌ها، از فیلدهای سفارشیِ انواعِ فعالِ سازمان داینامیک می‌سازد، کلید `cf:<type_def_id>:<field_key>`)
  + `get_columns(table, scope)` (می‌خواند از `ColumnConfig`، پیش‌فرض اگر تنظیم نشده) +
  `cell_value(obj, col)`. حالت‌های نمایش: `text, number, time(دقیقه→ساعت), date, timeago,
  bool, badge(status/priority/state/عمومی), link_icon, progress, **spark**(نمودارِ کوچک؛
  مقدار = لیستِ `{h,n}`، هاور=تعداد)، **status_col**(HTMLِ ازپیش‌ساخته‌ی امنِ ویو). **فیلدِ
  جدید = فقط اینجا اضافه کن**، در ویو/تمپلیت تکرار نکن.
  - **ستون‌های پیش‌فرضِ پروژه‌ها (این تغییر):** «ساعت تخمین» (`est_minutes`) به‌جای «ساعت
    کارکرد»، **`spark`** (روند ۱۴روزِ انجام‌شده‌ها، مثلِ اسپارک‌لاینِ افراد) به‌جای `progress`،
    و یک **`status_col`** («وضعیت» = آخرین گزارش + آخرین پرداخت) به‌جای دو ستونِ جدای
    `last_report`/`last_payment`. مقدارِ `spark`/`status_col`/`est_minutes`/`last_payment` را
    `ProjectListView` روی هر ردیف می‌گذارد. ردیف‌های ماهِ گزارش داده‌ی spark ندارند پس نمودار
    نمی‌گیرند (خودکار «—»).
- `templatetags/seo_extras.py` — `jalali, jalali_long, money, timeago, fa_digits, dictkey,
  repfield, elided_pages` + **`{% column_cell obj col %}`** (رندرِ یک سلولِ جدولِ سفارشی طبق
  `col.display`؛ منبعِ واحدِ رندرِ ستون‌ها — در تسک/پروژه/همکار/داشبورد همه‌جا از همین استفاده کن).
- **صفحه‌بندیِ شماره‌دارِ مشترک:** `templates/components/_pagination.html` (۱ ۲ ۳ … ۲۰) — فقط
  به `page_obj` نیاز دارد (`{% querystring %}` بقیه‌ی پارامترها را حفظ می‌کند، `elided_pages`
  بازه را می‌سازد). در هر لیستِ صفحه‌بندی‌شده `{% include %}`اش کن؛ CSS: `.pagi/.pg` در `style.css`.

## اعلان‌ها (`Notification` + `context_processors.notifications`)
مدلِ سبکِ per-user (نه tenant): `user, text, url, icon(قدیمی), kind, task(FK، CASCADE), read, created_at`. ساخت با
`Notification.push(user, text, url, icon, actor=None, task=None, kind='')` (بی‌خطا؛ اگر گیرنده=عامل باشد یا
`user=None` چیزی نمی‌سازد). `kind` ∈ `assigned/review/needs_fix/approved` (آیکنِ SVG در UI از همین می‌آید، نه ایموجی).
نقاطِ ساخت در `tasks/api.py`: `_notify(request, colleague, text, task, icon, kind)`/`_notify_pending_review`.
- **خودپاک‌شونده — منبعِ واحد `Notification.cleanup(user)`** (در `notifications_api` و context processor، پس هر مسیرِ
  تغییرِ تسک حتی آپدیتِ گروهی را پوشش می‌دهد): تسکِ حذف‌شده (نرم؛ سخت = CASCADE)، `assigned/needs_fix` وقتی تسک
  `done/pending` شد، `review` وقتی تسک دیگر `pending` نیست (بازبینی شد)، و خوانده‌شده‌های بالای ۳۰ روز.
- **نمایش — `Notification.payload()`** (منبعِ واحدِ API و بارِ اول): `kind, ago`(«۳ ساعت پیش»)`, date`(شمسی + ساعت)`, today`.
  هدر داده‌ی بارِ اول را با `json_script` (`#notif-init`) می‌گیرد و **یک رندرکنندهٔ JS** هم آن و هم پولِ ۶۰ثانیه را
  می‌سازد (گروهِ «امروز/قبل‌تر»، نقطهٔ خوانده‌نشده، × حذف، «پاک‌کردنِ خوانده‌ها»). باز کردن = خوانده‌شدنِ همه.
- API: `/api/notifications/` (GET)، `/api/notifications/read/` (POST)، **`/api/notifications/delete/`** (POST `{id}` یا `{read:true}`).
- `[hidden]{display:none !important}` سراسری در `style.css` — بَجِ `display:flex` قبلاً `hidden` را بی‌اثر می‌کرد («۰»ِ قرمز).

### به‌روزرسانیِ زنده بدونِ رفرش (پولرِ واحدِ ۶۰ثانیه‌ای)
**یک پولرِ سراسری بس است — همان پولِ ۶۰ثانیه‌ایِ زنگوله.** پولِ دیگری نساز.
- `notifications_api` علاوه بر `unread`/`items`، `review_count` را هم می‌دهد
  (منبعِ واحد: `tasks/queries.py: review_pending_count(request)` — context processor
  و این API هر دو از همین می‌خوانند).
- پولِ هدر هر ۶۰ثانیه: (۱) بَجِ زنگوله، (۲) بَجِ زندهٔ «بازبینی»ی سایدبار
  (`#review-badge`، همیشه رندر می‌شود، `hidden` وقتی صفر)، (۳) **توستِ اعلانِ تازه‌رسیده**
  (نسبت به `lastMaxId` که از `#notif-list[data-max-id]` هنگامِ بارگذاری seed می‌شود — تا
  اعلانِ رسیده *بعد از* باز شدنِ صفحه توست شود، نه باز-پایه). سپس رویدادِ `window`ِ
  **`notif-poll`** با `{unread, review, fresh}` می‌فرستد.
- **چیپِ «به‌روزرسانی»** (`components/_live_refresh.html`): در صفحاتی که لیستشان باید زنده
  تازه شود include می‌شود (فعلاً `tasks/list.html` + `tasks/review.html`). به `notif-poll`
  گوش می‌دهد؛ با `fresh>0` یک چیپِ بالای صفحه («N موردِ جدید — نمایش») نشان می‌دهد که
  کلیک=رفرش. رفرشِ خودکار عمداً نیست (کاربر ممکن است وسطِ ویرایشِ inline باشد).
- نتیجه: مدیر بدونِ رفرش می‌فهمد تسکی به بازبینی رفت (توست + بَجِ سایدبار) و کارمند
  می‌فهمد تسکش برگشت (توستِ needs_fix + چیپِ لیست) — چون `task_review`/`_notify_pending_review`
  از قبل این اعلان‌ها را می‌سازند؛ فقط لایهٔ نمایشِ زنده اضافه شد.

## PWA / کشِ آپدیت (`pwa.py`) — «کاربران آپدیت‌ها را نمی‌بینند»
`core/pwa.py` مانیفست + سرویس‌ورکر (`/sw.js`) را می‌سازد. **قانونِ ضدِ کشِ کهنه:**
- **نسخه از محتوا مشتق می‌شود:** `_asset_version()` = هشِ بایت‌های `style.css/app.js/tasks.js`.
  با هر تغییرِ CSS/JS، هم نامِ کشِ سرویس‌ورکر عوض می‌شود (کشِ قدیمی در `activate` پاک)، هم
  `?v=` روی لینک‌های `base.html` (تگِ `{% asset_v %}`) → کشِ HTTPِ مرورگر هم باطل می‌شود.
  مستقل از DEBUG/هش‌دارشدنِ نامِ فایل کار می‌کند.
- **استاتیک = stale-while-revalidate** (نه cache-first)، **ناوبری = network-first**،
  `sw.js` با `no-store`. `skipWaiting`+`clients.claim` + رفرشِ یک‌بارهٔ صفحه در `base.html`
  (`controllerchange`) تا کاربر آپدیت را بدونِ پاک‌کردنِ دستیِ کش ببیند.
- **تله:** هرگز استاتیک را cache-first با نسخهٔ ثابت نگه ندار (باگِ قبلی: کاربران تا ابد
  روی نسخهٔ قدیمی می‌ماندند). **توصیهٔ تولید:** `DEBUG=False` تا WhiteNoiseِ
  ManifestStaticFilesStorage نامِ فایل‌ها را هم هش‌دار و immutable کند (لایهٔ محکم‌تر).

## ویوها / دستورها
- `views.py`: `HolidayListView` (`/settings/holidays/`) + **`editor_upload`** (`/api/editor/upload/`
  در config/urls؛ آپلود عکس ادیتور، فقط تصویر، سقف ۲۰MB) + `ColumnsSettingsView`/`columns_save`
  (`/settings/columns/` — پنج بخش: تسک‌ها(صفحه)، پروژه‌ها(صفحه/داشبورد)، همکاران(صفحه/داشبورد)؛
  تیک+ترتیبِ ▲▼ در `templates/settings/columns.html`، ذخیره با POST به `columns/api/save/`)
  + **`ReportMonthsView`** (`/settings/report-months/`، گیت `manage_task_types`) — تعریفِ
  ماه‌های گزارش (`tasks.models.ReportPeriod`، «مرداد ۱۴۰۵»)؛ منبعِ واحدِ مودالِ تسک و بردِ
  سئوِ پروژه (`tasks/CLAUDE.md`). `report_month_add`/`report_month_delete` (چیپ‌های افزودن/حذف).

## افزودنِ جدول/محلِ جدید به سفارشی‌سازیِ ستون‌ها
۱) آیتم‌های کاتالوگ در `core/columns.py` (`_BASE[table]`) ۲) `get_columns(table, scope)` در
ویوِ مربوطه صدا بزن و به context بده ۳) در تمپلیت با `{% column_cell obj col %}` رندر کن
۴) اگر بخشِ جدیدی از تنظیمات لازم است، ردیفش را به `COLUMN_SECTIONS` در `core/views.py` اضافه کن.
- `management/commands/seed_holidays.py` — از `core/data/holidays_<year>.json`. آرگومان
  انعطاف‌پذیر: `1405` · چند سال `1405 1406` · بازه `1405-1408` · بی‌آرگومان = همه‌ی فایل‌ها.
  داده‌ی ۱۴۰۵–۱۴۰۸ موجود است (خورشیدی ثابت + قمریِ محاسبه‌شده). **قمری‌ها بر پایه‌ی
  تقویم رصدیِ ایران (ام‌القری +۱ روز)‌اند و ممکن است ±۱ روز جابه‌جا شوند؛ JSON ویرایش‌پذیر.**
  اسکریپت تولیدِ داده (یک‌بارمصرف، نیازِ `hijridate`) در تاریخچه هست؛ seed خودش وابستگی ندارد.
  **محدودیتِ شناخته‌شده:** این دستور فقط `get_or_create`/`update` می‌کند — رکوردهایی که
  در نسخه‌ی جدیدِ JSON دیگر نیستند (تاریخ عوض شده یا مناسبت حذف شده) را خودش پاک
  نمی‌کند؛ روی دیتابیسی که قبلاً seed شده، جایگزینیِ کاملِ یک فایلِ سال باید با پاک‌کردنِ
  دستیِ `Holiday`های همان بازه (یا از نو ساختنِ DB) همراه شود.

PWA: پوستهٔ عمومی /personal/quick/ در sw.js بدون داده و توکن. JS صف مشترک با صفحه در static/js/personal-queue.js. manifest میان‌بر خصوصی با Vary: Cookie.
