import { useState } from 'react'
import { Plus, Search, Trash2 } from 'lucide-react'
import { useData } from '../lib/api'
import { cn, day, removable, type Row } from '../lib/utils'
import type { DocLink } from '../lib/types'
import { Badge, Card, fieldClass, linkClass, PageHeader, Select, Table, buttonStyles } from '../components/ui'

const types = ['Política', 'Contrato', 'E-mail', 'Conversa', 'Aprovação', 'Norma', 'Solicitação', 'Processo judicial', 'Desconhecido']
const states = ['vigente', 'substituída', 'minuta', 'em revisão', 'encerrado', 'aprovada', 'assinado', 'informal', 'histórico', 'classificação pendente', 'anexado']

export function Knowledge({revision, sources, docLink, openProcess, upload, busy, remove}: {revision: number; sources: Row[]; docLink: DocLink;
  openProcess: (id: string) => void; upload: (f: File) => void; busy: boolean; remove: (id: string, processBacked: boolean) => void}) {
  const [q, setQ] = useState('')
  const [source, setSource] = useState('')
  const [status, setStatus] = useState('')
  const [type, setType] = useState('')
  const query = new URLSearchParams({q, source, status, type})
  const docs = useData<Row[]>('/documents?' + query, [], revision)
  return <div className="space-y-8">
    <PageHeader eyebrow="Acervo" title="Documentos" description="Busque no acervo ou importe um arquivo TXT, Markdown ou JSON.">
      <label className={cn(buttonStyles('primary'), busy && 'pointer-events-none opacity-50')}>
        <Plus size={16}/>{busy ? 'Processando…' : 'Importar documento'}
        <input type="file" accept=".txt,.md,.json" disabled={busy} className="sr-only"
          onChange={e => {const file = e.target.files?.[0]; if (file) upload(file); e.target.value = ''}}/>
      </label>
    </PageHeader>
    <Card>
      <div className="flex flex-col gap-3 border-b border-line p-4 md:flex-row md:items-center">
        <label className="relative min-w-0 flex-1">
          <Search size={16} aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint"/>
          <span className="sr-only">Buscar documentos</span>
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Buscar documentos" className={cn(fieldClass, 'pl-9')}/>
        </label>
        <div className="grid gap-2 sm:grid-cols-3 md:flex">
          <Select aria-label="Fonte" value={source} onChange={e => setSource(e.target.value)} className="md:w-44">
            <option value="">Todas as fontes</option>{sources.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}</Select>
          <Select aria-label="Tipo" value={type} onChange={e => setType(e.target.value)} className="md:w-44">
            <option value="">Todos os tipos</option>{types.map(s => <option key={s}>{s}</option>)}</Select>
          <Select aria-label="Estado" value={status} onChange={e => setStatus(e.target.value)} className="md:w-44">
            <option value="">Todos os estados</option>{states.map(s => <option key={s}>{s}</option>)}</Select>
        </div>
      </div>
      <Table headers={['Documento', 'Fonte', 'Data', 'Estado', '']} rows={docs.map(d => [
        <div className="min-w-0">{docLink(d.id, d.title)}
          {d.metadata?.process && <span className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-mute">Peça da sala
            <button type="button" className={linkClass} onClick={() => openProcess(d.metadata.process)}>Abrir sala</button></span>}
          <small className="mt-0.5 block text-xs text-mute">{d.type} · {d.id}</small></div>,
        sources.find(s => s.id === d.source)?.name, day(d.date), <Badge>{d.status}</Badge>,
        removable(d) && <button type="button" aria-label={`Remover ${d.title} do acervo`} title="Remover do acervo"
          onClick={() => remove(d.id, Boolean(d.metadata?.process))}
          className="grid size-8 place-items-center rounded-lg text-mute transition-colors hover:bg-danger-soft hover:text-danger">
          <Trash2 size={16} aria-hidden="true"/></button>,
      ])}/>
    </Card>
  </div>
}
