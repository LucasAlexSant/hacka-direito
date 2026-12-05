import { api, waitForJob } from '../../lib/api'
import type { Row } from '../../lib/utils'

/** Peças de polo e do juízo têm teses ou decisões para extrair. */
export const extractable = (side?: string | null) => side === 'Polo ativo' || side === 'Polo passivo' || side === 'Juízo'

/** Andamento da extração de uma peça: texto do estágio, ou o motivo da falha. */
export type Progress = {text: string; error?: boolean}

/** Provedores de dados não respondem por IA: DataJud e webhook de notificações. */
const DATA_PROVIDERS = ['datajud', 'webhook']

/** Há IA aprovada e configurada em `LEXGRAPH_APPROVED_PROVIDERS`? Só então a extração automática roda. */
export async function aiReady(): Promise<boolean> {
  const {providers} = await api('/governance/providers')
  return (providers as Row[]).some(p => p.approved && p.configured && !DATA_PROVIDERS.includes(p.id))
}

/** Extrai teses (peça de polo) ou decisão (peça do juízo) como tarefa em segundo plano. `onStage` recebe o andamento. */
export async function extractTheses(processId: string, doc: string, onStage: (stage: string) => void) {
  const path = '/processes/' + encodeURIComponent(processId) + '/documents/' + encodeURIComponent(doc) + '/arguments/extract'
  const job = await api(path, {})
  return waitForJob(job.id, onStage)
}
