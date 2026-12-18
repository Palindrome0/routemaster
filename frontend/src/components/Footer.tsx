interface Props {
  onNavigate: (view: 'passenger' | 'ops') => void
  onOpenHelp: () => void
}

export function Footer({ onNavigate, onOpenHelp }: Props) {
  return (
    <footer className="w-full border-t border-[#cfe0f5] dark:border-[#30363d] bg-[#e8f3ff] dark:bg-[#010409] mt-12">
      <div className="w-full max-w-[1440px] mx-auto px-4 sm:px-6 lg:px-8 py-10">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-8">
          <div className="space-y-2.5">
            <div className="flex items-center gap-2.5">
              <span className="w-7 h-7 rounded-xl bg-[#2563eb] text-white text-xs font-bold flex items-center justify-center">
                R
              </span>
              <span className="text-sm font-semibold text-[#0f172a] dark:text-[#e6edf3] tracking-tight">RouteMaster</span>
            </div>
            <p className="text-xs text-[#526580] dark:text-[#8b949e] leading-relaxed max-w-xs">
              Built for Indian Railways passengers checking tight junctions, fog delays, and backup road exits.
            </p>
            <div className="inline-flex items-center gap-1.5 text-[11px] text-[#1e3a8a] dark:text-[#8b949e] pt-1">
              <span className="w-2 h-2 rounded-full bg-[#1a7f37] dark:bg-[#3fb950]" />
              Live weather &amp; route checks active
            </div>
          </div>

          <div className="space-y-2.5 text-xs">
            <div className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">Planner</div>
            <ul className="space-y-2 text-[#526580] dark:text-[#8b949e]">
              <li><button type="button" onClick={() => onNavigate('passenger')} className="hover:text-[#1d4ed8] dark:hover:text-[#60a5fa] cursor-pointer">Route Planner</button></li>
              <li><button type="button" onClick={() => onNavigate('ops')} className="hover:text-[#1d4ed8] dark:hover:text-[#60a5fa] cursor-pointer">Weather &amp; Delays</button></li>
              <li><button type="button" onClick={() => onNavigate('ops')} className="hover:text-[#1d4ed8] dark:hover:text-[#60a5fa] cursor-pointer">Connection Buffers</button></li>
            </ul>
          </div>

          <div className="space-y-2.5 text-xs">
            <div className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">Passenger Help</div>
            <ul className="space-y-2 text-[#526580] dark:text-[#8b949e]">
              <li><button type="button" onClick={onOpenHelp} className="hover:text-[#1d4ed8] dark:hover:text-[#60a5fa] cursor-pointer">Missed connection &amp; TDR</button></li>
              <li><button type="button" onClick={onOpenHelp} className="hover:text-[#1d4ed8] dark:hover:text-[#60a5fa] cursor-pointer">Tatkal booking timings</button></li>
              <li><button type="button" onClick={onOpenHelp} className="hover:text-[#1d4ed8] dark:hover:text-[#60a5fa] cursor-pointer">Fog safety &amp; cautions</button></li>
            </ul>
          </div>

          <div className="space-y-2.5 text-xs">
            <div className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">Good to know</div>
            <ul className="space-y-2 text-[#526580] dark:text-[#8b949e]">
              <li>Voice search in English (India)</li>
              <li>Road times &amp; fares are estimates</li>
              <li>Confirm refunds via TTE or IRCTC</li>
            </ul>
          </div>
        </div>

        <div className="mt-8 pt-5 border-t border-[#cfe0f5] dark:border-[#21262d] flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-[11px] text-[#526580] dark:text-[#8b949e]">
          <span>© {new Date().getFullYear()} RouteMaster · Independent travel tool, not affiliated with Indian Railways or IRCTC.</span>
          <button
            type="button"
            onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })}
            className="text-left sm:text-right font-medium text-[#2563eb] dark:text-[#60a5fa] hover:text-[#1d4ed8] dark:hover:text-[#93c5fd] cursor-pointer"
          >
            Back to top ↑
          </button>
        </div>
      </div>
    </footer>
  )
}
