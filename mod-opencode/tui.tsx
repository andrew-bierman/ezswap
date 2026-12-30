// ccswap inside opencode. Draws what `ccswap agents` reports; it reads nothing itself.
import { Plugin } from "@opencode/plugin/tui"
import { execFile } from "node:child_process"

const POLL_MS = 180_000

type Warning = { provider: string; account: string; window: string; resetsAt: string | null; message: string }

function ccswap(args: string[]): Promise<string | undefined> {
  return new Promise((resolve) => {
    execFile("ccswap", ["agents", ...args], { timeout: 60_000 }, (error, stdout) =>
      resolve(error ? undefined : stdout.trim()),
    )
  })
}

// The reset hour is part of the key, so the next window warns again.
const key = (w: Warning) => `${w.provider}|${w.account}|${w.window}|${w.resetsAt?.slice(0, 13)}`

export default Plugin.define({
  id: "ccswap",
  setup(context) {
    const [state, setState] = context.storage.memory("status", { initial: { line: "", warn: false } })
    const warned = new Set<string>()

    const poll = async () => {
      const json = await ccswap(["--json"])
      const line = await ccswap(["--line"])
      if (!json || !line) {
        setState((draft) => {
          draft.line = "ccswap agents unavailable"
          draft.warn = false
        })
        return
      }
      const warnings = JSON.parse(json).warnings as Warning[]
      setState((draft) => {
        draft.line = line
        draft.warn = warnings.length > 0
      })
      const fresh = warnings.filter((w) => !warned.has(key(w)))
      for (const w of fresh) warned.add(key(w))
      if (fresh.length)
        context.ui.toast.show({
          title: "ccswap",
          message: fresh.map((w) => `${w.provider} ${w.window}: ${w.message}`).join("\n"),
          variant: "warning",
          duration: 10_000,
        })
    }

    const tick = () => void poll().catch(() => undefined)
    tick()
    const timer = setInterval(tick, POLL_MS)

    context.keymap.layer(() => ({
      mode: "global",
      commands: [
        {
          id: "ccswap.agents",
          title: "Agent quota (ccswap)",
          group: "ccswap",
          palette: true,
          slash: { name: "ccswap" },
          run: async () => {
            const text = await ccswap([])
            await context.ui.dialog.alert({
              title: "Agent quota",
              message: text ?? "`ccswap agents` failed. Install the ezswap branch of ccswap.",
            })
          },
        },
      ],
    }))

    // The prompt footer is drawn on the home screen and in sessions alike.
    const stop = context.ui.slot({
      append: "prompt.footer.status",
      render: () => (
        <text fg={state.warn ? context.theme.text.feedback?.warning?.base : context.theme.text.base}>
          {state.line}
        </text>
      ),
    })

    return () => {
      clearInterval(timer)
      stop()
    }
  },
})
