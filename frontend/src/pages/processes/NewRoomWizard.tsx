import { useEffect, useRef, useState, type ChangeEvent, type DragEvent, type ReactNode } from 'react'
import { Check, FileText, Plus, Trash2, UploadCloud } from 'lucide-react'
import { api, useData } from '../../lib/api'
import { deadlinePresets, defaultSide, doubleTermNotice, guessPiece, phaseLabel, pieceTypes, risks } from '../../lib/catalog'
import { autoTitle, digits, emptyProfile, maskCnj, newKey, newParty, partyPayload, profilePayload, validCnpj, validCpf,
  withProfile, type PartyDraft, type ProfileDraft } from '../../lib/profile'
import type { PartySide } from '../../lib/types'
import { cn, day, plural, weekday, type Row } from '../../lib/utils'
import { Badge, Button, Disclosure, Drawer, Hint, IconButton, Notice, Segmented, Select, fieldClass } from '../../components/ui'
import { extractable } from './extraction'
import { CaseFields, ClientCards, FieldShell, PartyFields, ProcessFields, TeamFields, described } from './profileFields'

/** Assistente "Nova sala": cinco etapas. O rascunho vive no estado de `Processes`, só na memória da página: fechar a
 * gaveta não perde o que foi digitado. Nada disto vai para o `localStorage`, porque há CPF e estratégia do cliente. */

export type DeadlineDraft = {choice: '' | 'sim' | 'nao' | 'nao-sei'; preset: string; title: string; start: string; amount: string;
  unit: string}
export type DraftFile = {key: string; file: File; piece: string; side: string; filed: string}
export type WizardDraft = {number: string; noNumber: boolean; step: number; datajud: Row | null; profile: ProfileDraft
  parties: PartyDraft[]; clientSide: PartySide | ''; ownTitle: string | null; deadline: DeadlineDraft; files: DraftFile[]}

export function emptyWizard(creator: string): WizardDraft {
  return {number: '', noNumber: false, step: 0, datajud: null, profile: emptyProfile(creator),
    parties: [{...newParty('Polo ativo', true), key: 'client'}, {...newParty('Polo passivo'), key: 'adverse'}],
    clientSide: '', ownTitle: null, deadline: {choice: '', preset: '', title: '', start: '', amount: '', unit: 'dias úteis'},
    files: []}
}

const STEPS = ['Processo', 'Partes e cliente', 'Caso', 'Equipe, prazo e peças', 'Revisão']
const OPTIONAL = [2, 3]
const MAX_FILES = 10
const MAX_BYTES = 15 * 1024 * 1024
const SIDE_OPTIONS = ['', 'Polo ativo', 'Polo passivo', 'Juízo', 'Perito', 'Terceiro']
const opposite = (side: PartySide): PartySide => side === 'Polo ativo' ? 'Polo passivo' : 'Polo ativo'

type Check = {status: 'idle' | 'loading' | 'ok' | 'error'; data?: Row; message?: string}
type RowState = {state: 'aguardando' | 'enviando' | 'anexada' | 'erro'; message?: string}
type Phase = 'editing' | 'sending' | 'done'
type Result = {roomId: string; attached: number; failed: number; notes: string[]}

/** Campo citado numa mensagem de erro do servidor. Sem campo reconhecido, a mensagem vai para o aviso do topo. */
export function fieldOf(message: string): {key: string; step: number} | null {
  const m = message.toLowerCase()
  if (m.includes('cnj')) return {key: 'number', step: 0}
  if (m.includes('distribuição')) return {key: 'filed', step: 0}
  if (m.includes('vara') || m.includes('órgão')) return {key: 'courtUnit', step: 0}
  if (m.includes('classe')) return {key: 'classe', step: 0}
  if (m.includes('assunto')) return {key: 'subjects', step: 0}
  if (m.includes('polo do cliente') || m.includes('lado do cliente')) return {key: 'clientSide', step: 1}
  if (m.includes('cpf') || m.includes('cnpj')) return {key: 'client:doc', step: 1}
  if (m.includes('nome da parte')) return {key: 'client', step: 1}
  if (m.includes('provisionado')) return {key: 'provision', step: 2}
  if (m.includes('valor')) return {key: 'value', step: 2}
  if (m.includes('objetivo')) return {key: 'objective', step: 2}
  if (m.includes('contrato')) return {key: 'contracts', step: 2}
  if (m.includes('responsável') || m.includes('equipe')) return {key: 'owner', step: 3}
  return null
}

/** Mensagem de dígito verificador, mostrada assim que o CNJ é conferido. */
function cnjMessage(check: Check) {
  if (check.status === 'error') return check.message || 'Não foi possível conferir o número.'
  if (check.status === 'ok' && check.data && !check.data.valid) {
    return `Dígito verificador inválido: o esperado é ${check.data.expected_check}.`
  }
  return ''
}

export function NewRoomWizard({draft, setDraft, today, roles, revision, refresh, afterAttach, creator, onClose, onOpen}: {
  draft: WizardDraft; setDraft: (update: (d: WizardDraft) => WizardDraft) => void; today: string; roles: Record<string, string[]>;
  revision: number; refresh: () => void; afterAttach: (processId: string, detail: Row) => Promise<void>; creator: string;
  onClose: () => void; onOpen: (roomId: string, created: boolean) => void}) {
  const contracts = useData<Row[]>('/contracts', [], revision)
  const [check, setCheck] = useState<Check>({status: 'idle'})
  const [phase, setPhase] = useState<Phase>('editing')
  const [errors, setErrors] = useState<Record<string, string>>({})
  const [topError, setTopError] = useState('')
  const [lookup, setLookup] = useState<{busy: boolean; error?: string}>({busy: false})
  const [rows, setRows] = useState<Record<string, RowState>>({})
  const [result, setResult] = useState<Result | null>(null)
  const [preview, setPreview] = useState<Row | null>(null)
  const [previewError, setPreviewError] = useState('')
  const [dragging, setDragging] = useState(false)
  const contentRef = useRef<HTMLDivElement>(null)
  const step = draft.step
  const busy = phase === 'sending'
  const court: string | undefined = check.data?.court
  const digitsNow = digits(draft.number)
  const deadline = draft.deadline

  // Conferência do CNJ: 300 ms depois da última tecla, ao completar 20 dígitos. Não cria sala.
  useEffect(() => {
    if (draft.noNumber || digitsNow.length !== 20) {
      setCheck({status: 'idle'})
      return
    }
    let alive = true
    setCheck({status: 'loading'})
    const timer = window.setTimeout(() => {
      api('/processes/cnj?number=' + encodeURIComponent(maskCnj(draft.number)))
        .then((data: Row) => {if (alive) setCheck({status: 'ok', data})})
        .catch((error: Error) => {if (alive) setCheck({status: 'error', message: error.message})})
    }, 300)
    return () => {
      alive = false
      window.clearTimeout(timer)
    }
  }, [digitsNow, draft.noNumber, draft.number])

  // Prévia do vencimento: `GET /api/prazos`, com o tribunal do número quando há.
  useEffect(() => {
    if (deadline.choice !== 'sim' || !deadline.start || !Number(deadline.amount)) {
      setPreview(null)
      setPreviewError('')
      return
    }
    let alive = true
    const query = `publicacao=${deadline.start}&prazo=${Number(deadline.amount)}&unidade=${encodeURIComponent(deadline.unit)}`
      + (court ? `&tribunal=${encodeURIComponent(court)}` : '')
    api('/prazos?' + query)
      .then((data: Row) => {
        if (alive) {
          setPreview(data)
          setPreviewError('')
        }
      })
      .catch((error: Error) => {
        if (alive) {
          setPreview(null)
          setPreviewError(error.message)
        }
      })
    return () => {alive = false}
  }, [deadline.choice, deadline.start, deadline.amount, deadline.unit, court])

  // Foco no primeiro campo com erro, depois de validar.
  useEffect(() => {
    if (!Object.keys(errors).length) return
    contentRef.current?.querySelector<HTMLElement>('[aria-invalid="true"]')?.focus()
  }, [errors])

  const update = (patch: Partial<WizardDraft>) => setDraft(d => ({...d, ...patch}))
  const setProfile = (patch: Partial<ProfileDraft>) => setDraft(d => ({...d, profile: withProfile(d.profile, patch)}))
  const setDeadline = (patch: Partial<DeadlineDraft>) => setDraft(d => ({...d, deadline: {...d.deadline, ...patch}}))
  const setParty = (key: string, patch: Partial<PartyDraft>) =>
    setDraft(d => ({...d, parties: d.parties.map(p => p.key === key ? {...p, ...patch} : p)}))
  const setFile = (key: string, patch: Partial<DraftFile>) =>
    setDraft(d => ({...d, files: d.files.map(f => f.key === key ? {...f, ...patch} : f)}))
  const setRow = (key: string, value: RowState) => setRows(r => ({...r, [key]: value}))
  const clientName = draft.parties[0].name.trim()
  const title = autoTitle(draft.parties, draft.noNumber ? null : draft.number || null)

  /** Define o polo do cliente e espelha nas partes: cliente no polo escolhido, contrária no outro. */
  function chooseClient(side: PartySide) {
    setDraft(d => ({...d, clientSide: side, parties: d.parties.map((p, i) => i === 0 ? {...p, side, client: true}
      : i === 1 ? {...p, side: opposite(side), client: false}
        : {...p, client: p.side === side ? p.client : false})}))
  }

  function isDirty() {
    return Boolean(draft.number || draft.clientSide || draft.parties.some(p => p.name || p.doc) || draft.files.length
      || draft.profile.classe || draft.profile.courtUnit || draft.profile.objective || draft.profile.contracts.length)
  }
  function guardedClose() {
    if (busy) return
    if (phase === 'done' && result) {
      onOpen(result.roomId, true)
      return
    }
    if (isDirty() && phase === 'editing' && !confirm('Fechar o assistente? O que você digitou continua aqui até a página ser recarregada.')) return
    onClose()
  }

  // ---- validação por etapa
  function validate(at: number): Record<string, string> {
    const found: Record<string, string> = {}
    if (at === 0 && !draft.noNumber) {
      if (check.status === 'idle' || check.status === 'loading') found.number = 'Informe o número CNJ completo, com 20 dígitos.'
      else if (cnjMessage(check)) found.number = cnjMessage(check)
      else if (check.data?.room?.visible) found.number = 'Este processo já tem sala. Abra a sala existente.'
      else if (check.data?.room) found.number = 'Já existe uma sala para este processo. Peça acesso à equipe dela.'
    }
    if (at === 1) {
      if (!draft.clientSide) found.clientSide = 'Escolha quem é o seu cliente.'
      if (clientName.length < 3) found.client = 'Informe o nome do cliente, com ao menos 3 caracteres.'
      draft.parties.forEach(p => {
        const d = digits(p.doc)
        const invalid = (d.length === 11 && !validCpf(d)) || (d.length === 14 && !validCnpj(d)) || (d.length > 0 && d.length !== 11 && d.length !== 14)
        if (p.name.trim() && invalid) found[p.key + ':doc'] = 'Informe um CPF (11 dígitos) ou um CNPJ (14 dígitos), com dígito verificador válido.'
      })
    }
    if (at === 3) {
      if (deadline.choice === 'sim') {
        if (!deadline.start) found['deadline.start'] = 'Informe a data de início da contagem.'
        if (!Number(deadline.amount) || Number(deadline.amount) < 1) found['deadline.amount'] = 'Informe a quantidade de dias.'
      }
      if (draft.files.some(f => f.file.size > MAX_BYTES)) found.files = 'Há arquivo acima de 15 MiB. Remova-o para continuar.'
    }
    return found
  }

  function next() {
    const found = validate(step)
    setErrors(found)
    setTopError(Object.keys(found).length ? 'Confira os campos destacados.' : '')
    if (!Object.keys(found).length) update({step: step + 1})
  }
  function goTo(at: number) {
    setErrors({})
    setTopError('')
    update({step: at})
  }

  // ---- consulta ao DataJud: só com número válido e chave liberada. Preenche campos vazios e marca a origem.
  async function consultDatajud() {
    setLookup({busy: true})
    try {
      const found: Row = await api('/processes/lookup', {number: maskCnj(draft.number)})
      setDraft(d => {
        const current = d.profile
        const fills: Partial<ProfileDraft> = {}
        if (!current.classe && found.classe) fills.classe = found.classe
        if (!current.courtUnit && found.court_unit) fills.courtUnit = found.court_unit
        if (!current.filed && found.filed) fills.filed = found.filed
        if (!current.subjects.length && found.subjects?.length) fills.subjects = found.subjects
        const datajud = {...current.datajud}
        if (fills.classe) datajud.classe = true
        if (fills.courtUnit) datajud.courtUnit = true
        if (fills.filed) datajud.filed = true
        if (fills.subjects) datajud.subjects = true
        const secret = current.secret || Number(found.secret_level) > 0
        return {...d, datajud: found, profile: {...current, ...fills, datajud, secret}}
      })
      setLookup({busy: false})
    } catch (error) {
      setLookup({busy: false, error: (error as Error).message})
    }
  }

  // ---- arquivos: até 10 por vez; o tipo vem do nome e o polo do mapa do servidor
  function addFiles(list: FileList | File[]) {
    const all = Array.from(list)
    const room = Math.max(MAX_FILES - draft.files.length, 0)
    const incoming = all.slice(0, room).map(file => {
      const piece = guessPiece(file.name)
      return {key: newKey(), file, piece, side: defaultSide(piece) ?? '', filed: ''}
    })
    if (all.length > room) setTopError(`Até ${MAX_FILES} arquivos por vez. Os excedentes não entraram.`)
    update({files: [...draft.files, ...incoming]})
  }
  function onDrop(e: DragEvent<HTMLLabelElement>) {
    e.preventDefault()
    setDragging(false)
    if (!busy) addFiles(e.dataTransfer.files)
  }

  // ---- envio: sala primeiro; se ela falhar, nada mais é tentado. Depois, peça por peça, com estado por linha.
  async function send() {
    setPhase('sending')
    setTopError('')
    let room: Row
    try {
      room = await api('/processes/rooms', roomPayload(draft))
    } catch (error) {
      const message = (error as Error).message
      const field = fieldOf(message)
      setPhase('editing')
      setTopError(message)
      if (field) {
        setErrors({[field.key]: message})
        update({step: field.step})
      }
      return
    }
    const id: string = room.id
    const notes: string[] = []
    setRows(Object.fromEntries(draft.files.map(f => [f.key, {state: 'aguardando'} as RowState])))
    const attached: {detail: Row; side: string}[] = []
    for (const item of draft.files) {
      setRow(item.key, {state: 'enviando'})
      const form = new FormData()
      form.append('file', item.file)
      if (item.piece) form.append('piece', item.piece)
      if (item.side) form.append('side', item.side)
      if (item.filed) form.append('filed', item.filed)
      try {
        const detail: Row = await api(`/processes/${encodeURIComponent(id)}/documents`, form)
        setRow(item.key, {state: 'anexada'})
        attached.push({detail, side: item.side})
      } catch (error) {
        setRow(item.key, {state: 'erro', message: (error as Error).message})
      }
    }
    if (draft.datajud) {
      try {
        await api(`/processes/${encodeURIComponent(id)}/datajud`, {})
      } catch (error) {
        notes.push('Sincronização com o DataJud não concluída: ' + (error as Error).message)
      }
    }
    for (const item of attached) {
      if (extractable(item.side)) await afterAttach(id, item.detail)
    }
    refresh()
    setResult({roomId: id, attached: attached.length, failed: draft.files.length - attached.length, notes})
    setPhase('done')
  }

  const numberError = errors.number || cnjMessage(check)
  return <Drawer title="Nova sala" close={guardedClose} width="max-w-[760px]">
    <div className="flex min-h-full flex-col">
      <p className="mb-2 text-xs font-semibold text-brand md:hidden">Etapa {step + 1} de {STEPS.length} · {STEPS[step]}</p>
      <ol className="mb-6 grid grid-cols-5 gap-1.5" aria-label="Etapas do assistente">
        {STEPS.map((label, i) => <li key={label} className="min-w-0">
          <button type="button" disabled={i > step || busy} aria-current={i === step ? 'step' : undefined} onClick={() => goTo(i)}
            aria-label={`${i + 1}. ${label}`}
            className={cn('flex w-full flex-col gap-1.5 rounded-lg px-1 py-2 text-left text-[12px] font-medium transition-colors disabled:cursor-default md:px-2',
              i === step ? 'text-brand' : i < step ? 'text-ink-2 hover:bg-sunk' : 'text-faint')}>
            <span className={cn('h-1 w-full rounded-full', i <= step ? 'bg-brand' : 'bg-line')}/>
            <span className="hidden items-start gap-1 leading-snug md:flex">{i < step && <Check size={12} aria-hidden="true" className="mt-0.5 shrink-0"/>}<span>{i + 1}. {label}</span></span>
          </button>
        </li>)}
      </ol>

      <div ref={contentRef} className="min-h-0 flex-1 space-y-6">
        {topError && <Notice tone="danger" role="alert">{topError}</Notice>}

        {step === 0 && <div className="space-y-6">
          <p className="text-sm text-mute">Informe o número do processo. Se ainda não houver número, marque a opção abaixo.</p>
          {!draft.noNumber && <FieldShell id="wiz-number" label="Número CNJ" error={numberError || undefined}
            hint={numberError ? undefined : 'NNNNNNN-DD.AAAA.J.TR.OOOO'}>
            <input id="wiz-number" inputMode="numeric" value={draft.number} placeholder="NNNNNNN-DD.AAAA.J.TR.OOOO"
              onChange={e => update({number: maskCnj(e.target.value)})} className={fieldClass}
              {...described('wiz-number', numberError || undefined, 'NNNNNNN-DD.AAAA.J.TR.OOOO')}/>
          </FieldShell>}
          {!draft.noNumber && check.status === 'loading' && <p role="status" className="text-xs text-mute">Conferindo o número…</p>}
          {!draft.noNumber && check.status === 'ok' && check.data?.valid && <p className="flex items-center gap-1.5 text-xs font-medium text-ok">
            <Check size={13} aria-hidden="true"/>{[check.data.court, check.data.segment, check.data.year, check.data.origin_label].filter(Boolean).join(' · ')}</p>}
          <label className="flex items-center gap-2.5 text-sm text-ink-2">
            <input type="checkbox" checked={draft.noNumber} className="size-4 accent-brand"
              onChange={e => update({noNumber: e.target.checked, profile: withProfile(draft.profile, {phase: e.target.checked ? 'pré-processual'
                : draft.profile.phase === 'pré-processual' ? '' : draft.profile.phase})})}/>
            Ainda não tem número (pré-processual ou não distribuído)
          </label>
          {!draft.noNumber && check.status === 'ok' && check.data?.valid && check.data.room?.visible && <Notice tone="brand"
            action={<Button size="sm" variant="primary" onClick={() => onOpen(check.data?.room.id, false)}>Abrir sala</Button>}>
            Este processo já tem sala.</Notice>}
          {!draft.noNumber && check.status === 'ok' && check.data?.valid && check.data.room && !check.data.room.visible && <Notice tone="warn">
            Já existe uma sala para este processo. Peça acesso à equipe dela.</Notice>}
          {!draft.noNumber && check.status === 'ok' && check.data?.valid && check.data.datajud && !draft.datajud && <div className="flex flex-wrap items-center gap-3 rounded-xl bg-sunk/60 p-4 ring-1 ring-line">
            <p className="min-w-0 flex-1 text-sm text-ink-2">Busca classe, vara, data de distribuição e assuntos no DataJud. Só preenche campos vazios.</p>
            <Button size="sm" disabled={lookup.busy} onClick={consultDatajud}>{lookup.busy ? 'Consultando…' : 'Buscar dados no DataJud'}</Button>
          </div>}
          {!draft.noNumber && check.status === 'ok' && check.data?.valid && check.data.datajud === false && <Hint>
            Consulta ao DataJud desativada. Peça a liberação em Configurações.</Hint>}
          {lookup.error && <Notice tone="danger" role="alert">{lookup.error}</Notice>}
          {draft.datajud && <Notice tone="brand">
            {Number(draft.datajud.movements) ? `${plural(Number(draft.datajud.movements), 'movimentação encontrada', 'movimentações encontradas')}.`
              : 'Nenhuma movimentação encontrada.'} Elas entram na sala quando ela for criada.
            {Number(draft.datajud.secret_level) > 0 && ' O DataJud informa segredo de justiça, e o campo já está marcado.'}
          </Notice>}
          <ProcessFields draft={draft.profile} set={setProfile} today={today} errors={errors} id="wiz-process"/>
        </div>}

        {step === 1 && <div className="space-y-6">
          <ClientCards value={draft.clientSide} onChange={chooseClient} error={errors.clientSide}/>
          <section className="space-y-3" aria-label="Cliente">
            <h3 className="text-sm font-semibold text-ink">Cliente</h3>
            <PartyFields party={draft.parties[0]} id="wiz-client" clientSide={draft.clientSide} editableSide={false}
              error={errors.client} onChange={patch => setParty('client', patch)}/>
            {errors['client:doc'] && <p className="text-xs font-medium text-danger">{errors['client:doc']}</p>}
          </section>
          <section className="space-y-3" aria-label="Parte contrária">
            <h3 className="text-sm font-semibold text-ink">Parte contrária</h3>
            <PartyFields party={draft.parties[1]} id="wiz-adverse" clientSide={draft.clientSide} editableSide={false}
              onChange={patch => setParty('adverse', patch)}/>
          </section>
          {draft.parties.slice(2).map((p, i) => <PartyFields key={p.key} party={p} id={`wiz-party-${i}`} clientSide={draft.clientSide}
            editableSide error={errors[p.key]} onChange={patch => setParty(p.key, patch)}
            onRemove={() => update({parties: draft.parties.filter(x => x.key !== p.key)})}/>)}
          <Button size="sm" variant="secondary" disabled={draft.parties.length >= 20}
            onClick={() => update({parties: [...draft.parties, newParty(draft.clientSide || 'Polo passivo')]})}>
            <Plus size={14} aria-hidden="true"/>Adicionar parte</Button>
          <TitlePreview title={title} own={draft.ownTitle} onChange={value => update({ownTitle: value})}/>
        </div>}

        {step === 2 && <div className="space-y-6">
          <p className="text-sm text-mute">Opcional. Você pode completar depois, no painel da sala.</p>
          <CaseFields draft={draft.profile} set={setProfile} errors={errors} id="wiz-case" contracts={contracts}/>
        </div>}

        {step === 3 && <div className="space-y-8">
          <section className="space-y-4" aria-label="Equipe">
            <h3 className="text-sm font-semibold text-ink">Equipe</h3>
            <TeamFields draft={draft.profile} set={setProfile} roles={roles} creator={creator} id="wiz-team"/>
            {errors.owner && <p className="text-xs font-medium text-danger">{errors.owner}</p>}
          </section>
          <section className="space-y-4" aria-label="Prazo">
            <h3 className="text-sm font-semibold text-ink">Há prazo correndo?</h3>
            <Segmented label="Há prazo correndo?" value={deadline.choice}
              onChange={v => setDeadline({choice: v as DeadlineDraft['choice']})}
              options={[['sim', 'Sim'], ['nao', 'Não'], ['nao-sei', 'Não sei']]}/>
            {deadline.choice === 'nao' && <Hint>A sala fica marcada como sem prazo correndo.</Hint>}
            {deadline.choice === 'sim' && <DeadlineFields draft={deadline} set={setDeadline} errors={errors} preview={preview}
              previewError={previewError} court={court} today={today}/>}
          </section>
          <section className="space-y-4" aria-label="Peças">
            <h3 className="text-sm font-semibold text-ink">Peças</h3>
            <label onDragOver={e => {e.preventDefault(); setDragging(true)}} onDragLeave={() => setDragging(false)} onDrop={onDrop}
              className={cn('flex cursor-pointer flex-col items-center gap-2 rounded-2xl border border-dashed px-5 py-7 text-center transition-colors',
                dragging ? 'border-brand bg-brand-soft/50' : 'border-line-strong bg-sunk/40 hover:bg-sunk')}>
              <UploadCloud size={22} aria-hidden="true" className="text-brand"/>
              <span className="text-sm font-semibold text-ink">Arraste até {MAX_FILES} arquivos aqui, ou escolha no computador</span>
              <span className="text-xs text-mute">.pdf, .txt, .md ou .json · até 15 MiB cada · o tipo é sugerido pelo nome</span>
              <input type="file" multiple accept=".pdf,.txt,.md,.json" className="sr-only"
                disabled={busy || draft.files.length >= MAX_FILES}
                onChange={(e: ChangeEvent<HTMLInputElement>) => {if (e.target.files) addFiles(e.target.files); e.target.value = ''}}/>
            </label>
            {errors.files && <p className="text-xs font-medium text-danger">{errors.files}</p>}
            {draft.files.length > 0 && <ul className="space-y-2.5">{draft.files.map(f => <FileRow key={f.key} item={f} today={today}
              onChange={patch => setFile(f.key, patch)} onRemove={() => update({files: draft.files.filter(x => x.key !== f.key)})}/>)}</ul>}
          </section>
        </div>}

        {step === 4 && <ReviewStep draft={draft} title={title} rows={rows} phase={phase} result={result} goTo={goTo}
          onOpen={() => result && onOpen(result.roomId, true)} onClose={guardedClose}/>}
      </div>

      {step < 4 && <footer className="sticky bottom-0 -mx-6 -mb-6 mt-8 flex flex-wrap items-center justify-between gap-3 border-t border-line bg-paper px-6 py-4">
        <Button variant="ghost" disabled={step === 0 || busy} onClick={() => goTo(step - 1)}>Voltar</Button>
        <div className="flex flex-wrap items-center gap-2">
          {OPTIONAL.includes(step) && <Button variant="secondary" disabled={busy} onClick={() => goTo(step + 1)}>Pular</Button>}
          <Button variant="primary" disabled={busy || (step === 0 && Boolean(check.data?.room))} onClick={next}>Continuar</Button>
        </div>
      </footer>}
      {step === 4 && phase !== 'done' && <footer className="sticky bottom-0 -mx-6 -mb-6 mt-8 flex flex-wrap items-center justify-between gap-3 border-t border-line bg-paper px-6 py-4">
        <Button variant="ghost" disabled={busy} onClick={() => goTo(3)}>Voltar</Button>
        <Button variant="primary" disabled={busy} onClick={send}>{busy ? 'Criando…' : 'Criar sala'}</Button>
      </footer>}
    </div>
  </Drawer>
}

/** Nome da sala: o automático (clientes × contrárias) ou um nome próprio. */
function TitlePreview({title, own, onChange}: {title: string; own: string | null; onChange: (value: string | null) => void}) {
  const [editing, setEditing] = useState(false)
  const shown = own ?? title
  return <div className="space-y-2 rounded-xl bg-brand-soft/40 p-4 ring-1 ring-inset ring-brand/15">
    <div className="flex items-start justify-between gap-3">
      {editing ? <label className="grid min-w-0 flex-1 gap-1.5 text-sm font-semibold text-ink">Nome da sala
        <input value={shown} maxLength={160} onChange={e => onChange(e.target.value)} className={cn(fieldClass, 'font-normal')}/></label>
        : <p className="min-w-0 text-sm text-ink-2"><span className="font-semibold text-ink">Nome da sala:</span> {shown}
          {own !== null && <span className="ml-2 text-xs text-mute">(nome próprio)</span>}</p>}
      {!editing && <IconButton label="Editar o nome da sala" onClick={() => {setEditing(true); if (own === null) onChange(title)}}>
        <FileText size={15} aria-hidden="true"/></IconButton>}
    </div>
    {editing && <div className="flex flex-wrap items-center justify-between gap-2">
      <Button size="sm" variant="link" onClick={() => {onChange(null); setEditing(false)}}>Usar o nome automático</Button>
      <Button size="sm" onClick={() => setEditing(false)}>Pronto</Button>
    </div>}
  </div>
}

function DeadlineFields({draft, set, errors, preview, previewError, court, today}: {draft: DeadlineDraft;
  set: (patch: Partial<DeadlineDraft>) => void; errors: Record<string, string>; preview: Row | null; previewError: string;
  court?: string; today: string}) {
  const chosen = deadlinePresets.find(p => p.label === draft.preset)
  const startHint = 'Publicação, intimação ou juntada do mandado.'
  return <div className="grid gap-5 sm:grid-cols-2">
    <FieldShell id="wiz-deadline-preset" label="Tipo de prazo" className="sm:col-span-2">
      <Select id="wiz-deadline-preset" value={draft.preset} onChange={e => {
        const item = deadlinePresets.find(p => p.label === e.target.value)
        const named = item && item.label !== 'Outro'
        set({preset: e.target.value, title: named ? item.label : draft.title,
          amount: named ? String(item.amount) : draft.amount, unit: 'dias úteis'})
      }}>
        <option value="">Escolha ou descreva</option>
        {deadlinePresets.map(p => <option key={p.label} value={p.label}>{p.label}{p.basis ? ` (${p.basis})` : ''}</option>)}
      </Select>
    </FieldShell>
    <FieldShell id="wiz-deadline-title" label="Descrição do prazo" className="sm:col-span-2">
      <input id="wiz-deadline-title" value={draft.title} maxLength={200} onChange={e => set({title: e.target.value})} className={fieldClass}/>
    </FieldShell>
    <FieldShell id="wiz-deadline-start" label="Data de início da contagem" error={errors['deadline.start']} hint={startHint}>
      <input id="wiz-deadline-start" type="date" value={draft.start} max={today || undefined} onChange={e => set({start: e.target.value})}
        className={fieldClass} {...described('wiz-deadline-start', errors['deadline.start'], startHint)}/>
    </FieldShell>
    <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1.4fr)] gap-3">
      <FieldShell id="wiz-deadline-amount" label="Quantidade" error={errors['deadline.amount']}>
        <input id="wiz-deadline-amount" type="number" min={1} max={3650} value={draft.amount} onChange={e => set({amount: e.target.value})}
          className={fieldClass} {...described('wiz-deadline-amount', errors['deadline.amount'])}/>
      </FieldShell>
      <FieldShell id="wiz-deadline-unit" label="Unidade">
        <Select id="wiz-deadline-unit" value={draft.unit} onChange={e => set({unit: e.target.value})}>
          <option value="dias úteis">dias úteis</option><option value="dias corridos">dias corridos</option>
        </Select>
      </FieldShell>
    </div>
    <div className="space-y-2 rounded-xl bg-sunk/60 p-4 ring-1 ring-line sm:col-span-2" aria-live="polite">
      {previewError ? <p className="text-sm font-medium text-danger">{previewError}</p>
        : preview ? <p className="text-sm font-semibold text-ink">Vence em {day(preview.vencimento)} ({weekday(preview.vencimento)})</p>
          : <p className="text-sm text-mute">Informe a data e a quantidade para ver o vencimento.</p>}
      {chosen?.basis && <p className="text-xs text-mute">Base: {chosen.basis}.</p>}
      {preview && <Disclosure summary={<span className="text-sm font-medium text-ink">Como foi contado</span>} className="bg-paper">
        <p className="text-sm leading-relaxed text-ink-2">{preview.regra}</p>
        {preview.feriados_excluidos?.length > 0 && <p className="mt-2 text-xs text-mute">
          Feriados fora da contagem: {preview.feriados_excluidos.map((d: string) => day(d)).join(', ')}.</p>}
        {preview.dias_em_recesso > 0 && <p className="mt-2 text-xs text-mute">Dias de recesso no período: {preview.dias_em_recesso}.</p>}
        {!court && <p className="mt-2 text-xs text-mute">Sem número CNJ, a contagem usa o calendário nacional.</p>}
      </Disclosure>}
    </div>
    <p className="rounded-lg bg-warn-soft/60 px-3 py-2 text-xs leading-relaxed text-warn ring-1 ring-warn-line sm:col-span-2">{doubleTermNotice}</p>
  </div>
}

function FileRow({item, today, onChange, onRemove}: {item: DraftFile; today: string; onChange: (patch: Partial<DraftFile>) => void;
  onRemove: () => void}) {
  const tooBig = item.file.size > MAX_BYTES
  const size = item.file.size >= 1024 * 1024 ? `${(item.file.size / 1024 / 1024).toFixed(1).replace('.', ',')} MiB`
    : `${Math.max(1, Math.round(item.file.size / 1024))} KiB`
  return <li className="grid gap-3 rounded-xl bg-paper p-4 ring-1 ring-line sm:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-end">
    <div className="min-w-0">
      <p className="truncate text-sm font-semibold text-ink" title={item.file.name}>{item.file.name}</p>
      <p className={cn('text-xs', tooBig ? 'font-medium text-danger' : 'text-mute')}>{size}{tooBig ? ' · acima de 15 MiB' : ''}</p>
    </div>
    <FieldShell id={`file-${item.key}-piece`} label="Tipo">
      <Select id={`file-${item.key}-piece`} value={item.piece} onChange={e => {
        const piece = e.target.value
        onChange({piece, side: defaultSide(piece) ?? ''})
      }}>
        {pieceTypes.map(type => <option key={type} value={type}>{type.charAt(0).toUpperCase() + type.slice(1)}</option>)}
      </Select>
    </FieldShell>
    <FieldShell id={`file-${item.key}-side`} label="Polo">
      <Select id={`file-${item.key}-side`} value={item.side} onChange={e => onChange({side: e.target.value})}>
        {SIDE_OPTIONS.map(side => <option key={side} value={side}>{side || 'Sem polo'}</option>)}
      </Select>
    </FieldShell>
    <div className="flex items-end gap-2">
      <FieldShell id={`file-${item.key}-filed`} label="Protocolo" className="min-w-0 flex-1">
        <input id={`file-${item.key}-filed`} type="date" value={item.filed} max={today || undefined}
          onChange={e => onChange({filed: e.target.value})} className={fieldClass}/>
      </FieldShell>
      <IconButton label={`Remover ${item.file.name}`} onClick={onRemove} className="mb-0.5 text-danger hover:bg-danger-soft hover:text-danger">
        <Trash2 size={15} aria-hidden="true"/></IconButton>
    </div>
  </li>
}

/** Corpo do POST /processes/rooms. Título nulo volta ao automático; sem prazo, `deadline` vai nulo. */
function roomPayload(d: WizardDraft): Row {
  return {
    number: d.noNumber ? null : d.number || null,
    title: d.ownTitle?.trim() || null,
    client_side: d.clientSide || null,
    secret: d.profile.secret,
    parties: d.parties.filter(p => p.name.trim()).map(partyPayload),
    profile: {...profilePayload(d.profile), no_deadline: d.deadline.choice === 'nao'},
    members: d.profile.members,
    deadline: d.deadline.choice === 'sim' ? {title: d.deadline.title.trim() || 'Prazo', start: d.deadline.start,
      amount: Number(d.deadline.amount), unit: d.deadline.unit, owner: null} : null,
  }
}

function ReviewStep({draft, title, rows, phase, result, goTo, onOpen, onClose}: {draft: WizardDraft; title: string;
  rows: Record<string, RowState>; phase: Phase; result: Result | null; goTo: (step: number) => void; onOpen: () => void;
  onClose: () => void}) {
  const profile = draft.profile
  const [client, adverse] = draft.parties
  const extra = draft.parties.slice(2).filter(p => p.name.trim())
  const blank = (text: string) => <span className="text-mute">{text}</span>
  const deadlineText = draft.deadline.choice === 'sim'
    ? `${draft.deadline.title || 'Prazo'}: ${draft.deadline.amount} ${draft.deadline.unit}, início ${day(draft.deadline.start)}`
    : draft.deadline.choice === 'nao' ? 'Sem prazo correndo'
      : draft.deadline.choice === 'nao-sei' ? 'Ainda não sabemos' : ''
  const card = (label: string, at: number, body: ReactNode) => <section className="rounded-xl bg-paper p-4 ring-1 ring-line">
    <div className="mb-2 flex items-center justify-between gap-3">
      <h3 className="text-sm font-semibold text-ink">{label}</h3>
      {phase === 'editing' && <Button size="sm" variant="link" onClick={() => goTo(at)}>Editar</Button>}
    </div>
    <div className="space-y-1.5 text-sm text-ink-2">{body}</div>
  </section>

  if (phase === 'done' && result) return <div className="space-y-5">
    <Notice tone={result.failed ? 'warn' : 'ok'} role="status" icon={<Check size={16} aria-hidden="true"/>} title="Sala criada">
      {plural(result.attached, 'peça anexada', 'peças anexadas')}{result.failed ? `, ${result.failed} com falha.` : '.'}
      {result.notes.map(note => <span key={note} className="block">{note}</span>)}
    </Notice>
    <FileStates files={draft.files} rows={rows}/>
    <div className="flex flex-wrap items-center justify-end gap-2">
      <Button variant="secondary" onClick={onClose}>Fechar</Button>
      <Button variant="primary" onClick={onOpen}>Abrir sala</Button>
    </div>
  </div>

  return <div className="space-y-4">
    <p className="text-sm text-mute">Confira antes de criar. Campos em branco podem ser completados depois, no painel da sala.</p>
    {card('Processo', 0, <>
      <p>{draft.noNumber ? blank('Sem número CNJ (pré-processual ou não distribuído)') : <span className="font-mono">{draft.number}</span>}</p>
      <p>Classe: {profile.classe || blank('não informada')}</p>
      <p>Vara: {profile.courtUnit || blank('não informada')}</p>
      <p>Distribuição: {profile.filed ? day(profile.filed) : blank('não informada')}</p>
      {profile.secret && <Badge tone="red">Segredo de justiça</Badge>}
    </>)}
    {card('Partes e cliente', 1, <>
      <p>Cliente: <span className="font-semibold text-ink">{client.name || blank('não informado')}</span>
        {draft.clientSide && <span className="text-mute"> · {draft.clientSide}</span>}</p>
      <p>Parte contrária: {adverse.name || blank('não informada')}</p>
      {extra.length > 0 && <p>Outras partes: {extra.map(p => p.name).join(', ')}</p>}
      <p>Nome da sala: <span className="text-ink">{draft.ownTitle?.trim() || title}</span></p>
    </>)}
    {card('Caso', 2, <>
      <p>Área: {profile.area || blank('não informada')}</p>
      <p>Fase: {profile.phase ? phaseLabel(profile.phase) : blank('não informada (você pode completar depois)')}</p>
      <p>Valor da causa: {profile.value ? `R$ ${profile.value}` : blank('não informado')}</p>
      <p>Risco: {profile.risk ? risks.find(([v]) => v === profile.risk)?.[1] : blank('não avaliado')}</p>
      <p>Objetivo: {profile.objective ? `${profile.objective.length} caracteres · ${profile.objectiveAi ? 'usado pela IA' : 'não enviado à IA'}`
        : blank('não informado')}</p>
      <p>Contratos: {profile.contracts.length ? profile.contracts.join(', ') : blank('nenhum')}</p>
    </>)}
    {card('Equipe, prazo e peças', 3, <>
      <p>Equipe: {profile.members.length} {profile.members.length === 1 ? 'pessoa' : 'pessoas'}
        {profile.owner ? ` · responsável: ${profile.owner}` : ''}</p>
      <p>Prazo: {deadlineText || blank('não respondido (você pode completar depois)')}</p>
      <p>Peças: {draft.files.length ? draft.files.map(f => `${f.file.name} (${f.piece})`).join(' · ') : blank('nenhuma')}</p>
    </>)}
    <FileStates files={draft.files} rows={rows}/>
    {phase === 'sending' && <p role="status" className="text-xs text-mute">Criando a sala e anexando as peças…</p>}
  </div>
}

/** Estado por arquivo durante e depois do envio. Cada falha mostra a mensagem do servidor. */
function FileStates({files, rows}: {files: DraftFile[]; rows: Record<string, RowState>}) {
  if (!files.length || !Object.keys(rows).length) return null
  const label: Record<RowState['state'], string> = {aguardando: 'aguardando', enviando: 'enviando…', anexada: 'anexada', erro: 'falhou'}
  return <ul aria-live="polite" className="space-y-1.5">
    {files.map(f => {
      const state = rows[f.key]
      if (!state) return null
      return <li key={f.key} className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-sunk/60 px-3 py-2 text-sm">
        <span className="min-w-0 truncate text-ink">{f.file.name}</span>
        <span className={cn('flex flex-wrap items-center gap-2 text-xs font-medium',
          state.state === 'erro' ? 'text-danger' : state.state === 'anexada' ? 'text-ok' : 'text-mute')}>
          {state.state === 'anexada' && <Check size={13} aria-hidden="true"/>}{label[state.state]}
          {state.message && <span className="block w-full font-normal">{state.message}</span>}
        </span>
      </li>
    })}
  </ul>
}
