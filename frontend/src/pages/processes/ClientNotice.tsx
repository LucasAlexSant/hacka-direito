import type { Run } from '../../lib/types'
import { Button, Notice } from '../../components/ui'

/** Aviso de sala sem lado do cliente: dois botões que definem o cliente. Usado no quadro de teses e no cabeçalho. */
export function ClientNotice({base, busy, run, notice}: {base: string; busy: boolean; run: Run; notice: string}) {
  return <Notice tone="warn" action={<div className="flex flex-wrap gap-2">
    {['Polo ativo', 'Polo passivo'].map(side => <Button key={side} size="sm" disabled={busy}
      onClick={() => run(base, {client_side: side}, 'Lado do cliente', 'PATCH')}>O cliente é o {side}</Button>)}
  </div>}>{notice}</Notice>
}
