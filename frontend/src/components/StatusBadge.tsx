import { useEffect, useState } from 'react'

interface Health {
  ok: boolean
  text: string
}

export function StatusBadge() {
  const [health, setHealth] = useState<Health | null>(null)

  useEffect(() => {
    let alive = true

    const check = async () => {
      try {
        const res = await fetch('/healthz')
        const data = await res.json()
        if (!alive) return
        if (data.ollama !== 'ok') {
          setHealth({ ok: false, text: 'Ollama 不可达' })
        } else if (!data.model_present) {
          setHealth({ ok: false, text: '模型未就绪' })
        } else {
          setHealth({ ok: true, text: `服务正常 · ${data.model}` })
        }
      } catch {
        if (alive) setHealth({ ok: false, text: '服务不可达' })
      }
    }

    void check()
    const timer = setInterval(check, 30000)
    return () => {
      alive = false
      clearInterval(timer)
    }
  }, [])

  const color = health === null ? 'bg-slate-500' : health.ok ? 'bg-emerald-500' : 'bg-amber-500'

  return (
    <span className="inline-flex items-center gap-2 rounded-full border border-slate-700 bg-slate-900 px-3 py-1 text-xs text-slate-300">
      <span className={`h-2 w-2 rounded-full ${color}`} />
      {health?.text ?? '检测中…'}
    </span>
  )
}
