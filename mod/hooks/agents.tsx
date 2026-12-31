// The other agents (agy, Grok, MiniMax, Pi, opencode, ...) in the ccswap pane and
// band. Everything comes from `ccswap agents --json`; this file only draws it, and
// owns the row layout the Claude accounts share with them.
import { atom, read, update } from 'claude-code'
import type { ElementTable, EngineInterface, RenderElement } from 'claude-code'

import type { CcswapAgents } from '../types'

type $ = EngineInterface

// The accounts pane register.tsx draws.
const PANE = 'ccswap'
const POLL_MS = 180_000
const TIMEOUT_MS = 60_000
const UPGRADE = 'This ccswap has no `agents` command. Install the ezswap branch, then refresh.'

const agents = atom({ plugin: 'ccswap', key: 'agents' } as const, null)
const toasted = atom({ plugin: 'ccswap', key: 'agentsToasted' } as const, [] as string[])
const hidden = atom({ plugin: 'ccswap', key: 'agentsHidden' } as const, [] as string[])
const tab = atom({ plugin: 'ccswap', key: 'tab' } as const, 'claude')

export type Palette = Record<'accent' | 'fg' | 'muted' | 'ok' | 'warn' | 'crit' | 'track', string>

export type Cell = { label: string; pct: number | null }

export type Row = {
  key: string
  dot: '●' | '○' | ' '
  active: boolean
  name: string
  cells: Cell[]
  /** Drawn in place of the bars: a status, or why there is no quota. */
  note?: { text: string; color: string }
  warns: { text: string; color: string }[]
  button?: { element: RenderElement; width: number }
}

export type Look = {
  c: Palette
  /** Cells across the pane's body. */
  columns: number
  /** "89%", "  3% used": the person's quota display setting. */
  quota: (used: number) => string
  /** How full the bar draws, 0-100: used, or remaining. */
  level: (used: number) => number
  tint: (used: number) => string
}

// The reset time is part of the key: the next window warns again.
function warnings(view: CcswapAgents) {
  return view.providers.flatMap(p =>
    p.accounts.flatMap(a =>
      a.windows.flatMap(w =>
        w.warn
          ? [{ key: `${p.id}|${a.name}|${w.label}|${w.resetsAt?.slice(0, 13) ?? ''}`, text: `${p.id} ${w.label}: ${w.warn}` }]
          : [],
      ),
    ),
  )
}

async function collect($: $, extra: string[]): Promise<CcswapAgents> {
  const failed = (error: string): CcswapAgents => ({ providers: [], error })
  try {
    const out = await $.process.run(['ccswap', 'agents', '--json', ...extra], { timeoutMs: TIMEOUT_MS })
    if (out.exitCode === 2) return failed(UPGRADE)
    const data = JSON.parse(out.stdout)
    return Array.isArray(data?.providers) ? { providers: data.providers, error: null } : failed('ccswap returned no providers')
  } catch {
    return failed('Could not run `ccswap agents --json`.')
  }
}

export async function pollAgents($: $, extra: string[] = []): Promise<CcswapAgents> {
  const view = await collect($, extra)
  await update($, agents, () => view)
  const found = warnings(view)
  const before = await read($, toasted)
  const fresh = found.filter(w => !before.includes(w.key))
  if (fresh.length) {
    await update($, toasted, list => [...list, ...fresh.map(w => w.key)].slice(-100))
    $.ui.toast(`ccswap: ${fresh[0]!.text}${fresh.length > 1 ? ` (+${fresh.length - 1} more)` : ''}. /ccswap agents`)
  }
  return view
}

export async function openAgents($: $): Promise<void> {
  void pollAgents($).catch(() => undefined)
  await update($, tab, () => 'claude')
  await $.ui.open({ id: PANE, title: 'ccswap', focus: true, closeOnEscape: true })
}

function short(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  return n >= 1_000 ? `${(n / 1_000).toFixed(1)}k` : String(n)
}

function resets(iso: string | null, now: number): string {
  if (!iso) return ''
  const min = Math.round((Date.parse(iso) - now) / 60_000)
  if (!Number.isFinite(min) || min <= 0) return ''
  const d = Math.floor(min / 1440)
  const h = Math.floor((min % 1440) / 60)
  return `, resets in ${d ? `${d}d ${h}h` : h ? `${h}h ${min % 60}m` : `${min}m`}`
}

// Provider errors and notes are free text: never let an address or a key through.
export function scrub(text: string): string {
  return text
    .replace(/[\w.%+-]+@[\w.-]+\.[A-Za-z]{2,}/g, '•••@•••')
    .replace(/\b(bearer|key|token|secret|password)(["']?\s*[:=]\s*|\s+)[^\s"'&,;]{8,}/gi, '$1$2•••')
    .replace(/[A-Za-z0-9_\-+/=]{32,}/g, '•••')
    .replace(/\s+/g, ' ')
}

const shortLabel = (label: string) =>
  label.replace(/ models/i, '').replace(' and ', '/').replace(' · ', ' ').replace('weekly', '7d')

/** One row per account with quota; the accounts without any share one row. */
export function agentRows(view: CcswapAgents, c: Palette, now: number): Row[] {
  return view.providers.flatMap(p => {
    const rows: Row[] = []
    const base = { dot: ' ' as const, active: false, cells: [], warns: [] }
    if (p.error) rows.push({ ...base, key: `${p.id}-error`, name: p.label, note: { text: `unavailable: ${scrub(p.error)}`, color: c.muted } })
    const bare = p.accounts.filter(a => !a.windows.length)
    for (const a of p.accounts) {
      if (!a.windows.length) continue
      rows.push({
        ...base,
        key: `${p.id}-${a.name}`,
        name: `${p.label}${p.accounts.length > 1 ? ` ${a.name}` : ''}${a.stale ? ' (stale)' : ''}`,
        cells: a.windows.map(w => ({ label: shortLabel(w.label), pct: Math.round(w.pct) })),
        warns: a.windows.flatMap(w =>
          w.warn ? [{ text: `! ${shortLabel(w.label)}: ${scrub(w.warn)}${resets(w.resetsAt, now)}`, color: w.pct >= 90 ? c.crit : c.warn }] : [],
        ),
      })
    }
    if (bare.length) {
      // The longest window that has a local count, summed over those accounts.
      const label = bare.flatMap(a => a.localUsage).at(-1)?.label
      const tokens = bare.flatMap(a => a.localUsage).reduce((n, u) => (u.label === label ? n + u.tokens : n), 0)
      const why = label
        ? `no quota reported · ${short(tokens)} tok sent from here (${label})`
        : bare[0]!.note ? scrub(bare[0]!.note) : 'no quota reported'
      const who = bare.length > 1 ? ` · ${bare.map(a => scrub(a.name)).join(', ')}` : ''
      rows.push({ ...base, key: `${p.id}-bare`, name: p.label, note: { text: why + who, color: c.muted } })
    }
    return rows
  })
}

/** Keeps both ends, so "#2 " and the domain of a long address stay readable. */
function clip(text: string, width: number): string {
  if (text.length <= width) return text
  const head = Math.ceil((width - 1) / 2)
  return `${text.slice(0, head)}…${text.slice(text.length - (width - 1 - head))}`
}

/** Draws accounts as `● name  5h ━━── 40%  7d ━─── 10%`, wrapped to the pane. */
export function drawRows(ui: ElementTable, look: Look, rows: Row[]): RenderElement[] {
  const { Box, Text } = ui
  const { c, columns } = look
  const barWidth = columns >= 64 ? 10 : columns >= 44 ? 5 : 0
  // A missing window takes the width of a drawn one, so the columns stay aligned.
  const barred = barWidth ? barWidth + 1 : 0
  const width = (cell: Cell) => cell.label.length + 1 + barred + look.quota(cell.pct ?? 0).length
  const nameCap = Math.max(10, Math.min(32, Math.floor(columns * 0.35)))
  const nameWidth = Math.min(nameCap, Math.max(0, ...rows.map(r => r.name.length)))
  const widest = Math.max(0, ...rows.flatMap(r => r.cells.map(width)))
  // Too narrow for a name beside even one bar: the bars go underneath.
  const stacked = columns - (nameWidth + 4) < widest
  const indent = stacked ? 4 : nameWidth + 4
  const room = columns - indent

  const bar = (cell: Cell, gap: boolean) => {
    const lead = gap ? '  ' : ''
    if (cell.pct === null) return <Text color={c.muted}>{lead}{`${cell.label} -`.padEnd(width(cell))}</Text>
    const filled = Math.max(0, Math.min(barWidth, Math.round((look.level(cell.pct) / 100) * barWidth)))
    return (
      <Text>
        <Text color={c.muted}>{lead}{cell.label} </Text>
        <Text color={look.tint(cell.pct)}>{'━'.repeat(filled)}</Text>
        <Text color={c.track}>{'─'.repeat(barWidth - filled)}</Text>
        <Text color={c.fg}>{barWidth ? ' ' : ''}{look.quota(cell.pct)}</Text>
      </Text>
    )
  }

  return rows.flatMap(row => {
    const lines: Cell[][] = []
    let used = 0
    for (const cell of row.cells) {
      const w = width(cell)
      if (lines.length && used + 2 + w <= room) {
        lines.at(-1)!.push(cell)
        used += 2 + w
      } else {
        lines.push([cell])
        used = w
      }
    }
    const name = (
      <Text color={row.active ? c.accent : c.fg} bold={row.active}>
        {clip(row.name, stacked ? columns - 2 : nameWidth).padEnd(stacked ? 0 : nameWidth)}{'  '}
      </Text>
    )
    const dot = <Text color={row.active ? c.accent : c.muted}>{row.dot} </Text>
    // Only the last column of a line may give up cells; the ones before it hold.
    const fixed = (child: RenderElement) => <Box flexShrink={0}>{child}</Box>
    const pad = fixed(<Text>{' '.repeat(indent)}</Text>)
    const noteText = row.note && <Text color={row.note.color} wrap="truncate-end">{row.note.text}</Text>
    const out: RenderElement[] = []
    if (stacked) out.push(<Box flexDirection="row">{fixed(dot)}{name}</Box>)
    const body: (RenderElement | undefined)[] = row.note ? [noteText] : lines.map(line => <Text wrap="truncate-end">{line.map((cell, i) => bar(cell, i > 0))}</Text>)
    // The button rides the last line of bars when there is room for it.
    const lastUsed = row.note ? row.note.text.length : used
    const inline = row.button && lastUsed + 2 + row.button.width <= room
    body.forEach((content, i) => {
      out.push(
        <Box flexDirection="row">
          {!stacked && i === 0 ? fixed(dot) : null}
          {!stacked && i === 0 ? fixed(name) : pad}
          <Box flexShrink={1}>{content}</Box>
          {inline && i === body.length - 1 ? <Text>{'  '}</Text> : null}
          {inline && i === body.length - 1 ? row.button!.element : null}
        </Box>,
      )
    })
    if (row.button && !inline) out.push(<Box flexDirection="row">{pad}{row.button.element}</Box>)
    for (const warn of row.warns) {
      out.push(
        <Box flexDirection="row">
          {fixed(<Text>{' '.repeat(stacked ? 2 : indent)}</Text>)}
          <Box flexShrink={1}>
            <Text color={warn.color}>{warn.text}</Text>
          </Box>
        </Box>,
      )
    }
    return [<Box key={`row-${row.key}`} flexDirection="column">{...out}</Box>]
  })
}

export function startAgents($: $): void {
  void pollAgents($).catch(() => undefined)
  $.clock.every(POLL_MS, () => void pollAgents($).catch(() => undefined))
}

/** The accounts tab's lower half: a loading or error line, else nothing extra. */
export async function readAgents($: $): Promise<CcswapAgents | null> {
  return read($, agents)
}

/** Puts the agents warning row above whatever else the band draws. */
export async function agentsBand($: $, ui: ElementTable, c: Palette, hasSurvey: boolean, below: RenderElement): Promise<RenderElement> {
  if (hasSurvey) return below
  const view = await read($, agents)
  const off = await read($, hidden)
  const live = view ? warnings(view).filter(w => !off.includes(w.key)) : []
  if (!live.length) return below
  const { Box, Text, Button } = ui
  return (
    <Box flexDirection="column">
      <Box flexDirection="row" columnGap={2}>
        <Box flexShrink={1}>
          <Text wrap="truncate-end">
            <Text color={c.accent} bold>ccswap</Text>
            <Text color={c.muted}> · </Text>
            <Text color={c.warn}>{shortLabel(live[0]!.text)}</Text>
            <Text color={c.muted}>{live.length > 1 ? ` · +${live.length - 1} more` : ''}</Text>
          </Text>
        </Box>
        <Box flexShrink={0} flexDirection="row" columnGap={2}>
          <Button key="agents-open" label="Show" plain onPress={async () => { await openAgents($) }} />
          <Button key="agents-hide" label="Dismiss" plain onPress={async () => { await update($, hidden, list => [...list, ...live.map(w => w.key)].slice(-100)) }} />
        </Box>
      </Box>
      {below}
    </Box>
  )
}
