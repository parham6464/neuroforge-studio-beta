import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Activity,
  BookMarked,
  Bot,
  Cable,
  CalendarClock,
  ClipboardList,
  Code2,
  Command,
  GitBranch,
  FileDiff,
  FlaskConical,
  FolderKanban,
  Globe,
  KeyRound,
  LayoutDashboard,
  MessagesSquare,
  Mic,
  Network,
  Moon,
  PlugZap,
  Search,
  ShieldCheck,
  Smartphone,
  Sun,
  Target,
  Terminal,
  Workflow,
  X,
} from 'lucide-react';
import { get } from '../lib/api';
import type { PageId, Room } from '../lib/types';
import { useStudio } from '../state/StudioContext';

type PaletteItem = {
  id: string;
  group: string;
  label: string;
  hint: string;
  keywords: string;
  icon: typeof Search;
  run: () => void;
};

const PAGE_ITEMS: Array<{ page: PageId; label: string; hint: string; icon: typeof Search; keywords?: string }> = [
  { page: 'workspace', label: 'Workspace', hint: 'چت اصلی، کامپوزر، فایل‌ها و ایجنت‌ها', icon: MessagesSquare, keywords: 'chat workspace گفتگو چت' },
  { page: 'karen', label: 'Karen HUD', hint: 'میز فرمان کارن', icon: Target, keywords: 'karen کارن هدف' },
  { page: 'operations', label: 'Operations', hint: 'نمای زندهٔ اجراها و تسک‌ها', icon: Terminal, keywords: 'ops live operations' },
  { page: 'agents', label: 'Agents', hint: 'ساخت، ویرایش و مدیریت ایجنت‌ها و subagentها', icon: Bot, keywords: 'agent ایجنت subagent' },
  { page: 'tasks', label: 'Task Board', hint: 'تختهٔ کارها و todoها', icon: ClipboardList, keywords: 'task todo کار' },
  { page: 'projects', label: 'Projects', hint: 'باز کردن پوشه‌ها و پروژه‌ها', icon: FolderKanban, keywords: 'project پروژه فولدر' },
  { page: 'hub', label: 'AI Hub', hint: 'پروایدرها و مدل‌ها', icon: PlugZap, keywords: 'model provider ai hub مدل' },
  { page: 'connectors', label: 'Integrations', hint: 'اتصال‌ها و ابزارها', icon: Cable, keywords: 'connector integration tools اتصال' },
  { page: 'env', label: 'Env Vault', hint: 'کلیدهای رمزنگاری‌شدهٔ مشترک بین ایجنت‌ها', icon: KeyRound, keywords: 'env vault key secret token github zai متغیر کلید' },
  { page: 'graph', label: 'Causal graph', hint: 'گراف علّی وابستگی‌ها، فایل‌های داغ و Blast a diff', icon: Network, keywords: 'graph causal blast diff impact git graphify گراف وابستگی' },
  { page: 'code', label: 'Code Environment', hint: 'ویرایشگر کد، ترمینال واقعی، اجرا/دیباگ و ابزارها', icon: Code2, keywords: 'code ide editor terminal run debug editor کد ویرایشگر ترمینال اجرا دیباگ nce' },
  { page: 'gitflow', label: 'GitFlow', hint: 'گیت و گیت‌هاب ساده: شاخه‌ها، ادغام، تاریخچه، همگام‌سازی امن و دستیار', icon: GitBranch, keywords: 'git github branch merge commit push pull stash revert gitflow گیت گیت‌هاب شاخه ادغام کامیت' },
  { page: 'references', label: 'Reference Learning', hint: 'کتاب‌ها و مرجع‌ها', icon: BookMarked, keywords: 'reference learning مرجع' },
  { page: 'schedules', label: 'Cron Jobs', hint: 'کارهای زمان‌بندی‌شده', icon: CalendarClock, keywords: 'cron schedule زمان‌بندی' },
  { page: 'browser', label: 'Studio Browser', hint: 'مرورگر داخلی', icon: Globe, keywords: 'browser مرورگر' },
  { page: 'mobile', label: 'Mobile Companion', hint: 'جفت‌سازی گوشی و QR', icon: Smartphone, keywords: 'mobile phone گوشی' },
  { page: 'subagents', label: 'Subagent Explorer', hint: 'درخت و هماهنگی subagentها', icon: Workflow, keywords: 'subagent explorer' },
  { page: 'changes', label: 'Change Intelligence', hint: 'تغییرات، Impact و Snapshotها', icon: FileDiff, keywords: 'changes diff impact' },
  { page: 'workflows', label: 'Workflows', hint: 'ورک‌فلوهای چندایجنتی', icon: Workflow, keywords: 'workflow' },
  { page: 'benchmarks', label: 'Benchmark Lab', hint: 'بنچمارک NeuroForge', icon: FlaskConical, keywords: 'benchmark' },
  { page: 'memory', label: 'Memory Vault', hint: 'حافظهٔ پروژه', icon: BookMarked, keywords: 'memory حافظه' },
  { page: 'dashboard', label: 'Dashboard', hint: 'خلاصهٔ وضعیت', icon: LayoutDashboard, keywords: 'dashboard' },
  { page: 'timeline', label: 'Timeline', hint: 'رویدادهای مهندسی', icon: Activity, keywords: 'timeline رویداد' },
  { page: 'voice', label: 'Voice Studio', hint: 'صدای محلی', icon: Mic, keywords: 'voice صدا' },
  { page: 'privacy', label: 'Privacy Center', hint: 'Vault، تأییدها و Audit', icon: ShieldCheck, keywords: 'privacy امنیت' },
];

export function CommandPalette({ open, onClose, theme, onToggleTheme }: { open: boolean; onClose: () => void; theme: 'dark' | 'light'; onToggleTheme: () => void }) {
  const { projects, agents, selectedProjectId, setPage, setSelectedProjectId, openAgent, openRoom, notify } = useStudio();
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState(0);
  const [rooms, setRooms] = useState<Room[]>([]);
  const inputRef = useRef<HTMLInputElement>(null);
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setSelected(0);
    window.setTimeout(() => inputRef.current?.focus(), 0);
    let cancelled = false;
    Promise.all(projects.map((project) => get<Room[]>(`/api/projects/${project.id}/rooms`).catch(() => [] as Room[])))
      .then((groups) => { if (!cancelled) setRooms(groups.flat()); })
      .catch(() => { if (!cancelled) setRooms([]); });
    return () => { cancelled = true; };
  }, [open, projects]);

  const items = useMemo<PaletteItem[]>(() => {
    const list: PaletteItem[] = [
      {
        id: 'theme',
        group: 'عملیات سریع',
        label: theme === 'dark' ? 'تغییر به تم روشن' : 'تغییر به تم تیره',
        hint: 'تم کل برنامه و نوار بالا را عوض می‌کند',
        keywords: 'theme dark light تم روشن تیره',
        icon: theme === 'dark' ? Sun : Moon,
        run: onToggleTheme,
      },
      {
        id: 'new-agent',
        group: 'عملیات سریع',
        label: 'ساخت ایجنت جدید',
        hint: 'صفحهٔ Agents و پنجرهٔ ساخت ایجنت یا subagent',
        keywords: 'new agent create ایجنت جدید بساز',
        icon: Bot,
        run: () => setPage('agents'),
      },
      {
        id: 'new-project',
        group: 'عملیات سریع',
        label: 'باز کردن یا ساخت پروژه',
        hint: 'انتخاب پوشهٔ پروژه',
        keywords: 'new project folder پروژه جدید پوشه',
        icon: FolderKanban,
        run: () => setPage('projects'),
      },
      {
        id: 'goal',
        group: 'عملیات سریع',
        label: 'حالت هدف پروژهٔ فعال',
        hint: 'Goal Mode و تلاش‌های زنده',
        keywords: 'goal mode حالت هدف',
        icon: Target,
        run: () => {
          const project = projects.find((item) => item.id === selectedProjectId) || projects[0];
          if (project) {
            setSelectedProjectId(project.id);
            setPage('workspace');
            notify('برای باز کردن حالت هدف، از نوار کنار چت یا کارت پروژه روی «حالت هدف» بزن.', 'info');
          } else notify('اول یک پروژه باز کن.', 'info');
        },
      },
    ];
    for (const page of PAGE_ITEMS) {
      list.push({
        id: `page-${page.page}`,
        group: 'صفحه‌ها',
        label: page.label,
        hint: page.hint,
        keywords: `${page.label} ${page.hint} ${page.keywords || ''}`,
        icon: page.icon,
        run: () => setPage(page.page),
      });
    }
    for (const agent of agents.filter((item) => !item.internal)) {
      list.push({
        id: `agent-${agent.id}`,
        group: 'ایجنت‌ها',
        label: agent.name,
        hint: `چت شخصی · ${agent.role} · ${agent.model || agent.engine}`,
        keywords: `agent ایجنت ${agent.name} ${agent.role} ${agent.model || ''}`,
        icon: Bot,
        run: () => openAgent(agent.id, selectedProjectId || undefined),
      });
    }
    for (const room of rooms) {
      list.push({
        id: `room-${room.id}`,
        group: 'روم‌ها و گفتگوها',
        label: room.name,
        hint: `${room.project_name || ''} · ${room.category || ''} · ${room.kind}`,
        keywords: `room chat گفتگو روم ${room.name} ${room.project_name || ''} ${room.category || ''}`,
        icon: MessagesSquare,
        run: () => openRoom(room.id, room.project_id),
      });
    }
    return list;
  }, [agents, notify, onToggleTheme, openAgent, openRoom, projects, rooms, selectedProjectId, setPage, setSelectedProjectId, theme]);

  const filtered = useMemo(() => {
    const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    if (!terms.length) return items.slice(0, 16);
    return items.filter((item) => terms.every((term) => `${item.label} ${item.hint} ${item.keywords} ${item.group}`.toLowerCase().includes(term))).slice(0, 24);
  }, [items, query]);

  useEffect(() => setSelected(0), [query]);
  useEffect(() => {
    if (!open) return;
    const node = listRef.current?.querySelector<HTMLElement>('.nf-palette-item.active');
    node?.scrollIntoView({ block: 'nearest' });
  }, [selected, open]);

  if (!open) return null;

  const execute = (item?: PaletteItem) => {
    if (!item) return;
    onClose();
    window.setTimeout(() => item.run(), 0);
  };

  return createPortal(
    <div className="nf-palette-backdrop" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose(); }}>
      <div className="nf-palette" role="dialog" aria-modal="true" aria-label="Command palette">
        <div className="nf-palette-search">
          <Search size={17} aria-hidden="true" />
          <input
            ref={inputRef}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="جستجوی صفحه، ایجنت، روم یا دستور…"
            aria-label="جستجوی Command Palette"
            onKeyDown={(event) => {
              if (event.key === 'ArrowDown') {
                event.preventDefault();
                setSelected((index) => (filtered.length ? (index + 1) % filtered.length : 0));
              } else if (event.key === 'ArrowUp') {
                event.preventDefault();
                setSelected((index) => (filtered.length ? (index - 1 + filtered.length) % filtered.length : 0));
              } else if (event.key === 'Enter') {
                event.preventDefault();
                execute(filtered[selected]);
              } else if (event.key === 'Escape') {
                event.preventDefault();
                onClose();
              }
            }}
          />
          <kbd>Esc</kbd>
          <button type="button" className="nf-icon-btn" onClick={onClose} aria-label="بستن"><X size={15} /></button>
        </div>
        <div className="nf-palette-list" ref={listRef} role="listbox">
          {filtered.length === 0 && <div className="nf-palette-empty">چیزی پیدا نشد. عبارت دیگری امتحان کن.</div>}
          {filtered.map((item, index) => {
            const Icon = item.icon;
            const showGroup = index === 0 || filtered[index - 1].group !== item.group;
            return (
              <div key={item.id}>
                {showGroup && <div className="nf-palette-group">{item.group}</div>}
                <button
                  type="button"
                  role="option"
                  aria-selected={selected === index}
                  className={`nf-palette-item ${selected === index ? 'active' : ''}`}
                  onMouseEnter={() => setSelected(index)}
                  onClick={() => execute(item)}
                >
                  <span className="nf-palette-icon"><Icon size={15} /></span>
                  <span className="grow"><strong>{item.label}</strong><small>{item.hint}</small></span>
                  {selected === index && <span className="nf-palette-enter">↵</span>}
                </button>
              </div>
            );
          })}
        </div>
        <div className="nf-palette-foot"><span><Command size={12} /> Ctrl+K برای باز/بسته کردن</span><span>↑↓ انتخاب · Enter اجرا</span></div>
      </div>
    </div>,
    document.body,
  );
}
