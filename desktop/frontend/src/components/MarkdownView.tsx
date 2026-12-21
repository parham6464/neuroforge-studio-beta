import type { ReactNode } from 'react';

function inline(text: string, keyBase: string): ReactNode[] {
  const nodes: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\((https?:\/\/[^)]+)\))/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let index = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) nodes.push(text.slice(last, match.index));
    const token = match[0];
    const key = `${keyBase}-i${index++}`;
    if (token.startsWith('**') && token.endsWith('**')) {
      nodes.push(<strong key={key}>{token.slice(2, -2)}</strong>);
    } else if (token.startsWith('`') && token.endsWith('`')) {
      nodes.push(<code key={key} dir="ltr">{token.slice(1, -1)}</code>);
    } else if (token.startsWith('[')) {
      const linkMatch = /^\[([^\]]+)\]\((https?:\/\/[^)]+)\)$/.exec(token);
      if (linkMatch) {
        nodes.push(
          <a key={key} href={linkMatch[2]} target="_blank" rel="noreferrer noopener">
            {linkMatch[1]}
          </a>,
        );
      } else {
        nodes.push(token);
      }
    }
    last = match.index + token.length;
  }
  if (last < text.length) nodes.push(text.slice(last));
  return nodes;
}

function isTableSeparator(line: string): boolean {
  return /^\s*\|?[\s:|-]+\|?\s*$/.test(line) && line.includes('-');
}

function splitRow(line: string): string[] {
  return line
    .trim()
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((cell) => cell.trim());
}

type ListEntry = { text: string; task?: boolean; checked?: boolean };

function parseListLine(line: string): ListEntry | null {
  const trimmed = line.replace(/^\s*/, '');
  const task = /^[-*]\s+\[([ xX])\]\s+(.*)$/.exec(trimmed);
  if (task) return { text: task[2], task: true, checked: task[1].toLowerCase() === 'x' };
  const plain = /^[-*]\s+(.*)$/.exec(trimmed);
  if (plain) return { text: plain[1] };
  return null;
}

export function MarkdownView({ text, className = '' }: { text: string; className?: string }) {
  const lines = (text || '').replace(/\r\n/g, '\n').split('\n');
  const blocks: ReactNode[] = [];
  let i = 0;
  let key = 0;

  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i += 1;
      continue;
    }
    if (/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(line)) {
      blocks.push(<hr key={`b${key++}`} />);
      i += 1;
      continue;
    }
    if (line.trim().startsWith('```')) {
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      i += 1;
      blocks.push(
        <pre key={`b${key++}`} dir="ltr">
          <code>{codeLines.join('\n')}</code>
        </pre>,
      );
      continue;
    }
    if (line.includes('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]) && line.trim().startsWith('|')) {
      const header = splitRow(line);
      i += 2;
      const rows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) {
        rows.push(splitRow(lines[i]));
        i += 1;
      }
      blocks.push(
        <div className="md-table-wrap" key={`b${key++}`}>
          <table>
            <thead>
              <tr>
                {header.map((cell, idx) => (
                  <th key={idx}>{inline(cell, `th${key}-${idx}`)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, rIdx) => (
                <tr key={rIdx}>
                  {row.map((cell, cIdx) => (
                    <td key={cIdx}>{inline(cell, `td${key}-${rIdx}-${cIdx}`)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }
    const heading = /^(#{1,4})\s+(.*)$/.exec(line);
    if (heading) {
      const level = Math.min(heading[1].length + 1, 4);
      const Tag = (`h${level}` as unknown) as 'h2';
      blocks.push(<Tag key={`b${key++}`}>{inline(heading[2], `h${key}`)}</Tag>);
      i += 1;
      continue;
    }
    if (line.trim().startsWith('> ')) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith('> ')) {
        quoteLines.push(lines[i].trim().slice(2));
        i += 1;
      }
      blocks.push(<blockquote key={`b${key++}`}>{inline(quoteLines.join(' '), `q${key}`)}</blockquote>);
      continue;
    }
    if (/^\s*[-*]\s+/.test(line)) {
      const items: ListEntry[] = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])) {
        const entry = parseListLine(lines[i]);
        if (entry) items.push(entry);
        i += 1;
      }
      const allTasks = items.every((item) => item.task);
      blocks.push(
        <ul key={`b${key++}`} className={allTasks ? 'md-task-list' : undefined}>
          {items.map((item, idx) => (
            <li key={idx} className={item.task ? `md-task ${item.checked ? 'checked' : 'open'}` : undefined}>
              {item.task && <span className="md-check" aria-hidden="true">{item.checked ? '✓' : '○'}</span>}
              <span>{inline(item.text, `ul${key}-${idx}`)}</span>
            </li>
          ))}
        </ul>,
      );
      continue;
    }
    if (/^\s*\d+[.)]\s+/.test(line)) {
      const items: string[] = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])) {
        items.push(lines[i].replace(/^\s*\d+[.)]\s+/, ''));
        i += 1;
      }
      blocks.push(
        <ol key={`b${key++}`}>
          {items.map((item, idx) => (
            <li key={idx}>{inline(item, `ol${key}-${idx}`)}</li>
          ))}
        </ol>,
      );
      continue;
    }
    const paragraph: string[] = [line];
    i += 1;
    while (
      i < lines.length &&
      lines[i].trim() &&
      !lines[i].trim().startsWith('```') &&
      !/^(#{1,4})\s+/.test(lines[i]) &&
      !/^\s*[-*]\s+/.test(lines[i]) &&
      !/^\s*\d+[.)]\s+/.test(lines[i]) &&
      !/^\s*(?:---+|\*\*\*+|___+)\s*$/.test(lines[i]) &&
      !(lines[i].trim().startsWith('|') && i + 1 < lines.length && isTableSeparator(lines[i + 1]))
    ) {
      paragraph.push(lines[i]);
      i += 1;
    }
    blocks.push(<p key={`b${key++}`}>{inline(paragraph.join(' '), `p${key}`)}</p>);
  }

  return <div className={`md ${className}`} dir="auto">{blocks.length ? blocks : <p className="text-muted">No content.</p>}</div>;
}
