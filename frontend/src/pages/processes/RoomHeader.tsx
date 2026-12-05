import { useState, type MouseEvent, type ReactNode } from 'react'
import { Check, Copy, Lock, MessageSquare, MoreHorizontal, Trash2 } from 'lucide-react'
import { useData } from '../../lib/api'
import { maskedCpf } from '../../lib/profile'
import type { CaseDocument, DocLink, Run } from '../../lib/types'
import type { Row } from '../../lib/utils'
import { Badge, Button, Drawer } from '../../components/ui'
import { ChatPanel } from './chat'
import { ClientNotice } from './ClientNotice'
import { PieceTag } from './CaseFiles'

/** Cabeçalho da sala: o caso nomeado pelas partes (cliente primeiro), o número CNJ como identificador e as ações.
 * Seletor de polo e equipe saem daqui: ficam na gaveta "Editar ficha". */
export function RoomHeader({item, revision, busy, run, remove, docLink, pieces, edit}: {item: Row; revision: number;
  busy: boolean; run: Run; remove: () => void; docLink: DocLink; pieces: Map<string, CaseDocument>; edit: (section?: string) => void}) {
  const [chat, setChat] = useState(false)
  const [copied, setCopied] = useState(false)
  const path = '/processes/' + encodeURIComponent(item.id)
  const cnj = item.cnj
  const clientSide: string = item.client?.side || ''
  const parties: Row[] = item.parties || []
  const clients = parties.filter(p => p.client)
  const others = parties.filter(p => !p.client)
  const critical = (item.alerts || []).filter((a: Row) => a.level === 'alta').length
  const datajud = useData<Row | null>(item.number ? '/processes/cnj?number=' + encodeURIComponent(item.number) : '', null, revision)
  const canSync = Boolean(item.number) && datajud?.datajud === true
  // Consulta da situação do CNPJ: só aparece com o provedor BrasilAPI aprovado e uma parte com CNPJ declarado.
  const providers = useData<Row | null>('/governance/providers', null, revision)
  const canCheckCnpj = Array.isArray(providers?.approved) && providers.approved.includes('brasilapi')
    && (item.parties || []).some((p: Row) => Boolean(p.cnpj))
  const profile: Row = item.profile || {}
  const opposite = clientSide === 'Polo ativo' ? 'Polo passivo' : 'Polo ativo'

  function copyNumber() {
    if (!item.number) return
    void navigator.clipboard?.writeText(item.number)
    setCopied(true)
    window.setTimeout(() => setCopied(false), 2000)
  }
  function menuAction(event: MouseEvent<HTMLButtonElement>, action: () => void) {
    (event.currentTarget.closest('details') as HTMLDetailsElement | null)?.removeAttribute('open')
    action()
  }

  return <div className="space-y-5">
    <div className="flex flex-wrap items-start justify-between gap-4">
      <div className="min-w-[min(100%,18rem)] flex-1 space-y-2.5">
        <div className="flex flex-wrap items-center gap-2">
          {cnj ? <Badge tone={cnj.valid ? 'green' : 'red'}>{cnj.valid ? 'CNJ válido' : 'Dígito verificador inválido'}</Badge>
            : <Badge tone="amber">Sem número CNJ</Badge>}
          {item.secret && <Badge tone="red"><Lock size={12} aria-hidden="true"/>Segredo de justiça</Badge>}
          {critical > 0 && <Badge tone="red">{critical} {critical === 1 ? 'alerta crítico' : 'alertas críticos'}</Badge>}
          {item.synthetic && <Badge tone="muted">Exemplo sintético</Badge>}
        </div>
        <h2 id="process-title" className="font-display text-2xl font-medium tracking-tight text-ink md:text-[1.75rem] md:leading-tight line-clamp-2">
          {item.title}</h2>
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-mute">
          {cnj ? <>
            <span className="font-mono text-[13px] text-ink-2">{item.number}</span>
            <button type="button" onClick={copyNumber} aria-label="Copiar número CNJ" title="Copiar número"
              className="grid size-6 place-items-center rounded-md text-mute hover:bg-sunk hover:text-ink">
              {copied ? <Check size={13} aria-hidden="true"/> : <Copy size={13} aria-hidden="true"/>}</button>
            {copied && <span role="status" className="text-xs text-ok">Copiado</span>}
          </> : <span>Sem número CNJ</span>}
          {[cnj?.court, profile.court_unit, item.classe, item.value?.text].filter(Boolean).map((text: string) => <span key={text}>· {text}</span>)}
        </div>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        <Button variant="secondary" onClick={() => setChat(true)}><MessageSquare size={15} aria-hidden="true"/>Perguntar à sala</Button>
        <details className="relative">
          <summary aria-label="Mais ações da sala" title="Mais ações"
            className="grid size-9 cursor-pointer list-none place-items-center rounded-lg text-mute ring-1 ring-line hover:bg-sunk hover:text-ink [&::-webkit-details-marker]:hidden">
            <MoreHorizontal size={17} aria-hidden="true"/>
          </summary>
          <div role="menu" className="absolute right-0 z-20 mt-1.5 grid w-60 gap-0.5 rounded-xl bg-paper p-1.5 shadow-float ring-1 ring-line">
            <MenuItem onClick={e => menuAction(e, () => edit('processo'))} disabled={busy}>Editar ficha</MenuItem>
            <MenuItem onClick={e => menuAction(e, () => edit('equipe'))} disabled={busy}>Equipe</MenuItem>
            {canSync && <MenuItem onClick={e => menuAction(e, () => run(path + '/datajud', {}, 'Sincronização com o DataJud'))} disabled={busy}>
              Sincronizar com o DataJud</MenuItem>}
            {canCheckCnpj && <MenuItem onClick={e => menuAction(e, () => run(path + '/cnpj', {}, 'Consulta da situação do CNPJ'))} disabled={busy}>
              Consultar situação do CNPJ</MenuItem>}
            <MenuItem danger onClick={e => menuAction(e, remove)} disabled={busy}><Trash2 size={14} aria-hidden="true"/>Remover sala</MenuItem>
          </div>
        </details>
      </div>
    </div>

    {clientSide ? <div className="grid items-stretch gap-3 md:grid-cols-2">
      <PartyCard label={`Cliente · ${clientSide}`} parties={clients} pieces={pieces} docLink={docLink} client/>
      <PartyCard label={`Parte contrária · ${opposite}`} parties={others} pieces={pieces} docLink={docLink}/>
    </div> : <div className="space-y-3">
      <div className="grid items-stretch gap-3 md:grid-cols-2">
        <PartyCard label="Polo ativo" parties={parties.filter(p => p.side === 'Polo ativo')} pieces={pieces} docLink={docLink}/>
        <PartyCard label="Polo passivo" parties={parties.filter(p => p.side === 'Polo passivo')} pieces={pieces} docLink={docLink}/>
      </div>
      <ClientNotice base={path} processId={item.id} busy={busy} run={run} notice="Defina quem é o cliente. Sem isso, as teses e o quadro não separam os lados."/>
    </div>}

    {chat && <Drawer title="Perguntar à sala" close={() => setChat(false)} width="max-w-[720px]">
      <ChatPanel item={item} revision={revision} docLink={docLink}/>
    </Drawer>}
  </div>
}

function PartyCard({label, parties, pieces, docLink, client = false}: {label: string; parties: Row[];
  pieces: Map<string, CaseDocument>; docLink: DocLink; client?: boolean}) {
  return <div className={client ? 'min-w-0 rounded-xl border-l-[3px] border-brand bg-brand-soft/30 p-4 ring-1 ring-brand/15'
    : 'min-w-0 rounded-xl bg-sunk/60 p-4 ring-1 ring-line'}>
    <p className={client ? 'text-[11px] font-semibold tracking-[.14em] text-brand uppercase' : 'text-[11px] font-semibold tracking-[.14em] text-mute uppercase'}>{label}</p>
    {parties.length ? <ul className="mt-3 space-y-3">{parties.map(p => <li key={p.name} className="min-w-0">
      <p className="font-semibold break-words text-ink">{p.name}</p>
      <p className="mt-0.5 text-xs leading-relaxed text-mute">
        {[p.role, p.cnpj ? 'CNPJ ' + p.cnpj : p.cpf ? 'CPF ' + maskedCpf(p.cpf) : null].filter(Boolean).join(' · ')}
      </p>
      {p.counsel && <p className="mt-0.5 text-xs text-mute">Advogado: {p.counsel}</p>}
      <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
        {(p.sources || []).includes('informado') && <Badge tone="brand">informado</Badge>}
        {(p.documents || []).slice(0, 3).map((doc: string) => <PieceTag key={doc} doc={doc} pieces={pieces} docLink={docLink}/>)}
        {(p.documents || []).length > 3 && <span className="text-xs text-mute">+{p.documents.length - 3}</span>}
      </div>
    </li>)}</ul> : <p className="mt-3 text-sm text-mute">{client ? 'Nenhuma parte cliente declarada.' : 'Não identificada.'}</p>}
  </div>
}

function MenuItem({children, onClick, disabled, danger = false}: {children: ReactNode; onClick: (e: MouseEvent<HTMLButtonElement>) => void;
  disabled?: boolean; danger?: boolean}) {
  return <button type="button" role="menuitem" disabled={disabled} onClick={onClick}
    className={danger ? 'flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium text-danger hover:bg-danger-soft disabled:opacity-50'
      : 'flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-sm font-medium text-ink-2 hover:bg-sunk hover:text-ink disabled:opacity-50'}>
    {children}
  </button>
}
