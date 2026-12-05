import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, BookOpen, GitBranch, Layers, Search } from 'lucide-react'
import type { XYPosition } from '@xyflow/react'
import { GraphCanvas, type GraphDotNode } from '../GraphCanvas'
import { useData } from '../lib/api'
import { graphRelations, graphTypes, palette } from '../lib/catalog'
import { cn, count, day, type Row } from '../lib/utils'
import type { DocLink, GraphData, GraphEntity } from '../lib/types'
import { Badge, Button, Card, fieldClass, Hint, linkClass, Notice, PageHeader, Select, SectionTitle, Table } from '../components/ui'

const emptyGraph: GraphData = {nodes: [], edges: [], paths: {}}
const emptyNodes: GraphEntity[] = []

export function GraphPage({id, revision, docLink}: {id: string; revision: number; docLink: DocLink}) {
  const [schema, setSchema] = useState(false)
  const ontology = useData<Row>(schema ? '/ontology' : '', {}, revision)
  const corpus = useData<Row>('/corpus', {}, revision)
  return <div className="space-y-8">
    <PageHeader eyebrow="Acervo e regras" title="Grafo de conhecimento" description="Arraste um nó para mover as conexões. Clique para ver de onde elas vêm.">
      <Button onClick={() => setSchema(!schema)}><BookOpen size={16}/>{schema ? 'Ver grafo de conhecimento' : 'Ver ontologia'}</Button>
    </PageHeader>
    {corpus.available && <Notice tone="brand" icon={<Layers size={16}/>}>
      Acervo normativo ctresb/leis: {count(corpus.norms)} normas e {count(corpus.edges)} relações de citação, alteração e revogação.
      Busque uma norma pelo número ou pelo tema e explore a partir dela.</Notice>}
    {schema ? <div className="space-y-6">
      <Card title="Tipos de entidades"><div className="flex flex-wrap gap-2 p-5">{ontology.types?.map((t: string) => <Badge key={t} tone="brand">{t}</Badge>)}</div></Card>
      <Card title="Relações permitidas"><Table headers={['Origem', 'Relacionamento', 'Destino']}
        rows={Object.entries(ontology.relationships || {}).map(([r, v]) => [(v as string[])[0], r, (v as string[])[1]])}/></Card>
    </div> : <Card className="overflow-hidden"><NetworkView id={id} revision={revision} docLink={docLink}/></Card>}
  </div>
}

function graphPositions(entries: GraphEntity[], root: string, paths: GraphData['paths']) {
  const positions = new Map([[root, {x: 0, y: 0}]])
  const rings = new Map<number, GraphEntity[]>()
  for (const node of entries) {
    if (node.id === root) continue
    const ring = paths[node.id]?.length || 1
    const neighbors = rings.get(ring) || []
    neighbors.push(node)
    rings.set(ring, neighbors)
  }
  let radius = 0
  for (const [level, nodes] of [...rings].sort(([a], [b]) => a - b)) {
    nodes.sort((a, b) => a.type.localeCompare(b.type) || a.label.localeCompare(b.label, 'pt-BR'))
    radius = Math.max(radius + 130, level * 140, nodes.length * 57 / (2 * Math.PI))
    nodes.forEach((n, index) => {
      const angle = 2 * Math.PI * index / nodes.length - Math.PI / 2 + (level - 1) * 0.32
      positions.set(n.id, {x: Math.cos(angle) * radius, y: Math.sin(angle) * radius})
    })
  }
  return positions
}

export function NetworkView({id, revision, docLink, compact = false}: {id: string; revision: number; docLink: DocLink; compact?: boolean}) {
  const [root, setRoot] = useState(id)
  const [depth, setDepth] = useState(1)
  const [selected, setSelected] = useState(id)
  const [hovered, setHovered] = useState('')
  const [type, setType] = useState('')
  const [relation, setRelation] = useState('')
  const [current, setCurrent] = useState(false)
  const [query, setQuery] = useState('')
  const [target, setTarget] = useState('')
  const details = useRef<HTMLDivElement>(null)
  useEffect(() => { if (details.current) details.current.scrollTop = 0 }, [selected])
  const all = useData<GraphData>(compact ? '' : '/graph', emptyGraph, revision)
  const ontology = useData<Row>(compact ? '' : '/ontology', {}, revision)
  const params = new URLSearchParams({root, depth: String(depth), relation, current: String(current)})
  const data = useData<GraphData>('/graph?' + params, emptyGraph, revision)
  const known = new Map([...(compact ? [] : all.nodes), ...data.nodes].map(node => [node.id, node]))
  const includedPath = type ? target : ''
  const {entries, ids, visibleEdges, initial} = useMemo(() => {
    const path = new Set(data.paths[includedPath])
    const linkedNodes = new Set(data.edges.filter(e => path.has(e.id)).flatMap(e => [e.source, e.target]))
    const entries = data.nodes.filter(n => !type || n.type === type || n.id === root || linkedNodes.has(n.id))
    const ids = new Set(entries.map(n => n.id))
    return {
      entries, ids, visibleEdges: data.edges.filter(e => ids.has(e.source) && ids.has(e.target)),
      initial: entries.length ? graphPositions(entries, root, data.paths) : new Map<string, XYPosition>(),
    }
  }, [data, includedPath, root, type])
  const route = new Set(data.paths[target])
  const routeNodes = new Set<string>()
  for (const edge of data.edges) {
    if (route.has(edge.id)) {
      routeNodes.add(edge.source)
      routeNodes.add(edge.target)
    }
  }
  const active = ids.has(hovered) ? hovered : ids.has(selected) ? selected : root
  const adjacent = visibleEdges.filter(e => e.source === active || e.target === active)
  const neighborhood = new Set(adjacent.flatMap(e => [e.source, e.target]))
  neighborhood.add(active)
  const connected = visibleEdges.filter(e => e.source === selected || e.target === selected)
  const highlight = route.size ? route : new Set(adjacent.map(e => e.id))
  const emphasized = route.size ? routeNodes : neighborhood
  const templates: GraphDotNode[] = entries.map(n => {
    const isRoot = n.id === root
    const isActive = n.id === active
    const inFocus = emphasized.has(n.id)
    const showLabel = isRoot || isActive || n.id === selected || routeNodes.has(n.id) || entries.length <= 10
    const size = isRoot ? 56 : 34
    return {
      id: n.id, type: 'graphDot', position: initial.get(n.id)!,
      origin: [0.5, 0.5], width: size, height: size,
      measured: {width: size, height: size},
      ariaLabel: n.label + ' · ' + (graphTypes[n.type] || n.type),
      className: 'graph-dot' + (inFocus ? ' graph-dot-lit' : '') + (isActive ? ' graph-dot-active' : '') + (showLabel ? ' graph-dot-named' : ''),
      style: {color: n.revogada ? '#9aa6b2' : palette[n.type] || '#7b8794'},
      data: {label: n.label},
      zIndex: isActive ? 4 : showLabel ? 2 : 1,
    }
  })
  const item = known.get(selected) || data.nodes.find(n => n.id === selected)
  const name = (value: string) => known.get(value)?.label || value
  const [needle, setNeedle] = useState('')
  useEffect(() => { const timer = setTimeout(() => setNeedle(query.trim()), 250); return () => clearTimeout(timer) }, [query])
  const found = useData<GraphEntity[]>(!compact && needle.length > 1 ? '/graph/search?' + new URLSearchParams({q: needle}) : '', emptyNodes, revision)
  const matches = query.trim() ? found.slice(0, 10) : []
  function select(node: string) {
    setSelected(node)
    if (node !== target) setTarget('')
  }
  function focus(node: string) {
    setRoot(node)
    setSelected(node)
    setHovered('')
    setDepth(1)
    setQuery('')
    setTarget('')
  }
  function clearHighlight() {
    setTarget('')
    setHovered('')
    setSelected(root)
  }

  return <div className="min-w-0">
    {!compact && <div className="flex flex-col gap-3 border-b border-line p-4 xl:flex-row xl:flex-wrap xl:items-center">
      <div className="relative min-w-0 xl:w-80">
        <label className="relative block">
          <Search size={16} aria-hidden="true" className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-faint"/>
          <span className="sr-only">Buscar entidade</span>
          <input value={query} onChange={e => setQuery(e.target.value)} placeholder="Buscar entidade" className={cn(fieldClass, 'pl-9')}/>
        </label>
        {matches.length > 0 && <div className="absolute top-full left-0 z-10 mt-1.5 w-full min-w-64 overflow-hidden rounded-xl bg-paper p-1.5 shadow-float ring-1 ring-line">
          {matches.map(n => <button key={n.id} type="button" onClick={() => focus(n.id)}
            className="flex w-full flex-col items-start rounded-lg px-3 py-2 text-left transition-colors hover:bg-sunk">
            <span className="text-sm font-medium text-ink">{n.label}</span>
            {n.corpus && <small className="text-xs text-mute">{[n.tipo, n.data?.slice(0, 4)].filter(Boolean).join(' · ')}</small>}
          </button>)}
        </div>}
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Select aria-label="Filtrar tipo" value={type} onChange={e => {setType(e.target.value); clearHighlight()}}>
          <option value="">Todos os tipos</option>{ontology.types?.map((t: string) => <option value={t} key={t}>{graphTypes[t] || t}</option>)}</Select>
        <Select aria-label="Filtrar relacionamento" value={relation} onChange={e => {setRelation(e.target.value); clearHighlight()}}>
          <option value="">Todas as relações</option>{Object.keys(ontology.relationships || {}).map(t => <option value={t} key={t}>{graphRelations[t] || t}</option>)}</Select>
        <label className="flex items-center gap-2 px-1 text-sm text-ink-2">
          <input type="checkbox" checked={current} onChange={e => {setCurrent(e.target.checked); clearHighlight()}} className="size-4 accent-brand"/>Vigentes
        </label>
        <Button size="sm" disabled={depth >= 4} onClick={() => {setDepth(d => d + 1); setHovered('')}}>Expandir nível ({depth})</Button>
      </div>
    </div>}
    <div className={cn('grid', !compact && 'xl:grid-cols-[minmax(0,1fr)_320px]')}>
      <GraphCanvas graphKey={params.toString() + type + entries.length} root={root} compact={compact} initial={initial}
        templates={templates} links={visibleEdges} highlight={highlight} showPath={route.size > 0}
        onSelect={select} onHover={setHovered} onClear={clearHighlight}/>
      {!compact && <div ref={details} className="min-w-0 space-y-5 overflow-y-auto border-t border-line p-5 xl:max-h-[560px] xl:border-t-0 xl:border-l">
        {item ? <>
          <div className="space-y-3">
            <Badge tone="brand">{graphTypes[item.type] || item.type}</Badge>
            <h3 className="font-display text-2xl leading-tight font-medium tracking-tight break-words text-ink">{item.label}</h3>
            {item.corpus && <>
              {item.ementa && <p className="text-sm leading-relaxed text-ink-2">{item.ementa}</p>}
              <p className="text-xs text-mute">{[item.tipo, day(item.data), item.revogada ? 'Revogada' : item.situacao].filter(Boolean).join(' · ')}</p>
              {item.in_degree !== undefined && <p className="text-xs text-mute">{count(item.in_degree)} relações recebidas · {count(item.out_degree)} relações com outras normas</p>}
              {item.fonte && <a className={linkClass} target="_blank" rel="noreferrer" href={item.fonte}>Fonte oficial</a>}
            </>}
            {item.document && docLink(item.document, item.corpus ? 'Abrir texto integral' : 'Abrir documento original')}
          </div>
          <div className="flex flex-wrap gap-2">
            {item.id !== root && <Button size="sm" onClick={() => focus(item.id)}>Explorar a partir daqui</Button>}
            {!!data.paths[item.id]?.length && <Button size="sm" variant={target === item.id ? 'primary' : 'secondary'} aria-pressed={target === item.id}
              onClick={() => setTarget(target === item.id ? '' : item.id)}>
              <GitBranch size={15}/>{target === item.id ? 'Limpar caminho' : 'Destacar caminho'}
            </Button>}
          </div>
          {data.limits?.[item.id] && <p className="text-xs leading-relaxed text-mute">
            Exibindo {count(data.limits[item.id].shown)} de {count(data.limits[item.id].total)} relações desta norma no acervo.
            Revogações e alterações aparecem primeiro, depois as citações mais frequentes.</p>}
          {route.size > 0 && <p className="text-sm font-medium text-brand" role="status">
            {route.size} {route.size === 1 ? 'relação destacada' : 'relações destacadas'} a partir de {name(root)}.</p>}
          <div className="space-y-3 border-t border-line pt-5">
            <SectionTitle count={connected.length}>Relações visíveis</SectionTitle>
            <ul className="space-y-2.5">{connected.map(e => <li key={e.id} className="space-y-2 rounded-xl bg-sunk/70 p-3.5 ring-1 ring-line">
              <p className="text-sm font-semibold text-ink">{graphRelations[e.type] || e.type}</p>
              <div className="flex flex-wrap items-center gap-1.5 text-sm text-ink-2">
                <span className="min-w-0 break-words">{name(e.source)}</span>
                <ArrowRight size={13} aria-hidden="true" className="shrink-0 text-faint"/>
                <span className="min-w-0 break-words">{name(e.target)}</span>
              </div>
              {e.document && docLink(e.document, 'Ver fonte' + (e.section ? ' · ' + e.section : ''), e.section)}
            </li>)}</ul>
          </div>
        </> : <Hint>Selecione uma entidade para ver suas relações.</Hint>}
      </div>}
    </div>
  </div>
}
