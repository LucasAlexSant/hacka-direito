import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import { cn } from '../../lib/utils'
import type { Argument, HearingDossier, HearingThesis, Side, Tone } from '../../lib/types'
import { Badge, Button, Hint, Notice, SectionTitle, Skeleton } from '../../components/ui'

/** Teses do cliente por simulação (`docs/specs/simulador-audiencia.md`, seção 3.1). */
export const MAX_THESES = 5
const strongWeakness = ['norma_problema', 'impugnada', 'rejeitada', 'sem_rebate']
const weaknessTone = (code: string): Tone => strongWeakness.includes(code) ? 'red' : 'amber'

/** Simulador de audiência, fase 1 (spec seção 6, itens 1 e 2): escolha de até 5 teses do cliente e preparação sem IA.
 * A preparação traz as peças que faltam, os pontos fracos de cada tese e as teses da parte contrária ligadas a ela. */
export function HearingPanel({processId, client, theses, edit}: {processId: string; client: Side | null; theses: Argument[];
  edit: (section?: string) => void}) {
  const [picked, setPicked] = useState<string[]>([])
  const [dossier, setDossier] = useState<HearingDossier | null>(null)
  const [error, setError] = useState('')
  // Só vale o que ainda está no quadro: tese apagada ou desconfirmada sai da simulação.
  const ids = picked.filter(id => theses.some(t => t.id === id))
  const key = ids.join(',')

  useEffect(() => {
    let alive = true
    setError('')
    setDossier(null)
    if (key) api('/processes/' + encodeURIComponent(processId) + '/hearing/prep', {theses: key.split(',')})
      .then((data: HearingDossier) => {if (alive) setDossier(data)})
      .catch((e: Error) => {if (alive) setError(e.message)})
    return () => {alive = false}
  }, [processId, key])

  if (!client) return <Notice tone="warn" action={<Button size="sm" variant="primary" onClick={() => edit()}>Completar ficha</Button>}>
    Defina o lado do cliente para simular a audiência.
  </Notice>

  const full = ids.length >= MAX_THESES
  return <div className="space-y-6">
    <section aria-label="Escolha das teses" className="space-y-3">
      <SectionTitle count={ids.length} hint={full ? `Limite de ${MAX_THESES} teses atingido.` : `Escolha até ${MAX_THESES} teses.`}>
        Teses do cliente · {client}</SectionTitle>
      {theses.length ? <ul className="grid gap-2 md:grid-cols-2">
        {theses.map(arg => {
          const on = ids.includes(arg.id)
          return <li key={arg.id}>
            <label className={cn('flex cursor-pointer items-start gap-3 rounded-xl p-3 ring-1 ring-inset transition-colors',
              on ? 'bg-brand-soft/40 ring-brand/30' : 'bg-paper ring-line', !on && full && 'opacity-60')}>
              <input type="checkbox" className="mt-1 size-4 shrink-0 accent-brand" checked={on} disabled={!on && full}
                onChange={() => setPicked(current => current.includes(arg.id) ? current.filter(id => id !== arg.id)
                  : [...current, arg.id])}/>
              <span className="min-w-0 space-y-1.5">
                <span className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-[11px] text-mute">{arg.id}</span><Badge tone="muted">{arg.kind}</Badge>
                </span>
                <span className="block text-sm leading-relaxed text-ink">{arg.text}</span>
              </span>
            </label>
          </li>
        })}
      </ul> : <Hint>Nenhuma tese confirmada do cliente. Confirme uma tese no Quadro para testá-la.</Hint>}
    </section>

    <section aria-label="Preparação da audiência" aria-live="polite" className="space-y-4">
      {!ids.length ? <Hint>Escolha de 1 a {MAX_THESES} teses para ver os pontos fracos.</Hint>
        : error ? <Notice tone="danger" role="alert">{error}</Notice>
        : !dossier ? <div role="status" aria-label="Carregando preparação" className="space-y-3">
          <Skeleton className="h-16 rounded-xl"/><Skeleton className="h-32 rounded-xl"/></div>
        : <Preparation dossier={dossier}/>}
    </section>
  </div>
}

function Preparation({dossier}: {dossier: HearingDossier}) {
  return <>
    {dossier.missing.length > 0 && <Notice tone="warn" title="Peças que faltam">
      <ul className="flex flex-wrap gap-1.5">{dossier.missing.map(name => <li key={name}>
        <Badge tone="amber">Sem {name} nos autos</Badge></li>)}</ul>
    </Notice>}
    <div className="grid items-start gap-4 md:grid-cols-2">
      {dossier.theses.map(thesis => <ThesisCheck key={thesis.id} thesis={thesis} dossier={dossier}/>)}
    </div>
  </>
}

function ThesisCheck({thesis, dossier}: {thesis: HearingThesis; dossier: HearingDossier}) {
  const weak = dossier.weaknesses[thesis.id] ?? []
  // `rebuts` do oponente aponta para esta tese (ataque); `rebuts` desta tese aponta para o oponente (resposta).
  const attacks = dossier.opposing.filter(o => o.rebuts.includes(thesis.id))
  const answers = dossier.opposing.filter(o => thesis.rebuts.includes(o.id))
  return <article className="min-w-0 space-y-3 rounded-xl bg-paper p-4 shadow-card ring-1 ring-line">
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="font-mono text-[11px] text-mute">{thesis.id}</span><Badge tone="muted">{thesis.kind}</Badge>
    </div>
    <p className="text-sm leading-relaxed text-ink">{thesis.text}</p>
    {weak.length ? <ul className="space-y-2">{weak.map(w => <li key={w.code} className="space-y-1">
      <Badge tone={weaknessTone(w.code)}>{w.label}</Badge>
      <p className="text-xs leading-relaxed text-ink-2">{w.detail}</p>
    </li>)}</ul> : <Hint>Nenhum ponto fraco determinístico nesta tese.</Hint>}
    {(attacks.length > 0 || answers.length > 0) && <ul className="space-y-1 border-t border-line pt-3 text-xs text-ink-2">
      {attacks.map(o => <li key={o.id}><strong className="font-semibold">Rebate esta tese:</strong> {o.text}</li>)}
      {answers.map(o => <li key={o.id}><strong className="font-semibold">Esta tese rebate:</strong> {o.text}</li>)}
    </ul>}
  </article>
}
