import { useEffect, useState, type InputHTMLAttributes } from 'react';

/** Numeric input that lets you clear/type digits freely (no snap-to-min on every keystroke) and clamps on blur/Enter. */
export function NumberInput({
  value,
  onChange,
  min,
  max,
  fallback,
  integer = true,
  className = 'input',
  onFocus,
  onBlur,
  onKeyDown,
  ...rest
}: {
  value: number;
  onChange: (next: number) => void;
  min: number;
  max: number;
  fallback?: number;
  integer?: boolean;
} & Omit<InputHTMLAttributes<HTMLInputElement>, 'value' | 'onChange' | 'type' | 'min' | 'max'>) {
  const [draft, setDraft] = useState(String(value ?? ''));
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) setDraft(String(value ?? ''));
  }, [value, focused]);

  const normalize = (raw: number) => {
    const clamped = Math.max(min, Math.min(max, raw));
    return integer ? Math.round(clamped) : Math.round(clamped * 10) / 10;
  };

  const commit = (raw: string) => {
    const parsed = Number(String(raw).replace(/[^\d.-]/g, ''));
    if (!Number.isFinite(parsed)) {
      setDraft(String(value ?? fallback ?? min));
      return;
    }
    const next = normalize(parsed);
    setDraft(String(next));
    if (next !== value) onChange(next);
  };

  return (
    <input
      {...rest}
      type="number"
      className={className}
      min={min}
      max={max}
      value={draft}
      onFocus={(event) => {
        setFocused(true);
        onFocus?.(event);
      }}
      onChange={(event) => {
        const raw = event.target.value;
        setDraft(raw);
        if (raw.trim() === '') return;
        const parsed = Number(raw);
        if (Number.isFinite(parsed) && parsed >= min && parsed <= max) {
          const next = integer ? Math.round(parsed) : Math.round(parsed * 10) / 10;
          if (next !== value) onChange(next);
        }
      }}
      onBlur={(event) => {
        setFocused(false);
        commit(event.target.value || String(fallback ?? value ?? min));
        onBlur?.(event);
      }}
      onKeyDown={(event) => {
        if (event.key === 'Enter') {
          commit((event.target as HTMLInputElement).value);
          (event.target as HTMLInputElement).blur();
        }
        onKeyDown?.(event);
      }}
    />
  );
}
