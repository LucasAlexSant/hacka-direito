import { useState } from 'react'
import { Play, RefreshCw, ShieldCheck, TestTube2 } from 'lucide-react'
import { useData } from '../lib/api'
import { cn, day, type Row } from '../lib/utils'
import { fieldClass, Button, Card, Hint, Notice, PageHeader, Table, Timeline } from '../components/ui'

export function Audit({revision, busy, saveFile}: {revision: number; busy: boolean;
  saveFile: (path: string, filename: string, label: string) => Promise<void>}) {
  const [entity, setEntity] = useState('')
  const [contract, setContract] = useState('')
  const [actor, setActor] = useState('')
  const [type, setType] = useState('')
  const query = new URLSearchParams({entity, contract, actor, type})
  const rows = useData<Row[]>('/audit?' + query, [], revision)
  const filters: [string, string, (v: string) => void][] = [
    ['Contrato', contract, setContract], ['Entidade', entity, setEntity], ['Usuário', actor, setActor], ['Tipo de evento', type, setType],
  ]
  return <div className="space-y-8">
    <PageHeader eyebrow="Operação" title="Auditoria" description="Histórico das operações registradas pelo workspace.">
      <Button disabled={busy} onClick={() => saveFile('/audit/export', 'auditoria.csv', 'Exportação da auditoria')}>Exportar CSV</Button>
    </PageHeader>
    <Card>
      <div className="grid gap-3 border-b border-line p-4 sm:grid-cols-2 xl:grid-cols-4">
        {filters.map(([label, value, set]) => <input key={label} aria-label={label} placeholder={label} value={value}
          onChange={e => set(e.target.value)} className={fieldClass}/>)}
      </div>
      <div className="p-6"><Timeline rows={rows}/></div>
    </Card>
  </div>
}

export function Evaluation({revision, busy, run}: {revision: number; busy: boolean;
  run: (p: string, d: object, l: string) => Promise<Row | undefined>}) {
  const result = useData<Row | null>('/evaluation/results', null, revision)
  const [k, setK] = useState(5)
  const groups = ['textual', 'contextual'].map(mode => ({mode, rows: (result?.rows || []).filter((r: Row) => r.mode === mode)}))
  const sum = (rows: Row[], key: string) => rows.reduce((a, r) => a + Number(r[key]), 0)
  const avg = (rows: Row[], key: string) => sum(rows, key) / Math.max(rows.length, 1)
  const pct = (v: number) => (v * 100).toFixed(1).replace('.', ',') + '%'
  return <div className="space-y-8">
    <PageHeader eyebrow="Operação" title="Avaliação do sistema"
      description="Experimento sobre dados sintéticos. Os resultados não representam validação em ambiente jurídico real.">
      <label className="flex items-center gap-2 text-sm text-ink-2">Documentos por consulta
        <input type="number" aria-label="Documentos por consulta" min="1" max="20" value={k} onChange={e => setK(+e.target.value)}
          className={cn(fieldClass, 'w-20 tabular-nums')}/>
      </label>
      <Button variant="primary" disabled={busy || k < 1 || k > 20} onClick={() => run('/evaluation/run', {k}, 'Avaliação comparativa')}>
        <Play size={16}/> Executar avaliação</Button>
    </PageHeader>
    <Card title="Busca textual × Context Engine" icon={<TestTube2 size={16}/>}>
      {result
        ? <Table headers={['Modo', 'Precision@' + result.k, 'Recall@' + result.k, 'Relevantes', 'Obsoletos', 'Cobertura', 'Acertos', 'Tempo médio']}
          rows={groups.map(({mode, rows}) => [mode, pct(avg(rows, 'precision')), pct(avg(rows, 'recall')), sum(rows, 'relevant'),
            sum(rows, 'obsolete'), pct(avg(rows, 'coverage')), sum(rows, 'correct') + '/' + rows.length, avg(rows, 'ms').toFixed(2) + ' ms'])}/>
        : <div className="p-6"><Hint>Execute a avaliação para comparar a busca textual com o Context Engine.</Hint></div>}
    </Card>
    {result && <Card title="Resultados por pergunta">
      <Table headers={['Pergunta', 'Modo', 'Esperados', 'Recuperados', 'Precision', 'Recall', 'Acerto', 'Tempo']}
        rows={result.rows.map((r: Row) => [r.question, r.mode, r.expected.join(', '), r.documents.join(', '), pct(r.precision), pct(r.recall), r.correct ? 'Sim' : 'Não', r.ms + ' ms'])}/>
    </Card>}
  </div>
}

export function Settings({demo, busy, reset}: {demo: Row; busy: boolean; reset: () => void}) {
  return <div className="space-y-8">
    <PageHeader eyebrow="Operação" title="Configurações" />
    <Card title="Ambiente de demonstração" icon={<ShieldCheck size={17}/>}>
      <div className="max-w-2xl space-y-5 p-6">
        <p className="text-sm text-ink-2">Data de referência da simulação · <span className="font-medium text-ink">{day(demo.date)}</span></p>
        <Notice>Os documentos são sintéticos e os perfis simulam os responsáveis pela revisão.</Notice>
        <div>
          <Button variant="danger" disabled={busy} onClick={reset}><RefreshCw size={16}/> Reiniciar demonstração</Button>
          <p className="mt-2 text-xs text-mute">Restaura o cenário inicial e apaga as alterações feitas na demonstração.</p>
        </div>
      </div>
    </Card>
  </div>
}
