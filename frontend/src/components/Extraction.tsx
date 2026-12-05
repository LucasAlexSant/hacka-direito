import { useState, type FormEvent } from 'react'
import { Check, FileUp } from 'lucide-react'
import { type Row } from '../lib/utils'
import { Badge, Button, Field, fieldClass, Hint, Notice } from './ui'

type Run = (path: string, payload: object | FormData, label: string, method?: 'DELETE') => Promise<Row | undefined>

/** Valor digitado no formulário para o tipo do campo. Texto que não couber no tipo segue para o servidor, que recusa. */
function parse(type: string, raw: string): unknown {
  if (type === 'boolean') return raw === 'sim' ? true : raw === 'nao' ? false : null
  const text = raw.trim()
  if (!text) return null
  const number = Number(text.replace(',', '.'))
  return Number.isFinite(number) ? number : text
}

function initial(field: Row): string {
  if (field.type === 'boolean') return field.value === true ? 'sim' : field.value === false ? 'nao' : ''
  return field.value == null ? '' : String(field.value)
}

/** Proposta de campos de uma nova versão: o documento é lido, a pessoa confere cada valor e confirma. Nada entra
 * no motor de regras antes da confirmação. */
export function ExtractionPanel({id, busy, run}: {id: string; busy: boolean; run: Run}) {
  const [extraction, setExtraction] = useState<Row>()
  const [values, setValues] = useState<Record<string, string>>({})

  async function propose(file: File) {
    const data = new FormData()
    data.append('file', file)
    const document = await run('/documents/upload', data, 'Envio do documento')
    if (!document) return
    const record = await run('/contracts/' + encodeURIComponent(id) + '/extractions', {document: document.id}, 'Proposta de campos')
    if (!record) return
    setExtraction(record)
    setValues(Object.fromEntries((record.fields as Row[]).map(field => [field.field, initial(field)])))
  }

  async function confirm(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!extraction) return
    const fields = Object.fromEntries((extraction.fields as Row[]).map(field => [field.field, parse(field.type, values[field.field] ?? '')]))
    const result = await run('/contracts/' + encodeURIComponent(id) + '/versions', {extraction: extraction.id, fields},
      'Confirmação da nova versão')
    if (result) {
      setExtraction(undefined)
      setValues({})
    }
  }

  return <div className="space-y-5">
    <Field label="Documento revisado (TXT, Markdown ou JSON)">
      <input type="file" accept=".txt,.md,.json" disabled={busy} className="text-sm text-ink-2 file:mr-3 file:rounded-lg file:border-0 file:bg-sunk file:px-3 file:py-2 file:font-medium file:text-ink-2 hover:file:bg-line"
        onChange={event => {
          const file = event.target.files?.[0]
          event.target.value = ''
          if (file) propose(file)
        }}/>
    </Field>

    {!extraction && <Hint>Envie o texto da versão revisada. A leitura sugere os valores e mostra o trecho de cada um; você confirma antes de qualquer análise.</Hint>}

    {extraction && <form className="space-y-5" onSubmit={confirm}>
      <Notice tone={extraction.source === 'modelo' ? 'brand' : 'neutral'}>
        Proposta por {extraction.source === 'modelo' ? 'modelo de IA, com trecho conferido no texto' : 'regras de leitura (sem provedor de IA aprovado)'}.
        Confirme ou corrija cada valor. Campos vazios ficam sem valor.
      </Notice>
      <div className="space-y-4">
        {(extraction.fields as Row[]).map(field => <div key={field.field} className="grid gap-3 rounded-xl bg-sunk/60 p-4 ring-1 ring-line md:grid-cols-[minmax(0,1fr)_200px] md:items-start">
          <div className="min-w-0 space-y-2">
            <p className="text-sm font-medium text-ink">{field.label}</p>
            {field.excerpt
              ? <p className="border-l-2 border-brand/40 pl-3 text-sm leading-relaxed text-ink-2">“{field.excerpt}”
                <span className="block pt-1 text-xs text-mute">Seção: {field.section}</span></p>
              : <p className="text-sm text-mute">Nenhum trecho conferido para este campo.</p>}
            <div className="flex flex-wrap gap-2">
              <Badge tone={field.grounded ? 'green' : 'muted'}>{field.grounded ? 'trecho conferido' : 'sem trecho conferido'}</Badge>
              {field.value != null && <Badge>confiança {Math.round(Number(field.confidence) * 100)}%</Badge>}
            </div>
          </div>
          <Field label="Valor confirmado">
            {field.type === 'boolean'
              ? <select className={fieldClass} value={values[field.field] ?? ''} disabled={busy}
                  onChange={event => setValues(current => ({...current, [field.field]: event.target.value}))}>
                <option value="">Não informado</option>
                <option value="sim">Sim</option>
                <option value="nao">Não</option>
              </select>
              : <input className={fieldClass} inputMode="decimal" value={values[field.field] ?? ''} disabled={busy}
                  placeholder="Não informado"
                  onChange={event => setValues(current => ({...current, [field.field]: event.target.value}))}/>}
          </Field>
        </div>)}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" variant="primary" disabled={busy}><Check size={15}/>Confirmar e revisar</Button>
        <Button variant="link" disabled={busy} onClick={() => {setExtraction(undefined); setValues({})}}>Descartar proposta</Button>
      </div>
    </form>}
    {!extraction && <p className="flex items-center gap-2 text-xs text-mute"><FileUp size={14} aria-hidden="true"/>Cada nova versão gera uma revisão completa.</p>}
  </div>
}
