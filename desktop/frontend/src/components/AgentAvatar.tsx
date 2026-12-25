import { useState } from 'react';
import { initials } from '../lib/format';

export type AvatarAgentLike = {
  name?: string;
  role?: string;
  avatar?: string;
  avatar_url?: string;
  super_agent?: boolean;
  status?: string;
};

export const AVATAR_OPTIONS: Array<{ id: string; label: string; hint: string }> = [
  { id: 'karen', label: 'کارن', hint: 'مدیر و سوپر ایجنت' },
  { id: 'manager', label: 'مدیر محصول', hint: 'برنامه‌ریزی و محصول' },
  { id: 'designer', label: 'طراح UI/UX', hint: 'طراحی و تجربهٔ کاربری' },
  { id: 'architect', label: 'معمار نرم‌افزار', hint: 'معماری و تصمیم‌های فنی' },
  { id: 'builder', label: 'برنامه‌نویس', hint: 'توسعهٔ فرانت و بک' },
  { id: 'tester', label: 'مهندس تست', hint: 'تست و تضمین کیفیت' },
  { id: 'guardian', label: 'بازبین امنیت', hint: 'امنیت و بازبینی کد' },
  { id: 'ops', label: 'مهندس استقرار', hint: 'DevOps و زیرساخت' },
  { id: 'researcher', label: 'پژوهشگر', hint: 'تحقیق و یادگیری' },
  { id: 'bot', label: 'دستیار عمومی', hint: 'دستیار چندکاره' },
];

export function avatarUrlFor(agent: AvatarAgentLike): string {
  if (agent.avatar_url) return agent.avatar_url;
  if (agent.avatar) return `/avatars/${agent.avatar}.svg`;
  if (agent.super_agent || String(agent.name || '').trim().toLowerCase() === 'karen') return '/avatars/karen.svg';
  return '/avatars/bot.svg';
}

export function AgentAvatar({
  agent,
  size = 'md',
  working,
  className = '',
  showStatus = false,
}: {
  agent: AvatarAgentLike;
  size?: 'xs' | 'sm' | 'md' | 'lg' | 'xl';
  working?: boolean;
  className?: string;
  showStatus?: boolean;
}) {
  const [failed, setFailed] = useState(false);
  const isWorking = working ?? agent.status === 'working';
  const url = avatarUrlFor(agent);
  const label = agent.name || 'Agent';
  return (
    <span
      className={`nf-avatar3d size-${size} ${isWorking ? 'is-working' : ''} ${agent.super_agent ? 'is-super' : ''} ${className}`}
      title={`${label}${isWorking ? ' · در حال کار' : ''}`}
      data-avatar-id={agent.avatar || (agent.super_agent ? 'karen' : '')}
    >
      {failed ? (
        <span className="nf-avatar3d-fallback">{initials(label)}</span>
      ) : (
        <img src={url} alt="" draggable={false} loading="lazy" onError={() => setFailed(true)} />
      )}
      {isWorking && (
        <>
          <span className="nf-avatar3d-ring" aria-hidden="true" />
          <span className="nf-avatar3d-spark" aria-hidden="true" />
        </>
      )}
      {showStatus && <i className={`nf-avatar3d-status ${isWorking ? 'working' : agent.status || 'idle'}`} aria-hidden="true" />}
    </span>
  );
}
