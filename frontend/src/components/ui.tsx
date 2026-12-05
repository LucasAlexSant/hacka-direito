import { useEffect, useId, useRef, type ButtonHTMLAttributes, type KeyboardEvent as ReactKeyboardEvent, type ReactNode,
  type SelectHTMLAttributes } from 'react'
import { motion } from 'motion/react'
import { ChevronDown, X } from 'lucide-react'
import { cn, day, type Row } from '../lib/utils'
import type { Tone } from '../lib/types'

export const fieldClass = 'h-10 w-full min-w-0 rounded-lg border border-line-strong bg-paper px-3 text-sm text-ink shadow-sm transition placeholder:text-faint hover:border-faint focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/10 disabled:opacity-50'
export const linkClass = 'cursor-pointer text-left font-medium text-brand underline decoration-brand/30 underline-offset-[3px] transition-colors hover:decoration-brand'

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: 'primary' | 'secondary' | 'ghost' | 'danger' | 'link'
  size?: 'sm' | 'md'
}
const buttonSizes = {sm: 'h-8 px-3 text-[13px]', md: 'h-10 px-4 text-sm'}
const buttonVariants = {
  primary: 'bg-brand text-white shadow-sm hover:bg-brand-hover',
  secondary: 'bg-paper text-ink ring-1 ring-inset ring-line-strong shadow-sm hover:bg-sunk hover:ring-faint',
  ghost: 'text-ink-2 hover:bg-ink/5 hover:text-ink',
  danger: 'bg-paper text-danger ring-1 ring-inset ring-danger-line hover:bg-danger-soft',
  link: 'h-auto p-0 text-brand underline decoration-brand/30 underline-offset-4 hover:decoration-brand active:scale-100',
}
export function buttonStyles(variant: ButtonProps['variant'] = 'secondary', size: ButtonProps['size'] = 'md', className?: string) {
  return cn(
    'inline-flex items-center justify-center gap-2 whitespace-nowrap rounded-lg font-medium select-none transition-all duration-150',
    'active:scale-[.98] disabled:pointer-events-none disabled:opacity-50 [&>svg]:shrink-0',
    buttonSizes[size], buttonVariants[variant], className,
  )
}

export function Button({variant = 'secondary', size = 'md', className, children, ...props}: ButtonProps) {
  return <button className={buttonStyles(variant, size, className)} {...props}>{children}</button>
}

export function IconButton({label, className, children, ...props}: ButtonHTMLAttributes<HTMLButtonElement> & {label: string}) {
  return <button aria-label={label} title={label}
    className={cn('grid size-8 shrink-0 place-items-center rounded-lg text-mute transition-colors hover:bg-ink/5 hover:text-ink', className)}
    {...props}>{children}</button>
}

const badgeTones: Record<Tone, string> = {
  red: 'bg-danger-soft text-danger ring-danger-line',
  amber: 'bg-warn-soft text-warn ring-warn-line',
  green: 'bg-ok-soft text-ok ring-ok-line',
  muted: 'bg-sunk text-ink-2 ring-line-strong',
  brand: 'bg-brand-soft text-brand ring-brand/15',
}
export function Badge({children, tone, className}: {children: ReactNode; tone?: Tone; className?: string}) {
  const value = String(children).toLowerCase()
  const resolved: Tone = tone ?? (/^(não conforme|violação)/.test(value) ? 'red'
    : /pendente|revisão|avaliação|insuficiente|minuta/.test(value) ? 'amber'
    : /conforme|vigente|aprovad|apto/.test(value) ? 'green' : 'muted')
  return <span className={cn('inline-flex max-w-full items-center gap-1 rounded-md px-2 py-0.5 text-xs leading-5 font-medium ring-1 ring-inset', badgeTones[resolved], className)}>{children}</span>
}

export function Card({title, icon, extra, children, className}: {title?: string; icon?: ReactNode; extra?: ReactNode;
  children: ReactNode; className?: string}) {
  return <section className={cn('min-w-0 rounded-2xl bg-paper shadow-card ring-1 ring-line', className)}>
    {title && <header className="flex min-h-14 flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-3.5">
      <h2 className="flex items-center gap-2 text-[15px] font-semibold text-ink">{icon && <span className="text-mute">{icon}</span>}{title}</h2>
      {extra}
    </header>}
    {children}
  </section>
}

export function SectionTitle({icon, count, hint, children}: {icon?: ReactNode; count?: number; hint?: string; children: ReactNode}) {
  return <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
    <h3 className="flex items-center gap-2 text-[15px] font-semibold text-ink">{icon && <span className="text-mute">{icon}</span>}{children}
      {count !== undefined && <span className="rounded-md bg-sunk px-1.5 text-xs font-medium text-mute tabular-nums ring-1 ring-line">{count}</span>}
    </h3>
    {hint && <p className="text-xs text-mute">{hint}</p>}
  </div>
}

export function Hint({children, className}: {children: ReactNode; className?: string}) {
  return <p className={cn('text-sm leading-relaxed text-mute', className)}>{children}</p>
}

export function PageHeader({eyebrow, title, description, children}: {eyebrow?: string; title: string; description?: string; children?: ReactNode}) {
  return <header className="flex flex-col gap-5 md:flex-row md:items-end md:justify-between">
    <div className="min-w-0 space-y-2.5">
      {eyebrow && <p className="text-[11px] font-semibold tracking-[.18em] text-gold uppercase">{eyebrow}</p>}
      <h1 className="font-display text-4xl font-medium tracking-tight text-ink md:text-[2.75rem] md:leading-[1.05]">{title}</h1>
      {description && <p className="max-w-2xl text-[15px] leading-relaxed text-mute">{description}</p>}
    </div>
    {children && <div className="flex flex-wrap items-center gap-2">{children}</div>}
  </header>
}

const noticeTones = {
  neutral: 'bg-sunk text-ink-2 ring-line',
  brand: 'bg-brand-soft text-brand ring-brand/15',
  warn: 'bg-warn-soft text-warn ring-warn-line',
  danger: 'bg-danger-soft text-danger ring-danger-line',
  ok: 'bg-ok-soft text-ok ring-ok-line',
}
export function Notice({tone = 'neutral', icon, title, children, role, action, onClose, className}: {
  tone?: keyof typeof noticeTones; icon?: ReactNode; title?: string; children?: ReactNode; role?: 'alert' | 'status'
  action?: ReactNode; onClose?: () => void; className?: string
}) {
  return <div role={role} className={cn('flex gap-3 rounded-xl px-4 py-3 text-sm ring-1 ring-inset', noticeTones[tone], className)}>
    {icon && <span className="mt-0.5 shrink-0">{icon}</span>}
    <div className="min-w-0 flex-1 space-y-1.5">
      {title && <p className="font-semibold">{title}</p>}
      {children && <div className="leading-relaxed">{children}</div>}
      {action}
    </div>
    {onClose && <IconButton label="Fechar" onClick={onClose} className="-mr-1 -mt-1 size-7 self-start"><X size={15}/></IconButton>}
  </div>
}

const statTones = {red: 'text-danger', amber: 'text-warn', green: 'text-ok', muted: 'text-ink'}
export function Stat({label, value, note, tone = 'muted', onClick}: {label: string; value: ReactNode; note?: string;
  tone?: keyof typeof statTones; onClick?: () => void}) {
  const content = <>
    <span className="text-xs font-medium text-mute">{label}</span>
    <span className={cn('font-display text-[2rem] leading-none font-medium tracking-tight tabular-nums', statTones[tone])}>{value}</span>
    {note && <span className="truncate text-xs text-mute">{note}</span>}
  </>
  const base = 'flex min-w-0 flex-col gap-2 px-5 py-4 text-left transition-colors'
  if (onClick) return <button className={cn(base, 'group hover:bg-paper')} onClick={onClick}>
    {content}
    <span className="mt-auto h-px w-0 bg-brand transition-all duration-300 group-hover:w-8"/>
  </button>
  return <div className={base}>{content}</div>
}

export function Tabs({tabs, value, onChange, label}: {tabs: [string, string, number?][]; value: string;
  onChange: (id: string) => void; label: string}) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({})
  const uid = useId()
  function key(e: ReactKeyboardEvent<HTMLButtonElement>, index: number) {
    const move = e.key === 'ArrowRight' ? 1 : e.key === 'ArrowLeft' ? -1 : 0
    if (!move) return
    e.preventDefault()
    const next = tabs[(index + move + tabs.length) % tabs.length][0]
    onChange(next)
    refs.current[next]?.focus()
  }
  return <div role="tablist" aria-label={label} className="flex gap-1 overflow-x-auto border-b border-line px-3 [mask-image:linear-gradient(to_right,#000_calc(100%_-_2.5rem),transparent)] [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
    {tabs.map(([id, text, n], i) => {
      const selected = value === id
      return <button key={id} ref={el => {refs.current[id] = el}} type="button" role="tab" id={'tab-' + id}
        aria-selected={selected} aria-controls={'panel-' + id} tabIndex={selected ? 0 : -1}
        onClick={() => onChange(id)} onKeyDown={e => key(e, i)}
        className={cn('relative inline-flex shrink-0 items-center gap-1.5 px-2.5 pt-3.5 pb-3 text-[13.5px] font-medium transition-colors',
          selected ? 'text-ink' : 'text-mute hover:text-ink')}>
        {text}
        {n !== undefined && <span className={cn('rounded-md px-1.5 text-xs tabular-nums ring-1 ring-inset transition-colors',
          selected ? 'bg-brand-soft text-brand ring-brand/15' : 'bg-sunk text-mute ring-line')}>{n}</span>}
        {selected && <motion.span layoutId={'tab-indicator-' + uid} className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-brand"
          transition={{type: 'spring', stiffness: 500, damping: 38}}/>}
      </button>
    })}
  </div>
}

export function Segmented({options, value, onChange, label}: {options: [string, string, number?][]; value: string;
  onChange: (id: string) => void; label: string}) {
  return <div role="group" aria-label={label} className="inline-flex rounded-lg bg-sunk p-1 ring-1 ring-line">
    {options.map(([id, text, n]) => <button key={id} type="button" aria-pressed={value === id} onClick={() => onChange(id)}
      className={cn('inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-all',
        value === id ? 'bg-paper text-ink shadow-card ring-1 ring-line' : 'text-mute hover:text-ink')}>
      {text}{n !== undefined && <span className="text-xs tabular-nums text-faint">{n}</span>}
    </button>)}
  </div>
}

export function Select({className, children, ...props}: SelectHTMLAttributes<HTMLSelectElement>) {
  return <div className={cn('relative inline-flex min-w-0', className)}>
    <select className={cn(fieldClass, 'cursor-pointer appearance-none pr-9')} {...props}>{children}</select>
    <ChevronDown size={16} aria-hidden="true" className="pointer-events-none absolute top-1/2 right-3 -translate-y-1/2 text-mute"/>
  </div>
}

export function Field({label, children, className}: {label: string; children: ReactNode; className?: string}) {
  return <label className={cn('grid gap-1.5 text-sm font-medium text-ink-2', className)}>{label}{children}</label>
}

/** `open` é controlado só quando vem definido: ao mudar, o bloco abre ou fecha; sem ele, a pessoa decide. */
export function Disclosure({summary, children, className, open, onToggle}: {summary: ReactNode; children: ReactNode;
  className?: string; open?: boolean; onToggle?: (open: boolean) => void}) {
  return <details className={cn('group rounded-2xl bg-paper ring-1 ring-line', className)} open={open}
    onToggle={e => onToggle?.(e.currentTarget.open)}>
    <summary className="flex list-none items-center justify-between gap-3 rounded-2xl px-5 py-3.5 text-[15px] font-semibold text-ink transition-colors hover:bg-sunk [&::-webkit-details-marker]:hidden group-open:rounded-b-none group-open:border-b group-open:border-line">
      {summary}<ChevronDown size={17} aria-hidden="true" className="shrink-0 text-mute transition-transform duration-200 group-open:rotate-180"/>
    </summary>
    <div className="p-5">{children}</div>
  </details>
}

export function Block({title, children, className}: {title: string; children: ReactNode; className?: string}) {
  return <div className={cn('space-y-3 border-t border-line pt-6 first:border-t-0 first:pt-0', className)}>
    <h3 className="text-[11px] font-semibold tracking-[.16em] text-mute uppercase">{title}</h3>
    {children}
  </div>
}

export function Skeleton({className}: {className?: string}) {
  return <div aria-hidden="true" className={cn('animate-pulse rounded-lg bg-line/70', className)}/>
}

export function Table({headers, rows, empty = 'Nenhum registro encontrado.'}: {headers: ReactNode[]; rows: ReactNode[][]; empty?: string}) {
  return <div className="overflow-x-auto">
    <table className="w-full border-collapse text-left text-sm">
      <thead><tr>{headers.map((h, i) => <th key={i} className="border-b border-line bg-sunk px-4 py-2.5 text-[11px] font-semibold tracking-wider whitespace-nowrap text-mute uppercase first:pl-5 last:pr-5">{h}</th>)}</tr></thead>
      <tbody>{rows.map((cols, i) => <tr key={i} className="transition-colors hover:bg-sunk/70">
        {cols.map((v, j) => <td key={j} className={cn('border-b border-line px-4 py-3 align-middle text-ink-2 first:pl-5 last:pr-5', i === rows.length - 1 && 'border-b-0')}>{v}</td>)}
      </tr>)}</tbody>
    </table>
    {!rows.length && <p className="px-5 py-10 text-center text-sm text-mute">{empty}</p>}
  </div>
}

export function Timeline({rows}: {rows: Row[]}) {
  if (!rows.length) return <Hint>Sem eventos registrados.</Hint>
  return <ol className="relative space-y-5 border-l border-line pl-6">{rows.map((r, i) => <motion.li key={r.id}
    initial={{opacity: 0, x: -4}} animate={{opacity: 1, x: 0}} transition={{delay: Math.min(i, 10) * 0.035}} className="relative">
    <span className="absolute -left-[29px] top-1.5 size-2.5 rounded-full bg-brand ring-4 ring-paper"/>
    <p className="font-medium text-ink">{r.type}</p>
    <p className="text-sm text-ink-2">{r.detail || r.entity}</p>
    <p className="mt-0.5 text-xs text-mute">{r.actor} · {day(r.date)}</p>
  </motion.li>)}</ol>
}

export function Drawer({title, close, children, width = 'max-w-[600px]'}: {title: string; close: () => void; children: ReactNode; width?: string}) {
  useEffect(() => {
    const escape = (e: KeyboardEvent) => {if (e.key === 'Escape') close()}
    window.addEventListener('keydown', escape)
    return () => window.removeEventListener('keydown', escape)
  }, [close])
  return <div className="fixed inset-0 z-40 flex justify-end">
    <motion.button type="button" aria-label="Fechar painel" onClick={close}
      className="absolute inset-0 cursor-default bg-ink/30 backdrop-blur-[2px]"
      initial={{opacity: 0}} animate={{opacity: 1}} exit={{opacity: 0}}/>
    <motion.aside role="dialog" aria-modal="true" aria-label={title}
      className={cn('relative flex h-full w-full flex-col bg-paper shadow-float', width)}
      initial={{x: '100%'}} animate={{x: 0}} exit={{x: '100%'}} transition={{type: 'spring', stiffness: 380, damping: 40}}>
      <header className="flex items-center justify-between gap-3 border-b border-line px-6 py-4">
        <h2 className="font-display text-xl font-medium tracking-tight text-ink">{title}</h2>
        <IconButton label="Fechar painel" onClick={close}><X size={18}/></IconButton>
      </header>
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-6">{children}</div>
    </motion.aside>
  </div>
}
