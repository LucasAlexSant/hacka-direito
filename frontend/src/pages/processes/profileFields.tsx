import { useId, useState, type KeyboardEvent, type ReactNode } from 'react'
import { X } from 'lucide-react'
import { areas, phases, risks, roleLists } from '../../lib/catalog'
import { docError, maskDoc, maskMoney, type PartyDraft, type ProfileDraft } from '../../lib/profile'
import type { PartySide } from '../../lib/types'
import { cn, type Row } from '../../lib/utils'
import { Badge, Hint, Segmented, Select, fieldClass } from '../../components/ui'

/** Campos da ficha usados pelo assistente e pela gaveta "Editar ficha". Cada um mostra a origem e o erro preso a ele
 * (`aria-describedby`). Quem chama guarda o rascunho; estes componentes só mostram e avisam a mudança. */

/** Atributos de acessibilidade de um controle com mensagem (erro ou dica). */
export function described(id: string, error?: string, hint?: string) {
  const message = error || hint
  return {'aria-invalid': Boolean(error), ...(message ? {'aria-describedby': id + '-msg'} : {})}
}

export function FieldShell({id, label, tag, hint, error, className, children}: {id: string; label: ReactNode; tag?: ReactNode;
  hint?: ReactNode; error?: string; className?: string; children: ReactNode}) {
  return <div className={cn('grid content-start gap-1.5', className)}>
    <div className="flex flex-wrap items-center gap-2">
      <label htmlFor={id} className="text-sm font-medium text-ink-2">{label}</label>{tag}
    </div>
    {children}
    {(error || hint) && <p id={id + '-msg'} className={cn('text-xs leading-relaxed', error ? 'font-medium text-danger' : 'text-mute')}>
      {error || hint}</p>}
  </div>
}

const datajudTag = (on: boolean | undefined) => on ? <Badge tone="brand">DataJud</Badge> : null

/** Processo: classe, vara, data de distribuição, assuntos e segredo de justiça. */
export function ProcessFields({draft, set, today, errors, id}: {draft: ProfileDraft; set: (patch: Partial<ProfileDraft>) => void;
  today: string; errors: Record<string, string>; id: string}) {
  return <div className="grid gap-5 sm:grid-cols-2">
    <FieldShell id={id + '-classe'} label="Classe" tag={datajudTag(draft.datajud.classe)} error={errors.classe} className="sm:col-span-2">
      <input id={id + '-classe'} value={draft.classe} maxLength={120} onChange={e => set({classe: e.target.value})}
        className={fieldClass} {...described(id + '-classe', errors.classe)}/>
    </FieldShell>
    <FieldShell id={id + '-vara'} label="Vara ou órgão julgador" tag={datajudTag(draft.datajud.courtUnit)} error={errors.courtUnit}
      className="sm:col-span-2">
      <input id={id + '-vara'} value={draft.courtUnit} maxLength={160} placeholder="Ex.: 2ª Vara Empresarial de São Paulo"
        onChange={e => set({courtUnit: e.target.value})} className={fieldClass} {...described(id + '-vara', errors.courtUnit)}/>
    </FieldShell>
    <FieldShell id={id + '-filed'} label="Data de distribuição" tag={datajudTag(draft.datajud.filed)} error={errors.filed}>
      <input id={id + '-filed'} type="date" value={draft.filed} max={today || undefined} onChange={e => set({filed: e.target.value})}
        className={fieldClass} {...described(id + '-filed', errors.filed)}/>
    </FieldShell>
    <FieldShell id={id + '-subjects'} label="Assuntos" tag={datajudTag(draft.datajud.subjects)} error={errors.subjects}
      hint={draft.subjects.length >= 10 ? 'Limite de 10 assuntos.' : 'Digite e tecle Enter para adicionar.'}>
      <SubjectsInput id={id + '-subjects'} value={draft.subjects} onChange={subjects => set({subjects})}
        error={errors.subjects} hint={draft.subjects.length >= 10 ? 'Limite de 10 assuntos.' : 'Digite e tecle Enter para adicionar.'}/>
    </FieldShell>
    <label className="flex items-start gap-3 text-sm font-medium text-ink-2 sm:col-span-2">
      <input type="checkbox" checked={draft.secret} onChange={e => set({secret: e.target.checked})} className="mt-0.5 size-4 accent-brand"/>
      <span>Segredo de justiça<span className="mt-0.5 block text-xs font-normal text-mute">
        Com segredo de justiça, só o modelo local recebe o conteúdo da sala.</span></span>
    </label>
  </div>
}

function SubjectsInput({id, value, onChange, error, hint}: {id: string; value: string[]; onChange: (next: string[]) => void;
  error?: string; hint: string}) {
  const [typed, setTyped] = useState('')
  function add() {
    const item = typed.trim().slice(0, 120)
    setTyped('')
    if (item && value.length < 10 && !value.includes(item)) onChange([...value, item])
  }
  return <div className="space-y-2">
    <input id={id} value={typed} maxLength={120} placeholder="Ex.: Cláusula penal" disabled={value.length >= 10}
      onChange={e => setTyped(e.target.value)} className={fieldClass} {...described(id, error, hint)}
      onKeyDown={(e: KeyboardEvent<HTMLInputElement>) => {if (e.key === 'Enter') {e.preventDefault(); add()}}}/>
    {value.length > 0 && <ul className="flex flex-wrap gap-1.5">{value.map(item => <li key={item}
      className="inline-flex items-center gap-1 rounded-md bg-sunk py-0.5 pr-1 pl-2 text-xs font-medium text-ink-2 ring-1 ring-line">
      {item}
      <button type="button" aria-label={`Remover o assunto ${item}`} onClick={() => onChange(value.filter(v => v !== item))}
        className="grid size-5 place-items-center rounded text-mute hover:bg-ink/5 hover:text-ink"><X size={12} aria-hidden="true"/></button>
    </li>)}</ul>}
  </div>
}

/** Caso: área, fase, valor, objetivo (com a opção de enviar à IA), risco e contratos ligados pela equipe. */
export function CaseFields({draft, set, errors, id, contracts}: {draft: ProfileDraft; set: (patch: Partial<ProfileDraft>) => void;
  errors: Record<string, string>; id: string; contracts: Row[]}) {
  const phase = phases.find(([value]) => value === draft.phase)
  return <div className="grid gap-5 sm:grid-cols-2">
    <FieldShell id={id + '-area'} label="Área">
      <Select id={id + '-area'} value={draft.area} onChange={e => set({area: e.target.value})} {...described(id + '-area')}>
        {areas.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </Select>
    </FieldShell>
    <FieldShell id={id + '-phase'} label="Fase atual" hint={phase?.[2] || undefined}>
      <Select id={id + '-phase'} value={draft.phase} onChange={e => set({phase: e.target.value})} {...described(id + '-phase', undefined, phase?.[2])}>
        {phases.map(([value, text]) => <option key={value} value={value}>{text}</option>)}
      </Select>
    </FieldShell>
    <FieldShell id={id + '-value'} label="Valor da causa" error={errors.value}>
      <MoneyInput id={id + '-value'} value={draft.value} onChange={value => set({value})} error={errors.value}/>
    </FieldShell>
    <div className="grid content-start gap-1.5 sm:col-span-2">
      <label htmlFor={id + '-objective'} className="text-sm font-medium text-ink-2">Objetivo do cliente</label>
      <textarea id={id + '-objective'} rows={4} maxLength={1000} value={draft.objective} placeholder="Ex.: Afastar a multa de 20%; aceitar acordo até R$ 200 mil"
        onChange={e => set({objective: e.target.value})} {...described(id + '-objective', errors.objective)}
        className={cn(fieldClass, 'h-auto py-2.5 leading-relaxed')}/>
      <div className="flex flex-wrap items-start justify-between gap-2 text-xs">
        <span id={id + '-objective-msg'} className={errors.objective ? 'font-medium text-danger' : 'text-mute'}>{errors.objective || ''}</span>
        <span className="text-mute tabular-nums">{draft.objective.length}/1000</span>
      </div>
      <label className="mt-1 flex items-start gap-2.5 text-sm text-ink-2">
        <input type="checkbox" checked={draft.objectiveAi} onChange={e => set({objectiveAi: e.target.checked})} className="mt-0.5 size-4 accent-brand"/>
        <span>Usar nas análises com IA<span className="block text-xs text-mute">O texto vai para a IA com os nomes de pessoas mascarados.</span></span>
      </label>
    </div>
    <div className="grid content-start gap-2 sm:col-span-2">
      <span className="text-sm font-medium text-ink-2" id={id + '-risk'}>Classificação de risco</span>
      <Segmented label="Classificação de risco" value={draft.risk}
        onChange={risk => set({risk, provision: risk ? draft.provision : ''})}
        options={[['', 'Não avaliado'], ...risks]}/>
      <p className="text-xs text-mute">Classificação contábil do risco de perda: provável, possível ou remota.</p>
    </div>
    {draft.risk && <FieldShell id={id + '-provision'} label="Valor provisionado" error={errors.provision}
      hint="Não é enviado à IA." className="sm:col-span-2">
      <MoneyInput id={id + '-provision'} value={draft.provision} onChange={provision => set({provision})} error={errors.provision}/>
    </FieldShell>}
    <fieldset className="grid content-start gap-2 sm:col-span-2">
      <legend className="text-sm font-medium text-ink-2">Contratos relacionados</legend>
      {contracts.length ? <ul className="grid gap-2 sm:grid-cols-2">{contracts.map(c => <li key={c.id}>
        <label className="flex items-center gap-2.5 text-sm text-ink-2">
          <input type="checkbox" checked={draft.contracts.includes(c.id)} className="size-4 accent-brand"
            onChange={e => set({contracts: e.target.checked ? [...draft.contracts, c.id] : draft.contracts.filter(x => x !== c.id)})}/>
          <span><span className="font-mono text-xs">{c.id}</span> · {c.supplier} · <span className="text-mute">{c.status}</span></span>
        </label>
      </li>)}</ul> : <Hint>Nenhum contrato cadastrado.</Hint>}
      {errors.contracts && <p className="text-xs font-medium text-danger">{errors.contracts}</p>}
    </fieldset>
  </div>
}

function MoneyInput({id, value, onChange, error}: {id: string; value: string; onChange: (masked: string) => void; error?: string}) {
  return <div className="relative">
    <span aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-sm text-mute">R$</span>
    <input id={id} inputMode="numeric" value={value} placeholder="0,00" onChange={e => onChange(maskMoney(e.target.value))}
      className={cn(fieldClass, 'pl-9')} {...described(id, error)}/>
  </div>
}

/** Equipe: quem vê a sala. Quem cria a sala entra sempre; o responsável é escolhido entre os marcados. */
export function TeamFields({draft, set, roles, creator, id}: {draft: ProfileDraft; set: (patch: Partial<ProfileDraft>) => void;
  roles: Record<string, string[]>; creator: string; id: string}) {
  const members = Object.entries(roles)
  function toggle(actor: string, on: boolean) {
    const next = on ? [...draft.members, actor] : draft.members.filter(m => m !== actor)
    set({members: next, owner: next.includes(draft.owner) ? draft.owner : ''})
  }
  return <div className="grid gap-6">
    <fieldset className="grid gap-2">
      <legend className="text-sm font-medium text-ink-2">Quem acompanha a sala</legend>
      <ul className="grid gap-2 sm:grid-cols-2">{members.map(([actor, [person, department]]) => <li key={actor}>
        <label className="flex items-center gap-2.5 text-sm text-ink-2">
          <input type="checkbox" checked={draft.members.includes(actor)} disabled={actor === creator}
            onChange={e => toggle(actor, e.target.checked)} className="size-4 accent-brand"/>
          <span>{person}<span className="text-mute"> · {department}{actor === creator ? ' · quem criou' : ''}</span></span>
        </label>
      </li>)}</ul>
    </fieldset>
    <fieldset className="grid gap-2">
      <legend className="text-sm font-medium text-ink-2">Responsável</legend>
      <ul className="flex flex-wrap gap-2">{members.filter(([actor]) => draft.members.includes(actor)).map(([actor, [person]]) => <li key={actor}>
        <label className={cn('inline-flex cursor-pointer items-center gap-2 rounded-lg px-3 py-1.5 text-sm ring-1 ring-inset transition-colors',
          draft.owner === actor ? 'bg-brand-soft text-brand ring-brand/25' : 'bg-paper text-ink-2 ring-line hover:bg-sunk')}>
          <input type="radio" name={id + '-owner'} checked={draft.owner === actor} onChange={() => set({owner: actor})} className="accent-brand"/>
          {person}
        </label>
      </li>)}</ul>
      {!draft.owner && <Hint>Escolha quem responde pela sala.</Hint>}
    </fieldset>
  </div>
}

/** Quem é o cliente: dois cartões de escolha, como rádio. */
export function ClientCards({value, onChange, error}: {value: PartySide | ''; onChange: (side: PartySide) => void; error?: string}) {
  const name = useId()
  const options: [PartySide, string, string][] = [['Polo ativo', 'Autor · polo ativo', 'Quem propôs a ação.'],
    ['Polo passivo', 'Réu · polo passivo', 'Quem foi processado.']]
  return <fieldset className="grid gap-2.5">
    <legend className="text-sm font-semibold text-ink">Quem é o seu cliente?</legend>
    <div className="grid gap-3 sm:grid-cols-2">{options.map(([side, title, sub]) => <label key={side}
      className={cn('flex cursor-pointer gap-3 rounded-xl p-4 ring-1 ring-inset transition-colors',
        value === side ? 'bg-brand-soft/60 ring-brand/40' : 'bg-paper ring-line hover:bg-sunk/60')}>
      <input type="radio" name={name} value={side} checked={value === side} onChange={() => onChange(side)}
        className="mt-1 size-4 accent-brand" aria-describedby={error ? name + '-msg' : undefined}/>
      <span><span className="block font-semibold text-ink">{title}</span><span className="block text-xs text-mute">{sub}</span></span>
    </label>)}</div>
    {error && <p id={name + '-msg'} className="text-xs font-medium text-danger">{error}</p>}
  </fieldset>
}

/** Uma parte: nome, polo (fixo nas partes do cliente e da contrária), papel, documento, advogado e marca de cliente. */
export function PartyFields({party, id, clientSide, editableSide, error, onChange, onRemove}: {party: PartyDraft; id: string;
  clientSide: PartySide | ''; editableSide: boolean; error?: string; onChange: (patch: Partial<PartyDraft>) => void;
  onRemove?: () => void}) {
  const roles = roleLists[party.side]
  const docMessage = error || docError(party.doc)
  const canBeClient = clientSide !== '' && party.side === clientSide
  return <div className="grid gap-4 rounded-xl bg-sunk/50 p-4 ring-1 ring-line sm:grid-cols-2">
    <FieldShell id={id + '-name'} label="Nome" error={error} className="sm:col-span-2">
      <input id={id + '-name'} value={party.name} maxLength={160} required placeholder="Nome completo ou razão social"
        onChange={e => onChange({name: e.target.value})} className={fieldClass} {...described(id + '-name', error)}/>
    </FieldShell>
    {editableSide ? <FieldShell id={id + '-side'} label="Polo">
      <Select id={id + '-side'} value={party.side} onChange={e => onChange({side: e.target.value as PartySide})}>
        <option value="Polo ativo">Polo ativo</option><option value="Polo passivo">Polo passivo</option>
      </Select>
    </FieldShell> : <div className="grid content-start gap-1.5">
      <span className="text-sm font-medium text-ink-2">Polo</span>
      <p className="flex h-10 items-center text-sm text-ink">{clientSide ? party.side : 'Defina o polo do cliente acima'}</p>
    </div>}
    <FieldShell id={id + '-role'} label="Papel">
      <div className="grid gap-2">
        <Select id={id + '-role'} value={party.roleChoice} onChange={e => onChange({roleChoice: e.target.value, roleText: ''})}>
          <option value="">Não informado</option>
          {roles.map(role => <option key={role} value={role}>{role === 'outro' ? 'Outro' : role}</option>)}
        </Select>
        {party.roleChoice === 'outro' && <input aria-label="Papel da parte" value={party.roleText} maxLength={40}
          placeholder="Descreva o papel" onChange={e => onChange({roleText: e.target.value})} className={fieldClass}/>}
      </div>
    </FieldShell>
    <FieldShell id={id + '-doc'} label="CPF ou CNPJ" error={docMessage || undefined} hint="Não vai para a IA.">
      <input id={id + '-doc'} inputMode="numeric" value={party.doc} maxLength={18} placeholder="000.000.000-00"
        onChange={e => onChange({doc: maskDoc(e.target.value)})} className={fieldClass}
        {...described(id + '-doc', docMessage || undefined, 'Não vai para a IA.')}/>
    </FieldShell>
    <FieldShell id={id + '-counsel'} label="Advogado (nome e OAB)" hint="Texto livre. Não vai para a IA." className="sm:col-span-2">
      <input id={id + '-counsel'} value={party.counsel} maxLength={160} placeholder="Ex.: Ana Lima · OAB/SP 123.456"
        onChange={e => onChange({counsel: e.target.value})} className={fieldClass}
        {...described(id + '-counsel', undefined, 'Texto livre. Não vai para a IA.')}/>
    </FieldShell>
    <div className="flex flex-wrap items-center justify-between gap-3 sm:col-span-2">
      <label className={cn('flex items-center gap-2.5 text-sm', canBeClient ? 'text-ink-2' : 'text-mute')}>
        <input type="checkbox" checked={party.client} disabled={!canBeClient} onChange={e => onChange({client: e.target.checked})}
          className="size-4 accent-brand"/>
        {canBeClient || party.client ? 'É parte cliente' : 'Parte cliente só no polo do cliente'}
      </label>
      {onRemove && <button type="button" onClick={onRemove} className="text-sm font-medium text-danger hover:underline">Remover parte</button>}
    </div>
  </div>
}
