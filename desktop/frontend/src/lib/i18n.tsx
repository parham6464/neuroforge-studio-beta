import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react';
import { Globe } from 'lucide-react';
import { get, patch } from './api';

export type Lang = 'fa' | 'en' | 'ru' | 'tr' | 'hi' | 'ar';

export const LANGS: Array<{ code: Lang; native: string; english: string; dir: 'rtl' | 'ltr' }> = [
  { code: 'fa', native: 'فارسی', english: 'Persian', dir: 'rtl' },
  { code: 'en', native: 'English', english: 'English', dir: 'ltr' },
  { code: 'ar', native: 'العربية', english: 'Arabic', dir: 'rtl' },
  { code: 'tr', native: 'Türkçe', english: 'Turkish', dir: 'ltr' },
  { code: 'ru', native: 'Русский', english: 'Russian', dir: 'ltr' },
  { code: 'hi', native: 'हिन्दी', english: 'Hindi', dir: 'ltr' },
];

const STORAGE_KEY = 'nf.studio.lang';

const EN: Record<string, string> = {
  nav_chat: 'Chat', nav_karen: 'Karen', nav_ops: 'Ops', nav_graph: 'Graph', nav_code: 'Code', nav_git: 'Git', nav_agents: 'Agents', nav_hub: 'AI Hub', nav_tools: 'Tools', nav_vault: 'Vault', nav_learn: 'Learn', nav_cron: 'Cron', nav_browser: 'Browser', nav_mobile: 'Mobile', nav_more: 'More', nav_privacy: 'Privacy', nav_search: 'Search', nav_theme_light: 'Light', nav_theme_dark: 'Dark',
  page_workspace: 'Workspace', page_karen: 'Karen', page_operations: 'Operations', page_graph: 'Causal graph', page_code: 'Code Environment', page_gitflow: 'GitFlow', page_agents: 'Agents', page_hub: 'AI Hub', page_connectors: 'Integrations & coworker tools', page_env: 'Env Vault', page_references: 'Reference Learning', page_schedules: 'Scheduled Jobs', page_browser: 'Studio Browser', page_mobile: 'Mobile Companion', page_more: 'All tools', page_memory: 'Memory Vault', page_dashboard: 'Dashboard', page_timeline: 'Engineering Timeline', page_voice: 'Voice Studio', page_privacy: 'Privacy Center', page_tasks: 'Task Board', page_projects: 'Projects', page_changes: 'Change Intelligence', page_workflows: 'Workflows', page_benchmarks: 'Benchmark Lab', page_subagents: 'Subagent Explorer', page_chat: 'Shared Chat',
  live: 'Live', reconnecting: 'Reconnecting', workspace_button: 'Workspace', project_label: 'Project',
  language_title: 'Choose your language', language_hint: 'You can change it later from the language menu or settings. The AI replies in the language you chat in.', language_continue: 'Continue', language: 'Language',
  ws_tab_agents: 'Agents', ws_tab_projects: 'Projects', ws_filter_agents: 'Search agents…', ws_filter_projects: 'Search projects or rooms…', ws_label_agents: 'Agents', ws_label_projects: 'Projects', ws_new_agent: 'New Agent', ws_recent_chats: 'Recent chats', ws_direct_chats: 'Direct chats', ws_chrome: 'Workspace · chat, voice, files',
  composer_ph: 'Type a message, attach any file, or use the microphone.', composer_recording: 'Recording… press again to stop and transcribe.', composer_memory_title: 'View memory (Studio vault + NeuroForge memory)', memory_title: 'Memory · حافظه‌ها', memory_close: 'Close', memory_refresh: 'Refresh', memory_search_ph: 'Search saved memories, ADRs, lessons, notes…',
  code_title: 'Code Environment (NCE)', code_desc: 'Editor, terminal, run/debug and toolchain. Git stays optional; tools are discovered from the project first and nothing is installed or added to PATH automatically.', code_fullscreen: 'Full screen', code_exit_fullscreen: 'Exit full screen', code_refresh_tree: 'Refresh tree', code_hide_terminal: 'Hide terminal', code_show_terminal: 'Show terminal', code_files: 'Files', code_filter_files: 'Filter files…', code_save: 'Save', code_find: 'Find', code_format: 'Format', code_definition: 'Definition', code_references: 'References', code_split: 'Split', code_problems: 'Problems', code_no_file: 'No file open — choose a file from the tree.', code_ai_tab: 'AI', code_run_tab: 'Run', code_debug_tab: 'Debug', code_tools_tab: 'Tools', code_propose: 'Propose edit', code_explain: 'Explain', code_apply: 'Apply to editor', code_reject: 'Reject', code_search_panel: 'Find / Replace', code_new_file: 'New file', code_new_folder: 'New folder', code_terminal: 'Terminal', code_stop: 'Stop', code_debug_project: 'Debug whole project', code_debug_file: 'Single Python file', code_debug_run_project: 'Run project in debug mode', code_debug_start_file: 'Start file debug', code_debug_stop: 'Stop debug', code_detect: 'Detect', code_ask: 'Ask',
  gfi_title: 'GitFlow Intelligence', gfi_desc: 'Simple Git and GitHub for everyone — merges, sync and recovery always show a preview and ask for confirmation; no force-push or history rewriting.', gfi_simple: 'Simple', gfi_pro: 'Pro', gfi_refresh: 'Refresh', gfi_overview: 'Overview', gfi_branches: 'Branches & merge', gfi_history: 'History & recovery', gfi_sync: 'Safe sync', gfi_stash: 'Stash', gfi_people: 'Contributors & PRs', gfi_assistant: 'Git assistant', gfi_commit: 'Commit', gfi_commit_all: 'Commit all ({count} files)', gfi_stash_btn: 'Stash', gfi_fetch: 'Fetch', gfi_pull: 'Pull', gfi_push: 'Push', gfi_github_title: 'Connect to GitHub', gfi_github_connect: 'Connect / change Remote', gfi_github_create: 'Create new GitHub repo', gfi_github_private: 'Private', gfi_github_no_remote: 'Not connected to any GitHub repository yet.', gfi_assistant_title: 'Git assistant — ask in plain language', gfi_assistant_ph: 'Write your Git request simply… e.g. connect this project to GitHub or commit all files', gfi_assistant_ask: 'Ask', gfi_execute_step: 'Run this step', gfi_confirm_yes: 'Confirm & continue', gfi_confirm_no: 'Cancel', gfi_commit_ph: 'Commit message — e.g. fix login bug',
};

const FA: Record<string, string> = {
  nav_chat: 'چت', nav_karen: 'کارن', nav_ops: 'عملیات', nav_graph: 'گراف', nav_code: 'کد', nav_git: 'گیت', nav_agents: 'ایجنت‌ها', nav_hub: 'هوش مصنوعی', nav_tools: 'ابزارها', nav_vault: 'خزانه', nav_learn: 'یادگیری', nav_cron: 'زمان‌بندی', nav_browser: 'مرورگر', nav_mobile: 'موبایل', nav_more: 'بیشتر', nav_privacy: 'حریم خصوصی', nav_search: 'جستجو', nav_theme_light: 'روشن', nav_theme_dark: 'تیره',
  page_workspace: 'میز کار', page_karen: 'کارن', page_operations: 'عملیات', page_graph: 'گراف علّی', page_code: 'محیط کد', page_gitflow: 'گیت‌فلو', page_agents: 'ایجنت‌ها', page_hub: 'مرکز هوش مصنوعی', page_connectors: 'اتصال‌ها و ابزارها', page_env: 'خزانهٔ متغیرها', page_references: 'یادگیری از مراجع', page_schedules: 'کارهای زمان‌بندی‌شده', page_browser: 'مرورگر استودیو', page_mobile: 'همراه موبایل', page_more: 'همهٔ ابزارها', page_memory: 'خزانهٔ حافظه', page_dashboard: 'داشبورد', page_timeline: 'خط زمانی', page_voice: 'استودیوی صدا', page_privacy: 'مرکز حریم خصوصی', page_tasks: 'تختهٔ کارها', page_projects: 'پروژه‌ها', page_changes: 'تغییرات', page_workflows: 'ورک‌فلوها', page_benchmarks: 'بنچمارک', page_subagents: 'زیرایجنت‌ها', page_chat: 'چت مشترک',
  live: 'زنده', reconnecting: 'در حال اتصال…', workspace_button: 'میز کار', project_label: 'پروژه',
  language_title: 'زبان خود را انتخاب کنید', language_hint: 'هر زمان بخواهید می‌توانید از منوی زبان یا تنظیمات عوضش کنید. هوش مصنوعی به همان زبانی که با او چت می‌کنید جواب می‌دهد.', language_continue: 'ادامه', language: 'زبان',
  ws_tab_agents: 'ایجنت‌ها', ws_tab_projects: 'پروژه‌ها', ws_filter_agents: 'جستجوی ایجنت…', ws_filter_projects: 'جستجوی پروژه یا اتاق…', ws_label_agents: 'ایجنت‌ها', ws_label_projects: 'پروژه‌ها', ws_new_agent: 'ایجنت جدید', ws_recent_chats: 'گفتگوهای اخیر', ws_chrome: 'میز کار · چت، صدا، فایل‌ها',
  composer_ph: 'پیام بنویس، فایل پیوست کن یا از میکروفون استفاده کن.', composer_recording: 'در حال ضبط… دوباره بزن تا متوقف و رونویسی شود.', composer_memory_title: 'مشاهدهٔ حافظه‌ها (خزانهٔ استودیو + حافظهٔ NeuroForge)', memory_title: 'حافظه‌ها', memory_close: 'بستن', memory_refresh: 'به‌روزرسانی', memory_search_ph: 'جستجو در حافظه‌ها، تصمیم‌ها، درس‌ها و یادداشت‌ها…',
  code_title: 'محیط کد (NCE)', code_desc: 'ویرایشگر، ترمینال، اجرا/دیباگ و زنجیرهٔ ابزار. گیت اختیاری است؛ ابزارها اول از خود پروژه شناسایی می‌شوند و هیچ چیزی خودکار نصب یا به PATH اضافه نمی‌شود.', code_fullscreen: 'تمام‌صفحه', code_exit_fullscreen: 'خروج از تمام‌صفحه', code_refresh_tree: 'به‌روزرسانی درخت', code_hide_terminal: 'پنهان‌کردن ترمینال', code_show_terminal: 'نمایش ترمینال', code_files: 'فایل‌ها', code_filter_files: 'فیلتر فایل‌ها…', code_save: 'ذخیره', code_find: 'یافتن', code_format: 'مرتب‌سازی', code_definition: 'تعریف', code_references: 'ارجاع‌ها', code_split: 'تقسیم صفحه', code_problems: 'مشکلات', code_no_file: 'فایلی باز نیست — از درخت یک فایل انتخاب کن.', code_ai_tab: 'هوش مصنوعی', code_run_tab: 'اجرا', code_debug_tab: 'دیباگ', code_tools_tab: 'ابزارها', code_propose: 'پیشنهاد تغییر', code_explain: 'توضیح بده', code_apply: 'اعمال در ویرایشگر', code_reject: 'رد کردن', code_search_panel: 'جستجو / جایگزینی', code_new_file: 'فایل جدید', code_new_folder: 'پوشهٔ جدید', code_terminal: 'ترمینال', code_stop: 'توقف', code_debug_project: 'دیباگ کل پروژه', code_debug_file: 'یک فایل Python', code_debug_run_project: 'اجرای پروژه در حالت دیباگ', code_debug_start_file: 'شروع دیباگ فایل', code_debug_stop: 'توقف دیباگ', code_detect: 'شناسایی', code_ask: 'بپرس',
  gfi_title: 'هوشمندی گیت‌فلو', gfi_desc: 'گیت و گیت‌هاب ساده برای همه — ادغام، همگام‌سازی و بازیابی همیشه پیش‌نمایش و تأیید دارند؛ بدون Force Push یا بازنویسی تاریخچه.', gfi_simple: 'ساده', gfi_pro: 'حرفه‌ای', gfi_refresh: 'به‌روزرسانی', gfi_overview: 'نمای کلی', gfi_branches: 'شاخه‌ها و ادغام', gfi_history: 'تاریخچه و بازیابی', gfi_sync: 'همگام‌سازی امن', gfi_stash: 'Stash', gfi_people: 'مشارکت‌کنندگان و PR', gfi_assistant: 'دستیار گیت', gfi_commit: 'Commit', gfi_commit_all: 'Commit همه ({count} فایل)', gfi_stash_btn: 'Stash', gfi_fetch: 'Fetch', gfi_pull: 'Pull', gfi_push: 'Push', gfi_github_title: 'اتصال به GitHub', gfi_github_connect: 'وصل کردن / تغییر Remote', gfi_github_create: 'ساخت مخزن جدید در GitHub', gfi_github_private: 'خصوصی', gfi_github_no_remote: 'هنوز به مخزنی در گیت‌هاب وصل نیست.', gfi_assistant_title: 'دستیار گیت — ساده بپرس', gfi_assistant_ph: 'درخواست گیتت را ساده بنویس… مثلاً به گیت‌هاب وصل کن یا همه فایل‌ها را کامیت کن', gfi_assistant_ask: 'بپرس', gfi_execute_step: 'اجرای این مرحله', gfi_confirm_yes: 'تأیید و ادامه', gfi_confirm_no: 'لغو', gfi_commit_ph: 'پیام Commit — مثلاً رفع خطای ورود کاربر',
};

const AR: Record<string, string> = {
  nav_chat: 'الدردشة', nav_karen: 'كارن', nav_ops: 'العمليات', nav_graph: 'الرسم', nav_code: 'الكود', nav_git: 'جيت', nav_agents: 'الوكلاء', nav_hub: 'مركز الذكاء', nav_tools: 'الأدوات', nav_vault: 'الخزنة', nav_learn: 'التعلّم', nav_cron: 'المهام', nav_browser: 'المتصفح', nav_mobile: 'الجوال', nav_more: 'المزيد', nav_privacy: 'الخصوصية', nav_search: 'بحث', nav_theme_light: 'فاتح', nav_theme_dark: 'داكن',
  page_workspace: 'مساحة العمل', page_karen: 'كارن', page_operations: 'العمليات', page_graph: 'الرسم السببي', page_code: 'بيئة الكود', page_gitflow: 'جيت فلو', page_agents: 'الوكلاء', page_hub: 'مركز الذكاء الاصطناعي', page_connectors: 'التكاملات والأدوات', page_env: 'خزنة المتغيرات', page_references: 'التعلّم من المراجع', page_schedules: 'المهام المجدولة', page_browser: 'متصفح الاستوديو', page_mobile: 'رفيق الجوال', page_more: 'كل الأدوات', page_memory: 'خزنة الذاكرة', page_dashboard: 'لوحة التحكم', page_timeline: 'الخط الزمني', page_voice: 'استوديو الصوت', page_privacy: 'مركز الخصوصية', page_tasks: 'لوحة المهام', page_projects: 'المشاريع', page_changes: 'التغييرات', page_workflows: 'سير العمل', page_benchmarks: 'القياس', page_subagents: 'الوكلاء الفرعيون', page_chat: 'الدردشة المشتركة',
  live: 'مباشر', reconnecting: 'إعادة الاتصال…', workspace_button: 'مساحة العمل', project_label: 'المشروع',
  language_title: 'اختر لغتك', language_hint: 'يمكنك تغييرها لاحقاً من قائمة اللغة أو الإعدادات. يجيب الذكاء الاصطناعي باللغة التي تتحدث بها معه.', language_continue: 'متابعة', language: 'اللغة',
  ws_tab_agents: 'الوكلاء', ws_tab_projects: 'المشاريع', ws_filter_agents: 'ابحث عن وكيل…', ws_filter_projects: 'ابحث عن مشروع أو غرفة…', ws_label_agents: 'الوكلاء', ws_label_projects: 'المشاريع', ws_new_agent: 'وكيل جديد', ws_recent_chats: 'أحدث المحادثات', ws_chrome: 'مساحة العمل · دردشة وصوت وملفات',
  composer_ph: 'اكتب رسالة أو أرفق ملفاً أو استخدم الميكروفون.', composer_recording: 'جارٍ التسجيل… اضغط مجدداً للإيقاف والتحويل إلى نص.', composer_memory_title: 'عرض الذاكرة (خزنة الاستوديو + ذاكرة NeuroForge)', memory_title: 'الذاكرة', memory_close: 'إغلاق', memory_refresh: 'تحديث', memory_search_ph: 'ابحث في الذكريات والقرارات والدروس والملاحظات…',
  code_title: 'بيئة الكود (NCE)', code_desc: 'محرر وطرفية وتشغيل/تنقيح وسلسلة أدوات. جيت اختيارية؛ تُكتشف الأدوات من المشروع أولاً ولا يُثبَّت شيء تلقائياً.', code_fullscreen: 'ملء الشاشة', code_exit_fullscreen: 'الخروج من ملء الشاشة', code_refresh_tree: 'تحديث الشجرة', code_hide_terminal: 'إخفاء الطرفية', code_show_terminal: 'إظهار الطرفية', code_files: 'الملفات', code_filter_files: 'تصفية الملفات…', code_save: 'حفظ', code_find: 'بحث', code_format: 'تنسيق', code_definition: 'التعريف', code_references: 'المراجع', code_split: 'تقسيم', code_problems: 'المشكلات', code_no_file: 'لا يوجد ملف مفتوح — اختر ملفاً من الشجرة.', code_ai_tab: 'الذكاء', code_run_tab: 'تشغيل', code_debug_tab: 'تنقيح', code_tools_tab: 'الأدوات', code_propose: 'اقترح تعديلاً', code_explain: 'اشرح', code_apply: 'تطبيق في المحرر', code_reject: 'رفض', code_search_panel: 'بحث / استبدال', code_new_file: 'ملف جديد', code_new_folder: 'مجلد جديد', code_terminal: 'الطرفية', code_stop: 'إيقاف', code_debug_project: 'تنقيح المشروع كاملاً', code_debug_file: 'ملف Python واحد', code_debug_run_project: 'تشغيل المشروع في وضع التنقيح', code_debug_start_file: 'بدء تنقيح الملف', code_debug_stop: 'إيقاف التنقيح', code_detect: 'اكتشاف', code_ask: 'اسأل',
  gfi_title: 'ذكاء GitFlow', gfi_desc: 'جيت وجيت‌هاب ببساطة — الدمج والمزامنة والاستعادة تعرض معاينة وتطلب تأكيداً دائماً؛ بلا Force Push أو إعادة كتابة التاريخ.', gfi_simple: 'بسيط', gfi_pro: 'احترافي', gfi_refresh: 'تحديث', gfi_overview: 'نظرة عامة', gfi_branches: 'الفروع والدمج', gfi_history: 'التاريخ والاستعادة', gfi_sync: 'مزامنة آمنة', gfi_stash: 'Stash', gfi_people: 'المساهمون وطلبات الدمج', gfi_assistant: 'مساعد جيت', gfi_commit: 'Commit', gfi_commit_all: 'Commit الكل ({count} ملف)', gfi_stash_btn: 'Stash', gfi_fetch: 'Fetch', gfi_pull: 'Pull', gfi_push: 'Push', gfi_github_title: 'الاتصال بـ GitHub', gfi_github_connect: 'ربط / تغيير Remote', gfi_github_create: 'إنشاء مستودع GitHub جديد', gfi_github_private: 'خاص', gfi_github_no_remote: 'لم يتم الاتصال بأي مستودع GitHub بعد.', gfi_assistant_title: 'مساعد جيت — اسأل ببساطة', gfi_assistant_ph: 'اكتب طلبك ببساطة… مثلاً اربط المشروع بـ GitHub أو اعمل Commit لكل الملفات', gfi_assistant_ask: 'اسأل', gfi_execute_step: 'نفّذ هذه الخطوة', gfi_confirm_yes: 'تأكيد ومتابعة', gfi_confirm_no: 'إلغاء', gfi_commit_ph: 'رسالة Commit — مثلاً إصلاح خطأ تسجيل الدخول',
};

const TR: Record<string, string> = {
  nav_chat: 'Sohbet', nav_karen: 'Karen', nav_ops: 'İşlemler', nav_graph: 'Graf', nav_code: 'Kod', nav_git: 'Git', nav_agents: 'Ajanlar', nav_hub: 'AI Merkezi', nav_tools: 'Araçlar', nav_vault: 'Kasa', nav_learn: 'Öğren', nav_cron: 'Zamanlanmış', nav_browser: 'Tarayıcı', nav_mobile: 'Mobil', nav_more: 'Daha', nav_privacy: 'Gizlilik', nav_search: 'Ara', nav_theme_light: 'Açık', nav_theme_dark: 'Koyu',
  page_workspace: 'Çalışma Alanı', page_karen: 'Karen', page_operations: 'İşlemler', page_graph: 'Nedensel Grafik', page_code: 'Kod Ortamı', page_gitflow: 'GitFlow', page_agents: 'Ajanlar', page_hub: 'AI Merkezi', page_connectors: 'Entegrasyonlar', page_env: 'Ortam Kasası', page_references: 'Referans Öğrenimi', page_schedules: 'Zamanlanmış İşler', page_browser: 'Studio Tarayıcı', page_mobile: 'Mobil Yardımcı', page_more: 'Tüm araçlar', page_memory: 'Hafıza Kasası', page_dashboard: 'Panel', page_timeline: 'Zaman Çizelgesi', page_voice: 'Ses Stüdyosu', page_privacy: 'Gizlilik Merkezi', page_tasks: 'Görev Panosu', page_projects: 'Projeler', page_changes: 'Değişiklikler', page_workflows: 'İş Akışları', page_benchmarks: 'Benchmark', page_subagents: 'Alt Ajanlar', page_chat: 'Paylaşılan Sohbet',
  live: 'Canlı', reconnecting: 'Yeniden bağlanıyor…', workspace_button: 'Çalışma Alanı', project_label: 'Proje',
  language_title: 'Dilinizi seçin', language_hint: 'Daha sonra dil menüsünden veya ayarlardan değiştirebilirsiniz. Yapay zeka, sohbet ettiğiniz dilde yanıt verir.', language_continue: 'Devam', language: 'Dil',
  ws_tab_agents: 'Ajanlar', ws_tab_projects: 'Projeler', ws_filter_agents: 'Ajan ara…', ws_filter_projects: 'Proje veya oda ara…', ws_label_agents: 'Ajanlar', ws_label_projects: 'Projeler', ws_new_agent: 'Yeni Ajan', ws_recent_chats: 'Son sohbetler', ws_chrome: 'Çalışma Alanı · sohbet, ses, dosyalar',
  composer_ph: 'Mesaj yaz, dosya ekle veya mikrofonu kullan.', composer_recording: 'Kaydediliyor… durdurmak ve yazıya çevirmek için tekrar bas.', composer_memory_title: 'Hafızayı görüntüle (Studio kasası + NeuroForge hafızası)', memory_title: 'Hafıza', memory_close: 'Kapat', memory_refresh: 'Yenile', memory_search_ph: 'Kayıtlı anılar, kararlar, dersler ve notlarda ara…',
  code_title: 'Kod Ortamı (NCE)', code_desc: 'Düzenleyici, terminal, çalıştır/ayıkla ve araç zinciri. Git isteğe bağlıdır; araçlar önce projeden keşfedilir, hiçbir şey otomatik kurulmaz veya PATH’e eklenmez.', code_fullscreen: 'Tam ekran', code_exit_fullscreen: 'Tam ekrandan çık', code_refresh_tree: 'Ağacı yenile', code_hide_terminal: 'Terminali gizle', code_show_terminal: 'Terminali göster', code_files: 'Dosyalar', code_filter_files: 'Dosyaları filtrele…', code_save: 'Kaydet', code_find: 'Bul', code_format: 'Biçimlendir', code_definition: 'Tanım', code_references: 'Referanslar', code_split: 'Böl', code_problems: 'Sorunlar', code_no_file: 'Açık dosya yok — ağaçtan bir dosya seç.', code_ai_tab: 'AI', code_run_tab: 'Çalıştır', code_debug_tab: 'Ayıkla', code_tools_tab: 'Araçlar', code_propose: 'Değişiklik öner', code_explain: 'Açıkla', code_apply: 'Düzenleyiciye uygula', code_reject: 'Reddet', code_search_panel: 'Bul / Değiştir', code_new_file: 'Yeni dosya', code_new_folder: 'Yeni klasör', code_terminal: 'Terminal', code_stop: 'Durdur', code_debug_project: 'Tüm projeyi ayıkla', code_debug_file: 'Tek Python dosyası', code_debug_run_project: 'Projeyi hata ayıklama modunda çalıştır', code_debug_start_file: 'Dosya ayıklamayı başlat', code_debug_stop: 'Ayıklamayı durdur', code_detect: 'Algıla', code_ask: 'Sor',
  gfi_title: 'GitFlow Zekası', gfi_desc: 'Herkes için sade Git ve GitHub — birleştirme, eşitleme ve kurtarma her zaman önizleme gösterir ve onay ister; Force Push veya geçmişi yeniden yazma yok.', gfi_simple: 'Sade', gfi_pro: 'Pro', gfi_refresh: 'Yenile', gfi_overview: 'Genel bakış', gfi_branches: 'Dallar ve birleştirme', gfi_history: 'Geçmiş ve kurtarma', gfi_sync: 'Güvenli eşitleme', gfi_stash: 'Stash', gfi_people: 'Katkıda bulunanlar ve PR', gfi_assistant: 'Git asistanı', gfi_commit: 'Commit', gfi_commit_all: 'Tümünü Commit et ({count} dosya)', gfi_stash_btn: 'Stash', gfi_fetch: 'Fetch', gfi_pull: 'Pull', gfi_push: 'Push', gfi_github_title: 'GitHub’a bağlan', gfi_github_connect: 'Remote bağla / değiştir', gfi_github_create: 'Yeni GitHub deposu oluştur', gfi_github_private: 'Özel', gfi_github_no_remote: 'Henüz bir GitHub deposuna bağlı değil.', gfi_assistant_title: 'Git asistanı — sade sor', gfi_assistant_ph: 'Git isteğini sade yaz… örn. bu projeyi GitHub’a bağla veya tüm dosyaları commit et', gfi_assistant_ask: 'Sor', gfi_execute_step: 'Bu adımı çalıştır', gfi_confirm_yes: 'Onayla ve devam et', gfi_confirm_no: 'İptal', gfi_commit_ph: 'Commit mesajı — örn. giriş hatasını düzelt',
};

const RU: Record<string, string> = {
  nav_chat: 'Чат', nav_karen: 'Карен', nav_ops: 'Операции', nav_graph: 'Граф', nav_code: 'Код', nav_git: 'Git', nav_agents: 'Агенты', nav_hub: 'ИИ-центр', nav_tools: 'Инструменты', nav_vault: 'Хранилище', nav_learn: 'Обучение', nav_cron: 'По расписанию', nav_browser: 'Браузер', nav_mobile: 'Мобильный', nav_more: 'Ещё', nav_privacy: 'Приватность', nav_search: 'Поиск', nav_theme_light: 'Светлая', nav_theme_dark: 'Тёмная',
  page_workspace: 'Рабочая область', page_karen: 'Карен', page_operations: 'Операции', page_graph: 'Причинный граф', page_code: 'Среда кода', page_gitflow: 'GitFlow', page_agents: 'Агенты', page_hub: 'ИИ-центр', page_connectors: 'Интеграции', page_env: 'Хранилище переменных', page_references: 'Обучение по источникам', page_schedules: 'Запланированные задачи', page_browser: 'Браузер студии', page_mobile: 'Мобильный компаньон', page_more: 'Все инструменты', page_memory: 'Хранилище памяти', page_dashboard: 'Панель', page_timeline: 'Хронология', page_voice: 'Голосовая студия', page_privacy: 'Центр приватности', page_tasks: 'Доска задач', page_projects: 'Проекты', page_changes: 'Изменения', page_workflows: 'Рабочие процессы', page_benchmarks: 'Бенчмарк', page_subagents: 'Субагенты', page_chat: 'Общий чат',
  live: 'Онлайн', reconnecting: 'Переподключение…', workspace_button: 'Рабочая область', project_label: 'Проект',
  language_title: 'Выберите язык', language_hint: 'Позже его можно сменить в меню языка или настройках. ИИ отвечает на языке вашего общения.', language_continue: 'Продолжить', language: 'Язык',
  ws_tab_agents: 'Агенты', ws_tab_projects: 'Проекты', ws_filter_agents: 'Поиск агентов…', ws_filter_projects: 'Поиск проектов или комнат…', ws_label_agents: 'Агенты', ws_label_projects: 'Проекты', ws_new_agent: 'Новый агент', ws_recent_chats: 'Недавние чаты', ws_chrome: 'Рабочая область · чат, голос, файлы',
  composer_ph: 'Напишите сообщение, прикрепите файл или используйте микрофон.', composer_recording: 'Идёт запись… нажмите ещё раз для остановки и расшифровки.', composer_memory_title: 'Просмотр памяти (хранилище Studio + память NeuroForge)', memory_title: 'Память', memory_close: 'Закрыть', memory_refresh: 'Обновить', memory_search_ph: 'Поиск по воспоминаниям, решениям, урокам и заметкам…',
  code_title: 'Среда кода (NCE)', code_desc: 'Редактор, терминал, запуск/отладка и цепочка инструментов. Git необязателен; инструменты сначала ищутся в проекте, ничего не устанавливается и не меняет PATH автоматически.', code_fullscreen: 'Во весь экран', code_exit_fullscreen: 'Выйти из полноэкранного', code_refresh_tree: 'Обновить дерево', code_hide_terminal: 'Скрыть терминал', code_show_terminal: 'Показать терминал', code_files: 'Файлы', code_filter_files: 'Фильтр файлов…', code_save: 'Сохранить', code_find: 'Найти', code_format: 'Форматировать', code_definition: 'Определение', code_references: 'Ссылки', code_split: 'Разделить', code_problems: 'Проблемы', code_no_file: 'Файл не открыт — выберите файл в дереве.', code_ai_tab: 'ИИ', code_run_tab: 'Запуск', code_debug_tab: 'Отладка', code_tools_tab: 'Инструменты', code_propose: 'Предложить правку', code_explain: 'Объяснить', code_apply: 'Применить в редакторе', code_reject: 'Отклонить', code_search_panel: 'Найти / Заменить', code_new_file: 'Новый файл', code_new_folder: 'Новая папка', code_terminal: 'Терминал', code_stop: 'Остановить', code_debug_project: 'Отладка всего проекта', code_debug_file: 'Один файл Python', code_debug_run_project: 'Запустить проект в режиме отладки', code_debug_start_file: 'Начать отладку файла', code_debug_stop: 'Остановить отладку', code_detect: 'Найти', code_ask: 'Спросить',
  gfi_title: 'GitFlow Intelligence', gfi_desc: 'Простой Git и GitHub для всех — слияния, синхронизация и восстановление всегда показывают предпросмотр и просят подтверждение; без Force Push и перезаписи истории.', gfi_simple: 'Просто', gfi_pro: 'Про', gfi_refresh: 'Обновить', gfi_overview: 'Обзор', gfi_branches: 'Ветки и слияние', gfi_history: 'История и восстановление', gfi_sync: 'Безопасная синхронизация', gfi_stash: 'Stash', gfi_people: 'Участники и PR', gfi_assistant: 'Git-помощник', gfi_commit: 'Commit', gfi_commit_all: 'Commit всё ({count} файлов)', gfi_stash_btn: 'Stash', gfi_fetch: 'Fetch', gfi_pull: 'Pull', gfi_push: 'Push', gfi_github_title: 'Подключить GitHub', gfi_github_connect: 'Подключить / сменить Remote', gfi_github_create: 'Создать новый репозиторий GitHub', gfi_github_private: 'Приватный', gfi_github_no_remote: 'Пока не подключено к репозиторию GitHub.', gfi_assistant_title: 'Git-помощник — спросите простыми словами', gfi_assistant_ph: 'Напишите запрос просто… например, подключи проект к GitHub или закоммить все файлы', gfi_assistant_ask: 'Спросить', gfi_execute_step: 'Выполнить шаг', gfi_confirm_yes: 'Подтвердить и продолжить', gfi_confirm_no: 'Отмена', gfi_commit_ph: 'Сообщение Commit — например, исправить вход',
};

const HI: Record<string, string> = {
  nav_chat: 'चैट', nav_karen: 'कैरेन', nav_ops: 'ऑपरेशन', nav_graph: 'ग्राफ़', nav_code: 'कोड', nav_git: 'गिट', nav_agents: 'एजेंट', nav_hub: 'AI हब', nav_tools: 'टूल्स', nav_vault: 'वॉल्ट', nav_learn: 'सीखें', nav_cron: 'शेड्यूल', nav_browser: 'ब्राउज़र', nav_mobile: 'मोबाइल', nav_more: 'और', nav_privacy: 'प्राइवेसी', nav_search: 'खोजें', nav_theme_light: 'हल्का', nav_theme_dark: 'गहरा',
  page_workspace: 'वर्कस्पेस', page_karen: 'कैरेन', page_operations: 'ऑपरेशन', page_graph: 'कारण ग्राफ़', page_code: 'कोड वातावरण', page_gitflow: 'GitFlow', page_agents: 'एजेंट', page_hub: 'AI हब', page_connectors: 'इंटीग्रेशन', page_env: 'एनवी वॉल्ट', page_references: 'संदर्भ लर्निंग', page_schedules: 'शेड्यूल किए काम', page_browser: 'स्टूडियो ब्राउज़र', page_mobile: 'मोबाइल साथी', page_more: 'सभी टूल्स', page_memory: 'मेमोरी वॉल्ट', page_dashboard: 'डैशबोर्ड', page_timeline: 'टाइमलाइन', page_voice: 'वॉइस स्टूडियो', page_privacy: 'प्राइवेसी सेंटर', page_tasks: 'टास्क बोर्ड', page_projects: 'प्रोजेक्ट्स', page_changes: 'बदलाव', page_workflows: 'वर्कफ़्लो', page_benchmarks: 'बेंचमार्क', page_subagents: 'सबएजेंट', page_chat: 'साझा चैट',
  live: 'लाइव', reconnecting: 'फिर से जुड़ रहा है…', workspace_button: 'वर्कस्पेस', project_label: 'प्रोजेक्ट',
  language_title: 'अपनी भाषा चुनें', language_hint: 'बाद में इसे भाषा मेनू या सेटिंग्स से बदल सकते हैं। AI उसी भाषा में जवाब देता है जिसमें आप चैट करते हैं।', language_continue: 'जारी रखें', language: 'भाषा',
  ws_tab_agents: 'एजेंट', ws_tab_projects: 'प्रोजेक्ट्स', ws_filter_agents: 'एजेंट खोजें…', ws_filter_projects: 'प्रोजेक्ट या रूम खोजें…', ws_label_agents: 'एजेंट', ws_label_projects: 'प्रोजेक्ट्स', ws_new_agent: 'नया एजेंट', ws_recent_chats: 'हाल की चैट', ws_chrome: 'वर्कस्पेस · चैट, आवाज़, फ़ाइलें',
  composer_ph: 'संदेश लिखें, फ़ाइल जोड़ें या माइक्रोफ़ोन इस्तेमाल करें।', composer_recording: 'रिकॉर्ड हो रहा है… रोकने और टेक्स्ट बनाने के लिए फिर दबाएँ।', composer_memory_title: 'मेमोरी देखें (Studio वॉल्ट + NeuroForge मेमोरी)', memory_title: 'मेमोरी', memory_close: 'बंद करें', memory_refresh: 'रीफ़्रेश', memory_search_ph: 'सहेजी यादें, फ़ैसले, सबक और नोट्स खोजें…',
  code_title: 'कोड वातावरण (NCE)', code_desc: 'एडिटर, टर्मिनल, रन/डीबग और टूलचेन। Git ज़रूरी नहीं; टूल पहले प्रोजेक्ट से खोजे जाते हैं और कुछ भी अपने-आप इंस्टॉल या PATH में नहीं जोड़ा जाता।', code_fullscreen: 'पूरी स्क्रीन', code_exit_fullscreen: 'फ़ुलस्क्रीन से बाहर', code_refresh_tree: 'ट्री रीफ़्रेश', code_hide_terminal: 'टर्मिनल छिपाएँ', code_show_terminal: 'टर्मिनल दिखाएँ', code_files: 'फ़ाइलें', code_filter_files: 'फ़ाइलें छानें…', code_save: 'सेव', code_find: 'खोजें', code_format: 'फ़ॉर्मैट', code_definition: 'परिभाषा', code_references: 'संदर्भ', code_split: 'विभाजित करें', code_problems: 'समस्याएँ', code_no_file: 'कोई फ़ाइल खुली नहीं — ट्री से फ़ाइल चुनें।', code_ai_tab: 'AI', code_run_tab: 'चलाएँ', code_debug_tab: 'डीबग', code_tools_tab: 'टूल्स', code_propose: 'बदलाव सुझाएँ', code_explain: 'समझाएँ', code_apply: 'एडिटर में लागू करें', code_reject: 'अस्वीकार', code_search_panel: 'खोजें / बदलें', code_new_file: 'नई फ़ाइल', code_new_folder: 'नया फ़ोल्डर', code_terminal: 'टर्मिनल', code_stop: 'रोकें', code_debug_project: 'पूरे प्रोजेक्ट को डीबग करें', code_debug_file: 'एक Python फ़ाइल', code_debug_run_project: 'प्रोजेक्ट डीबग मोड में चलाएँ', code_debug_start_file: 'फ़ाइल डीबग शुरू करें', code_debug_stop: 'डीबग रोकें', code_detect: 'पहचानें', code_ask: 'पूछें',
  gfi_title: 'GitFlow इंटेलिजेंस', gfi_desc: 'सबके लिए आसान Git और GitHub — मर्ज, सिंक और रिकवरी हमेशा पूर्वावलोकन दिखाते हैं और पुष्टि माँगते हैं; कोई Force Push या इतिहास बदलाव नहीं।', gfi_simple: 'आसान', gfi_pro: 'प्रो', gfi_refresh: 'रीफ़्रेश', gfi_overview: 'अवलोकन', gfi_branches: 'ब्रांच और मर्ज', gfi_history: 'इतिहास और रिकवरी', gfi_sync: 'सुरक्षित सिंक', gfi_stash: 'Stash', gfi_people: 'योगदानकर्ता और PR', gfi_assistant: 'Git सहायक', gfi_commit: 'Commit', gfi_commit_all: 'सभी Commit करें ({count} फ़ाइलें)', gfi_stash_btn: 'Stash', gfi_fetch: 'Fetch', gfi_pull: 'Pull', gfi_push: 'Push', gfi_github_title: 'GitHub से जोड़ें', gfi_github_connect: 'Remote जोड़ें / बदलें', gfi_github_create: 'नया GitHub रिपॉज़िटरी बनाएँ', gfi_github_private: 'प्राइवेट', gfi_github_no_remote: 'अभी किसी GitHub रिपॉज़िटरी से नहीं जुड़ा है।', gfi_assistant_title: 'Git सहायक — सरल भाषा में पूछें', gfi_assistant_ph: 'अपना Git अनुरोध सरल लिखें… जैसे इस प्रोजेक्ट को GitHub से जोड़ो या सभी फ़ाइलें Commit करो', gfi_assistant_ask: 'पूछें', gfi_execute_step: 'यह चरण चलाएँ', gfi_confirm_yes: 'पुष्टि करें और जारी रखें', gfi_confirm_no: 'रद्द करें', gfi_commit_ph: 'Commit संदेश — जैसे लॉगिन बग ठीक करें',
};

const DICT: Record<Lang, Record<string, string>> = { fa: FA, en: EN, ar: AR, tr: TR, ru: RU, hi: HI };

function normalizeLang(value: unknown): Lang | '' {
  return typeof value === 'string' && ['fa', 'en', 'ru', 'tr', 'hi', 'ar'].includes(value) ? (value as Lang) : '';
}

function readLocalLang(): Lang | '' {
  try {
    return normalizeLang(window.localStorage.getItem(STORAGE_KEY));
  } catch {
    return '';
  }
}

interface I18nValue {
  lang: Lang;
  setLanguage: (next: Lang) => void;
  t: (key: string, vars?: Record<string, string | number>) => string;
  needsChoice: boolean;
  langMeta: (typeof LANGS)[number];
}

const I18nContext = createContext<I18nValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(() => readLocalLang() || 'fa');
  const [needsChoice, setNeedsChoice] = useState(false);

  const applyDocumentLang = useCallback((next: Lang) => {
    try {
      document.documentElement.lang = next;
      document.documentElement.dataset.lang = next;
      document.documentElement.dataset.dir = next === 'fa' || next === 'ar' ? 'rtl' : 'ltr';
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    const local = readLocalLang();
    if (local) {
      applyDocumentLang(local);
      setLangState(local);
      setNeedsChoice(false);
      return undefined;
    }
    get<{ ui_language?: string }>('/api/settings')
      .then((settings) => {
        if (cancelled) return;
        const backend = normalizeLang(settings?.ui_language);
        if (backend) {
          applyDocumentLang(backend);
          setLangState(backend);
          try { window.localStorage.setItem(STORAGE_KEY, backend); } catch { /* ignore */ }
          setNeedsChoice(false);
        } else {
          applyDocumentLang('fa');
          setNeedsChoice(true);
        }
      })
      .catch(() => {
        if (!cancelled) setNeedsChoice(true);
      });
    return () => { cancelled = true; };
  }, [applyDocumentLang]);

  const setLanguage = useCallback((next: Lang) => {
    const safe = normalizeLang(next) || 'fa';
    setLangState(safe);
    setNeedsChoice(false);
    applyDocumentLang(safe);
    try { window.localStorage.setItem(STORAGE_KEY, safe); } catch { /* ignore */ }
    patch('/api/settings', { ui_language: safe }).catch(() => undefined);
  }, [applyDocumentLang]);

  const t = useCallback((key: string, vars?: Record<string, string | number>) => {
    let text = DICT[lang][key] ?? EN[key] ?? FA[key] ?? key;
    if (vars) {
      for (const [name, value] of Object.entries(vars)) text = text.replace(new RegExp(`\\{${name}\\}`, 'g'), String(value));
    }
    return text;
  }, [lang]);

  const value = useMemo<I18nValue>(() => ({ lang, setLanguage, t, needsChoice, langMeta: LANGS.find((item) => item.code === lang) || LANGS[0] }), [lang, setLanguage, t, needsChoice]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export function useI18n(): I18nValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    return { lang: 'fa', setLanguage: () => undefined, t: (key) => FA[key] || EN[key] || key, needsChoice: false, langMeta: LANGS[0] };
  }
  return ctx;
}

export function LanguageSwitcher({ className = '' }: { className?: string }) {
  const { lang, setLanguage, t, langMeta } = useI18n();
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return undefined;
    const close = () => setOpen(false);
    window.setTimeout(() => window.addEventListener('click', close), 0);
    return () => window.removeEventListener('click', close);
  }, [open]);
  return (
    <div className={`nf-lang-switch ${className}`} onClick={(event) => event.stopPropagation()}>
      <button type="button" className="nf-lang-btn" onClick={() => setOpen((value) => !value)} aria-label="Language" title={t('language')} data-testid="lang-switcher-btn" aria-expanded={open}>
        <Globe size={15} aria-hidden="true" /> <span>{langMeta.native}</span>
      </button>
      {open && (
        <div className="nf-lang-menu" role="menu" aria-label="Language" data-testid="lang-switcher-menu">
          {LANGS.map((item) => (
            <button type="button" key={item.code} role="menuitemradio" aria-checked={item.code === lang} className={item.code === lang ? 'active' : ''} onClick={() => { setLanguage(item.code); setOpen(false); }} data-testid={`lang-option-${item.code}`}>
              <strong>{item.native}</strong><small>{item.english}</small>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function LanguageChooser() {
  const { setLanguage, t } = useI18n();
  return (
    <div className="nf-lang-chooser" role="dialog" aria-modal="true" aria-label={t('language_title')} data-testid="lang-chooser">
      <div className="nf-lang-chooser-card">
        <div className="nf-lang-chooser-icon"><Globe size={26} /></div>
        <h2>{t('language_title')}</h2>
        <p>{t('language_hint')}</p>
        <div className="nf-lang-chooser-grid">
          {LANGS.map((item) => (
            <button type="button" key={item.code} onClick={() => setLanguage(item.code)} data-testid={`lang-choice-${item.code}`} lang={item.code}>
              <strong>{item.native}</strong>
              <small>{item.english}</small>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

export function railLabelKey(id: string): string {
  return `nav_${({ workspace: 'chat', operations: 'ops', graph: 'graph', code: 'code', gitflow: 'git', agents: 'agents', hub: 'hub', connectors: 'tools', env: 'vault', references: 'learn', schedules: 'cron', browser: 'browser', mobile: 'mobile', more: 'more', privacy: 'privacy' } as Record<string, string>)[id] || id}`;
}
