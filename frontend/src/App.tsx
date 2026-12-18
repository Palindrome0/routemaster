import { useEffect, useRef, useState } from 'react'

const API = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'

type Weather = { temp_c: number | null; visibility_m: number | null; label: string; foggy: boolean }
type StationHit = { code: string; name: string }
type TrainHit = { number: string; name: string; source_name?: string; dest_name?: string }
type Stop = { code: string; name: string; platform: string; dist_from_now_km: number; sched_arr_fmt: string; eta_fmt: string; weather: Weather }
type OptionItem = {
  serial: number; mode: 'TRAIN' | 'BUS' | 'TAXI'; title: string; subtitle: string
  time_label: string; platform: string; status: string; fare: string
  train_number?: string; from_code?: string; to_code?: string; dep_date?: string; can_make: boolean
  wait_min?: number | null; ride_min?: number | null; total_min?: number | null; dep_ts?: number | null; arr_ts?: number | null; same_day?: boolean; duration_label?: string
  predicted_delay_min?: number | null; risk_level?: 'LOW' | 'MODERATE' | 'HIGH' | 'SEVERE' | null; delay_model?: string | null
}
type Journey = {
  verdict: 'STAY_ON_TRAIN' | 'BAIL_OUT_BUS' | 'IMPOSSIBLE'
  risk_label: string; headline: string; summary: string; spoken_summary: string; steps: string[]
  leg1: {
    number: string; name: string; is_live: boolean; status: string; delay_min: number
    current_station_name: string; distance_to_junction_km: number | null
    last_updated_fmt: string | null; staleness_min: number; eta_window: string; live_eta_fmt?: string; ml_extra_min?: number; stops: Stop[]
  }
  leg2: { number: string; name: string; dep_fmt: string; dest_arr_fmt: string; platform: string; delay_min: number; is_live: boolean } | null
  transfer: {
    station: string; station_name: string; leg1_arr_fmt: string; leg1_window: string; leg2_dep_fmt: string
    arr_platform: string; dep_platform: string; same_platform: boolean; platforms_known: boolean
    required_transfer_min: number; raw_buffer_min: number; rail_margin_min: number; catch_prob_pct?: number; spread_min?: number
  } | null
  best_bailout: { station_name: string; bus_arr_fmt: string; taxi_arr_fmt: string; fares: { bus_label: string; taxi_label: string } } | null
  direct_road: { from_name: string; to_name: string; distance_km: number; bus_min: number; taxi_min: number; fares: { bus_label: string; taxi_label: string } } | null
  options: OptionItem[]
  gps: { dist_to_junction_km: number | null; dist_to_dest_km: number | null; at_junction: boolean } | null
  data_quality: { is_live: boolean; staleness_min: number; fog_stops: string[]; uncertainty_min: number }
}

type SpeechRecEvent = { results?: ArrayLike<ArrayLike<{ transcript: string }>> }

const SILENCE_MS = 3000
const MAX_LISTEN_MS = 45000

function joinHeard(results: SpeechRecEvent['results'], k: number) {
  const parts: string[] = []
  for (const r of Array.from(results ?? [])) {
    const t = (r[k]?.transcript ?? r[0]?.transcript ?? '').trim()
    if (!t) continue
    const last = parts[parts.length - 1]
    if (last && t.toLowerCase().startsWith(last.toLowerCase())) parts[parts.length - 1] = t
    else parts.push(t)
  }
  return parts.join(' ')
}
type SpeechRec = {
  lang: string
  interimResults: boolean
  maxAlternatives: number
  continuous: boolean
  onresult: ((e: SpeechRecEvent) => void) | null
  onerror: ((e: { error: string }) => void) | null
  onend: (() => void) | null
  start: () => void
  stop: () => void
}
type BrowserSpeech = {
  SpeechRecognition?: new () => SpeechRec
  webkitSpeechRecognition?: new () => SpeechRec
}

type VoiceInfo = {
  corrected: string
  fuzzy: { heard: string; matched: string }[]
  chips: { label: string; value: string; note?: string }[]
}

const VOICE_ERRORS: Record<string, string> = {
  'not-allowed': 'Microphone access is blocked. Allow the mic for this site in your browser settings, then try again.',
  'service-not-allowed': 'Microphone access is blocked. Allow the mic for this site in your browser settings, then try again.',
  'no-speech': "I didn't hear anything. Tap Voice query and speak right after it says Listening.",
  'audio-capture': 'No microphone was found. Connect one and try again.',
  'network': 'Speech recognition could not reach its service. Check your internet connection and try again.'
}

const VERDICT_STYLE = {
  STAY_ON_TRAIN: { border: 'border-l-emerald-600', badge: 'bg-emerald-50 text-emerald-700 border-emerald-200' },
  BAIL_OUT_BUS: { border: 'border-l-amber-500', badge: 'bg-amber-50 text-amber-700 border-amber-200' },
  IMPOSSIBLE: { border: 'border-l-red-600', badge: 'bg-red-50 text-red-700 border-red-200' }
}

const RISK_STYLE: Record<string, string> = {
  LOW: 'bg-emerald-50 text-emerald-700 border-emerald-200',
  MODERATE: 'bg-amber-50 text-amber-700 border-amber-200',
  HIGH: 'bg-orange-50 text-orange-700 border-orange-200',
  SEVERE: 'bg-red-50 text-red-700 border-red-200'
}

function StationPicker({ label, value, onSelect }: { label: string; value: StationHit; onSelect: (s: StationHit) => void }) {
  const [text, setText] = useState(value.name)
  const [items, setItems] = useState<StationHit[]>([])
  const [open, setOpen] = useState(false)

  useEffect(() => { setText(value.name) }, [value.name])

  useEffect(() => {
    if (!open) return
    const id = setTimeout(() => {
      fetch(`${API}/search-stations?q=${encodeURIComponent(text)}`)
        .then(r => r.json())
        .then(d => setItems(d.stations || []))
        .catch(() => {})
    }, 250)
    return () => clearTimeout(id)
  }, [text, open])

  return (
    <div className="relative">
      <label className="block text-xs font-medium text-slate-600 mb-1">{label}</label>
      <input
        value={text}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={e => { setText(e.target.value); setOpen(true) }}
        placeholder="Type station name"
        className="w-full h-9 px-3 text-sm bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-[#2563EB]"
      />
      {open && items.length > 0 && (
        <div className="absolute z-20 mt-1 w-full bg-white border border-slate-200 rounded-lg shadow-md max-h-56 overflow-y-auto">
          {items.map(s => (
            <button
              key={s.code}
              type="button"
              onMouseDown={() => { onSelect(s); setText(s.name); setOpen(false) }}
              className="w-full text-left px-3 py-2 text-sm hover:bg-slate-50 flex items-center justify-between"
            >
              <span className="text-slate-900">{s.name}</span>
              <span className="text-xs text-slate-400">{s.code}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

function TrainPicker({ label, value, placeholder, onChange }: { label: string; value: string; placeholder: string; onChange: (v: string) => void }) {
  const [items, setItems] = useState<TrainHit[]>([])
  const [open, setOpen] = useState(false)

  useEffect(() => {
    if (!open) return
    const id = setTimeout(() => {
      fetch(`${API}/search-trains?q=${encodeURIComponent(value)}`)
        .then(r => r.json())
        .then(d => setItems(d.trains || []))
        .catch(() => {})
    }, 300)
    return () => clearTimeout(id)
  }, [value, open])

  return (
    <div className="relative">
      <label className="block text-xs font-medium text-slate-600 mb-1">{label}</label>
      <input
        value={value}
        onFocus={() => setOpen(true)}
        onBlur={() => setTimeout(() => setOpen(false), 150)}
        onChange={e => { onChange(e.target.value); setOpen(true) }}
        placeholder={placeholder}
        className="w-full h-9 px-3 text-sm bg-white border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500/30 focus:border-[#2563EB]"
      />
      {open && items.length > 0 && (
        <div className="absolute z-20 mt-1 w-full bg-white border border-slate-200 rounded-lg shadow-md max-h-56 overflow-y-auto">
          {items.map(t => (
            <button
              key={t.number}
              type="button"
              onMouseDown={() => { onChange(t.number); setOpen(false) }}
              className="w-full text-left px-3 py-2 text-sm hover:bg-slate-50"
            >
              <div className="font-medium text-slate-900">{t.number} · {t.name}</div>
              {(t.source_name || t.dest_name) && (
                <div className="text-xs text-slate-500">{t.source_name} → {t.dest_name}</div>
              )}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export default function App() {
  const [leg1, setLeg1] = useState('')
  const [leg1Date, setLeg1Date] = useState('')
  const [leg2, setLeg2] = useState('')
  const [junction, setJunction] = useState<StationHit>({ code: '', name: '' })
  const [dest, setDest] = useState<StationHit>({ code: '', name: '' })
  const [gps, setGps] = useState<{ lat: number; lng: number } | null>(null)
  const [gpsStatus, setGpsStatus] = useState('')
  const [showPnr, setShowPnr] = useState(false)
  const [pnr, setPnr] = useState('')
  const [pnrNote, setPnrNote] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [journey, setJourney] = useState<Journey | null>(null)
  const [listening, setListening] = useState(false)
  const [voiceText, setVoiceText] = useState('')
  const recRef = useRef<SpeechRec | null>(null)
  const silenceRef = useRef<number | null>(null)
  const maxRef = useRef<number | null>(null)
  const heardRef = useRef('')
  const altsRef = useRef<string[]>([])
  const baseRef = useRef('')
  const stopRef = useRef(false)
  const lastSpeechRef = useRef(0)
  const startedRef = useRef(0)
  const [voiceBusy, setVoiceBusy] = useState(false)
  const [voiceInfo, setVoiceInfo] = useState<VoiceInfo | null>(null)
  const [seatClass, setSeatClass] = useState('3A')
  const [seatQuota, setSeatQuota] = useState('GN')
  const [seatMap, setSeatMap] = useState<Record<string, any>>({})
  const [seatBusy, setSeatBusy] = useState<Record<string, boolean>>({})
  const [showAllOpts, setShowAllOpts] = useState(false)
  const [sortBy, setSortBy] = useState<'arrival' | 'departure' | 'ride'>('arrival')

  const useGps = () => {
    if (!navigator.geolocation) {
      setGpsStatus('GPS not supported in this browser.')
      return
    }
    setGpsStatus('Locating...')
    navigator.geolocation.getCurrentPosition(
      pos => {
        setGps({ lat: pos.coords.latitude, lng: pos.coords.longitude })
        setGpsStatus('Location attached')
      },
      () => setGpsStatus('Location permission denied')
    )
  }

  const seatKey = (o: OptionItem) => `${o.train_number}_${o.from_code}_${o.to_code}_${o.dep_date}_${seatClass}_${seatQuota}`
  const checkSeats = async (o: OptionItem) => {
    const k = seatKey(o)
    setSeatBusy(m => ({ ...m, [k]: true }))
    try {
      const qs = new URLSearchParams({
        train: o.train_number || '', from: o.from_code || '', to: o.to_code || '',
        date: o.dep_date || '', class: seatClass, quota: seatQuota, fare: '1'
      })
      const r = await fetch(`${API}/seat-availability?${qs}`)
      const d = await r.json()
      setSeatMap(m => ({ ...m, [k]: d }))
    } catch {
      setSeatMap(m => ({ ...m, [k]: { ok: false, error: 'Seat check failed', fallback_url: 'https://www.irctc.co.in' } }))
    } finally {
      setSeatBusy(m => ({ ...m, [k]: false }))
    }
  }
  const checkPnr = async () => {
    const r = await fetch(`${API}/pnr?pnr=${encodeURIComponent(pnr.trim())}`)
    const d = await r.json()
    setPnrNote(d.message || 'PNR lookup unavailable.')
  }

  const checkJourney = async (v: { t1: string; t2: string; j: string; d: string; date: string }, refresh = false) => {
    if (!v.t1) {
      setError('Enter your current train number or pick one from the list.')
      return
    }
    setLoading(true)
    setError('')
    try {
      const r = await fetch(`${API}/journey-check`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          leg1_train: v.t1,
          junction: v.j,
          destination: v.d,
          leg1_date: v.date || null,
          leg2_train: v.t2 || null,
          user_lat: gps?.lat ?? null,
          user_lng: gps?.lng ?? null,
          refresh
        })
      })
      const d = await r.json()
      if (!r.ok) {
        setJourney(null)
        setError(d.error || 'Could not check live status.')
      } else {
        setJourney(d)
      }
    } catch {
      setError('Could not reach backend server on port 8000.')
    } finally {
      setLoading(false)
    }
  }

  const runCheck = async (overrideLeg2?: string, refresh = false) => {
    const t2 = overrideLeg2 !== undefined ? overrideLeg2 : leg2.trim()
    if (overrideLeg2 !== undefined) setLeg2(overrideLeg2)
    await checkJourney({ t1: leg1.trim(), t2, j: junction.code, d: dest.code, date: leg1Date }, refresh)
  }

  const clearVoiceTimers = () => {
    if (silenceRef.current !== null) window.clearTimeout(silenceRef.current)
    if (maxRef.current !== null) window.clearTimeout(maxRef.current)
    silenceRef.current = null
    maxRef.current = null
  }

  const understandVoice = async (text: string, alternatives: string[]) => {
    setVoiceBusy(true)
    let toCheck: { t1: string; t2: string; j: string; d: string; date: string } | null = null
    try {
      const r = await fetch(`${API}/voice-query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ text, alternatives, parse_only: true, junction: junction.code, destination: dest.code })
      })
      const d = await r.json()
      if (!r.ok) {
        setError(d.error || 'Voice query failed.')
        return
      }
      const p = d.parsed || {}
      if (!p.leg1_train) {
        setVoiceInfo(null)
        setError(p.error || "I couldn't catch a train number. Please try again.")
        return
      }
      const jNew: StationHit = p.junction ? { code: p.junction, name: p.junction_name || p.junction } : junction
      const dNew: StationHit = p.destination ? { code: p.destination, name: p.destination_name || p.destination } : dest
      const dateNew: string = p.leg1_date || ''
      setLeg1(p.leg1_train)
      setLeg2(p.leg2_train || '')
      setJunction(jNew)
      setDest(dNew)
      setLeg1Date(dateNew)
      setJourney(null)
      setVoiceInfo({
        corrected: p.corrected_text || text,
        fuzzy: p.fuzzy || [],
        chips: [
          { label: 'Current train', value: p.leg1_train },
          { label: 'Start date', value: dateNew || 'latest live run' },
          { label: 'Change at', value: `${jNew.name} (${jNew.code})`, note: p.junction ? undefined : 'not mentioned or not recognised, using current selection' },
          { label: 'Connecting train', value: p.leg2_train || 'best option will be suggested' },
          { label: 'Destination', value: `${dNew.name} (${dNew.code})`, note: p.destination ? undefined : 'not mentioned or not recognised, using current selection' }
        ]
      })
      toCheck = { t1: p.leg1_train, t2: p.leg2_train || '', j: jNew.code, d: dNew.code, date: dateNew }
    } catch {
      setError('Could not reach backend server on port 8000.')
    } finally {
      setVoiceBusy(false)
    }
    if (toCheck) await checkJourney(toCheck)
  }

  const startVoice = () => {
    if (listening) {
      stopRef.current = true
      recRef.current?.stop()
      return
    }
    const w = window as unknown as BrowserSpeech
    const SR = w.SpeechRecognition || w.webkitSpeechRecognition
    if (!SR) {
      setError('Voice input requires Chrome or Edge.')
      return
    }
    const rec = new SR()
    recRef.current = rec
    rec.lang = 'en-IN'
    rec.continuous = true
    rec.interimResults = true
    rec.maxAlternatives = 3
    heardRef.current = ''
    altsRef.current = []
    baseRef.current = ''
    stopRef.current = false
    lastSpeechRef.current = 0
    startedRef.current = Date.now()
    let failed = false
    setError('')
    setVoiceText('')
    setVoiceInfo(null)
    setListening(true)

    const requestStop = () => {
      stopRef.current = true
      rec.stop()
    }

    rec.onresult = e => {
      const base = baseRef.current
      const primary = `${base} ${joinHeard(e.results, 0)}`.trim()
      heardRef.current = primary
      altsRef.current = [1, 2].map(k => `${base} ${joinHeard(e.results, k)}`.trim()).filter(a => a && a !== primary)
      lastSpeechRef.current = Date.now()
      setVoiceText(primary)
      if (silenceRef.current !== null) window.clearTimeout(silenceRef.current)
      silenceRef.current = window.setTimeout(requestStop, SILENCE_MS)
    }
    rec.onerror = e => {
      if (e.error === 'aborted') return
      if (e.error !== 'no-speech' || !heardRef.current) {
        failed = true
        stopRef.current = true
        setError(VOICE_ERRORS[e.error] || `Voice input failed (${e.error}). Please try again.`)
      }
    }
    rec.onend = () => {
      const now = Date.now()
      const quietFor = now - lastSpeechRef.current
      if (!failed && !stopRef.current && lastSpeechRef.current > 0 && quietFor < SILENCE_MS && now - startedRef.current < MAX_LISTEN_MS) {
        baseRef.current = heardRef.current
        try {
          rec.start()
          return
        } catch {
        }
      }
      clearVoiceTimers()
      setListening(false)
      const text = heardRef.current.trim()
      const alts = altsRef.current
      heardRef.current = ''
      if (failed) return
      if (!text) {
        setError("I didn't hear anything. Tap Voice query and speak right after it says Listening.")
        return
      }
      void understandVoice(text, alts)
    }

    try {
      rec.start()
      maxRef.current = window.setTimeout(requestStop, MAX_LISTEN_MS)
    } catch {
      clearVoiceTimers()
      setListening(false)
      setError('Could not start the microphone. Please try again.')
    }
  }

  const speak = (text: string) => {
    if (!('speechSynthesis' in window)) return
    window.speechSynthesis.cancel()
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(text))
  }

  const vs = journey ? VERDICT_STYLE[journey.verdict] : VERDICT_STYLE.STAY_ON_TRAIN

  return (
    <div className="min-h-screen bg-[#f8fafc] text-slate-900">
      <header className="sticky top-0 z-10 bg-white border-b border-slate-200">
        <div className="max-w-5xl mx-auto px-5 py-3.5 flex items-center justify-between gap-4">
          <div className="flex items-baseline gap-3">
            <span className="text-lg font-semibold tracking-tight text-slate-900">RouteMaster</span>
            <span className="text-xs text-slate-500 hidden sm:inline">Live connection &amp; bail-out planner</span>
          </div>
          <button
            onClick={startVoice}
            className={`text-xs font-medium px-3 py-1.5 rounded-lg border transition ${listening ? 'border-[#2563EB] bg-blue-50 text-[#2563EB]' : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'}`}
          >
            {listening ? 'Listening… tap to stop' : 'Voice query'}
          </button>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-5 py-6 space-y-5">
        {(voiceText || voiceBusy || voiceInfo) && (
          <div className="bg-white border border-slate-200 rounded-lg px-3.5 py-2.5 space-y-2 text-xs">
            {voiceText && (
              <div className="text-slate-600">
                <span className="font-medium text-slate-700">{listening ? 'Listening: ' : 'Heard: '}</span>
                “{voiceText}”{listening && <span className="text-slate-400"> …</span>}
              </div>
            )}
            {voiceBusy && <div className="text-slate-500">Understanding…</div>}
            {voiceInfo && !listening && (
              <div className="border-t border-slate-100 pt-2 space-y-2">
                {voiceInfo.corrected.trim() !== voiceText.trim() && (
                  <div className="text-slate-700">
                    <span className="font-medium">Corrected: </span>“{voiceInfo.corrected}”
                  </div>
                )}
                <div className="flex flex-wrap gap-1.5">
                  {voiceInfo.chips.map(c => (
                    <span key={c.label} className="px-2 py-1 rounded-md bg-slate-50 border border-slate-200 text-slate-700">
                      <span className="text-slate-500">{c.label}: </span>
                      <span className="font-medium">{c.value}</span>
                      {c.note && <span className="text-slate-400"> ({c.note})</span>}
                    </span>
                  ))}
                </div>
                {voiceInfo.fuzzy.map(f => (
                  <div key={f.heard} className="text-slate-500">“{f.heard}” was read as {f.matched}.</div>
                ))}
                <div className="flex flex-wrap items-center gap-3">
                  <span className="text-slate-500">Checked with these details. If something is wrong, fix that box and check again.</span>
                  <button
                    type="button"
                    onClick={() => runCheck()}
                    disabled={loading}
                    className="h-8 px-4 text-xs font-medium text-white bg-[#2563EB] hover:bg-blue-700 disabled:opacity-60 rounded-lg"
                  >
                    {loading ? 'Tracking...' : 'Check again'}
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        <section className="bg-white border border-slate-200 rounded-xl p-5 shadow-xs space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3.5">
            <TrainPicker label="Current train" value={leg1} placeholder="Train no. or name (e.g. 12301)" onChange={setLeg1} />
            <div className="flex flex-col gap-1">
              <label className="text-xs font-medium text-slate-600">Start date (optional)</label>
              <input
                type="date"
                value={leg1Date}
                onChange={e => setLeg1Date(e.target.value)}
                title="Train start date (leave blank for latest live run)"
                className="w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm text-slate-900 focus:border-slate-400 focus:outline-none"
              />
            </div>
            <StationPicker label="Change station" value={junction} onSelect={setJunction} />
            <StationPicker label="Destination" value={dest} onSelect={setDest} />
            <TrainPicker label="Connecting train (optional)" value={leg2} placeholder="Leave blank to suggest" onChange={setLeg2} />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
            <div className="flex flex-wrap items-center gap-3">
              <button type="button" onClick={useGps} className="text-xs font-medium text-slate-700 border border-slate-300 bg-white hover:bg-slate-50 px-3 py-1.5 rounded-lg">
                {gps ? 'GPS attached' : 'Use my GPS'}
              </button>
              {gpsStatus && <span className="text-xs text-slate-500">{gpsStatus}</span>}
              <button type="button" onClick={() => setShowPnr(v => !v)} className="text-xs text-slate-500 hover:text-slate-800 underline">
                Have a PNR?
              </button>
            </div>
            <div className="flex items-center gap-2">
              {journey && (
                <button type="button" onClick={() => runCheck(undefined, true)} disabled={loading} className="h-9 px-3 text-sm font-medium text-slate-700 bg-white border border-slate-300 hover:bg-slate-50 rounded-lg">
                  Refresh live
                </button>
              )}
              <button type="button" onClick={() => runCheck()} disabled={loading} className="h-9 px-5 text-sm font-medium text-white bg-[#2563EB] hover:bg-blue-700 disabled:opacity-60 rounded-lg">
                {loading ? 'Tracking...' : 'Check live route'}
              </button>
            </div>
          </div>

          {showPnr && (
            <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-100">
              <input value={pnr} onChange={e => setPnr(e.target.value)} placeholder="10-digit PNR" className="h-9 px-3 text-sm border border-slate-300 rounded-lg w-52" />
              <button type="button" onClick={checkPnr} className="h-9 px-3 text-sm font-medium border border-slate-300 rounded-lg hover:bg-slate-50">Lookup</button>
              {pnrNote && <span className="text-xs text-slate-500">{pnrNote}</span>}
            </div>
          )}

          {error && <div className="text-sm text-red-700 bg-red-50 border border-red-200 rounded-lg px-3.5 py-2">{error}</div>}
        </section>

        {journey && (
          <>
            <section className={`bg-white border border-slate-200 border-l-4 ${vs.border} rounded-xl p-5 shadow-xs space-y-3`}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`text-xs font-medium px-2.5 py-0.5 rounded-full border ${vs.badge}`}>{journey.risk_label}</span>
                  {(journey.leg1.ml_extra_min ?? 0) > 0 && (
                    <span className="text-xs font-medium px-2.5 py-0.5 rounded-full border bg-amber-50 text-amber-700 border-amber-200">
                      +{journey.leg1.ml_extra_min}m ML (live {journey.leg1.live_eta_fmt})
                    </span>
                  )}
                  <span className="text-xs text-slate-500">
                    {journey.leg1.is_live
                      ? `Live · near ${journey.leg1.current_station_name} · ${journey.leg1.delay_min > 0 ? `${journey.leg1.delay_min}m late` : 'on time'} · updated ${journey.leg1.last_updated_fmt}`
                      : 'Not live right now · using timetable + weather estimate'}
                  </span>
                </div>
                <button onClick={() => speak(journey.spoken_summary)} className="text-xs font-medium text-[#2563EB] hover:underline">
                  Read aloud
                </button>
              </div>
              <h2 className="text-lg font-semibold text-slate-900">{journey.headline}</h2>
              <p className="text-sm text-slate-600">{journey.summary}</p>
              <ol className="list-decimal list-inside space-y-1.5 text-sm text-slate-800">
                {journey.steps.map((s, i) => <li key={i}>{s}</li>)}
              </ol>
            </section>

            <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3.5">
              <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs">
                <div className="text-xs font-medium text-slate-500">ETA at {journey.leg1.stops[journey.leg1.stops.length - 1]?.name}</div>
                <div className="mt-1 text-xl font-semibold tabular-nums">{journey.leg1.eta_window}</div>
                <div className="mt-1 text-xs text-slate-600">
                  {journey.leg1.distance_to_junction_km !== null ? `${journey.leg1.distance_to_junction_km} km left · ` : ''}speed + weather model
                </div>
              </div>

              <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs">
                <div className="text-xs font-medium text-slate-500">Platform transfer</div>
                <div className="mt-1 text-xl font-semibold tabular-nums">
                  {journey.transfer ? `P${journey.transfer.arr_platform} → P${journey.transfer.dep_platform}` : '—'}
                </div>
                <div className="mt-1 text-xs text-slate-600">
                  {journey.transfer
                    ? `${journey.transfer.catch_prob_pct !== undefined ? `${journey.transfer.catch_prob_pct}% catch chance · ` : ''}${journey.transfer.same_platform ? 'Same platform' : `${journey.transfer.required_transfer_min}m buffer`}`
                    : 'Pick a connecting train'}
                </div>
              </div>

              <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs">
                <div className="text-xs font-medium text-slate-500">Estimated road fare</div>
                <div className="mt-1 text-base font-semibold text-slate-900 tabular-nums">
                  {(journey.best_bailout?.fares || journey.direct_road?.fares)
                    ? `Bus ${(journey.best_bailout?.fares || journey.direct_road?.fares)!.bus_label}`
                    : 'Check options'}
                </div>
                <div className="mt-1 text-xs text-slate-600 tabular-nums">
                  {(journey.best_bailout?.fares || journey.direct_road?.fares)
                    ? `Taxi ${(journey.best_bailout?.fares || journey.direct_road?.fares)!.taxi_label}${journey.best_bailout ? '' : ' · direct'}`
                    : 'Based on highway distance'}
                </div>
              </div>

              <div className="bg-white border border-slate-200 rounded-xl p-4 shadow-xs">
                <div className="text-xs font-medium text-slate-500">Weather &amp; GPS</div>
                <div className="mt-1 text-sm font-semibold text-slate-900">
                  {journey.data_quality.fog_stops.length ? `Fog: ${journey.data_quality.fog_stops.slice(0, 2).join(', ')}` : 'Clear along route'}
                </div>
                <div className="mt-1 text-xs text-slate-600">
                  {journey.gps && journey.gps.dist_to_junction_km !== null
                    ? `You: ${journey.gps.dist_to_junction_km} km from change station`
                    : `Live feed age: ${journey.data_quality.staleness_min} min`}
                </div>
              </div>
            </section>

            <section className="bg-white border border-slate-200 rounded-xl shadow-xs overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-200 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h3 className="text-sm font-semibold text-slate-900">Available options</h3>
                  <p className="text-xs text-slate-500">Trains from {junction.name}, nearby earlier hubs, and short road backups</p>
                </div>
                <div className="flex flex-wrap items-center gap-2 text-xs">
                  <select value={sortBy} onChange={e => setSortBy(e.target.value as 'arrival' | 'departure' | 'ride')} className="h-8 px-2 border border-slate-300 rounded-lg bg-white text-slate-700">
                    <option value="arrival">Sort: Fastest arrival</option>
                    <option value="departure">Sort: Soonest departure</option>
                    <option value="ride">Sort: Shortest ride</option>
                  </select>
                  <select value={seatClass} onChange={e => setSeatClass(e.target.value)} className="h-8 px-2 border border-slate-300 rounded-lg bg-white">
                    {['SL', '3E', '3A', '2A', '1A', 'CC', '2S'].map(c => <option key={c} value={c}>{c}</option>)}
                  </select>
                  <select value={seatQuota} onChange={e => setSeatQuota(e.target.value)} className="h-8 px-2 border border-slate-300 rounded-lg bg-white">
                    <option value="GN">General (GN)</option>
                    <option value="TQ">Tatkal (TQ)</option>
                  </select>
                </div>
              </div>
              <div className="divide-y divide-slate-100">
                {journey.options.length === 0 && (
                  <div className="px-5 py-4 text-sm text-slate-500">No upcoming connections found right now.</div>
                )}
                {(() => {
                  const sorted = [...journey.options].sort((a, b) => {
                    const aStay = a.platform === 'Stay onboard' ? 0 : 1
                    const bStay = b.platform === 'Stay onboard' ? 0 : 1
                    if (aStay !== bStay) return aStay - bStay
                    if (a.can_make !== b.can_make) return a.can_make ? -1 : 1
                    if (sortBy === 'departure') return (a.dep_ts ?? 9e12) - (b.dep_ts ?? 9e12)
                    if (sortBy === 'ride') {
                      const aToday = a.same_day !== false
                      const bToday = b.same_day !== false
                      if (aToday !== bToday) {
                        const aArr = a.arr_ts ?? 9e12
                        const bArr = b.arr_ts ?? 9e12
                        if (aArr !== bArr) return aArr - bArr
                        return aToday ? -1 : 1
                      }
                      const rDiff = (a.ride_min ?? 9e9) - (b.ride_min ?? 9e9)
                      if (rDiff !== 0) return rDiff
                      return (a.arr_ts ?? 9e12) - (b.arr_ts ?? 9e12)
                    }
                    return (a.total_min ?? 9e9) - (b.total_min ?? 9e9)
                  })
                  return (showAllOpts ? sorted : sorted.slice(0, 3)).map(opt => (
                  <div key={opt.serial} className="px-5 py-3.5 flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-start gap-3">
                      <span className="text-xs font-semibold text-slate-500 tabular-nums w-5 pt-0.5">{opt.serial}.</span>
                      <div>
                        <div className="flex flex-wrap items-center gap-2">
                          <span className={`text-[11px] font-medium px-2 py-0.5 rounded border ${opt.mode === 'TRAIN' ? 'bg-blue-50 text-[#2563EB] border-blue-200' : opt.mode === 'BUS' ? 'bg-slate-50 text-slate-700 border-slate-200' : 'bg-amber-50 text-amber-700 border-amber-200'}`}>
                            {opt.mode}
                          </span>
                          <span className="text-sm font-medium text-slate-900">{opt.title}</span>
                          {opt.mode === 'TRAIN' && (opt.risk_level || opt.predicted_delay_min != null) && (
                            <span
                              title={opt.delay_model || 'fogchain_xgb_india_v2'}
                              className={`text-[11px] font-medium px-2 py-0.5 rounded-full border ${RISK_STYLE[opt.risk_level || 'LOW'] || RISK_STYLE.LOW}`}
                            >
                              {opt.risk_level ? opt.risk_level : 'ML'}{opt.predicted_delay_min != null ? ` · +${Math.round(opt.predicted_delay_min)}m pred` : ''}
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-slate-500 mt-0.5">{opt.subtitle}</div>
                        {opt.duration_label && (
                          <div className="text-[11px] font-medium text-slate-600 mt-1">{opt.duration_label}</div>
                        )}
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-4 text-right">
                      <div>
                        <div className="text-sm font-medium text-slate-900 tabular-nums">{opt.time_label}</div>
                        <div className="text-xs text-slate-500">{opt.platform} · {opt.fare}</div>
                      </div>
                      <span className={`text-xs font-medium px-2 py-0.5 rounded-full border ${opt.can_make ? 'bg-emerald-50 text-emerald-700 border-emerald-200' : 'bg-red-50 text-red-700 border-red-200'}`}>
                        {opt.status}
                      </span>
                      {opt.mode === 'TRAIN' && opt.train_number && opt.from_code && opt.to_code && opt.dep_date && (() => {
                        const k = seatKey(opt)
                        const sr = seatMap[k]
                        return (
                          <div className="flex items-center gap-2">
                            <button onClick={() => checkSeats(opt)} disabled={seatBusy[k]} className="text-xs font-medium px-2.5 py-1 rounded border border-slate-300 hover:bg-slate-50 disabled:opacity-50">
                              {seatBusy[k] ? 'Checking...' : 'Check seats'}
                            </button>
                            {sr && (sr.ok ? (
                              <span className="text-xs font-medium text-emerald-700">{sr.status_label}{sr.fare_inr ? ` · ₹${sr.fare_inr}` : ''}</span>
                            ) : (
                              <a href={sr.fallback_url || 'https://www.irctc.co.in'} target="_blank" rel="noreferrer" className="text-xs text-amber-700 underline" title={sr.error}>
                                Check IRCTC
                              </a>
                            ))}
                          </div>
                        )
                      })()}
                      {opt.mode === 'TRAIN' && opt.train_number && opt.train_number !== journey.leg1.number && (!opt.from_code || opt.from_code === junction.code) && (
                        <button onClick={() => runCheck(opt.train_number)} className="text-xs font-medium text-[#2563EB] hover:underline">
                          Compare
                        </button>
                      )}
                    </div>
                  </div>
                ))
                })()}
              </div>
              {journey.options.length > 3 && (
                <div className="px-5 py-2.5 border-t border-slate-100 bg-slate-50/50 text-center">
                  <button
                    type="button"
                    onClick={() => setShowAllOpts(v => !v)}
                    className="text-xs font-medium text-[#2563EB] hover:underline"
                  >
                    {showAllOpts ? 'Show top 3 only' : `Show all ${journey.options.length} options`}
                  </button>
                </div>
              )}
            </section>

            <section className="bg-white border border-slate-200 rounded-xl shadow-xs overflow-hidden">
              <div className="px-5 py-3.5 border-b border-slate-200">
                <h3 className="text-sm font-semibold text-slate-900">{journey.leg1.number} · {journey.leg1.name}</h3>
                <p className="text-xs text-slate-500">Remaining stops up to {junction.name} with speed/weather ETA and platforms</p>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-sm text-left">
                  <thead className="bg-slate-50 text-xs text-slate-500 border-b border-slate-200">
                    <tr>
                      <th className="px-5 py-2 font-medium">Station</th>
                      <th className="px-3 py-2 font-medium">Distance</th>
                      <th className="px-3 py-2 font-medium">Est. Arrival</th>
                      <th className="px-3 py-2 font-medium">Platform</th>
                      <th className="px-5 py-2 font-medium">Weather</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {journey.leg1.stops.map(s => (
                      <tr key={s.code}>
                        <td className="px-5 py-2.5 font-medium text-slate-900">{s.name}</td>
                        <td className="px-3 py-2.5 tabular-nums text-slate-600">{s.dist_from_now_km} km</td>
                        <td className="px-3 py-2.5 tabular-nums text-slate-900">
                          {s.eta_fmt} <span className="text-xs text-slate-400">(sch {s.sched_arr_fmt})</span>
                        </td>
                        <td className="px-3 py-2.5 tabular-nums text-slate-800">{s.platform !== 'TBD' ? `Platform ${s.platform}` : 'TBD'}</td>
                        <td className="px-5 py-2.5">
                          <span className={`text-xs px-2 py-0.5 rounded-full border ${s.weather.foggy ? 'bg-amber-50 text-amber-700 border-amber-200' : 'bg-slate-50 text-slate-600 border-slate-200'}`}>
                            {s.weather.temp_c !== null ? `${s.weather.temp_c}°C` : '--'} · {s.weather.visibility_m !== null ? `${s.weather.visibility_m}m` : s.weather.label}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          </>
        )}

        <footer className="text-xs text-slate-500 pb-6">
          Live positions &amp; boards: RailRadar. Weather &amp; visibility: Open-Meteo. Road times: OSRM. Bus &amp; taxi fares are distance-based estimates.
        </footer>
      </main>
    </div>
  )
}
