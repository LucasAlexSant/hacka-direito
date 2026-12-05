import { useEffect, useRef, useState, type KeyboardEvent } from 'react'
import { AnimatePresence, motion } from 'motion/react'
import { FileText, Play, Search } from 'lucide-react'
import { api } from '../lib/api'
import { pages } from '../lib/catalog'
import { cn, type Row } from '../lib/utils'

const normalize = (text: string) => text.normalize('NFD').replace(/\p{Diacritic}/gu, '').toLowerCase()

type Item = {key: string; label: string; hint: string; icon: typeof FileText; run: () => void}

export function CommandPalette({open, close, go, openDocument, startGuide}: {open: boolean; close: () => void;
  go: (page: string) => void; openDocument: (id: string) => void; startGuide: () => void}) {
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const [docs, setDocs] = useState<Row[]>([])
  const input = useRef<HTMLInputElement>(null)
  const needle = normalize(query.trim())

  useEffect(() => {
    if (!open) return
    setQuery(''); setActive(0); setDocs([])
    requestAnimationFrame(() => input.current?.focus())
  }, [open])

  useEffect(() => {
    if (!open || query.trim().length < 2) {setDocs([]); return}
    let live = true
    const timer = window.setTimeout(() => {
      api('/documents?' + new URLSearchParams({q: query.trim()}))
        .then(rows => {if (live) setDocs(rows.slice(0, 6))})
        .catch(() => {if (live) setDocs([])})
    }, 220)
    return () => {live = false; window.clearTimeout(timer)}
  }, [query, open])

  const pageItems: Item[] = pages.filter(([, label]) => !needle || normalize(label).includes(needle))
    .map(([id, label, icon]) => ({key: 'page-' + id, label, hint: 'Página', icon, run: () => go(id)}))
  const actionItems: Item[] = needle && !normalize('roteiro guiado').includes(needle) ? []
    : [{key: 'guide', label: 'Ver roteiro guiado', hint: 'Ação', icon: Play, run: startGuide}]
  const docItems: Item[] = docs.map(doc => ({key: 'doc-' + doc.id, label: doc.title, hint: doc.id + ' · ' + doc.type,
    icon: FileText, run: () => openDocument(doc.id)}))
  const items = [...pageItems, ...actionItems, ...docItems]

  function onKey(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'ArrowDown') {e.preventDefault(); setActive(i => Math.min(items.length - 1, i + 1))}
    else if (e.key === 'ArrowUp') {e.preventDefault(); setActive(i => Math.max(0, i - 1))}
    else if (e.key === 'Enter') {
      e.preventDefault()
      const item = items[active]
      if (item) {close(); item.run()}
    }
    else if (e.key === 'Escape') close()
  }

  return <AnimatePresence>
    {open && <motion.div key="palette" className="fixed inset-0 z-50 flex items-start justify-center px-4 pt-[14vh]"
      initial={{opacity: 0}} animate={{opacity: 1}} exit={{opacity: 0}} transition={{duration: 0.15}}>
      <button type="button" aria-label="Fechar busca" onClick={close} className="absolute inset-0 cursor-default bg-ink/35 backdrop-blur-sm"/>
      <motion.div role="dialog" aria-modal="true" aria-label="Buscar"
        className="relative w-full max-w-xl overflow-hidden rounded-2xl bg-paper shadow-float ring-1 ring-line"
        initial={{opacity: 0, y: -8, scale: 0.98}} animate={{opacity: 1, y: 0, scale: 1}} exit={{opacity: 0, y: -6, scale: 0.98}}
        transition={{duration: 0.18, ease: [0.2, 0.7, 0.2, 1]}}>
        <div className="flex items-center gap-3 border-b border-line px-4">
          <Search size={18} aria-hidden="true" className="shrink-0 text-mute"/>
          <input ref={input} role="combobox" aria-expanded="true" aria-controls="palette-list" aria-autocomplete="list"
            aria-activedescendant={items[active] ? 'palette-' + items[active].key : undefined}
            value={query} onKeyDown={onKey} placeholder="Ir para uma página ou buscar um documento"
            onChange={e => {setQuery(e.target.value); setActive(0)}}
            className="h-14 w-full min-w-0 bg-transparent text-[15px] text-ink outline-none placeholder:text-faint"/>
          <kbd className="shrink-0 rounded border border-line bg-sunk px-1.5 font-mono text-[11px] text-mute">Esc</kbd>
        </div>
        <ul id="palette-list" role="listbox" aria-label="Resultados" className="max-h-[50vh] overflow-y-auto p-2">
          {items.map((item, i) => {
            const Icon = item.icon
            const selected = i === active
            return <li key={item.key} id={'palette-' + item.key} role="option" aria-selected={selected}
              onMouseEnter={() => setActive(i)} onClick={() => {close(); item.run()}}
              className={cn('flex cursor-pointer items-center gap-3 rounded-xl px-3 py-2.5 transition-colors',
                selected ? 'bg-brand-soft text-brand' : 'text-ink-2')}>
              <Icon size={17} aria-hidden="true" className="shrink-0"/>
              <span className="min-w-0 flex-1">
                <span className="block truncate text-sm font-medium text-ink">{item.label}</span>
                <span className="block truncate text-xs text-mute">{item.hint}</span>
              </span>
            </li>
          })}
          {!items.length && <li className="px-3 py-10 text-center text-sm text-mute">Nenhum resultado para “{query.trim()}”.</li>}
        </ul>
        <div className="flex gap-4 border-t border-line bg-sunk px-4 py-2.5 text-xs text-mute">
          <span>↑ ↓ navegar</span><span>Enter abrir</span><span>Esc fechar</span>
        </div>
      </motion.div>
    </motion.div>}
  </AnimatePresence>
}
