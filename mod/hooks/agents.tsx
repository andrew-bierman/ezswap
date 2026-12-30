// `/ccswap agents`: accounts, quota and warnings for the other agents (agy, Pi,
// opencode, MiniMax, ...). Everything comes from `ccswap agents --json`; this file
// only draws it.
import { atom, read, update } from 'claude-code'
import type { ElementTable, EngineInterface, Register, RenderElement } from 'claude-code'

import type { CcswapAgents, CcswapAgentWindow } from '../types'

type $ = EngineInterface
type On = Parameters<Register>[0]

export const AGENTS_PANE = 'ccswap-agents'
const POLL_MS = 180_000
const TIMEOUT_MS = 60_000
const UPGRADE = 'This ccswap has no `agents` command. Install the ezswap branch, then refresh.'

const agents = atom({ plugin: 'ccswap', key: 'agents' } as const, null)
const toasted = atom({ plugin: 'ccswap', key: 'agentsToasted' } as const, [] as string[])
const hidden = atom({ plugin: 'ccswap', key: 'agentsHidden' } as const, [] as string[])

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
  await $.ui.open({ id: AGENTS_PANE, title: 'agents', focus: true, closeOnEscape: true })
}

function short(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(1)}M`
  return n >= 1_000 ? `${(n / 1_000).toFixed(1)}k` : String(n)
}

function resets(iso: string | null, now: number): string {
  if (!iso) return ''
  const min = Math.round((Date.parse(iso) - now) / 60_000)
  if (!Number.isFinite(min)) return ''
  if (min <= 0) return 'reset due'
  const d = Math.floor(min / 1440)
  const h = Math.floor((min % 1440) / 60)
  return `resets in ${d ? `${d}d ${h}h` : h ? `${h}h ${min % 60}m` : `${min}m`}`
}

function bar(pct: number): string {
  const full = Math.max(0, Math.min(10, Math.round(pct / 10)))
  return '█'.repeat(full) + '░'.repeat(10 - full)
}

const tint = (w: CcswapAgentWindow) => (w.warn ? (w.pct >= 90 ? 'error' : 'warning') : 'success')

export function startAgents($: $): void {
  void pollAgents($).catch(() => undefined)
  $.clock.every(POLL_MS, () => void pollAgents($).catch(() => undefined))
}

export function registerAgents(on: On): void {
  on('ui.render', { component: 'Pane', requestId: AGENTS_PANE }, async ($, e) => {
    const { Box, Text, Button } = $.ui.resolve(e)
    const view = await read($, agents)
    const now = await $.clock.now()
    const shown = view?.providers.filter(p => p.accounts.length || p.error) ?? []
    return (
      <Box flexDirection="column">
        <Box flexDirection="row" columnGap={3}>
          <Text bold>Agent quota</Text>
          <Button key="agents-refresh" label="Refresh" hotkey="r" plain onPress={async () => { await pollAgents($, ['--refresh']) }} />
        </Box>
        {!view && <Text dimColor>reading...</Text>}
        {view?.error && <Text color="error">{view.error}</Text>}
        {shown.map(p => (
          <Box key={p.id} flexDirection="column" marginTop={1}>
            <Text bold>{p.label}</Text>
            {p.error && <Text dimColor wrap="truncate-end">  unavailable: {p.error}</Text>}
            {p.accounts.map(a => (
              <Box key={`${p.id}-${a.name}`} flexDirection="column">
                <Text>  {a.name}{a.stale ? ' (stale)' : ''}</Text>
                {a.windows.map(w => (
                  <Box key={w.label} flexDirection="column">
                    <Text wrap="truncate-end">
                      {'    '}
                      <Text color={tint(w)}>{bar(w.pct)} {String(Math.round(w.pct)).padStart(3)}%</Text>
                      {' '}{w.label}
                      <Text dimColor>  {resets(w.resetsAt, now)}</Text>
                    </Text>
                    {w.warn && <Text color={tint(w)} wrap="truncate-end">      ! {w.warn}</Text>}
                  </Box>
                ))}
                {!a.windows.length && (
                  <Text dimColor wrap="truncate-end">
                    {'    '}quota unavailable
                    {a.localUsage.length ? `; sent from here: ${a.localUsage.map(u => `${u.label} ${short(u.tokens)} tok`).join(', ')}` : a.note ? `: ${a.note}` : ''}
                  </Text>
                )}
              </Box>
            ))}
          </Box>
        ))}
        {shown.length > 0 && <Text dimColor>Token counts are local records, not quota.</Text>}
      </Box>
    )
  })
}

/** Puts the agents warning row above whatever else the band draws. */
export async function agentsBand($: $, ui: ElementTable, hasSurvey: boolean, below: RenderElement): Promise<RenderElement> {
  if (hasSurvey) return below
  const view = await read($, agents)
  const off = await read($, hidden)
  const live = view ? warnings(view).filter(w => !off.includes(w.key)) : []
  if (!live.length) return below
  const { Box, Text, Button } = ui
  return (
    <Box flexDirection="column">
      <Box flexDirection="row" columnGap={2}>
        <Text color="warning" wrap="truncate-end">
          ! {live[0]!.text}{live.length > 1 ? ` (+${live.length - 1} more)` : ''}
        </Text>
        <Button key="agents-open" label="Show" plain onPress={async () => { await openAgents($) }} />
        <Button key="agents-hide" label="Dismiss" plain onPress={async () => { await update($, hidden, list => [...list, ...live.map(w => w.key)].slice(-100)) }} />
      </Box>
      {below}
    </Box>
  )
}
