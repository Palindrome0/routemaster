export const LAST_ROUTE_KEY = 'rm_last_route'
export const WEATHER_CITY_KEY = 'rm_weather_city'

export type FogLevel = 'CLEAR' | 'MIST' | 'MODERATE' | 'DENSE' | 'UNKNOWN'

export interface LastRoute {
  leg1?: string
  leg2?: string
  junctionCode?: string
  junctionName?: string
  destCode?: string
  destName?: string
  leg1Date?: string
  updatedAt?: string
}

export interface HourlyPoint {
  timeLabel: string
  tempC: number | null
  visM: number | null
  wmoCode: number | null
  isFoggy: boolean
}

export interface RichWeather {
  severity: FogLevel
  label: string
  advice: string
  tempC: number | null
  feelsLikeC: number | null
  visibilityM: number | null
  humidity: number | null
  windKmh: number | null
  wmoCode: number | null
  isDay: boolean
  hourly: HourlyPoint[]
  updatedAt: string
}

export interface OpsSnapshot {
  generated_at_ist: string
  summary: {
    stations_monitored: number
    foggy_stations: number
    stale_feeds: number
    active_alerts: number
  }
  stale_feeds: {
    train_number: string
    train_name: string
    age_min: number
    delay_min: number
  }[]
}

export function loadLastRoute(): LastRoute | null {
  try {
    const raw = localStorage.getItem(LAST_ROUTE_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

export function saveLastRoute(route: LastRoute) {
  try {
    if (!route.junctionCode && !route.destCode && !route.leg1) return
    localStorage.setItem(LAST_ROUTE_KEY, JSON.stringify({ ...route, updatedAt: new Date().toISOString() }))
  } catch {
  }
}

export function formatVisibility(visM: number | null | undefined): string {
  if (visM == null || Number.isNaN(visM)) return '—'
  if (visM >= 1000) return `${(visM / 1000).toFixed(1)} km`
  return `${Math.round(visM)} m`
}

export function formatUpdatedTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit' })
  } catch {
    return ''
  }
}

export function formatDelay(min: number): string {
  if (min < 60) return `${min}m`
  const h = Math.floor(min / 60)
  const m = min % 60
  return m ? `${h}h ${m}m` : `${h}h`
}

function formatHourLabel(isoTime: string, isNow: boolean): string {
  if (isNow) return 'Now'
  const h = parseInt(isoTime.slice(11, 13), 10)
  if (Number.isNaN(h)) return ''
  const suffix = h >= 12 ? 'PM' : 'AM'
  const h12 = h % 12 === 0 ? 12 : h % 12
  return `${h12} ${suffix}`
}

function decodeWmo(code: number | null): string {
  if (code == null) return 'Clear'
  if (code === 0) return 'Clear sky'
  if (code === 1) return 'Mainly clear'
  if (code === 2) return 'Partly cloudy'
  if (code === 3) return 'Overcast'
  if (code === 45 || code === 48) return 'Fog'
  if (code >= 51 && code <= 57) return 'Light drizzle'
  if (code >= 61 && code <= 67) return 'Rain'
  if (code >= 71 && code <= 77) return 'Snow'
  if (code >= 80 && code <= 82) return 'Showers'
  if (code >= 95) return 'Thunderstorm'
  return 'Cloudy'
}

function classify(visM: number | null, humidity: number | null, wmoCode: number | null) {
  const isFogCode = wmoCode === 45 || wmoCode === 48
  let severity: FogLevel = 'CLEAR'
  if (visM != null) {
    if (visM < 200) severity = 'DENSE'
    else if (visM < 500) severity = 'MODERATE'
    else if (visM < 1000) severity = 'MIST'
  } else if (isFogCode) {
    severity = 'MODERATE'
  } else if (humidity != null && humidity >= 90) {
    severity = 'MIST'
  }

  let advice = 'Clear tracks ahead — trains typically run close to live schedules.'
  if (severity === 'DENSE') advice = 'Dense fog limits train speeds sharply. Leave 45–60 min extra for connections.'
  else if (severity === 'MODERATE') advice = 'Fog caution orders may slow trains down. Check live status before leaving.'
  else if (severity === 'MIST') advice = 'Light mist around the area. Minor delays possible late at night or early morning.'

  const label =
    severity === 'DENSE'
      ? 'Dense fog'
      : severity === 'MODERATE'
      ? 'Moderate fog'
      : severity === 'MIST'
      ? 'Mist / haze'
      : decodeWmo(wmoCode)

  return { severity, label, advice }
}

function parseEntry(d: any, nowIso: string): RichWeather {
  const cur = d?.current || {}
  const wmoCode = typeof cur.weather_code === 'number' ? cur.weather_code : null
  const hum = typeof cur.relative_humidity_2m === 'number' ? Math.round(cur.relative_humidity_2m) : null
  const times: string[] = Array.isArray(d?.hourly?.time) ? d.hourly.time : []
  const visArr: (number | null)[] = Array.isArray(d?.hourly?.visibility) ? d.hourly.visibility : []
  const tempArr: (number | null)[] = Array.isArray(d?.hourly?.temperature_2m) ? d.hourly.temperature_2m : []
  const codeArr: (number | null)[] = Array.isArray(d?.hourly?.weather_code) ? d.hourly.weather_code : []

  const curPrefix = cur.time ? String(cur.time).slice(0, 13) : ''
  const foundIdx = curPrefix ? times.findIndex(t => t.startsWith(curPrefix)) : -1
  const startIdx = foundIdx >= 0 ? foundIdx : 0

  const visM = typeof visArr[startIdx] === 'number' ? visArr[startIdx] : null
  const { severity, label, advice } = classify(visM, hum, wmoCode)

  const hourly: HourlyPoint[] = []
  for (let i = 0; i < 12; i++) {
    const idx = startIdx + i
    if (idx >= times.length) break
    const hv = typeof visArr[idx] === 'number' ? visArr[idx] : null
    const hc = typeof codeArr[idx] === 'number' ? codeArr[idx] : null
    hourly.push({
      timeLabel: formatHourLabel(times[idx], i === 0),
      tempC: typeof tempArr[idx] === 'number' ? Math.round(tempArr[idx] as number) : null,
      visM: hv,
      wmoCode: hc,
      isFoggy: (hv != null && hv < 1000) || hc === 45 || hc === 48,
    })
  }

  return {
    severity,
    label,
    advice,
    tempC: typeof cur.temperature_2m === 'number' ? Math.round(cur.temperature_2m) : null,
    feelsLikeC: typeof cur.apparent_temperature === 'number' ? Math.round(cur.apparent_temperature) : null,
    visibilityM: visM,
    humidity: hum,
    windKmh: typeof cur.wind_speed_10m === 'number' ? Math.round(cur.wind_speed_10m) : null,
    wmoCode,
    isDay: cur.is_day !== 0,
    hourly,
    updatedAt: nowIso,
  }
}

export async function fetchBatchWeather(
  points: { id: string; lat: number; lng: number }[]
): Promise<Record<string, RichWeather>> {
  if (!points.length) return {}
  const nowIso = new Date().toISOString()
  const lats = points.map(p => p.lat.toFixed(4)).join(',')
  const lngs = points.map(p => p.lng.toFixed(4)).join(',')
  const url =
    `https://api.open-meteo.com/v1/forecast?latitude=${lats}&longitude=${lngs}` +
    `&current=temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,is_day` +
    `&hourly=visibility,temperature_2m,weather_code&forecast_days=2&timezone=Asia%2FKolkata`
  try {
    const r = await fetch(url)
    if (!r.ok) return {}
    const raw = await r.json()
    const list = Array.isArray(raw) ? raw : [raw]
    const out: Record<string, RichWeather> = {}
    points.forEach((p, i) => {
      if (list[i]) out[p.id] = parseEntry(list[i], nowIso)
    })
    return out
  } catch {
    return {}
  }
}

export function getQuietCoords(timeoutMs = 4000): Promise<{ lat: number; lng: number } | null> {
  if (typeof navigator === 'undefined' || !navigator.geolocation) return Promise.resolve(null)
  return new Promise(resolve => {
    let done = false
    const timer = window.setTimeout(() => {
      if (!done) {
        done = true
        resolve(null)
      }
    }, timeoutMs + 400)
    navigator.geolocation.getCurrentPosition(
      pos => {
        if (!done) {
          done = true
          window.clearTimeout(timer)
          resolve({ lat: pos.coords.latitude, lng: pos.coords.longitude })
        }
      },
      () => {
        if (!done) {
          done = true
          window.clearTimeout(timer)
          resolve(null)
        }
      },
      { enableHighAccuracy: false, timeout: timeoutMs, maximumAge: 600000 }
    )
  })
}
