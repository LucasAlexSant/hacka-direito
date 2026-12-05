import { useState } from 'react'
import { ArrowRight, BookOpen, Activity, Play, Scale, ShieldCheck, Zap } from 'lucide-react'
import { useData } from '../lib/api'
import { day, type Row } from '../lib/utils'
import type { DocLink } from '../lib/types'
import { Badge, Button, Card, PageHeader, Select, SectionTitle, Table, Notice } from '../components/ui'

export function Policies({revision, docLink}: {revision: number; docLink: DocLink}) {
  const policies = useData<Row[]>('/policies', [], revision)
  const rules = useData<Row[]>('/rules', [], revision)
  return <div className="space-y-8">
    <PageHeader eyebrow="Acervo e regras" title="Políticas e regras" description="Versões publicadas, minutas e regras vigentes." />
    {policies.map(p => <Card key={p.id} title={p.name} icon={<BookOpen size={16}/>}>
      <Table headers={['Documento', 'Versão', 'Vigência', 'Estado']}
        rows={p.documents.map((d: Row) => [docLink(d.id, d.title), d.version, day(d.start) + ' – ' + day(d.end), <Badge>{d.status}</Badge>])}/>
    </Card>)}
    <Card title="Regras vigentes" icon={<Scale size={16}/>}>
      <Table headers={['Regra', 'Campo', 'Operador', 'Valor', 'Responsável', 'Evidência']}
        rows={rules.map(r => [r.name, r.field, r.operator, String(r.expected), r.department, docLink(r.document, r.document + ' · ' + r.section)])}/>
    </Card>
  </div>
}

export function Decisions({revision, docLink, roles, open}: {revision: number; docLink: DocLink; roles: Row; open: (id: string) => void}) {
  const exceptions = useData<Row[]>('/exceptions', [], revision)
  const decisions = useData<Row[]>('/decisions', [], revision)
  const contracts = useData<Row[]>('/contracts', [], revision)
  const [supplier, setSupplier] = useState('DataCloud')
  const pool = contracts.filter(c => !supplier || c.supplier === supplier)
  const applies = (r: Row) => pool.some(c => c.id === r.contract)
  const exceptionDocs = new Set(exceptions.map(e => e.document))
  return <div className="space-y-8">
    <PageHeader eyebrow="Governança" title="Decisões e exceções" description="Aprovações por versão e escopo de cada exceção.">
      <Select aria-label="Fornecedor" value={supplier} onChange={e => setSupplier(e.target.value)} className="w-56">
        <option value="">Todos os fornecedores</option>
        {[...new Set(contracts.map(c => c.supplier))].map(id => <option key={id}>{id}</option>)}
      </Select>
    </PageHeader>
    <Card title="Exceções" icon={<Scale size={16}/>}>
      <Table headers={['Contrato', 'Limite', 'Escopo', 'Aprovador', 'Validade', 'Evidência']} rows={exceptions.filter(applies).map(e => [
        <Button variant="link" size="sm" onClick={() => open(e.contract)}>{e.contract}</Button>,
        <span className="font-semibold text-ink tabular-nums">{e.limit}%</span>,
        e.reusable ? 'Reutilizável para o fornecedor' : 'Exclusivo deste contrato',
        roles[e.actor]?.[0],
        day(e.date) + (e.end ? ' até ' + day(e.end) : ' · sem data final'),
        docLink(e.document, 'Ver autorização'),
      ])}/>
    </Card>
    <Card title="Decisões e aprovações" icon={<ShieldCheck size={16}/>}>
      <Table headers={['Decisão', 'Contrato e versão', 'Responsável', 'Data', 'Evidência']} rows={decisions
        .filter(d => applies(d) && !exceptionDocs.has(d.document)).map(d => [
          d.title,
          <Button variant="link" size="sm" onClick={() => open(d.contract)}>{d.contract} · {d.version?.split('-').at(-1)}</Button>,
          roles[d.actor]?.[0], day(d.date), d.document ? docLink(d.document, 'Ver documento') : d.review,
        ])}/>
    </Card>
  </div>
}

export function Impact({revision, busy, actor, setActor, action, docLink, open}: {revision: number; busy: boolean; actor: string;
  setActor: (actor: string) => void; action: (p: string, l: string) => Promise<Row | undefined>; docLink: DocLink; open: (id: string) => void}) {
  const policies = useData<Row[]>('/policies', [], revision)
  const documents: Row[] = policies.flatMap((p: Row) => p.documents || [])
  const current = documents.find(d => d.status === 'vigente')
  const draft = documents.find(d => d.status === 'minuta')
  const [preview, setPreview] = useState<Row>()
  const change: Row | undefined = preview?.changes?.[0]
  async function simulate() {
    const rows = await action('/impact/preview', 'Análise de impacto')
    if (rows) setPreview(rows)
  }
  async function publish() {
    if (!draft || !confirm(`Publicar a minuta v${draft.version} na data de referência da simulação?`)) return
    // A resposta da publicação traz o mesmo quadro de impacto, já com as tarefas de reavaliação registradas.
    const result = await action('/policies/' + encodeURIComponent(draft.id) + '/publish', 'Publicação da política')
    if (result) setPreview(result)
  }
  return <div className="space-y-8">
    <PageHeader eyebrow="Governança" title="Análise de impacto" description="Compare as versões da política e antecipe os efeitos nos contratos.">
      {draft && <Badge>minuta v{draft.version}</Badge>}
    </PageHeader>
    <Card title={change?.name || 'Limite de multa'} icon={<Zap size={16}/>}>
      <div className="grid gap-4 p-6 md:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] md:items-center">
        <div className="space-y-3 rounded-2xl bg-sunk p-6 ring-1 ring-line">
          <p className="text-xs font-semibold tracking-wider text-mute uppercase">Vigente · v{current?.version ?? '—'}</p>
          <p className="font-display text-5xl leading-none font-medium tracking-tight text-ink tabular-nums">{change ? `${change.old}%` : '—'}</p>
          {current && docLink(current.id, 'Abrir versão')}
        </div>
        <ArrowRight size={22} aria-hidden="true" className="mx-auto text-faint"/>
        <div className="space-y-3 rounded-2xl bg-brand-soft p-6 ring-1 ring-brand/15">
          <p className="text-xs font-semibold tracking-wider text-brand/80 uppercase">Minuta · v{draft?.version ?? '—'}</p>
          <p className="font-display text-5xl leading-none font-medium tracking-tight text-brand tabular-nums">{change ? `${change.new}%` : '—'}</p>
          {draft && docLink(draft.id, 'Abrir versão')}
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-line px-6 py-4">
        <Button variant={preview ? 'secondary' : 'primary'} disabled={busy} onClick={simulate}>
          <Play size={16}/>{draft ? (preview ? 'Atualizar simulação' : 'Simular impacto') : 'Consultar impacto'}
        </Button>
        {preview && draft && (actor === 'ricardo'
          ? <Button variant="primary" disabled={busy} onClick={publish}>Publicar minuta v{draft.version}</Button>
          : <Button disabled={busy} onClick={() => setActor('ricardo')}>Usar perfil de Ricardo Almeida para publicar</Button>)}
      </div>
    </Card>
    {preview && <Card title={`${preview.affected} ${preview.affected === 1 ? 'contrato' : 'contratos'} com impacto potencial`} icon={<Activity size={16}/>}>
      <Table headers={['Contrato', 'Multa', 'Classificação', 'Evidências', 'Caminho']} rows={preview.rows.map((r: Row) => [
        <Button variant="link" size="sm" onClick={() => open(r.contract)}>{r.supplier}</Button>,
        <span className="tabular-nums">{r.penalty}%</span>,
        <Badge>{r.status}</Badge>,
        <div className="flex flex-wrap gap-x-3 gap-y-1.5">{r.documents.map((id: string) => <span key={id}>{docLink(id)}</span>)}
          {r.exception && docLink(r.exception.document, 'Exceção')}</div>,
        <details className="group">
          <summary className="cursor-pointer list-none text-sm font-medium text-brand underline decoration-brand/30 underline-offset-4 [&::-webkit-details-marker]:hidden">Ver relações</summary>
          <p className="mt-2 max-w-md text-xs leading-relaxed text-mute">{r.path.join(' → ')}</p>
        </details>,
      ])}/>
      {preview.tasks?.length > 0 && <div className="space-y-3 border-t border-line p-6">
        <SectionTitle count={preview.tasks.length}>Reavaliações registradas</SectionTitle>
        <ul className="space-y-2">{preview.tasks.map((t: Row) => <li key={t.id} className="text-sm text-ink-2">{t.supplier} · {t.state}</li>)}</ul>
      </div>}
    </Card>}
    {!preview && <Notice>Simule para ver o efeito da minuta nos contratos.</Notice>}
  </div>
}
