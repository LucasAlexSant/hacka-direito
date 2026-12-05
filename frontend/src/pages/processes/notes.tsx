import { useState } from 'react'
import { StickyNote, Trash2 } from 'lucide-react'
import { useData } from '../../lib/api'
import { day, type Row } from '../../lib/utils'
import type { CaseDocument, Note, Run } from '../../lib/types'
import { Button, Hint, IconButton, SectionTitle, fieldClass } from '../../components/ui'
import { pieceLabel } from './CaseFiles'

const enc = encodeURIComponent

/** Nota da equipe, criada a partir de uma peça (com a seção aberta) ou de uma tese. Começa fora da IA: só entra nas
 * análises e no chat se o campo "Usar nas análises de IA" estiver marcado. */
export function NoteAction({processId, document, section, argument, busy, run, label = 'Nota'}: {processId: string;
  document?: string | null; section?: string | null; argument?: string | null; busy: boolean; run: Run; label?: string}) {
  const [open, setOpen] = useState(false)
  const [text, setText] = useState('')
  const [ai, setAi] = useState(false)
  const [saving, setSaving] = useState(false)

  async function save() {
    if (!text.trim() || saving) return
    setSaving(true)
    const created = await run('/processes/' + enc(processId) + '/notes', {text: text.trim(), document: document || null,
      section: section || null, argument: argument || null, ai}, 'Nota da equipe')
    setSaving(false)
    if (created) {setText(''); setAi(false); setOpen(false)}
  }

  return <>
    <Button size="sm" variant="ghost" disabled={busy} aria-expanded={open} onClick={() => setOpen(o => !o)}>
      <StickyNote size={14} aria-hidden="true"/>{label}</Button>
    {open && <form className="basis-full space-y-2.5 rounded-xl bg-sunk/70 p-3 ring-1 ring-line"
      onSubmit={e => {e.preventDefault(); void save()}}>
      <label className="block">
        <span className="sr-only">Texto da nota</span>
        <textarea value={text} maxLength={4000} rows={3} onChange={e => setText(e.target.value)} className={fieldClass}
          placeholder="Escreva a nota para a equipe"/>
      </label>
      <label className="flex items-center gap-2 text-xs text-ink-2">
        <input type="checkbox" checked={ai} onChange={e => setAi(e.target.checked)} className="accent-brand"/>
        Usar nas análises de IA
      </label>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" type="submit" variant="primary" disabled={saving || !text.trim()}>Salvar nota</Button>
        <Button size="sm" variant="ghost" onClick={() => setOpen(false)}>Cancelar</Button>
      </div>
    </form>}
  </>
}

/** Notas da sala na Visão (Resumo). O seletor de IA mostra e altera o que a IA pode ler; apagar é do autor ou de quem
 * tem acesso a todos os processos, e a API recusa o resto. */
export function NotesPanel({item, revision, run, pieces}: {item: Row; revision: number; run: Run;
  pieces: Map<string, CaseDocument>}) {
  const notes: Note[] = useData<Note[]>('/processes/' + enc(item.id) + '/notes', [], revision)
  const aiCount = notes.filter(n => n.ai).length
  return <section aria-label="Notas da equipe" className="space-y-4">
    <SectionTitle count={notes.length} hint={notes.length ? `${aiCount} liberada${aiCount === 1 ? '' : 's'} para a IA` : undefined}>
      Notas da equipe</SectionTitle>
    {!notes.length ? <Hint>Nenhuma nota. Use “Nota” ao lado de uma peça aberta ou de uma tese.</Hint>
      : <ul className="divide-y divide-line rounded-xl ring-1 ring-line">
        {notes.map(note => {
          const doc = note.document ? pieces.get(note.document) : undefined
          return <li key={note.id} className="flex flex-col gap-2 p-4 sm:flex-row sm:items-start sm:justify-between">
            <div className="min-w-0 space-y-1.5">
              <p className="text-sm leading-relaxed whitespace-pre-line text-ink">{note.text}</p>
              <p className="text-xs text-mute">
                {doc ? `${pieceLabel(doc)}${note.section ? ' · ' + note.section : ''}` : null}
                {note.argument ? `Tese ${note.argument}` : null}
                {(doc || note.argument) ? ' · ' : ''}{note.actor} · {day(note.date)}
              </p>
            </div>
            <div className="flex shrink-0 items-center gap-2">
              <label className="flex items-center gap-2 text-xs text-ink-2">
                <input type="checkbox" checked={note.ai} className="accent-brand"
                  onChange={() => run('/notes/' + enc(note.id), {ai: !note.ai}, 'Uso da nota pela IA', 'PATCH')}/>
                Usar nas análises de IA
              </label>
              <IconButton label={`Apagar nota de ${note.actor}`} className="text-danger hover:bg-danger-soft hover:text-danger"
                onClick={() => confirm('Apagar esta nota? Ela sai também do que a IA lê.') && run('/notes/' + enc(note.id), {}, 'Remoção da nota', 'DELETE')}>
                <Trash2 size={15} aria-hidden="true"/></IconButton>
            </div>
          </li>
        })}
      </ul>}
  </section>
}

