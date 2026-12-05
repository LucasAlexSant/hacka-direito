import { type ReactNode } from 'react'
import { phaseLabel } from '../../lib/catalog'
import type { Run, Situation } from '../../lib/types'
import { businessDays, cn, day, type Row } from '../../lib/utils'
import { Button } from '../../components/ui'

/** Faixa do topo da sala: fase, próximo prazo, último andamento e teses. Só mostra o que o servidor calculou
 * (`item.situation`); cada célula leva à seção que resolve o assunto. */
export function SituationStrip({item, run, busy, go, edit}: {item: Row; run: Run; busy: boolean; go: (tab: string) => void;
  edit: (section?: string) => void}) {
  const situation: Situation = item.situation || {phase: null, phase_hint: null, next_task: null, last_event: null,
    theses: null, proposals: {tasks: 0, arguments: 0}}
  const base = '/processes/' + encodeURIComponent(item.id)
  const next = situation.next_task
  const hint = situation.phase_hint
  const theses = situation.theses
  const total = theses ? theses.favor + theses.contra + theses.sem_resposta + theses.em_disputa : 0
  const last = situation.last_event

  const nextNote = !next ? '' : next.overdue ? `vencido há ${businessDays(next.business_days)}`
    : next.business_days === 0 ? 'vence hoje'
      : `vence ${day(next.due)} · em ${businessDays(next.business_days)}`
  const nextTone = next?.overdue ? 'text-danger' : next?.soon ? 'text-warn' : 'text-mute'

  return <div className="grid grid-cols-2 border-t border-line md:grid-cols-4">
    <Cell label="Fase" onOpen={() => edit('caso')} value={situation.phase ? phaseLabel(situation.phase) : 'Não informada'}
      note={hint ? `Sugerido: ${phaseLabel(hint.phase)} · ${hint.reason}` : situation.phase ? undefined : 'Complete a ficha'}
      action={hint ? <Button size="sm" variant="secondary" disabled={busy}
        onClick={() => run(base, {profile: {phase: hint.phase}}, 'Fase da sala', 'PATCH')}>Usar</Button> : undefined}/>
    <Cell label="Próximo prazo" onOpen={() => go('prazos')}
      value={next ? next.title : 'Nenhum prazo aberto'}
      note={nextNote} noteClass={nextTone}
      action={!next ? <Button size="sm" variant="secondary" onClick={() => go('prazos')}>Cadastrar</Button> : undefined}
      valueClass={next?.overdue ? 'text-danger' : undefined}/>
    <Cell label="Último andamento" onOpen={() => go('andamento')}
      value={last ? day(last.date) : 'Sem andamento'}
      note={last ? `${last.text} · ${last.source === 'datajud' ? 'DataJud' : 'peça'}` : 'Anexe peças ou sincronize com o DataJud.'}/>
    <Cell label="Teses" onOpen={() => go('teses')}
      value={theses ? `${theses.favor} a favor · ${theses.contra} contra` : 'Defina o cliente'}
      note={theses ? (theses.sem_resposta > 0 ? `${theses.sem_resposta} sem resposta` : total ? 'todas com resposta' : 'nenhuma tese ainda')
        : 'Sem cliente definido, não há lado a favor'}
      noteClass={theses && theses.sem_resposta > 0 ? 'font-medium text-warn' : undefined}/>
  </div>
}

function Cell({label, value, note, noteClass, valueClass, action, onOpen}: {label: string; value: string; note?: string;
  noteClass?: string; valueClass?: string; action?: ReactNode; onOpen: () => void}) {
  return <div className="flex min-w-0 flex-col border-line first:border-l-0 md:border-l">
    <button type="button" onClick={onOpen} className="group flex min-w-0 flex-1 flex-col gap-1.5 px-4 py-3.5 text-left transition-colors hover:bg-sunk/60 md:px-5">
      <span className="text-xs font-medium text-mute">{label}</span>
      <span className={cn('line-clamp-2 font-semibold leading-snug break-words text-ink', valueClass)}>{value}</span>
      {note && <span className={cn('line-clamp-2 text-xs leading-relaxed text-mute', noteClass)}>{note}</span>}
    </button>
    {action && <div className="px-4 pb-3 md:px-5">{action}</div>}
  </div>
}
