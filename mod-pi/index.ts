// ccswap inside Pi. Draws what `ccswap agents` reports; it reads nothing itself.
import type { ExtensionAPI, ExtensionContext } from "@earendil-works/pi-coding-agent";

const POLL_MS = 180_000;

type Warning = { provider: string; account: string; window: string; resetsAt: string | null; message: string };

// The reset hour is part of the key, so the next window warns again.
const key = (w: Warning) => `${w.provider}|${w.account}|${w.window}|${w.resetsAt?.slice(0, 13)}`;

export default function (pi: ExtensionAPI) {
  let timer: ReturnType<typeof setInterval> | undefined;
  const warned = new Set<string>();
  let shown = false;

  const ccswap = async (args: string[]) => {
    const out = await pi.exec("ccswap", ["agents", ...args], { timeout: 60_000 });
    return out.code === 0 ? out.stdout.trim() : undefined;
  };

  const poll = async (ctx: ExtensionContext) => {
    const [json, line] = [await ccswap(["--json"]), await ccswap(["--line"])];
    if (!json || !line) {
      ctx.ui.setStatus("ccswap", "ccswap agents unavailable");
      return;
    }
    ctx.ui.setStatus("ccswap", line);
    const fresh = (JSON.parse(json).warnings as Warning[]).filter(
      (w) => !warned.has(key(w)),
    );
    for (const w of fresh) warned.add(key(w));
    if (fresh.length) {
      ctx.ui.notify(fresh.map((w) => `${w.provider} ${w.window}: ${w.message}`).join("\n"), "warning");
    }
  };

  pi.on("session_start", async (_event, ctx) => {
    if (!ctx.hasUI) return;
    const tick = () => void poll(ctx).catch(() => undefined);
    tick();
    clearInterval(timer);
    timer = setInterval(tick, POLL_MS);
  });

  pi.on("session_shutdown", async () => clearInterval(timer));

  pi.registerCommand("ccswap", {
    description: "Agent accounts and quota from ccswap (again to hide, `refresh` to re-read)",
    handler: async (args, ctx) => {
      const refresh = args.trim() === "refresh";
      if (shown && !refresh) {
        shown = false;
        ctx.ui.setWidget("ccswap", undefined);
        return;
      }
      const text = await ccswap(refresh ? ["--refresh"] : []);
      if (!text) {
        ctx.ui.notify("`ccswap agents` failed. Install the ezswap branch of ccswap.", "error");
        return;
      }
      shown = true;
      // A component, not a string array: Pi cuts string widgets off after ten lines.
      ctx.ui.setWidget("ccswap", () => ({
        render: (width: number) => text.split("\n").map((l) => (l.length > width ? l.slice(0, width) : l)),
        invalidate() {},
      }));
    },
  });
}
