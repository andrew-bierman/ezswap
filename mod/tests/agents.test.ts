import { expect, test } from 'claude-code/testing'

const VIEW = {
  providers: [
    { id: 'agy', label: 'Antigravity', error: null, accounts: [{ name: 'current agy login', stale: false, localUsage: [], note: null,
      windows: [{ label: 'Gemini Models · weekly', pct: 89, resetsAt: '2099-01-05T22:46:50Z', warn: 'draining fast: 89% used, 13% into the window' }] }] },
    { id: 'pi', label: 'Pi', error: null, accounts: [{ name: 'zai', stale: false, windows: [], note: null,
      localUsage: [{ label: '5h', requests: 2, tokens: 1500 }] }] },
  ],
}

const PANE = {
  plugin: 'ccswap', component: 'Pane', requestId: 'ccswap-agents',
  viewport: { columns: 140, rows: 30 },
  props: { title: 'agents', isFocused: true, bodyColumns: 100, placement: 'inline', scroll: { offset: 0, bodyRows: 20 }, view: {} },
} as const

test('/ccswap agents draws quota, warns once, and never invents a number', async ($, on) => {
  const toasts: string[] = []
  on('process.run', ($, e) => ({ value: { exitCode: 0, stdout: e.argv[1] === 'agents' ? JSON.stringify(VIEW) : '{}', stderr: '', isStdoutTruncated: false, isStderrTruncated: false } }))
  on('ui.toast', ($, e) => { toasts.push(e.text); return { value: undefined } })
  on('ui.open', () => ({ value: { isPlaced: true } }))
  on('clock.now', () => ({ value: Date.parse('2026-12-30T20:00:00Z') }))

  const run = () => $.command.run({ command: 'ccswap', args: 'agents', origin: { kind: 'composer' }, presentation: { isFullscreen: false, columns: 140 } })
  expect((await run()).text).toBe('agents pane opened.')
  await run()

  const ui = await $.ui.mount({ ...PANE, surface: 'terminal' })
  expect(await ui.find({ type: 'Text', text: /89%/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /draining fast/ })).toBeDefined()
  expect(await ui.find({ type: 'Text', text: /quota unavailable; sent from here: 5h 1\.5k tok/ })).toBeDefined()
  await ui.unmount()
  expect(toasts.length).toBe(1)
})
