# Anti-Slop UI Review (NF-24)

- Gate: **PASS** — 0 HIGH, 61 medium, 0 low findings across 60 UI files. Static filter passed; this does not claim visual perfection.
- Files scanned: 60
- Browser evidence: applied from D:\NeuroForge-Studio-Beta\docs\evidence\antislop-browser-report.json
- Upstream: [anti-slop](https://github.com/miqdadbadjuber/anti-slop) by Miqdad Badjuber (antislop) (MIT)

## Findings

### 1. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/avatars.css:115` — `.nf-avatar-option small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; opacity: 0.6;`

### 2. [MEDIUM] AS-05 (R-32 / R-39) — Outline removed without any :focus-visible replacement in the file
- Where: `desktop/frontend/src/graph.css:91`
- Why: outline is removed and this file has no :focus-visible replacement; keyboard focus becomes invisible.
- Snippet: `flex: 1; min-width: 0; background: transparent; border: 0; outline: none; color: inherit; font-size: 12px; } .nce`

### 3. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/theme.css:518` — `.ws-subagent-count`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9px; font-weight: 650; padding: 1px 5px; border-radius: 999px; background: rgba(120, 145, 190, 0.18); color: var(--muted); white-space: nowrap;`

### 4. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:169` — `.nf-rail-count`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `position: absolute; top: 4px; right: 6px; background: #b83a24; color: #fff; border-radius: 999px; padding: 0 5px; font-size: 9.5px; font-weight: 700; line-height: 1.5;`

### 5. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:196` — `.nf-mic-timer`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `position: absolute; bottom: -13px; font-size: 9.5px; font-weight: 700; color: #c24135;`

### 6. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:339` — `.nf-msg-kind`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; font-weight: 700; letter-spacing: 0.04em; text-transform: uppercase; padding: 1px 6px; border-radius: 999px;`

### 7. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:353` — `.nf-pill-soft`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; font-weight: 600; color: #5d6e88; background: #f0f4fa; border: 1px solid #e2e9f4; border-radius: 999px; padding: 1px 6px;`

### 8. [MEDIUM] AS-08 (R-01 / R-06) — Gradient text technique (background-clip: text)
- Where: `desktop/frontend/src/v2.css:377` — `.nf-shimmer-text`
- Why: Gradient text detected; keep it only if it serves a stated hierarchy/brand purpose.
- Snippet: `background: linear-gradient(100deg, #586a88 20%, #172033 40%, #172033 55%, #586a88 75%); background-size: 220% 100%; -webkit-background-clip: text; background-clip: text; color: transparent; animation: nf-shimmer 1.8s li`

### 9. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:411` — `.nf-taskpanel-kicker`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; font-weight: 700; letter-spacing: 0.08em; text-transform: uppercase; color: #7b8aa2;`

### 10. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:482` — `.ws-file-row small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: #93a0b4; flex-shrink: 0;`

### 11. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:557` — `.karen-brand small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: block; font-size: 9.5px; letter-spacing: 0.13em; color: #77a4cf; margin-top: 2px;`

### 12. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:568` — `.karen-label`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; font-weight: 700; letter-spacing: 0.2em; color: #5c8bb8;`

### 13. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:625` — `.karen-side-badge`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: inline-flex; align-items: center; gap: 4px; border: 1px solid rgba(100, 155, 225, 0.25); border-radius: 999px; padding: 3px 8px; font-size: 9.5px; color: #86add6;`

### 14. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:675` — `.ops-workspace-row small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: block; font-size: 9.5px; color: #6d88aa; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; margin-top: 1px;`

### 15. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:683` — `.ops-room-main small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: block; font-size: 9.5px; color: #6c89ab; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;`

### 16. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:725` — `.ops-pane-title small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: block; font-size: 9.5px; color: #6c8ab0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;`

### 17. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:726` — `.ops-run-pill`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; font-weight: 700; border-radius: 999px; padding: 2px 7px; white-space: nowrap; border: 1px solid #2a405d; color: #8eabcb;`

### 18. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:734` — `.ops-terminal-banner`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: flex; justify-content: space-between; gap: 8px; color: #557699; font-size: 9.5px; letter-spacing: 0.05em; padding-bottom: 5px; margin-bottom: 5px; border-bottom: 1px solid #152740;`

### 19. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:736` — `.ops-tag`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: inline-flex; align-items: center; gap: 4px; border: 1px solid #243e5d; border-radius: 999px; padding: 1px 6px; font-size: 9px; color: #9ebbd9; font-family: var(--sans);`

### 20. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:758` — `.ops-line-kind`
- Why: font-size 8.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 8.5px; font-family: var(--sans); font-weight: 700; text-transform: uppercase; padding: 0 5px; border-radius: 999px; background: rgba(60, 150, 215, 0.18); color: #7cc9f3; margin-left: 4px;`

### 21. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:769` — `.ops-prompt-hint`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `color: #506e90; margin-left: 5px; font-size: 9.5px;`

### 22. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:774` — `.ops-inspector-tabs button span`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9px; background: #122640; border-radius: 999px; padding: 0 5px; color: #8ec4ee;`

### 23. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:776` — `.ops-inspector-section-title`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: flex; justify-content: space-between; font-size: 9.5px; font-weight: 700; letter-spacing: 0.1em; color: #6382a7; padding: 2px 4px 6px;`

### 24. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:785` — `.ops-agent-text em`
- Why: font-size 8px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-style: normal; font-size: 8px; letter-spacing: 0.06em; background: rgba(135, 120, 250, 0.25); color: #d1c8ff; padding: 1px 5px; border-radius: 999px; margin-left: 4px; vertical-align: 1px;`

### 25. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:786` — `.ops-agent-text small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: block; font-size: 9.5px; color: #6f8cae; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;`

### 26. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:787` — `.ops-agent-state`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: #7b97b9; display: inline-flex; align-items: center; gap: 4px; flex-shrink: 0;`

### 27. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:799` — `.ops-run-item small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `color: #6e8bae; font-size: 9.5px;`

### 28. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:1010` — `.nf-rail-item span`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px;`

### 29. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:1037` — `.nf-usage-main strong`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px;`

### 30. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v2.css:1044` — `.karen-mic-copy small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px;`

### 31. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v3.css:5` — `.nf-run-state-pill`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: inline-flex; align-items: center; border-radius: 999px; padding: 1px 7px; font-size: 9.5px; font-weight: 700; background: var(--accent-soft); color: var(--accent-2);`

### 32. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v3.css:9` — `.nf-todo-count, .nf-step-count`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: var(--muted); background: var(--surface-2); border-radius: 999px; padding: 1px 6px;`

### 33. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v3.css:14` — `.nf-task-section-head small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: inline-flex; align-items: center; gap: 3px; font-size: 9.5px; font-weight: 600; color: var(--muted);`

### 34. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/frontend/src/v3.css:137` — `.ops-live-head`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; color: #7dd9f2; font-size: 9.5px; font-weight: 700; letter-spacing: 0.04em; padding-bottom: 5px; border-bottom: 1px solid rgba(62, 110, 158, 0.28)`

### 35. [MEDIUM] AS-05 (R-32 / R-39) — Outline removed without any :focus-visible replacement in the file
- Where: `desktop/mobile/src/styles.css:29`
- Why: outline is removed and this file has no :focus-visible replacement; keyboard focus becomes invisible.
- Snippet: `r { text-decoration: underline; } input, textarea, select { outline: none; } .truncate { overflow: hidden; text-ov`

### 36. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:41` — `.m-logo span`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `position: absolute; top: 4px; right: 5px; font-size: 9px; color: #ffc16d;`

### 37. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:43` — `.m-brand small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: block; font-size: 9.5px; color: var(--muted); white-space: nowrap; overflow: hidden; text-overflow: ellipsis; max-width: 150px;`

### 38. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:45` — `.m-online`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: inline-flex; align-items: center; gap: 4px; font-size: 9.5px; font-weight: 650; color: var(--green); padding: 3px 7px; border-radius: 999px; background: rgba(60, 190, 150, 0.1); border: 1px solid rgba(75, 215, 1`

### 39. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:59` — `.m-tab`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `position: relative; flex: 1; border: 0; background: transparent; color: var(--muted); display: flex; flex-direction: column; align-items: center; gap: 1px; padding: 5px 2px 4px; border-radius: 10px; font-size: 9.5px; fon`

### 40. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:82` — `.m-badge`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: inline-flex; align-items: center; gap: 3px; padding: 1px 7px; border-radius: 999px; border: 1px solid #2d4d73; background: rgba(27, 51, 84, 0.65); color: #b5d2f2; font-size: 9.5px; font-weight: 650; white-space:`

### 41. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:132` — `.m-agent-chip small`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9px; color: #6f8db2;`

### 42. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:142` — `.m-chat-bar small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: var(--muted);`

### 43. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:145` — `.m-history-start`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: var(--muted-2);`

### 44. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:156` — `.m-msg-head`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `display: flex; align-items: center; gap: 5px; font-size: 9.5px; color: #7e9bbd; flex-wrap: wrap;`

### 45. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:158` — `.m-msg-head time`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `margin-left: 2px; font-size: 9px; color: #5d7c9f;`

### 46. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:159` — `.m-tag`
- Why: font-size 8px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 8px; font-weight: 700; text-transform: uppercase; background: rgba(74, 150, 225, 0.2); color: #83cff8; border-radius: 999px; padding: 1px 5px;`

### 47. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:167` — `.m-msg-pending`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9px; color: #7d9bbd;`

### 48. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:168` — `.m-msg-meta`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `margin-top: 4px; font-size: 9px; color: #7ea0c4;`

### 49. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:176` — `.m-att-chip small`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `color: var(--muted); font-size: 9px;`

### 50. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:188` — `.m-interaction-head span`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.07em; color: #ffc478;`

### 51. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:206` — `.m-mention-item small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: var(--muted);`

### 52. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:223` — `.m-composer-hint`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `text-align: center; font-size: 9px; color: #5f7d9f; margin-top: 4px;`

### 53. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:229` — `.m-sub-label`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: #9eaddf; line-height: 1.6; margin-bottom: 1px;`

### 54. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:238` — `.m-room-main small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: var(--muted);`

### 55. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:246` — `.m-tree-row small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `color: var(--muted); font-size: 9.5px; flex: 0 0 auto;`

### 56. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:256` — `.m-mini-row small`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `color: var(--muted); flex: 0 0 auto; font-size: 9px;`

### 57. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:269` — `.m-kv-grid small`
- Why: font-size 8.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 8.5px; color: var(--muted);`

### 58. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:281` — `.m-type-tag`
- Why: font-size 8.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `align-self: flex-start; font-family: var(--mono); font-size: 8.5px; color: #7fa4d2; background: rgba(45, 78, 124, 0.3); border-radius: 5px; padding: 1px 5px; margin-top: 2px; direction: ltr;`

### 59. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:289` — `.m-tile small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: var(--muted); line-height: 1.5;`

### 60. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:291` — `.m-audit-row small`
- Why: font-size 9px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `color: var(--muted); font-size: 9px; white-space: nowrap;`

### 61. [MEDIUM] AS-02 (R-03 / R-25) — Very small text (below 10px / arbitrary text-[9px])
- Where: `desktop/mobile/src/styles.css:336` — `.m-gate-grid small`
- Why: font-size 9.5px is below 10px; use at least 11-12px for readable UI text.
- Snippet: `font-size: 9.5px; color: var(--muted); line-height: 1.5;`
