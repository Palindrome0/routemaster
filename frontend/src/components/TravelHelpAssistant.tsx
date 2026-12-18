import { useEffect, useRef, useState, type ReactNode } from 'react'

interface Citation {
  section: string
}

interface AgentResponse {
  answer: string
  citations: Citation[]
  hasLiveRoute: boolean
  question: string
}

interface Props {
  apiBase: string
  context: {
    leg1_train?: string
    leg2_train?: string
    junction?: string
    junction_name?: string
    destination?: string
    leg1_date?: string
  }
}

const DEFAULT_PROMPTS = [
  'Missed my connection — can I get a refund?',
  'Can I stay on the same train past my stop?',
  'What time does Tatkal open?',
  'What happens during dense fog?',
  'Should I take a bus or taxi instead?',
  'How much time to change platforms?',
]

function renderBold(line: string): ReactNode[] {
  return line.split(/(\*\*[^*]+\*\*)/g).map((p, i) =>
    p.startsWith('**') && p.endsWith('**') ? (
      <strong key={i} className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">{p.slice(2, -2)}</strong>
    ) : (
      <span key={i}>{p}</span>
    )
  )
}

function cleanText(raw: string): string {
  return (raw || '').replace(/^Policy\s*\([^)]*\):\s*/gim, '').replace(/\n{3,}/g, '\n\n').trim()
}

export function TravelHelpAssistant({ apiBase, context }: Props) {
  const [question, setQuestion] = useState('')
  const [loading, setLoading] = useState(false)
  const [listening, setListening] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<AgentResponse | null>(null)
  const [speaking, setSpeaking] = useState(false)
  const [copied, setCopied] = useState(false)
  const recRef = useRef<any>(null)
  const askRef = useRef<(preset?: string) => void>(() => {})

  useEffect(() => {
    return () => {
      try {
        recRef.current?.stop()
      } catch {
      }
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) window.speechSynthesis.cancel()
    }
  }, [])

  const quickPrompts = [
    ...(context.junction ? [`Will fog delay my train near ${context.junction_name || context.junction}?`] : []),
    ...DEFAULT_PROMPTS,
  ].slice(0, 6)

  const ask = async (preset?: string) => {
    const q = (preset ?? question).trim()
    if (!q) return
    if (preset) setQuestion(preset)
    setLoading(true)
    setError(null)
    setCopied(false)
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel()
      setSpeaking(false)
    }
    try {
      const r = await fetch(`${apiBase}/agent-query`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          query: q,
          context: {
            leg1_train: context.leg1_train || undefined,
            leg2_train: context.leg2_train || undefined,
            junction: context.junction || undefined,
            destination: context.destination || undefined,
            leg1_date: context.leg1_date || undefined,
            station_code: context.junction || undefined,
          },
        }),
      })
      const d = await r.json()
      if (!r.ok) {
        setError('Could not get an answer right now. Please try again.')
        return
      }
      const tools: string[] = Array.isArray(d.tools_used) ? d.tools_used : []
      setResult({
        question: q,
        answer: cleanText(d.answer || ''),
        citations: Array.isArray(d.citations) ? d.citations : [],
        hasLiveRoute: tools.includes('evaluate_journey') || tools.includes('predict_delay_distribution'),
      })
    } catch {
      setError('Could not reach the help desk. Check your connection and try again.')
    } finally {
      setLoading(false)
    }
  }

  askRef.current = ask

  const toggleVoice = () => {
    const SpeechRec = (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition
    if (!SpeechRec) {
      setError('Voice input works best in Chrome, Edge, or Safari.')
      return
    }
    if (listening && recRef.current) {
      recRef.current.stop()
      setListening(false)
      return
    }
    setError(null)
    const rec = new SpeechRec()
    rec.lang = 'en-IN'
    rec.interimResults = true
    rec.continuous = false
    rec.onresult = (ev: any) => {
      let text = ''
      let isFinal = false
      for (let i = 0; i < ev.results.length; i++) {
        text += ev.results[i][0].transcript
        if (ev.results[i].isFinal) isFinal = true
      }
      const clean = text.trim()
      setQuestion(clean)
      if (isFinal && clean) {
        setListening(false)
        rec.stop()
        askRef.current(clean)
      }
    }
    rec.onerror = () => {
      setListening(false)
      setError('Could not hear you. Check mic permission and try again.')
    }
    rec.onend = () => setListening(false)
    recRef.current = rec
    setListening(true)
    rec.start()
  }

  const toggleSpeak = () => {
    if (!result || typeof window === 'undefined' || !('speechSynthesis' in window)) return
    if (speaking) {
      window.speechSynthesis.cancel()
      setSpeaking(false)
      return
    }
    const utter = new SpeechSynthesisUtterance(result.answer.replace(/\*\*/g, ''))
    utter.lang = 'en-IN'
    utter.onend = () => setSpeaking(false)
    utter.onerror = () => setSpeaking(false)
    setSpeaking(true)
    window.speechSynthesis.speak(utter)
  }

  const copyAnswer = async () => {
    if (!result) return
    try {
      await navigator.clipboard.writeText(result.answer.replace(/\*\*/g, ''))
      setCopied(true)
      window.setTimeout(() => setCopied(false), 1800)
    } catch {
    }
  }

  return (
    <section id="travel-help" className="rm-card bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] rounded-2xl overflow-hidden">
      <div className="px-5 py-3.5 border-b border-[#dbeafe] dark:border-[#21262d] bg-[#f4f8fe] dark:bg-[#161b22]">
        <h2 className="text-sm font-semibold text-[#0f172a] dark:text-[#e6edf3]">Travel Help &amp; Railway Rules</h2>
        <p className="text-xs text-[#526580] dark:text-[#8b949e] mt-0.5">
          Missed a train or stuck in fog? Ask about refunds, Tatkal, or what to do next.
        </p>
      </div>

      <div className="p-5 space-y-3.5">
        <div className="flex items-center gap-2.5">
          <div className="relative flex-1">
            <input
              value={question}
              onChange={e => setQuestion(e.target.value)}
              onKeyDown={e => {
                if (e.key === 'Enter') ask()
              }}
              placeholder={listening ? 'Listening… speak your question' : 'Type or tap the mic — e.g. Train is 2 hrs late, refund?'}
              className={`w-full h-11 pl-4 pr-12 text-sm bg-[#f4f8fe] dark:bg-[#0d1117] border rounded-xl text-[#0f172a] dark:text-[#e6edf3] placeholder:text-[#64748b] dark:placeholder:text-[#6e7681] focus:outline-none ${
                listening
                  ? 'border-[#cf222e] dark:border-[#f85149] ring-2 ring-[#f85149]/25'
                  : 'border-[#cfe0f5] dark:border-[#30363d] focus:border-[#2563eb] dark:focus:border-[#3b82f6]'
              }`}
            />
            <button
              type="button"
              onClick={toggleVoice}
              title={listening ? 'Stop listening' : 'Ask by voice'}
              className={`absolute right-1.5 top-1.5 h-8 w-8 rounded-full flex items-center justify-center cursor-pointer ${
                listening
                  ? 'bg-[#cf222e] dark:bg-[#f85149] text-white animate-pulse'
                  : 'bg-white dark:bg-[#21262d] border border-[#cfe0f5] dark:border-[#30363d] text-[#2563eb] dark:text-[#60a5fa] hover:bg-[#dbeafe] dark:hover:bg-[#30363d]'
              }`}
            >
              <svg viewBox="0 0 24 24" className="w-4 h-4" fill="none" stroke="currentColor" strokeWidth="2">
                <rect x="9" y="3" width="6" height="11" rx="3" />
                <path d="M5 10a7 7 0 0 0 14 0M12 17v4m-4 0h8" strokeLinecap="round" />
              </svg>
            </button>
          </div>
          <button
            type="button"
            onClick={() => ask()}
            disabled={loading || !question.trim()}
            className="h-11 px-5 text-sm font-medium text-white bg-[#2563eb] hover:bg-[#1d4ed8] disabled:opacity-45 rounded-xl shrink-0 cursor-pointer"
          >
            {loading ? 'Checking…' : 'Ask'}
          </button>
        </div>

        <div className="flex flex-wrap gap-2">
          {quickPrompts.map(prompt => (
            <button
              key={prompt}
              type="button"
              onClick={() => ask(prompt)}
              className="text-xs font-medium px-3 py-1.5 rounded-full bg-[#f4f8fe] dark:bg-[#21262d] border border-[#cfe0f5] dark:border-[#30363d] text-[#1e3a8a] dark:text-[#c9d1d9] hover:bg-[#dbeafe] dark:hover:bg-[#30363d] text-left cursor-pointer"
            >
              {prompt}
            </button>
          ))}
        </div>

        {error && (
          <div className="rm-fade-in text-sm text-[#cf222e] dark:text-[#f85149] bg-[#ffebe9]/70 dark:bg-[#f85149]/15 border border-[#ffcecb] dark:border-[#f85149]/40 rounded-xl px-4 py-2.5">
            {error}
          </div>
        )}

        {!loading && result && (
          <div className="rm-fade-in bg-[#f4f8fe] dark:bg-[#0d1117] border border-[#cfe0f5] dark:border-[#30363d] rounded-xl p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-xs">
                <span className="font-semibold text-[#0f172a] dark:text-[#e6edf3]">Here’s what to know</span>
                {result.hasLiveRoute && (
                  <span className="px-2.5 py-0.5 rounded-full bg-[#dbeafe] dark:bg-[#2563eb]/20 text-[#1d4ed8] dark:text-[#60a5fa] border border-[#bfdbfe] dark:border-[#3b82f6]/40 text-[11px] font-medium">
                    Checked with your route
                  </span>
                )}
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  onClick={toggleSpeak}
                  className="text-xs font-medium px-3 py-1 rounded-lg bg-white dark:bg-[#21262d] border border-[#cfe0f5] dark:border-[#30363d] text-[#1e3a8a] dark:text-[#c9d1d9] hover:bg-[#dbeafe]/60 dark:hover:bg-[#30363d] cursor-pointer"
                >
                  {speaking ? 'Stop' : 'Listen'}
                </button>
                <button
                  type="button"
                  onClick={copyAnswer}
                  className="text-xs font-medium px-3 py-1 rounded-lg bg-white dark:bg-[#21262d] border border-[#cfe0f5] dark:border-[#30363d] text-[#1e3a8a] dark:text-[#c9d1d9] hover:bg-[#dbeafe]/60 dark:hover:bg-[#30363d] cursor-pointer"
                >
                  {copied ? 'Copied' : 'Copy'}
                </button>
              </div>
            </div>

            <div className="space-y-2 text-sm leading-relaxed text-[#334155] dark:text-[#c9d1d9]">
              {result.answer.split(/\n\n+/).map((para, idx) => (
                <p key={idx}>{renderBold(para)}</p>
              ))}
            </div>

            {result.citations.length > 0 && (
              <div className="pt-2.5 border-t border-[#dbeafe] dark:border-[#21262d] flex flex-wrap gap-1.5">
                {result.citations.map(c => (
                  <span key={c.section} className="text-[11px] px-2.5 py-0.5 rounded-full bg-white dark:bg-[#161b22] border border-[#cfe0f5] dark:border-[#30363d] text-[#526580] dark:text-[#8b949e]">
                    {c.section}
                  </span>
                ))}
              </div>
            )}

            <p className="text-[11px] text-[#64748b] dark:text-[#6e7681]">
              General guidance — confirm final refunds, TDR deadlines, or extensions with the TTE or IRCTC.
            </p>
          </div>
        )}
      </div>
    </section>
  )
}
