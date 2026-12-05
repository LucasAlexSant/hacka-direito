import { useState } from 'react'
import { FileText } from 'lucide-react'
import { download } from '../../lib/api'
import type { Run } from '../../lib/types'
import { Button, Notice } from '../../components/ui'

/** Aviso de sala sem lado do cliente: dois botões que definem o cliente. Usado no quadro de teses e no cabeçalho.
 * Também traz o botão que baixa o relatório da sala em DOCX (`docs/specs/escritorio-visao.md`, lacuna L13c), para atualizar o cliente. */
export function ClientNotice({base, processId, busy, run, notice}: {base: string; processId: string; busy: boolean; run: Run;
  notice: string}) {
  return <Notice tone="warn" action={<div className="flex flex-wrap items-start gap-2">
    {['Polo ativo', 'Polo passivo'].map(side => <Button key={side} size="sm" disabled={busy}
      onClick={() => run(base, {client_side: side}, 'Lado do cliente', 'PATCH')}>O cliente é o {side}</Button>)}
    <ReportButton processId={processId}/>
  </div>}>{notice}</Notice>
}

/** Baixa o relatório da sala em DOCX (ficha, situação, prazos abertos e pendências). Falha do download aparece abaixo do botão. */
function ReportButton({processId}: {processId: string}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function save() {
    setBusy(true); setError('')
    try {
      await download('/processes/' + encodeURIComponent(processId) + '/relatorio.docx', 'relatorio-' + processId + '.docx')
    } catch (e) {
      setError((e as Error).message)
    } finally {setBusy(false)}
  }
  return <div className="space-y-1">
    <Button size="sm" disabled={busy} onClick={save}><FileText size={15} aria-hidden="true"/>Baixar relatório (DOCX)</Button>
    {error && <p role="alert" className="text-xs text-danger">{error}</p>}
  </div>
}
