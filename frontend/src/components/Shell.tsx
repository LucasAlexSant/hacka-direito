import type { Dispatch, SetStateAction } from 'react'
import { motion } from 'motion/react'
import { ArrowRight, Menu, Play, Search, Sparkles, X } from 'lucide-react'
import { cn } from '../lib/utils'
import { navSections, pages, steps } from '../lib/catalog'
import { Button, Select } from './ui'

type PageEntry = (typeof pages)[number]

export function BrandMark({className}: {className?: string}) {
  return <svg viewBox="0 0 32 32" aria-hidden="true" className={cn('size-9 shrink-0', className)}>
    <rect width="32" height="32" rx="9" fill="#1f3a5f" stroke="#3d5d86"/>
    <path d="M10.5 9.5v13h11" fill="none" stroke="#f6eedf" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round"/>
    <path d="M10.5 16.2 16.8 9.5" fill="none" stroke="#f6eedf" strokeOpacity=".55" strokeWidth="1.6" strokeLinecap="round"/>
    <circle cx="10.5" cy="9.5" r="2.3" fill="#f6eedf"/>
    <circle cx="21.5" cy="22.5" r="2.3" fill="#c9a25a"/>
  </svg>
}

export function Sidebar({page, navCurrent, open, setOpen, nav, roles, actor, setActor}: {page: string; navCurrent: string; open: boolean;
  setOpen: Dispatch<SetStateAction<boolean>>; nav: (id: string) => void; roles: Record<string, string[]>; actor: string;
  setActor: (id: string) => void}) {
  const entry = (id: string) => pages.find(p => p[0] === id)!
  const link = ([id, label, Icon]: PageEntry) => {
    const selected = navCurrent === id
    return <button key={id} type="button" aria-current={selected ? (page === id ? 'page' : 'location') : undefined}
      onClick={() => nav(id)}
      className={cn('group relative flex w-full items-center gap-3 rounded-lg px-3 py-2 text-left text-sm transition-colors',
        selected ? 'text-white' : 'text-slate-400 hover:text-slate-100')}>
      {selected && <motion.span layoutId="nav-indicator" aria-hidden="true"
        className="absolute inset-0 rounded-lg bg-white/[.07] ring-1 ring-white/[.06] ring-inset"
        transition={{type: 'spring', stiffness: 460, damping: 38}}/>}
      {selected && <span aria-hidden="true" className="absolute top-2 bottom-2 left-0 w-0.5 rounded-full bg-gold"/>}
      <Icon size={17} aria-hidden="true" className={cn('relative shrink-0 transition-colors',
        selected ? 'text-gold' : 'text-slate-500 group-hover:text-slate-300')}/>
      <span className="relative truncate">{label}</span>
    </button>
  }
  return <aside className="sticky top-0 z-30 border-b border-white/5 bg-sidebar text-slate-300 lg:fixed lg:inset-y-0 lg:left-0 lg:flex lg:w-64 lg:flex-col lg:overflow-y-auto lg:border-r lg:border-b-0">
    <div className="flex items-center justify-between gap-3 px-4 py-4 lg:px-5 lg:py-6">
      <div className="flex min-w-0 items-center gap-3">
        <BrandMark/>
        <div className="min-w-0">
          <p className="font-display text-[1.35rem] leading-none font-medium tracking-tight text-white">LexGraph</p>
          <p className="mt-1 truncate text-[11px] tracking-wide text-slate-500">Nexora · Demonstração</p>
        </div>
      </div>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open} aria-controls="main-nav"
        aria-label={open ? 'Fechar menu' : 'Abrir menu'}
        className="grid size-9 place-items-center rounded-lg text-slate-300 ring-1 ring-white/10 hover:bg-white/5 lg:hidden">
        {open ? <X size={18}/> : <Menu size={18}/>}
      </button>
    </div>
    <nav id="main-nav" aria-label="Navegação principal"
      className={cn('flex-col gap-6 px-3 pb-5', open ? 'flex' : 'hidden', 'lg:flex')}>
      {navSections.map(({name, pages: ids}) => <div key={name} role="group" aria-label={name} className="space-y-0.5">
        <p className="px-3 pb-1.5 text-[10px] font-semibold tracking-[.18em] text-slate-500 uppercase">{name}</p>
        {ids.map(id => link(entry(id)))}
      </div>)}
      <label className="block space-y-2 border-t border-white/5 pt-5">
        <span className="block px-3 text-[10px] font-semibold tracking-[.18em] text-slate-500 uppercase">Perfil simulado</span>
        <Select aria-label="Perfil simulado" value={actor} onChange={e => setActor(e.target.value)} className="w-full [&>select]:text-[13px]">
          {Object.entries(roles).map(([id, role]) => <option key={id} value={id}>{role.join(' · ')}</option>)}
        </Select>
      </label>
    </nav>
    <div className="mt-auto hidden border-t border-white/5 px-5 py-4 text-xs text-slate-500 lg:block">
      <p className="flex items-center gap-2"><span className="size-1.5 rounded-full bg-ok"/>Dados sintéticos</p>
      <p className="mt-1 text-slate-600">Perfis simulam os responsáveis pela revisão.</p>
    </div>
  </aside>
}

export function Topbar({onSearch, guided, toggleGuide}: {onSearch: () => void; guided: boolean; toggleGuide: () => void}) {
  return <header className="z-20 flex min-h-16 items-center justify-between gap-3 border-b border-line bg-canvas/85 px-4 py-3 backdrop-blur-md md:px-8 lg:sticky lg:top-0">
    <button type="button" onClick={onSearch}
      className="flex h-9 min-w-0 max-w-xl flex-1 items-center gap-2.5 rounded-lg bg-paper px-3 text-sm text-mute shadow-sm ring-1 ring-line-strong transition hover:ring-faint">
      <Search size={15} aria-hidden="true"/><span className="truncate">Buscar páginas e documentos</span>
      <kbd className="ml-auto hidden rounded border border-line bg-sunk px-1.5 font-mono text-[11px] whitespace-nowrap text-mute sm:inline">Ctrl K</kbd>
    </button>
    <Button size="sm" variant={guided ? 'secondary' : 'ghost'} onClick={toggleGuide}>
      {guided ? <X size={15}/> : <Play size={15}/>}{guided ? 'Sair do roteiro' : 'Ver roteiro'}
    </Button>
  </header>
}

export function GuideBar({step, guide}: {step: number; guide: (n: number) => void}) {
  const current = steps[step]
  return <motion.section aria-label="Roteiro guiado" initial={{opacity: 0, y: 16}} animate={{opacity: 1, y: 0}}
    transition={{type: 'spring', stiffness: 380, damping: 36}}
    className="fixed inset-x-3 bottom-3 z-30 mx-auto max-w-4xl rounded-2xl border border-line bg-paper/95 p-4 shadow-float backdrop-blur-md md:p-5 lg:inset-x-auto lg:right-8 lg:left-[calc(16rem+2rem)] lg:max-w-none">
    <div className="flex gap-1.5">
      {steps.map((s, i) => <button key={i} type="button" onClick={() => guide(i)} aria-label={`Etapa ${i + 1}: ${s[1]}`}
        aria-current={i === step ? 'step' : undefined}
        className={cn('h-1.5 flex-1 rounded-full transition-colors duration-300',
          i < step ? 'bg-brand/45' : i === step ? 'bg-brand' : 'bg-line-strong hover:bg-faint')}/>)}
    </div>
    <div className="mt-4 flex flex-col gap-4 md:flex-row md:items-center md:justify-between">
      <div className="min-w-0">
        <p className="flex items-center gap-1.5 text-[11px] font-semibold tracking-[.16em] text-gold uppercase">
          <Sparkles size={12} aria-hidden="true"/>Etapa {step + 1} de {steps.length}
        </p>
        <p className="mt-1 font-semibold text-ink">{current[1]}</p>
        <p className="mt-0.5 line-clamp-2 text-sm text-mute">{current[2]}</p>
      </div>
      <div className="flex shrink-0 gap-2">
        <Button disabled={step === 0} onClick={() => guide(step - 1)}>Anterior</Button>
        <Button variant="primary" onClick={() => guide(step === steps.length - 1 ? -1 : step + 1)}>
          {step === steps.length - 1 ? 'Concluir' : 'Próximo'}{step !== steps.length - 1 && <ArrowRight size={15}/>}
        </Button>
      </div>
    </div>
  </motion.section>
}
