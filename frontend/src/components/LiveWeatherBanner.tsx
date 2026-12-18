import { memo, useEffect, useRef, useState } from 'react'
import {
  findNearestStations,
  MAJOR_STATIONS,
  type StationPoint,
} from '../data/indianStations'
import {
  fetchBatchWeather,
  formatUpdatedTime,
  formatVisibility,
  getQuietCoords,
  WEATHER_CITY_KEY,
  type LastRoute,
  type RichWeather,
} from '../utils/weatherSource'

export interface ActiveLocation {
  lat: number
  lng: number
  label: string
  code?: string
  source?: 'gps' | 'search' | 'manual'
}

interface Props {
  lastRoute: LastRoute | null
  activeLocation?: ActiveLocation | null
  onActiveLocation?: (loc: ActiveLocation) => void
}

interface CachedHero {
  ts: number
  label: string
  sub: string
  code?: string
  lat: number
  lng: number
  source: 'gps' | 'search' | 'manual'
  weather: RichWeather
}

const WX_CACHE_TTL = 120_000
const heroCache = new Map<string, CachedHero>()

export const WeatherIcon = memo(function WeatherIcon({
  code,
  isDay = true,
  className = 'w-5 h-5',
}: {
  code: number | null
  isDay?: boolean
  className?: string
}) {
  if (code === 45 || code === 48) {
    return (
      <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.75">
        <path d="M4 10h16M3 14h18M6 18h12M7 7a5 5 0 0 1 9.5-1.5A3.5 3.5 0 0 1 18 7" strokeLinecap="round" />
      </svg>
    )
  }
  if (code != null && ((code >= 51 && code <= 67) || (code >= 80 && code <= 82) || code >= 95)) {
    return (
      <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.75">
        <path d="M6 14h11a4 4 0 0 0 .5-7.97A5.5 5.5 0 0 0 7 5.5a4 4 0 0 0-1 8.5Z" strokeLinejoin="round" />
        <path d="M8 17l-1 3m5-3-1 3m5-3-1 3" strokeLinecap="round" />
      </svg>
    )
  }
  if (code === 2 || code === 3) {
    return (
      <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.75">
        <path d="M6.5 18h10a4 4 0 0 0 .4-7.98A5.5 5.5 0 0 0 6.3 9.2 3.8 3.8 0 0 0 6.5 18Z" strokeLinejoin="round" />
      </svg>
    )
  }
  if (!isDay) {
    return (
      <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.75">
        <path d="M20 14.5A8 8 0 1 1 9.5 4a6.5 6.5 0 0 0 10.5 10.5Z" strokeLinejoin="round" />
      </svg>
    )
  }
  return (
    <svg viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="1.75">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2.5v2m0 15v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2.5 12h2m15 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4" strokeLinecap="round" />
    </svg>
  )
})

function severityDot(sev: string) {
  if (sev === 'DENSE') return 'bg-[#cf222e] dark:bg-[#f85149]'
  if (sev === 'MODERATE') return 'bg-orange-500'
  if (sev === 'MIST') return 'bg-[#9a6700] dark:bg-[#d29922]'
  return 'bg-[#1a7f37] dark:bg-[#3fb950]'
}

function visPercent(visM: number | null): number {
  if (visM == null) return 0
  return Math.max(4, Math.min(100, Math.round((visM / 6000) * 100)))
}

function smoothPath(pts: { x: number; y: number }[]): string {
  if (pts.length < 2) return ''
  let d = `M ${pts[0].x.toFixed(1)},${pts[0].y.toFixed(1)}`
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)]
    const p1 = pts[i]
    const p2 = pts[i + 1]
    const p3 = pts[Math.min(pts.length - 1, i + 2)]
    const cp1x = p1.x + (p2.x - p0.x) / 6
    const cp1y = p1.y + (p2.y - p0.y) / 6
    const cp2x = p2.x - (p3.x - p1.x) / 6
    const cp2y = p2.y - (p3.y - p1.y) / 6
    d += ` C ${cp1x.toFixed(1)},${cp1y.toFixed(1)} ${cp2x.toFixed(1)},${cp2y.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`
  }
  return d
}

export const LiveWeatherBanner = memo(function LiveWeatherBanner({
  lastRoute,
  activeLocation,
  onActiveLocation,
}: Props) {
  const [selectedCode, setSelectedCode] = useState<string>(() => {
    try {
      return localStorage.getItem(WEATHER_CITY_KEY) || 'AUTO'
    } catch {
      return 'AUTO'
    }
  })
  const [placeLabel, setPlaceLabel] = useState('')
  const [subLabel, setSubLabel] = useState('')
  const [weather, setWeather] = useState<RichWeather | null>(null)
  const [loading, setLoading] = useState(true)
  const [tick, setTick] = useState(0)
  const lastLocRef = useRef('')

  const jCode = lastRoute?.junctionCode || ''
  const dCode = lastRoute?.destCode || ''

  const emitLocation = (loc: ActiveLocation) => {
    const key = `${loc.lat.toFixed(3)},${loc.lng.toFixed(3)},${loc.code || ''},${loc.source || ''}`
    if (lastLocRef.current === key) return
    lastLocRef.current = key
    onActiveLocation?.(loc)
  }

  useEffect(() => {
    if (!activeLocation?.source) return
    if (activeLocation.source === 'gps') {
      if (selectedCode !== 'AUTO') {
        setSelectedCode('AUTO')
        try {
          localStorage.setItem(WEATHER_CITY_KEY, 'AUTO')
        } catch {}
      }
      return
    }
    if (activeLocation.code && activeLocation.code !== selectedCode) {
      setSelectedCode(activeLocation.code)
      try {
        localStorage.setItem(WEATHER_CITY_KEY, activeLocation.code)
      } catch {}
    }
  }, [activeLocation?.code, activeLocation?.source])

  useEffect(() => {
    let active = true
    const cacheKey = `${selectedCode}|${jCode}|${dCode}`
    const cached = tick === 0 ? heroCache.get(cacheKey) : undefined
    if (cached && Date.now() - cached.ts < WX_CACHE_TTL) {
      setPlaceLabel(cached.label)
      setSubLabel(cached.sub)
      setWeather(cached.weather)
      setLoading(false)
      emitLocation({
        lat: cached.lat,
        lng: cached.lng,
        label: cached.label,
        code: cached.code,
        source: cached.source,
      })
      return
    }

    setLoading(true)

    const load = async () => {
      let target: {
        lat: number
        lng: number
        label: string
        sub: string
        code?: string
        source: 'gps' | 'search' | 'manual'
      } | null = null

      if (selectedCode !== 'AUTO') {
        const st: StationPoint | undefined = MAJOR_STATIONS.find(s => s.code === selectedCode)
        if (st) {
          target = {
            lat: st.lat,
            lng: st.lng,
            label: st.city,
            sub: `${st.name} · ${st.code}`,
            code: st.code,
            source: 'manual',
          }
        }
      }

      if (!target) {
        const coords = await getQuietCoords()
        if (coords) {
          const nearest = findNearestStations(coords.lat, coords.lng, 1)[0]
          target = nearest
            ? {
                lat: coords.lat,
                lng: coords.lng,
                label: nearest.city,
                sub: `${nearest.distKm <= 12 ? nearest.name : `Near ${nearest.name}`} · ${nearest.code}`,
                code: nearest.code,
                source: 'gps',
              }
            : { lat: coords.lat, lng: coords.lng, label: 'Local area', sub: 'Current conditions', source: 'gps' }
        }
      }

      if (!target && (jCode || dCode)) {
        const routeSt = MAJOR_STATIONS.find(s => s.code === jCode || s.code === dCode)
        if (routeSt) {
          target = {
            lat: routeSt.lat,
            lng: routeSt.lng,
            label: routeSt.city,
            sub: `Last route · ${routeSt.code}`,
            code: routeSt.code,
            source: 'search',
          }
        }
      }

      if (!target) {
        const fallback = MAJOR_STATIONS[0]
        target = {
          lat: fallback.lat,
          lng: fallback.lng,
          label: fallback.city,
          sub: `${fallback.name} · ${fallback.code}`,
          code: fallback.code,
          source: 'gps',
        }
      }

      const map = await fetchBatchWeather([{ id: 'hero', lat: target.lat, lng: target.lng }])
      if (!active) return
      const w = map.hero || null
      setPlaceLabel(target.label)
      setSubLabel(target.sub)
      setWeather(w)
      setLoading(false)
      if (w) {
        heroCache.set(cacheKey, {
          ts: Date.now(),
          label: target.label,
          sub: target.sub,
          code: target.code,
          lat: target.lat,
          lng: target.lng,
          source: target.source,
          weather: w,
        })
      }
      emitLocation({
        lat: target.lat,
        lng: target.lng,
        label: target.label,
        code: target.code,
        source: target.source,
      })
    }

    load()
    return () => {
      active = false
    }
  }, [selectedCode, jCode, dCode, tick])

  const changeCity = (val: string) => {
    setSelectedCode(val)
    try {
      localStorage.setItem(WEATHER_CITY_KEY, val)
    } catch {}
    if (val !== 'AUTO') {
      const st = MAJOR_STATIONS.find(s => s.code === val)
      if (st) emitLocation({ lat: st.lat, lng: st.lng, label: st.city, code: st.code, source: 'manual' })
    }
  }

  if (loading && !weather) {
    return (
      <div className="rounded-2xl h-[420px] bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] rm-card animate-pulse" />
    )
  }

  if (!weather) return null

  const temps = weather.hourly.map(h => h.tempC).filter((t): t is number => t != null)
  const minT = temps.length ? Math.min(...temps) : null
  const maxT = temps.length ? Math.max(...temps) : null

  const chartPts = (() => {
    if (temps.length < 2 || minT == null || maxT == null) return []
    const span = Math.max(1, maxT - minT)
    return weather.hourly.map((h, i) => ({
      x: (i / Math.max(1, weather.hourly.length - 1)) * 280,
      y: 44 - (((h.tempC ?? minT) - minT) / span) * 32,
    }))
  })()

  const lineD = smoothPath(chartPts)
  const areaD = chartPts.length ? `${lineD} L ${chartPts[chartPts.length - 1].x.toFixed(1)},54 L ${chartPts[0].x.toFixed(1)},54 Z` : ''
  const vPct = visPercent(weather.visibilityM)

  const headerTint =
    weather.severity === 'DENSE' || weather.severity === 'MODERATE'
      ? 'bg-[radial-gradient(circle_at_92%_0%,rgba(245,158,11,0.16),transparent_60%)]'
      : 'bg-[radial-gradient(circle_at_92%_0%,rgba(37,99,235,0.14),transparent_62%)]'

  return (
    <aside className="rm-card rm-fade-in overflow-hidden rounded-2xl bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] divide-y divide-[#dbeafe] dark:divide-[#21262d]">
      <div className={`p-4 space-y-3 ${headerTint}`}>
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 text-[11px] font-medium text-[#526580] dark:text-[#8b949e]">
              <span className={`w-2 h-2 rounded-full shrink-0 ${severityDot(weather.severity)}`} />
              <span className="truncate">{subLabel}</span>
            </div>
            <h2 className="text-xl font-semibold tracking-tight text-[#0f172a] dark:text-[#e6edf3] mt-0.5 truncate">
              {placeLabel}
            </h2>
          </div>
          <button
            type="button"
            onClick={() => setTick(t => t + 1)}
            title={`Refresh weather (updated ${formatUpdatedTime(weather.updatedAt)})`}
            className="h-8 w-8 shrink-0 rounded-full border border-[#cfe0f5] dark:border-[#30363d] bg-[#f4f8fe] dark:bg-[#21262d] text-[#2563eb] dark:text-[#60a5fa] hover:bg-[#dbeafe] dark:hover:bg-[#30363d] flex items-center justify-center cursor-pointer"
          >
            <svg viewBox="0 0 24 24" className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} fill="none" stroke="currentColor" strokeWidth="2">
              <path d="M21 12a9 9 0 1 1-2.64-6.36" strokeLinecap="round" />
              <path d="M21 3v6h-6" strokeLinecap="round" strokeLinejoin="round" />
            </svg>
          </button>
        </div>

        <div className="flex items-center justify-between gap-3 pt-1">
          <div className="flex items-center gap-3">
            <div className="w-12 h-12 rounded-2xl border border-[#dbeafe] dark:border-[#30363d] bg-[#eff6ff] dark:bg-[#0d1117] flex items-center justify-center text-[#2563eb] dark:text-[#60a5fa]">
              <WeatherIcon code={weather.wmoCode} isDay={weather.isDay} className="w-6 h-6" />
            </div>
            <div>
              <div className="text-4xl font-semibold tracking-tight text-[#0f172a] dark:text-[#e6edf3] tabular-nums leading-none">
                {weather.tempC != null ? `${weather.tempC}°` : '—'}
              </div>
              <div className="text-xs text-[#526580] dark:text-[#8b949e] mt-1">{weather.label}</div>
            </div>
          </div>
          {minT != null && maxT != null && (
            <div className="text-right text-[11px] text-[#526580] dark:text-[#8b949e] tabular-nums space-y-0.5">
              <div>H <span className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">{maxT}°</span></div>
              <div>L <span className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">{minT}°</span></div>
            </div>
          )}
        </div>

        <div className="grid grid-cols-2 gap-2 pt-1 tabular-nums">
          <div className="rounded-xl border border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#0d1117] px-3 py-2">
            <div className="text-[10px] uppercase tracking-wider text-[#526580] dark:text-[#8b949e]">Visibility</div>
            <div className="text-xs font-semibold text-[#0f172a] dark:text-[#e6edf3] mt-0.5">{formatVisibility(weather.visibilityM)}</div>
          </div>
          <div className="rounded-xl border border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#0d1117] px-3 py-2">
            <div className="text-[10px] uppercase tracking-wider text-[#526580] dark:text-[#8b949e]">Feels like</div>
            <div className="text-xs font-semibold text-[#0f172a] dark:text-[#e6edf3] mt-0.5">{weather.feelsLikeC != null ? `${weather.feelsLikeC}°C` : '—'}</div>
          </div>
          <div className="rounded-xl border border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#0d1117] px-3 py-2">
            <div className="text-[10px] uppercase tracking-wider text-[#526580] dark:text-[#8b949e]">Humidity</div>
            <div className="text-xs font-semibold text-[#0f172a] dark:text-[#e6edf3] mt-0.5">{weather.humidity != null ? `${weather.humidity}%` : '—'}</div>
          </div>
          <div className="rounded-xl border border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#0d1117] px-3 py-2">
            <div className="text-[10px] uppercase tracking-wider text-[#526580] dark:text-[#8b949e]">Wind</div>
            <div className="text-xs font-semibold text-[#0f172a] dark:text-[#e6edf3] mt-0.5">{weather.windKmh != null ? `${weather.windKmh} km/h` : '—'}</div>
          </div>
        </div>

        <div className="space-y-1.5 pt-0.5">
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-[#526580] dark:text-[#8b949e]">Track fog clearance</span>
            <span className="font-semibold text-[#0f172a] dark:text-[#e6edf3] tabular-nums">{formatVisibility(weather.visibilityM)}</span>
          </div>
          <div className="h-2 w-full rounded-full bg-[#dbeafe]/70 dark:bg-[#21262d] overflow-hidden">
            <div
              className={`h-full rounded-full transition-[width] duration-300 ${
                weather.severity === 'DENSE'
                  ? 'bg-[#cf222e] dark:bg-[#f85149]'
                  : weather.severity === 'MODERATE'
                  ? 'bg-orange-500'
                  : weather.severity === 'MIST'
                  ? 'bg-[#9a6700] dark:bg-[#d29922]'
                  : 'bg-[#1a7f37] dark:bg-[#3fb950]'
              }`}
              style={{ width: `${vPct}%` }}
            />
          </div>
        </div>
      </div>

      {weather.hourly.length > 0 && (
        <div className="p-4 space-y-2.5">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">Next 12 hours</span>
            <span className="text-[#526580] dark:text-[#8b949e]">Scroll →</span>
          </div>

          {lineD && (
            <svg viewBox="0 0 280 56" className="w-full h-12" preserveAspectRatio="none">
              <defs>
                <linearGradient id="wxArea" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="0%" stopColor="currentColor" stopOpacity="0.24" />
                  <stop offset="100%" stopColor="currentColor" stopOpacity="0" />
                </linearGradient>
              </defs>
              <path d={areaD} fill="url(#wxArea)" className="text-[#2563eb] dark:text-[#3b82f6]" />
              <path
                d={lineD}
                fill="none"
                stroke="currentColor"
                strokeWidth="2.2"
                strokeLinecap="round"
                className="text-[#2563eb] dark:text-[#60a5fa]"
              />
            </svg>
          )}

          <div className="flex gap-1.5 overflow-x-auto pb-1.5 snap-x snap-mandatory thin-scroll touch-pan-x">
            {weather.hourly.map((h, i) => (
              <div
                key={`${h.timeLabel}-${i}`}
                className={`min-w-[58px] shrink-0 snap-start rounded-xl border px-2 py-2 flex flex-col items-center gap-1 tabular-nums ${
                  i === 0
                    ? 'border-[#2563eb]/50 dark:border-[#3b82f6]/60 bg-[#dbeafe]/75 dark:bg-[#2563eb]/20'
                    : 'border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#0d1117]'
                }`}
              >
                <span className="text-[10px] text-[#526580] dark:text-[#8b949e] whitespace-nowrap">{h.timeLabel}</span>
                <WeatherIcon
                  code={h.wmoCode}
                  isDay={weather.isDay}
                  className={`w-4 h-4 ${h.isFoggy ? 'text-[#9a6700] dark:text-[#d29922]' : i === 0 ? 'text-[#2563eb] dark:text-[#60a5fa]' : 'text-[#475569] dark:text-[#c9d1d9]'}`}
                />
                <span className="text-xs font-semibold text-[#0f172a] dark:text-[#e6edf3]">
                  {h.tempC != null ? `${h.tempC}°` : '—'}
                </span>
                <span className="text-[9px] text-[#526580] dark:text-[#6e7681]">
                  {formatVisibility(h.visM)}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="p-4 space-y-2.5 bg-[#f4f8fe]/80 dark:bg-[#0d1117]/40">
        <p className="text-xs text-[#526580] dark:text-[#8b949e] leading-relaxed">{weather.advice}</p>
        <select
          aria-label="Switch station weather"
          value={selectedCode}
          onChange={e => changeCity(e.target.value)}
          className="w-full h-9 px-3 text-xs font-medium rounded-xl bg-white dark:bg-[#0d1117] border border-[#cfe0f5] dark:border-[#30363d] text-[#0f172a] dark:text-[#e6edf3] focus:outline-none focus:border-[#2563eb] dark:focus:border-[#3b82f6] cursor-pointer"
        >
          <option value="AUTO">Auto-detect location</option>
          {MAJOR_STATIONS.map(s => (
            <option key={s.code} value={s.code}>
              {s.city} ({s.code})
            </option>
          ))}
        </select>
        <div className="text-[10px] text-[#64748b] dark:text-[#6e7681] flex items-center justify-between">
          <span>Updated {formatUpdatedTime(weather.updatedAt)}</span>
          <span>Live forecast</span>
        </div>
      </div>
    </aside>
  )
})
