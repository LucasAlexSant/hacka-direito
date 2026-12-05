import { useEffect, useMemo, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Element, ElementContent, Root } from 'hast'
import {
  Activity, ArrowDownToLine, ArrowRight, BookOpen, Check, ChevronDown, ClipboardCheck,
  Database, ExternalLink, FileText, GitBranch, LayoutDashboard, Menu, Network,
  Play, Plus, RefreshCw, Scale, Search, Send, Settings, ShieldCheck, TestTube2, X, Zap,
} from 'lucide-react'
import type { XYPosition } from '@xyflow/react'
import { GraphCanvas, type GraphDotNode } from './GraphCanvas'
import '@xyflow/react/dist/style.css'
import './style.css'

type Row = Record<string, any>
type OriginalDocument = {
  filename:string; media_type:string; url:string; download_url:string; sha256:string; bytes:number;
  kind:'upload'|'fixture';
}
type DocumentDetails = {
  id:string; title:string; source:string; author?:string; date?:string; status:string;
  content?:string; original?:OriginalDocument|null; sections?:Record<string,string>;
  section_pages?:Record<string,number>; start?:string; end?:string; version?:number;
  relationships?:Row[]; history?:Row[]; hash?:string; metadata?:IngestionDetails;
}
type IngestionDetails = {
  format:string; bytes:number; page_count?:number|null; suggested_type?:string|null; warnings?:string[];
}
type IngestionSummary = IngestionDetails & {id:string; sections:number; linked_entities:number; duplicate?:boolean}
const MAIN = 'CTR-2026-042'
const pages = [
  ['overview','Início', LayoutDashboard], ['contracts','Contratos', FileText],
  ['review','Revisão jurídica', ClipboardCheck], ['knowledge','Documentos', Database],
  ['graph','Grafo de conhecimento', Network], ['policies','Políticas e regras', BookOpen],
  ['decisions','Decisões e exceções', Scale], ['impact','Análise de impacto', Zap],
  ['context','Consultas', Search], ['audit','Auditoria', Activity],
  ['evaluation','Avaliação do sistema', TestTube2], ['settings','Configurações', Settings],
] as const
const primaryPages = ['overview','contracts','context','decisions','impact']
const navGroups = [
  {name:'Acervo e regras', pages:['knowledge','policies','graph'], icon:BookOpen},
  {name:'Mais ferramentas', pages:['audit','evaluation','settings'], icon:Settings},
]
const steps = [
  ['review','Identifique o que impede a formalização','Analise o contrato da DataCloud e abra a verificação da multa para comparar a cláusula com a política vigente.'],
  ['context','Confira a origem da resposta','Use a pergunta sugerida sobre a DataCloud e abra as fontes citadas para verificar o escopo da autorização anterior.'],
  ['review','Registre uma exceção para este contrato','Na verificação da multa, use o perfil de Ricardo Almeida para autorizar até 12%. A cláusula de 20% ainda precisa mudar.'],
  ['review','Receba a nova versão e conclua as aprovações','Como Mariana Costa, receba a versão revisada. Depois registre as aprovações de Financeiro, Privacidade e Segurança.'],
  ['decisions','Consulte o registro das decisões','Confira o escopo da exceção e a versão vinculada a cada aprovação da DataCloud.'],
  ['impact','Veja o efeito de uma nova política','Simule o novo limite de 8%. Com Ricardo Almeida, você pode publicar a v5 e conferir as reavaliações.'],
] as const
const money = (value: number) => new Intl.NumberFormat('pt-BR', {style:'currency',currency:'BRL',maximumFractionDigits:0}).format(value)
const day = (v?: string) => v ? v.split('-').reverse().join('/') : '—'
const empty: Row = {}

async function api(path: string, payload?: object | FormData) {
  const body = payload instanceof FormData ? payload : payload === undefined ? undefined : JSON.stringify(payload)
  const response = await fetch('/api' + path, body === undefined ? {} : {
    method:'POST',body,headers:payload instanceof FormData ? {} : {'Content-Type':'application/json'},
  })
  if (!response.ok) {
    const value = await response.json().catch(() => ({}))
    throw new Error(typeof value.detail === 'string' ? value.detail : value.detail?.[0]?.msg || 'Não foi possível concluir a operação.')
  }
  return response.json()
}

function useData<T>(path: string, fallback: T, revision: number): T {
  const [result, setResult] = useState<{path:string;data:T}>()
  useEffect(() => {
    let alive = true
    if (path) api(path).then(data => {if (alive) setResult({path,data})}).catch(() => {if (alive) setResult(undefined)})
    return () => {alive = false}
  }, [path, revision])
  return result?.path === path ? result.data : fallback
}

function Badge({children, tone}: {children: ReactNode; tone?:'red'|'amber'|'green'|'muted'}) {
  const value = String(children).toLowerCase()
  const color = tone ?? (/^(não conforme|violação)/.test(value) ? 'red'
    : /pendente|revisão|avaliação|insuficiente|minuta/.test(value) ? 'amber'
    : /conforme|vigente|aprovad|apto/.test(value) ? 'green' : 'muted')
  return <span className={'badge ' + color}>{children}</span>
}
function Card({title, icon, extra, children, className = ''}: {title?:string;icon?:ReactNode;extra?:ReactNode;children:ReactNode;className?:string}) {
  return <section className={'card '+className}>{title && <div className="card-head"><h2>{icon}{title}</h2>{extra}</div>}{children}</section>
}
function Table({headers, rows}: {headers:string[];rows:ReactNode[][]}) {
  return <div className="table-wrap"><table><thead><tr>{headers.map(h=><th key={h}>{h}</th>)}</tr></thead>
    <tbody>{rows.map((cols,i)=><tr key={i}>{cols.map((v,j)=><td key={j}>{v}</td>)}</tr>)}</tbody></table>
    {!rows.length && <p className="empty">Nenhum registro encontrado.</p>}</div>
}
function Hint({children}: {children:ReactNode}) { return <p className="hint">{children}</p> }

function App() {
  const initial = location.hash.slice(1)
  const [page, setPage] = useState<string>(pages.some(p=>p[0]===initial) ? initial : 'overview')
  const [actor, setActor] = useState('mariana')
  const [menuOpen, setMenuOpen] = useState(false)
  const [contract, setContract] = useState(MAIN)
  const [graphFocus, setGraphFocus] = useState<{id:string;request:number}>()
  const [revision, setRevision] = useState(0)
  const [step, setStep] = useState(-1)
  const [document, setDocument] = useState('')
  const [documentSection, setDocumentSection] = useState('')
  const [ingestion, setIngestion] = useState<IngestionSummary>()
  const [showException, setShowException] = useState(false)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const demo = useData<Row>('/demo/state',empty,revision)
  const featured = useData<Row>(page==='overview' ? '/contracts/'+MAIN : '',empty,revision)
  const sources = useData<Row[]>('/sources',[],revision)
  const details = useData<DocumentDetails|null>(document ? '/documents/'+encodeURIComponent(document) : '',null,revision)

  useEffect(()=>{
    const change = () => {
      const id = location.hash.slice(1)
      setPage(pages.some(p=>p[0]===id) ? id : 'overview')
    }
    window.addEventListener('hashchange', change)
    return ()=>window.removeEventListener('hashchange', change)
  },[])
  useEffect(()=>{ window.scrollTo(0,0) },[page])
  function nav(id:string) {
    setMenuOpen(false)
    if(id!==page) {
      setMessage('')
      setError('')
    }
    location.hash=id
    setPage(id)
  }
  function guide(n:number) {
    setStep(n)
    if(steps[n]) {
      setContract(MAIN)
      nav(steps[n][0])
    }
  }
  function openReview(id:string) {setContract(id); nav('review')}
  async function run(path:string, payload:object|FormData, label:string) {
    setBusy(label); setError(''); setMessage('')
    try {
      const result = await api(path,payload)
      setRevision(n=>n+1)
      setMessage('Operação concluída.')
      return result
    } catch(e) {
      setError((e as Error).message)
      return undefined
    } finally {setBusy('')}
  }
  function openDocument(id:string, section='') {
    setDocumentSection(section)
    setDocument(id)
  }
  function exploreDocument(id:string) {
    setGraphFocus(previous=>({id,request:(previous?.request ?? 0)+1}))
    setDocument('')
    nav('graph')
  }
  async function importDocument(file:File) {
    const data=new FormData()
    data.append('file',file)
    const result=await run('/documents/upload',data,'Ingestão do documento')
    if(result){
      setIngestion({id:result.id,...result.ingestion})
      setMessage(result.ingestion.duplicate?'Este arquivo já está no acervo.':'Documento importado.')
      openDocument(result.id)
    }
  }
  const docLink:DocLink = (id,label,section) => <button className="link" onClick={()=>openDocument(id,section)}>{label || id}</button>
  const roles = demo.roles || {}
  const action = (path:string, label:string) => run(path,{actor},label)
  const navCurrent = page==='review' ? 'contracts' : page
  const renderNav = (ids:string[]) => ids.map(id=>pages.find(p=>p[0]===id)!).map(([id,label,Icon])=>
    <button key={id} aria-current={navCurrent===id?(page===id?'page':'location'):undefined}
      className={navCurrent===id?'selected':''} onClick={()=>nav(id)}>
      <Icon size={17}/><span>{label}</span>
    </button>)

  return <div className="shell">
    <aside className={'sidebar '+(menuOpen?'menu-open':'')}>
      <div className="brand"><div className="brand-mark"><Network size={21}/></div><div><strong>LexGraph</strong><small>Nexora · Demonstração</small></div></div>
      <button className="btn menu-toggle" onClick={()=>setMenuOpen(!menuOpen)} aria-expanded={menuOpen} aria-controls="main-nav">
        <Menu size={16}/> Menu
      </button>
      <nav id="main-nav" aria-label="Navegação principal">
        {renderNav(primaryPages)}
        {navGroups.map(({name,pages,icon:Icon})=><details key={name} open={pages.includes(page)||undefined}>
          <summary><Icon size={17}/><span>{name}</span><ChevronDown size={14}/></summary>
          <div className="nav-subpages">{renderNav(pages)}</div>
        </details>)}
      </nav>
    </aside>
    <main className="main">
      <header className="topbar">
        <button className="btn" onClick={()=>guide(step<0?0:-1)}>{step<0?<Play size={15}/>:<X size={15}/>}
          {step<0?'Ver roteiro':'Sair do roteiro'}</button>
        <div className="toolbar">
          <label className="role"><span>Perfil simulado</span><select value={actor} onChange={e=>setActor(e.target.value)}>
          {Object.entries(roles).map(([id, role])=><option key={id} value={id}>{(role as string[]).join(' · ')}</option>)}</select></label>
        </div>
      </header>
      <div className="content">
        {step>=0 && <div className="guide"><div><small>Etapa {step+1} de {steps.length}</small><strong>{steps[step][1]}</strong><span>{steps[step][2]}</span></div>
          <div className="guide-actions">
            <button className="btn" disabled={step===0} onClick={()=>guide(step-1)}>Anterior</button>
            <button className="btn" onClick={()=>guide(step===steps.length-1?-1:step+1)}>{step===steps.length-1?'Concluir':'Próximo'}</button>
          </div></div>}
        {error && <div className="alert error" role="alert">{error}<button className="icon" onClick={()=>setError('')} aria-label="Fechar"><X size={16}/></button></div>}
        {busy && <div className="alert" role="status">{busy} em andamento…</div>}
        {message && !busy && <div className="alert success" role="status"><Check size={16}/>{message}<button className="icon" onClick={()=>setMessage('')} aria-label="Fechar"><X size={16}/></button></div>}
        {page==='overview' && <Overview contract={featured} open={()=>openReview(MAIN)} nav={nav}/>}
        {page==='contracts' && <Contracts revision={revision} open={openReview}/>}
        {page==='review' && <Review key={contract} id={contract} revision={revision} actor={actor} busy={!!busy} action={action}
          docLink={docLink} showException={()=>setShowException(true)} approve={(field)=>run('/approvals',{actor,contract,field},'Registro da aprovação')}
          roles={roles} setActor={setActor} nav={nav}/>}
        {page==='knowledge' && <Knowledge revision={revision} sources={sources} docLink={docLink} busy={!!busy} upload={importDocument}/>}
        {page==='graph' && <GraphPage key={graphFocus?.request ?? contract} revision={revision} id={graphFocus?.id ?? contract}
          docLink={docLink} busy={!!busy} upload={importDocument}/>}
        {page==='policies' && <Policies revision={revision} docLink={docLink}/>}
        {page==='decisions' && <Decisions revision={revision} docLink={docLink} roles={roles} open={openReview}/>}
        {page==='impact' && <Impact revision={revision} busy={!!busy} actor={actor} setActor={setActor} action={action} docLink={docLink} open={openReview}/>}
        {page==='context' && <ContextPanel questions={[demo.discovery_question, ...(demo.questions || [])].filter(Boolean)}
          key={revision} guided={step===1} docLink={docLink} id={contract}/>}
        {page==='audit' && <Audit revision={revision}/>}
        {page==='evaluation' && <Evaluation revision={revision} busy={!!busy} run={run}/>}
        {page==='settings' && <><Heading title="Configurações"/>
          <Card title="Ambiente de demonstração" icon={<ShieldCheck size={17}/>}><div className="pad stack">
            <p>Data de referência da simulação · {day(demo.date)}</p>
            <p>O acervo inicial é sintético e os perfis simulam os responsáveis pela revisão.</p>
            <button className="btn danger" disabled={!!busy} onClick={async()=>{if(confirm('Restaurar o cenário inicial e apagar os arquivos importados e as alterações da demonstração?')){
              const result=await run('/demo/reset',{confirm:true},'Restauração do cenário')
              if(result){setActor('mariana');setContract(MAIN);setGraphFocus(undefined);setIngestion(undefined);setStep(-1);nav('overview')}
            }}}><RefreshCw size={16}/> Reiniciar demonstração</button>
          </div></Card></>}
      </div>
    </main>
    {document && <DocumentDrawer id={document} section={documentSection} details={details} sources={sources}
      ingestion={ingestion?.id===document ? ingestion : undefined}
      close={()=>setDocument('')} explore={()=>exploreDocument(document)}/>}
    {showException && <Drawer title="Registrar exceção contratual" close={()=>setShowException(false)}>
      <form className="stack" onSubmit={async(e:FormEvent<HTMLFormElement>)=>{
        e.preventDefault()
        const data=new FormData(e.currentTarget)
        const result=await run('/exceptions',{actor,contract,limit:Number(data.get('limit')),justification:data.get('reason'),
          end:data.get('end') || null,reusable:data.get('reuse')==='on'},'Registro da exceção')
        if(result)setShowException(false)
      }}>
        <p>{contract} · RULE-001 · Multa contratual</p>
        <p>Aprovador · {roles[actor]?.[0]} · {day(demo.date)}</p>
        <label>Limite autorizado (%)<input name="limit" type="number" min=".01" max="100" step=".01" required defaultValue="12"/></label>
        <label>Justificativa<textarea name="reason" rows={4} required minLength={10} maxLength={1500} defaultValue="Fornecedor estratégico para a Nexora. Autorizo até 12% exclusivamente para este contrato. A proposta de 20% não foi aceita."/></label>
        <label>Fim da validade<input name="end" type="date" min={demo.date}/></label>
        <label className="inline"><input name="reuse" type="checkbox"/> Autorizar reutilização para o fornecedor</label>
        <Hint>O escopo padrão é exclusivo deste contrato. A cláusula em vigor será avaliada novamente após o registro.</Hint>
        {error && <div className="alert error">{error}</div>}
        <button className="btn primary" disabled={!!busy || actor!=='ricardo'}>Registrar exceção</button>
        {actor!=='ricardo' && <Hint>Selecione o perfil de Ricardo Almeida para registrar a exceção.</Hint>}
      </form>
    </Drawer>}
  </div>
}

type DocLink = (id:string,label?:string,section?:string)=>ReactNode
function Overview({contract,open,nav}: {contract:Row;open:()=>void;nav:(page:string)=>void}) {
  const version=contract.version
  const tools = [
    {page:'context', icon:Search, title:'Consultar fontes', description:'Pergunte sobre contratos, políticas e decisões e confira os documentos citados.'},
    {page:'impact', icon:Zap, title:'Simular mudança de política', description:'Veja quais contratos podem ser afetados por um novo limite de multa.'},
  ]
  return <>
    <Heading title="Revisão de contratos" description="Confira as regras aplicáveis, acompanhe aprovações e registre decisões com suas evidências."/>
    <section className="card featured-case" aria-labelledby="featured-case-title">
      <div className="featured-body">
        <div className="inline spread"><small className="case-label">Caso da demonstração</small>
          {contract.status && <Badge>{contract.ready?'Apto para formalização':contract.status}</Badge>}
        </div>
        <h2 id="featured-case-title">Contrato DataCloud</h2>
        {version?.number===1
          ? <p>A minuta propõe multa de <strong>{version.fields.penalty}%</strong>. Confira o limite vigente e veja se a autorização anterior vale para este contrato.</p>
          : <p>Confira as verificações da versão atual e as decisões registradas durante a revisão.</p>}
        <div className="featured-actions inline">
          <button className="btn primary" onClick={open}>Abrir revisão <ArrowRight size={16}/></button>
          <small className="mono">{MAIN}{version && ' · Versão '+version.number}</small>
        </div>
      </div>
    </section>
    <div className="overview-tools">
      {tools.map(({page, icon:Icon, title, description})=><button className="card overview-tool" key={page} onClick={()=>nav(page)}>
        <Icon size={19} aria-hidden="true"/><span><strong>{title}</strong><small>{description}</small></span><ArrowRight size={17} aria-hidden="true"/>
      </button>)}
    </div>
  </>
}

function Heading({title,description,children}: {title:string;description?:string;children?:ReactNode}) {
  return <div className="page-heading"><div><h1>{title}</h1>{description && <p>{description}</p>}</div>{children}</div>
}
function Drawer({title,close,children}: {title:string;close:()=>void;children:ReactNode}) {
  useEffect(()=>{
    const escape=(e:KeyboardEvent)=>{if(e.key==='Escape')close()}
    window.addEventListener('keydown',escape)
    return ()=>window.removeEventListener('keydown',escape)
  },[close])
  return <div className="drawer-layer"><button className="scrim" onClick={close} aria-label="Fechar painel"/><aside className="drawer" role="dialog" aria-modal="true" aria-label={title}>
    <div className="drawer-head"><h2>{title}</h2><button className="icon" onClick={close} aria-label="Fechar painel"><X size={20}/></button></div>
    <div className="drawer-body">{children}</div></aside></div>
}

const fileNumber = new Intl.NumberFormat('pt-BR',{maximumFractionDigits:1})
function fileSize(bytes:number) {
  if(bytes>=1024*1024)return fileNumber.format(bytes/(1024*1024))+' MiB'
  if(bytes>=1024)return fileNumber.format(bytes/1024)+' KiB'
  return fileNumber.format(bytes)+' B'
}

function DocumentDrawer({id,section,details,sources,ingestion,close,explore}: {
  id:string;section:string;details:DocumentDetails|null;sources:Row[];
  ingestion?:IngestionSummary;close:()=>void;explore:()=>void;
}) {
  const citation=useRef<HTMLDivElement>(null)
  const original=details?.original
  const excerpt=details?.sections?.[section]
  const page=details?.section_pages?.[section]
  const pdf=original?.media_type==='application/pdf'
  const openLabel=pdf ? (page ? `Abrir PDF na página ${page}` : 'Abrir PDF original') : 'Abrir arquivo'
  const ingestionDetails=ingestion ?? (original?.kind==='upload' ? details?.metadata : undefined)
  const sections=ingestion?.sections ?? Object.keys(details?.sections || {}).length
  const linkedEntities=ingestion?.linked_entities ?? details?.relationships?.filter(e=>e.source===id && e.type==='DOCUMENT_MENTIONS').length ?? 0
  useEffect(()=>{
    if(excerpt){
      citation.current?.scrollIntoView({block:'nearest'})
      citation.current?.focus({preventScroll:true})
    }
  },[id,section,excerpt])
  return <Drawer title={details?.title || 'Documento'} close={close}>
    <div className="stack" key={id}>
      <div className="inline"><span className="mono">{id}</span>{details?.status && <Badge>{details.status}</Badge>}</div>
      {details ? <>
        <p>{[sources.find(s=>s.id===details.source)?.name,details.author,details.date&&day(details.date)].filter(Boolean).join(' · ')}</p>
        {original ? <section className="document-origin" aria-label="Arquivo de origem">
          <div className="document-file"><FileText size={19} aria-hidden="true"/><div>
            <strong>{original.kind==='fixture' ? 'Arquivo de origem da demonstração' : 'Arquivo original'}</strong>
            <small className="block break">{original.filename} · {fileSize(original.bytes)}</small>
          </div></div>
          <div className="inline">
            <a className="btn primary" href={original.url+(pdf&&page ? `#page=${page}` : '')} target="_blank" rel="noreferrer">
              <ExternalLink size={15} aria-hidden="true"/>{openLabel}
            </a>
            <a className="btn" href={original.download_url} download={original.filename}>
              <ArrowDownToLine size={15} aria-hidden="true"/>Baixar arquivo
            </a>
          </div>
        </section> : <Hint>Arquivo de origem indisponível para este registro.</Hint>}
        <div className="inline">
          <button type="button" className="btn" onClick={explore}><Network size={15} aria-hidden="true"/>Explorar no grafo</button>
          {id==='DOC-011' && <a className="link" target="_blank" rel="noreferrer" href="https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/l13709.htm">Consultar texto oficial</a>}
        </div>
        {excerpt && <div className="evidence citation-target" tabIndex={-1} ref={citation}>
          <strong>Trecho citado · {section}</strong><p>{excerpt}</p>
        </div>}
        {ingestionDetails && <div className="evidence ingestion-report">
          <strong>{ingestion?.duplicate ? 'Arquivo já cadastrado' : ingestion ? 'Ingestão concluída' : 'Ingestão do arquivo'}</strong>
          <p>{[
            ingestionDetails.format.replace(/^\./,'').toUpperCase(), fileSize(ingestionDetails.bytes),
            `${sections} ${sections===1?'seção indexada':'seções indexadas'}`,
            `${linkedEntities} ${linkedEntities===1?'entidade vinculada':'entidades vinculadas'}`,
            ingestionDetails.page_count ? `${ingestionDetails.page_count} ${ingestionDetails.page_count===1?'página':'páginas'}` : '',
          ].filter(Boolean).join(' · ')}</p>
          {ingestionDetails.suggested_type && <p>Tipo sugerido · {ingestionDetails.suggested_type}</p>}
          {!!ingestionDetails.warnings?.length && <ul>{ingestionDetails.warnings.map(w=><li key={w}>{w}</li>)}</ul>}
        </div>}
        {details.content ? <><h3>Texto indexado</h3><pre className="original">{details.content}</pre></> : <Hint>Texto indexado indisponível.</Hint>}
        <details className="disclosure">
          <summary>Seções e histórico do documento<ChevronDown size={16}/></summary>
          <div className="pad stack">
            {details.start && <p>Vigência · {day(details.start)}{details.end?' até '+day(details.end):' em diante'}</p>}
            {details.version && <p>Versão {details.version}</p>}
            {Object.entries(details.sections || {}).map(([key,text])=><div className="evidence" key={key}><strong>{key}</strong><p>{text}</p></div>)}
            {(details.relationships || []).map(e=><div key={e.id} className="mono break">{e.source} · {e.type} · {e.target}</div>)}
            {!!details.history?.length && <Timeline rows={details.history}/>}
            {original && <small className="break">SHA-256 do arquivo · {original.sha256}</small>}
            {details.hash && details.hash!==original?.sha256 && <small className="break">SHA-256 do conteúdo indexado · {details.hash}</small>}
          </div>
        </details>
      </> : <p role="status">Carregando documento…</p>}
    </div>
  </Drawer>
}

function Timeline({rows}: {rows:Row[]}) {
  return <div className="timeline">{rows.map(r=><div className="event" key={r.id}>
    <div className="event-icon"><Activity size={14}/></div><div><strong>{r.type}</strong><p>{r.detail || r.entity}</p>
    <small>{r.actor} · {day(r.date)}</small></div></div>)}{!rows.length && <Hint>Sem eventos registrados.</Hint>}</div>
}
function Contracts({revision,open}: {revision:number;open:(id:string)=>void}) {
  const rows=useData<Row[]>('/contracts',[],revision)
  return <><Heading title="Contratos"/>
    <Card><Table headers={['Contrato','Fornecedor','Valor','Multa','Estado','']} rows={rows.map(c=>[
      <span className="mono">{c.id}</span>, c.supplier, money(c.value),c.penalty+'%',<Badge>{c.ready?'Apto para formalização':c.status}</Badge>,
      <button className="link" onClick={()=>open(c.id)}>{c.status==='em revisão'?'Abrir revisão':'Abrir contrato'}</button>,
    ])}/></Card></>
}

function Review({id,revision,actor,busy,action,docLink,showException,approve,roles,setActor,nav}: {
  id:string;revision:number;actor:string;busy:boolean;action:(p:string,l:string)=>Promise<Row|undefined>;
  docLink:DocLink;showException:()=>void;approve:(field:string)=>Promise<Row|undefined>;
  roles:Row;setActor:(actor:string)=>void;nav:(page:string)=>void;
}) {
  const c=useData<Row>('/contracts/'+id,empty,revision)
  const versions=useData<Row[]>('/contracts/'+id+'/versions',[],revision)
  const findings=useData<Row[]>('/contracts/'+id+'/findings',[],revision)
  const timeline=useData<Row[]>('/audit?contract='+id,[],revision)
  const [selected,setSelected]=useState('')
  const [version,setVersion]=useState('')
  const [contextOpen,setContextOpen]=useState(false)
  const [graphOpen,setGraphOpen]=useState(false)
  const [context,setContext]=useState<Row>(empty)
  const [showExplanation,setShowExplanation]=useState(false)
  const findingDetail=useRef<HTMLElement>(null)
  useEffect(()=>{
    if(!contextOpen)return
    let live=true
    api('/context/retrieve',{contract:id,task:id}).then(r=>{if(live)setContext(r)}).catch(()=>{})
    return ()=>{live=false}
  },[id,revision,contextOpen])

  const groups = [
    {label:'Violações',tone:'red',items:findings.filter(f=>f.status==='NÃO CONFORME')},
    {label:'Pendências',tone:'amber',items:findings.filter(f=>['PENDENTE','INFORMAÇÃO INSUFICIENTE'].includes(f.status))},
    {label:'Verificações concluídas',tone:'green',items:findings.filter(f=>['CONFORME','EXCEÇÃO APROVADA','NÃO APLICÁVEL'].includes(f.status))},
  ] as const
  const f=findings.find(item=>item.rule===selected) || groups.find(g=>g.items.length)?.items[0]
  const viewedVersion=versions.find(v=>v.id===version) || c.version
  const inReview=c.status==='em revisão'
  const canRevise=id===MAIN && inReview && c.version?.number===1
  const approvers:Record<string,string>={finance:'andre',privacy:'beatriz',security:'camila'}
  const approvalActor=f?.status==='PENDENTE' && inReview ? approvers[f.field] : undefined
  const exceptionActor=f?.field==='penalty' && inReview ? 'ricardo' : undefined
  const requiredActor=approvalActor || exceptionActor
  const evidences:Row[]=f?.evidences || []
  const appliedPolicies:string[]=c.reviews?.find((review:Row)=>review.id===f?.run)?.policy || []
  const diff = [['penalty','Multa','%'],['annex','Anexo de proteção de dados',''],['incident','Prazo para comunicar incidentes',' h']]
  const renderValue=(value:unknown,unit:string)=>value===undefined?'—':typeof value==='boolean'?value?'Incluído':'Ausente':String(value)+unit
  const renderEvidence=(e:Row)=><div className="evidence" key={e.id}>
    {docLink(e.document,e.document===c.version?.document?'Cláusula '+e.section+' do contrato'
      : appliedPolicies.includes(e.document)?'Política aplicável · seção '+e.section:e.document+' · '+e.section,e.section)}
    <p>{e.excerpt}</p>
  </div>

  function selectFinding(rule:string) {
    setSelected(rule)
    setShowExplanation(false)
    if(window.matchMedia('(max-width: 760px)').matches) {
      requestAnimationFrame(()=>findingDetail.current?.focus())
    }
  }
  async function analyze(revised=false) {
    const endpoint=revised?'versions':'review'
    const result=await action('/contracts/'+id+'/'+endpoint,revised?'Recebimento da versão revisada':'Análise do contrato')
    if(!result)return
    const items:Row[]=result.findings || []
    setSelected((items.find(item=>item.status==='NÃO CONFORME') || items.find(item=>item.status==='PENDENTE'))?.rule || '')
    setShowExplanation(false)
    if(revised)setVersion('')
  }

  return <>
    <Heading title={c.title || 'Revisão jurídica'} description={c.version ? id+' · Versão '+c.version.number : id}>
      {c.status && <Badge>{c.ready?'Apto para formalização':c.status}</Badge>}
    </Heading>
    <Card className="review-actions">
      <div className="pad inline spread">
        <div className="inline">
          <button className={'btn '+(!findings.length?'primary':'')} disabled={busy||!c.version} onClick={()=>analyze()}>
            <Play size={16}/>{findings.length?'Reanalisar contrato':'Analisar contrato'}
          </button>
          {canRevise && (actor==='mariana' ? <button className={'btn '+(findings.length?'primary':'')}
            disabled={busy} onClick={()=>analyze(true)}><ArrowDownToLine size={16}/> Receber versão revisada</button>
            : <button className="link" disabled={busy} onClick={()=>setActor('mariana')}>Usar perfil de Mariana Costa para receber a revisão</button>)}
        </div>
        {viewedVersion && <div className="inline">
          {versions.length>1 && <select aria-label="Versão do documento" value={viewedVersion.id} onChange={e=>setVersion(e.target.value)}>
            {versions.map(v=><option key={v.id} value={v.id}>Versão {v.number}</option>)}
          </select>}
          {docLink(viewedVersion.document,'Abrir contrato original')}
        </div>}
      </div>
    </Card>
    {c.ready && inReview && <p className="review-ready"><Check size={17}/> A revisão está concluída. O contrato pode ser encaminhado à formalização.</p>}
    {findings.length>0 && f && <div className="review-workspace">
      <Card title="Resultado da revisão" icon={<ShieldCheck size={16}/>}>
        {groups.filter(group=>group.items.length).map(group=><details key={group.label} className="finding-group"
          open={group.tone!=='green'||group.items.some(item=>item.rule===f.rule)}>
          <summary><span className={'verdict-dot '+group.tone} aria-hidden="true"/><strong>{group.label}</strong>
            <small>{group.items.length}</small><ChevronDown size={15}/></summary>
          {group.items.map(item=><button type="button" key={item.rule}
            aria-pressed={f.rule===item.rule} className={'finding-row '+(f.rule===item.rule?'chosen':'')} onClick={()=>selectFinding(item.rule)}>
            <span>{item.name}</span><ArrowRight size={14}/>
          </button>)}
        </details>)}
      </Card>
      <section className="card pad stack finding-detail" ref={findingDetail} tabIndex={-1} aria-labelledby="finding-title">
        <div className="finding-heading"><h2 id="finding-title">{f.name}</h2><Badge>{f.status}</Badge></div>
        <p className="finding-explanation">{f.explanation}</p>
        {requiredActor && <div className="finding-next inline">
          {actor!==requiredActor ? <button className="btn" disabled={busy} onClick={()=>setActor(requiredActor)}>
            Usar perfil de {roles[requiredActor]?.[0] || f.responsible}
          </button> : approvalActor ? <button className="btn primary" disabled={busy} onClick={()=>approve(f.field)}>
            <Check size={15}/> Registrar aprovação
          </button> : <button className="btn" disabled={busy} onClick={showException}><Plus size={15}/> Registrar exceção</button>}
          {exceptionActor && <small>{f.responsible}</small>}
        </div>}
        {f.recommendation && !approvalActor && f.status!=='CONFORME' && f.status!=='NÃO APLICÁVEL' && <p className="hint">{f.recommendation}</p>}
        {!!evidences.length && <div className="finding-evidence stack">
          <h3>Evidências</h3>
          {evidences.slice(0,4).map(renderEvidence)}
          {evidences.length>4 && <details key={f.rule} className="disclosure">
            <summary>Mais evidências ({evidences.length-4})<ChevronDown size={16}/></summary>
            <div className="stack">{evidences.slice(4).map(renderEvidence)}</div>
          </details>}
        </div>}
        <div className="finding-ai">
          <button className="link" aria-expanded={showExplanation} onClick={()=>setShowExplanation(!showExplanation)}>
            {showExplanation?'Recolher explicação da IA':'Pedir explicação à IA'}
          </button>
          {showExplanation && <FindingExplanation key={f.id} id={f.id} docLink={docLink}/>}
        </div>
      </section>
    </div>}
    {versions.length>1 && <Card title="Mudanças entre versões" icon={<GitBranch size={16}/>}>
      <Table headers={['Campo',...versions.map(v=>'Versão '+v.number)]}
        rows={diff.filter(([field])=>new Set(versions.map(v=>v.fields[field])).size>1)
          .map(([field,label,unit])=>[label,...versions.map(v=>renderValue(v.fields[field],unit))])}/>
    </Card>}
    <details className="disclosure card" onToggle={e=>setContextOpen(e.currentTarget.open)}>
      <summary>Contexto do contrato<ChevronDown size={16}/></summary>
      <div className="pad stack">
        {c.version && <p>{money(c.version.fields.value)} · {c.version.fields.months} meses</p>}
        {!!context.documents?.length && <div className="stack"><h3>Documentos relacionados</h3>
          {context.documents.map((d:Row)=><div className="evidence" key={d.id}>{docLink(d.id,d.title)}<p>{d.reason}</p></div>)}
        </div>}
        <div className="inline">
          <button className="link" onClick={()=>nav('graph')}>Abrir grafo completo</button>
          <button className="link" onClick={()=>nav('policies')}>Ver políticas e regras</button>
        </div>
        <details className="disclosure" onToggle={e=>setGraphOpen(e.currentTarget.open)}>
          <summary>Ver relações do contrato<ChevronDown size={16}/></summary>
          {graphOpen && <NetworkView id={id} revision={revision} docLink={docLink} compact/>}
        </details>
      </div>
    </details>
    {c.reviews?.length>0 && <details className="disclosure card">
      <summary>Histórico da revisão<ChevronDown size={16}/></summary>
      <ReviewHistory rows={c.reviews} revision={revision} docLink={docLink}/>
      <Timeline rows={timeline.slice(0,8)}/>
    </details>}
  </>
}

function FindingExplanation({id,docLink}: {id:string;docLink:DocLink}) {
  const [result,setResult]=useState<ChatAnswer>()
  const [error,setError]=useState('')
  const [attempt,retry]=useState(0)
  useEffect(()=>{
    let active=true
    api('/findings/'+encodeURIComponent(id)+'/explain',{})
      .then(value=>{if(active)setResult(value)})
      .catch(error=>{if(active)setError((error as Error).message)})
    return ()=>{active=false}
  },[id,attempt])
  if(error)return <div className="stack"><p role="alert">{error}</p>
    <button className="btn" onClick={()=>{setError('');retry(n=>n+1)}}>Tentar novamente</button></div>
  if(!result)return <p className="hint" role="status">Gerando explicação com as evidências da revisão…</p>
  return <div className="stack"><small>Explicação gerada · {result.provider}</small>
    <AnswerMarkdown text={result.answer} documents={result.documents} docLink={docLink}/>
    <div className="inline">{result.documents.map(doc=><span key={doc.id}>{docLink(doc.id,doc.id)}</span>)}</div>
  </div>
}

function ReviewHistory({rows,revision,docLink}: {rows:Row[];revision:number;docLink:DocLink}) {
  const [id,setId]=useState('')
  const item=useData<Row>(id?'/reviews/'+id:'',empty,revision)
  return <div className="pad stack"><select aria-label="Análise anterior" value={id} onChange={e=>setId(e.target.value)}>
    <option value="">Consultar análise anterior</option>{rows.slice().reverse().map(r=><option key={r.id} value={r.id}>{day(r.date)} · {r.version} · {r.id}</option>)}</select>
    {item.findings?.map((f:Row)=><div key={f.id} className="evidence"><div className="inline spread"><strong>{f.name}</strong><Badge>{f.status}</Badge></div>
      <div className="inline">{[...new Set<string>(f.evidences.map((e:Row)=>e.document))].map(id=><span key={id}>{docLink(id)}</span>)}</div></div>)}</div>
}

type ImportDocumentProps = {upload:(file:File)=>void;busy:boolean}
function ImportDocumentButton({upload,busy}:ImportDocumentProps) {
  return <label className={'btn primary upload'+(busy?' upload-busy':'')}>
    <Plus size={16} aria-hidden="true"/>{busy?'Processando…':'Importar documento'}
    <input type="file" accept=".pdf,.txt,.md,.json" disabled={busy}
      onChange={e=>{
        const file=e.currentTarget.files?.[0]
        if(file)upload(file)
        e.currentTarget.value=''
      }}/>
  </label>
}

function Knowledge({revision,sources,docLink,upload,busy}: ImportDocumentProps & {revision:number;sources:Row[];docLink:DocLink}) {
  const [q,setQ]=useState('')
  const [source,setSource]=useState('')
  const [status,setStatus]=useState('')
  const [type,setType]=useState('')
  const query=new URLSearchParams({q,source,status,type})
  const docs=useData<Row[]>('/documents?'+query,[],revision)
  return <>
    <Heading title="Documentos" description="Busque no acervo ou importe PDF, TXT, Markdown ou JSON de até 10 MiB.">
      <ImportDocumentButton busy={busy} upload={upload}/>
    </Heading>
    <Card><div className="filters"><label className="search"><Search size={16}/><input aria-label="Buscar documentos" placeholder="Buscar documentos" value={q} onChange={e=>setQ(e.target.value)}/></label>
      <select aria-label="Fonte" value={source} onChange={e=>setSource(e.target.value)}><option value="">Todas as fontes</option>{sources.map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select>
      <select aria-label="Tipo" value={type} onChange={e=>setType(e.target.value)}><option value="">Todos os tipos</option>{['Política','Contrato','E-mail','Conversa','Aprovação','Norma','Solicitação','Desconhecido'].map(s=><option key={s}>{s}</option>)}</select>
      <select aria-label="Estado" value={status} onChange={e=>setStatus(e.target.value)}><option value="">Todos os estados</option>{['vigente','substituída','minuta','em revisão','encerrado','aprovada','assinado','informal','histórico','classificação pendente'].map(s=><option key={s}>{s}</option>)}</select>
    </div><Table headers={['Documento','Fonte','Data','Estado']} rows={docs.map(d=>[
      <div>{docLink(d.id,d.title)}<small className="block">{d.type} · {d.id}</small></div>,
      <div>{sources.find(s=>s.id===d.source)?.name}
        {d.original?.kind==='upload' && <a className="link block" href={d.original.url} target="_blank" rel="noreferrer" aria-label={`Abrir original de ${d.title}`}>
          {d.original.media_type==='application/pdf' ? 'Abrir PDF original' : 'Abrir arquivo original'}
        </a>}
      </div>,day(d.date),<Badge>{d.status}</Badge>,
    ])}/></Card>
  </>
}

function Policies({revision,docLink}:{revision:number;docLink:DocLink}) {
  const policies=useData<Row[]>('/policies',[],revision)
  const rules=useData<Row[]>('/rules',[],revision)
  return <><Heading title="Políticas e regras" description="Versões publicadas, minutas e regras vigentes."/><div className="stack">
    {policies.map(p=><Card key={p.id} title={p.name} icon={<BookOpen size={16}/>}><Table headers={['Documento','Versão','Vigência','Estado']}
      rows={p.documents.map((d:Row)=>[docLink(d.id,d.title),d.version,day(d.start)+' – '+day(d.end),<Badge>{d.status}</Badge>])}/></Card>)}
    <Card title="Regras vigentes"><Table headers={['Regra','Campo','Operador','Valor','Responsável','Evidência']}
      rows={rules.map(r=>[r.name,r.field,r.operator,String(r.expected),r.department,docLink(r.document,r.document+' · '+r.section)])}/></Card>
  </div></>
}

function Decisions({revision,docLink,roles,open}: {revision:number;docLink:DocLink;roles:Row;open:(id:string)=>void}) {
  const exceptions=useData<Row[]>('/exceptions',[],revision)
  const decisions=useData<Row[]>('/decisions',[],revision)
  const contracts=useData<Row[]>('/contracts',[],revision)
  const [supplier,setSupplier]=useState('DataCloud')
  const pool=contracts.filter(c=>!supplier||c.supplier===supplier)
  const applies=(r:Row)=>pool.some(c=>c.id===r.contract)
  const exceptionDocs=new Set(exceptions.map(e=>e.document))
  return <><Heading title="Decisões e exceções" description="Confira as aprovações por versão e o escopo de cada exceção.">
    <select aria-label="Fornecedor" value={supplier} onChange={e=>setSupplier(e.target.value)}><option value="">Todos os fornecedores</option>{[...new Set(contracts.map(c=>c.supplier))].map(id=><option key={id}>{id}</option>)}</select></Heading>
    <Card title="Exceções" icon={<Scale size={16}/>}><Table headers={['Contrato','Limite','Escopo','Aprovador','Validade','Evidência']}
      rows={exceptions.filter(applies).map(e=>[
        <button className="link" onClick={()=>open(e.contract)}>{e.contract}</button>,e.limit+'%',
        e.reusable?'Reutilizável para o fornecedor':'Exclusivo deste contrato',roles[e.actor]?.[0],
        day(e.date)+(e.end?' até '+day(e.end):' · sem data final'),docLink(e.document,'Ver autorização'),
      ])}/></Card>
    <Card title="Decisões e aprovações"><Table headers={['Decisão','Contrato e versão','Responsável','Data','Evidência']}
      rows={decisions.filter(d=>applies(d)&&!exceptionDocs.has(d.document)).map(d=>[
        d.title,<button className="link" onClick={()=>open(d.contract)}>{d.contract} · {d.version?.split('-').at(-1)}</button>,
        roles[d.actor]?.[0],day(d.date),d.document?docLink(d.document,'Ver documento'):d.review,
      ])}/></Card>
  </>
}

function Impact({revision,busy,actor,setActor,action,docLink,open}:{revision:number;busy:boolean;actor:string;setActor:(actor:string)=>void;
  action:(p:string,l:string)=>Promise<Row|undefined>;docLink:DocLink;open:(id:string)=>void}) {
  const policy=useData<Row>('/policies/DOC-003',empty,revision)
  const [preview,setPreview]=useState<Row>()
  async function simulate() {const rows=await action('/impact/preview','Análise de impacto');if(rows)setPreview(rows)}
  async function publish() {if(confirm('Publicar a versão 5 na data de referência da simulação?')){
    const result=await action('/policies/DOC-003/publish','Publicação da política')
    if(result) await simulate()
  }}
  return <><Heading title="Análise de impacto" description="Compare versões da política e antecipe os efeitos sobre os contratos."/>
    <Card title="Limite padrão de multa" icon={<Zap size={16}/>} extra={policy.status && <Badge>v5 · {policy.status}</Badge>}>
      <div className="pad stack">
        <div className="policy-change">
          <div><strong>{preview?.old??10}%</strong>{docLink('DOC-002','Política v4')}</div>
          <ArrowRight size={21} aria-hidden="true"/>
          <div><strong>{preview?.new??8}%</strong>{docLink('DOC-003','Política v5')}</div>
        </div>
        <div className="inline">
          <button className={'btn '+(!preview?'primary':'')} disabled={busy} onClick={simulate}><Play size={16}/>
            {policy.status==='vigente'?'Consultar impacto':preview?'Atualizar simulação':'Simular impacto'}</button>
          {preview && policy.status==='minuta' && (actor==='ricardo'
            ? <button className="btn primary" disabled={busy} onClick={publish}>Publicar política v5</button>
            : <button className="btn" disabled={busy} onClick={()=>setActor('ricardo')}>Usar perfil de Ricardo Almeida para publicar</button>)}
        </div>
      </div>
    </Card>
      {preview && <Card title={preview.affected+' contratos com impacto potencial'} icon={<Activity size={16}/>}>
        <Table headers={['Contrato','Multa','Classificação','Evidências','Caminho']} rows={preview.rows.map((r:Row)=>[
          <button className="link" onClick={()=>open(r.contract)}>{r.supplier}</button>,r.penalty+'%',<Badge>{r.status}</Badge>,
          <div className="inline">{r.documents.map((id:string)=><span key={id}>{docLink(id)}</span>)}{r.exception&&docLink(r.exception.document,'Exceção')}</div>,
          <details className="table-details"><summary>Ver relações</summary><small>{r.path.join(' → ')}</small></details>,
        ])}/>
        {preview.tasks?.length>0 && <div className="pad"><h3>Reavaliações registradas</h3>{preview.tasks.map((t:Row)=><p key={t.id}>{t.supplier} · {t.state}</p>)}</div>}
      </Card>}
    </>
}

const graphTypes:Record<string,string>={
  Organization:'Organização', Department:'Área', Person:'Pessoa', Supplier:'Fornecedor',
  Contract:'Contrato', ContractVersion:'Versão contratual', Clause:'Cláusula', Policy:'Política',
  PolicyVersion:'Versão de política', Rule:'Regra', LegalNorm:'Norma', Document:'Documento',
  Evidence:'Evidência', Approval:'Aprovação', Exception:'Exceção', Risk:'Risco',
  Obligation:'Pendência', Review:'Revisão', Decision:'Decisão', Conversation:'Conversa', Email:'E-mail',
}
const graphRelations:Record<string,string>={
  CONTRACT_HAS_CLAUSE:'Tem cláusula', CONTRACT_HAS_VERSION:'Tem versão contratual',
  CONTRACT_WITH_SUPPLIER:'Fornecedor do contrato', CONTRACT_REQUESTED_BY:'Solicitado por',
  CONTRACT_GOVERNED_BY:'Política aplicável', POLICY_HAS_VERSION:'Tem versão de política',
  POLICY_HAS_RULE:'Regra da política', POLICY_SUPERSEDES:'Substitui', RULE_APPLIES_TO:'Regra aplicável',
  CLAUSE_VIOLATES_RULE:'Viola regra', CLAUSE_SATISFIES_RULE:'Atende à regra',
  DOCUMENT_MENTIONS:'Menção no documento', DOCUMENT_SUPPORTS:'Fonte de evidência',
  EXCEPTION_APPROVED_BY:'Exceção aprovada por', EXCEPTION_APPLIES_TO:'Escopo da autorização',
  APPROVAL_REQUIRED_FROM:'Aprovação exigida de', DECISION_BASED_ON:'Decisão baseada em',
  CONTRACT_REQUIRES_OBLIGATION:'Exige cumprimento de', CONTRACT_SUBJECT_TO_NORM:'Sujeito à norma',
  REVIEW_IDENTIFIES_RISK:'Identifica risco', RISK_SUPPORTED_BY_EVIDENCE:'Risco sustentado por',
  VERSION_HAS_CLAUSE:'Cláusula da versão', EXCEPTION_AUTHORIZES_RULE:'Exceção à regra',
  APPROVAL_APPLIES_TO:'Escopo da aprovação', APPROVAL_RECORDED_BY:'Aprovação registrada por',
  PERSON_IN_DEPARTMENT:'Integra a área', ORGANIZATION_HAS_DEPARTMENT:'Área da organização',
  CONTRACT_HAS_REVIEW:'Tem revisão',
}
const palette:Record<string,string>={
  Contract:'#82bdff', ContractVersion:'#9ed1fa', Policy:'#c2aff2', PolicyVersion:'#c2aff2', Rule:'#b695ec',
  Clause:'#96a6b6', Document:'#aebecd', Evidence:'#c7d4e0', Email:'#90e0d7', Conversation:'#90e0d7',
  Supplier:'#66d4c9', Person:'#7cca9b', Department:'#7cca9b', Approval:'#7cca9b',
  Risk:'#ef909c', Exception:'#edbd7d', Obligation:'#edbd7d', Review:'#9cadfa',
}
type GraphEntity = {id:string; label:string; type:string; document?:string}
type GraphMention = {section:string; excerpt:string; page?:number|null}
type GraphRelation = {
  id:string; source:string; target:string; type:string; document?:string; section?:string;
  page?:number|null; mentions?:GraphMention[];
}
type GraphData = {nodes:GraphEntity[]; edges:GraphRelation[]; paths:Record<string,string[]>}
const emptyGraph:GraphData={nodes:[],edges:[],paths:{}}

function GraphPage({id,revision,docLink,busy,upload}: ImportDocumentProps & {id:string;revision:number;docLink:DocLink}) {
  const [schema,setSchema]=useState(false)
  const ontology=useData<Row>(schema?'/ontology':'',empty,revision)
  return <><Heading title="Grafo de conhecimento" description="Arraste um nó para mover suas conexões. Clique para ver de onde elas vêm.">
    <div className="inline">
      <button className="btn" onClick={()=>setSchema(!schema)}><BookOpen size={16}/>{schema?'Ver grafo de conhecimento':'Ver ontologia'}</button>
      {!schema && <ImportDocumentButton busy={busy} upload={upload}/>}
    </div>
  </Heading>{schema?<div className="stack"><Card title="Tipos de entidades"><div className="pad inline">{ontology.types?.map((t:string)=><Badge key={t}>{t}</Badge>)}</div></Card>
    <Card title="Relações permitidas"><Table headers={['Origem','Relacionamento','Destino']} rows={Object.entries(ontology.relationships||{}).map(([r,v])=>[(v as string[])[0],r,(v as string[])[1]])}/></Card></div>
    :<Card><NetworkView id={id} revision={revision} docLink={docLink}/></Card>}</>
}

function graphPositions(entries:GraphEntity[],root:string,paths:GraphData['paths']) {
  const positions=new Map([[root,{x:0,y:0}]])
  const rings=new Map<number,GraphEntity[]>()
  for(const node of entries) {
    if(node.id===root)continue
    const ring=paths[node.id]?.length || 1
    const neighbors=rings.get(ring) || []
    neighbors.push(node)
    rings.set(ring,neighbors)
  }
  let radius=0
  for(const [level,nodes] of [...rings].sort(([a],[b])=>a-b)) {
    nodes.sort((a,b)=>a.type.localeCompare(b.type)||a.label.localeCompare(b.label,'pt-BR'))
    radius=Math.max(radius+130,level*140,nodes.length*57/(2*Math.PI))
    nodes.forEach((n,index)=>{
      const angle=2*Math.PI*index/nodes.length-Math.PI/2+(level-1)*.32
      positions.set(n.id,{x:Math.cos(angle)*radius,y:Math.sin(angle)*radius})
    })
  }
  return positions
}

function GraphConnectionSource({edge,docLink}:{edge:GraphRelation;docLink:DocLink}) {
  const {document,mentions=[],section,page}=edge
  if(!document)return null
  if(mentions.length<=1){
    const location=page ? `pág. ${page}` : section
    return docLink(document,location ? `Ver fonte · ${location}` : 'Ver fonte',section)
  }
  return <details className="graph-mentions">
    <summary>{mentions.length} trechos na fonte</summary>
    <ul>{mentions.map(mention=><li key={mention.section}>
      {docLink(document,`Ver fonte · ${mention.section}`,mention.section)}
      {mention.excerpt && <p>{mention.excerpt}</p>}
    </li>)}</ul>
  </details>
}

function NetworkView({id,revision,docLink,compact=false}: {id:string;revision:number;docLink:DocLink;compact?:boolean}) {
  const [root,setRoot]=useState(id)
  const [depth,setDepth]=useState(1)
  const [selected,setSelected]=useState(id)
  const [hovered,setHovered]=useState('')
  const [type,setType]=useState('')
  const [relation,setRelation]=useState('')
  const [current,setCurrent]=useState(false)
  const [query,setQuery]=useState('')
  const [target,setTarget]=useState('')
  const details=useRef<HTMLDivElement>(null)
  useEffect(()=>{ if(details.current) details.current.scrollTop=0 },[selected])
  const all=useData<GraphData>(compact?'':'/graph',emptyGraph,revision)
  const ontology=useData<Row>(compact?'':'/ontology',empty,revision)
  const params=new URLSearchParams({root,depth:String(depth),relation,current:String(current)})
  const data=useData<GraphData>('/graph?'+params,emptyGraph,revision)
  const known=new Map((compact?data.nodes:all.nodes).map(node=>[node.id,node]))
  const includedPath=type?target:''
  const {entries,ids,visibleEdges,initial}=useMemo(()=>{
    const path=new Set(data.paths[includedPath])
    const linkedNodes=new Set(data.edges.filter(e=>path.has(e.id)).flatMap(e=>[e.source,e.target]))
    const entries=data.nodes.filter(n=>!type||n.type===type||n.id===root||linkedNodes.has(n.id))
    const ids=new Set(entries.map(n=>n.id))
    return {
      entries,ids,visibleEdges:data.edges.filter(e=>ids.has(e.source)&&ids.has(e.target)),
      initial:entries.length?graphPositions(entries,root,data.paths):new Map<string,XYPosition>(),
    }
  },[data,includedPath,root,type])
  const route=new Set(data.paths[target])
  const routeNodes=new Set<string>()
  for(const edge of data.edges) {
    if(route.has(edge.id)) {
      routeNodes.add(edge.source)
      routeNodes.add(edge.target)
    }
  }
  const active=ids.has(hovered)?hovered:ids.has(selected)?selected:root
  const adjacent=visibleEdges.filter(e=>e.source===active||e.target===active)
  const neighborhood=new Set(adjacent.flatMap(e=>[e.source,e.target]))
  neighborhood.add(active)
  const connected=visibleEdges.filter(e=>e.source===selected||e.target===selected)
  const highlight=route.size ? route : new Set(adjacent.map(e=>e.id))
  const emphasized=route.size ? routeNodes : neighborhood
  const templates:GraphDotNode[]=entries.map(n=>{
    const isRoot=n.id===root
    const isActive=n.id===active
    const inFocus=emphasized.has(n.id)
    const showLabel=isRoot||isActive||n.id===selected||routeNodes.has(n.id)||entries.length<=10
    const size=isRoot?56:34
    return {
      id:n.id, type:'graphDot', position:initial.get(n.id)!,
      origin:[.5,.5], width:size, height:size,
      measured:{width:size,height:size},
      ariaLabel:n.label+' · '+(graphTypes[n.type] || n.type),
      className:'graph-dot'+(inFocus?' graph-dot-lit':'')+(isActive?' graph-dot-active':'')+(showLabel?' graph-dot-named':''),
      style:{color:palette[n.type]||'#b7c5d2'},
      data:{label:n.label},
      zIndex:isActive?4:showLabel?2:1,
    }
  })
  const item=known.get(selected) || data.nodes.find(n=>n.id===selected)
  const name=(value:string)=>known.get(value)?.label || value
  const needle=query.trim().toLocaleLowerCase('pt-BR')
  const matches=needle ? all.nodes.filter(n=>(n.id+' '+n.label).toLocaleLowerCase('pt-BR').includes(needle))
    .slice(0,8) : []
  function select(node:string) {
    setSelected(node)
    if(node!==target)setTarget('')
  }
  function focus(node:string) {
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
  return <div className={compact?'compact-graph':'graph-wrap'}>
    {!compact && <div className="filters"><div className="graph-search"><label className="search"><Search size={16}/>
      <input value={query} onChange={e=>setQuery(e.target.value)} placeholder="Buscar entidade" aria-label="Buscar entidade"/></label>
      {matches.length>0 && <div className="matches">{matches.map(n=><button key={n.id} className="btn" onClick={()=>focus(n.id)}>{n.label}</button>)}</div>}</div>
      <select value={type} onChange={e=>{setType(e.target.value);clearHighlight()}} aria-label="Filtrar tipo"><option value="">Todos os tipos</option>{ontology.types?.map((t:string)=><option value={t} key={t}>{graphTypes[t] || t}</option>)}</select>
      <select value={relation} onChange={e=>{setRelation(e.target.value);clearHighlight()}} aria-label="Filtrar relacionamento"><option value="">Todas as relações</option>{Object.keys(ontology.relationships||{}).map(t=><option value={t} key={t}>{graphRelations[t] || t}</option>)}</select>
      <label className="inline"><input type="checkbox" checked={current} onChange={e=>{setCurrent(e.target.checked);clearHighlight()}}/> Vigentes</label>
      <button className="btn" disabled={depth>=4} onClick={()=>{setDepth(d=>d+1);setHovered('')}}>Expandir nível ({depth})</button>
    </div>}
    <div className="graph-body">
    <GraphCanvas graphKey={params.toString()+type+entries.length} root={root} compact={compact} initial={initial}
      templates={templates} links={visibleEdges} highlight={highlight} showPath={route.size>0}
      onSelect={select} onHover={setHovered} onClear={clearHighlight}/>
    {!compact && <div className="graph-details stack" ref={details}>
      {item ? <>
        <div className="stack graph-entity"><Badge>{graphTypes[item.type] || item.type}</Badge><h3>{item.label}</h3>
          {item.document && docLink(item.document,'Ver documento e fonte')}
        </div>
        <div className="inline">
          {item.id!==root && <button className="btn" onClick={()=>focus(item.id)}>Explorar a partir daqui</button>}
          {!!data.paths[item.id]?.length && <button className="btn" aria-pressed={target===item.id}
            onClick={()=>setTarget(target===item.id?'':item.id)}>
            <GitBranch size={15}/>{target===item.id?'Limpar caminho':'Destacar caminho'}
          </button>}
        </div>
        {route.size>0 && <p className="graph-path-status" role="status">{route.size} {route.size===1?'relação destacada':'relações destacadas'} a partir de {name(root)}.</p>}
        <div className="stack graph-connections">
          <h4>Relações visíveis <small>{connected.length}</small></h4>
          {connected.map(e=><div className="evidence graph-connection" key={e.id}>
            <strong>{graphRelations[e.type] || e.type}</strong>
            <div className="graph-connection-ends"><span>{name(e.source)}</span><ArrowRight size={13} aria-hidden="true"/><span>{name(e.target)}</span></div>
            <GraphConnectionSource edge={e} docLink={docLink}/>
          </div>)}
          {!connected.length && <Hint>Nenhuma relação neste recorte.</Hint>}
        </div>
      </> : <Hint>Selecione uma entidade para ver suas relações.</Hint>}
    </div>}</div>
  </div>
}
type ChatAnswer = {answer:string; provider:string; contract:string; documents:{id:string;title:string;status:string}[]}
type GraphStep = {id:string; label:string; type:string; reverse:boolean}
type RetrievedContext = {
  label:string
  documents:(ChatAnswer['documents'][number]&{steps:GraphStep[];selection_reasons:string[]})[]
  payload:{question:string;reference_date:string;sources:Record<string,{title:string;status:string;text:string}>}
}
type ChatTurn = {question:string; answer?:ChatAnswer; error?:string; context?:RetrievedContext}
type QueryEvent = ({type:'context'} & RetrievedContext) | {type:'answer';answer:ChatAnswer} | {type:'error';message:string}

function ContextPath({context,docLink}: {context:RetrievedContext;docLink:DocLink}) {
  const [selected,setSelected]=useState(context.documents.find(d=>d.steps.length>1)?.id || context.documents[0]?.id)
  const [replay,setReplay]=useState(0)
  const source=context.documents.find(d=>d.id===selected)
  if(!source)return null
  return <section className="context-path" aria-label="Caminho da evidência">
    <div className="context-path-header"><h3><GitBranch size={16}/> Caminho da evidência</h3>
      <div className="inline"><select aria-label="Fonte do caminho" value={selected} onChange={e=>setSelected(e.target.value)}>
        {context.documents.map(doc=><option key={doc.id} value={doc.id}>{doc.title}</option>)}
      </select>{source.steps.length>0 && <button type="button" className="icon" onClick={()=>setReplay(n=>n+1)}
        title="Rever animação" aria-label="Rever animação"><RefreshCw size={16}/></button>}</div></div>
    {source.steps.length ? <ol key={selected+':'+replay} className="context-route" aria-label="Nós e conexões do grafo">
      <li><div className="context-node"><small>Contrato</small><strong>{context.label}</strong></div></li>
      {source.steps.map((step,i)=><li key={step.id}>
        <div className="context-edge" style={{animationDelay:`${i*480+100}ms`}}>
          <small title={step.type}>{graphRelations[step.type] || step.type.replaceAll('_',' ').toLowerCase()}</small>
          <span aria-hidden="true"/>
        </div>
        <div className={'context-node '+(step.id===source.id?'context-node-source':'')} style={{animationDelay:`${(i+1)*480}ms`}}>
          {step.id===source.id ? <><small>Documento · {source.id}</small>{docLink(source.id,source.title)}</> : <strong>{step.label}</strong>}
        </div>
      </li>)}
    </ol> : <p className="hint">{docLink(source.id,source.title)} · {source.status}. Recuperada sem um caminho de grafo exibível.</p>}
    <div className="context-selection">
      <strong>Por que esta fonte entrou?</strong>
      <p>{source.selection_reasons.join(' · ')}</p>
      <small>{source.id} · {source.status} · posição {context.documents.indexOf(source)+1} de {context.documents.length}</small>
    </div>
    <details className="context-payload">
      <summary>Contexto enviado à IA · {context.documents.length} fontes</summary>
      <dl><dt>Pergunta</dt><dd>{context.payload.question}</dd>
        <dt>Data de referência</dt><dd>{day(context.payload.reference_date)}</dd></dl>
      {context.documents.map(doc=><details key={doc.id}>
        <summary>{doc.id} · {doc.title}</summary>
        <p>{doc.selection_reasons.join(' · ')}</p>
        <small>Estado enviado: {context.payload.sources[doc.id].status}</small>
        <pre>{context.payload.sources[doc.id].text}</pre>
      </details>)}
    </details>
  </section>
}

function AnswerMarkdown({text,documents,docLink}: {text:string;documents:ChatAnswer['documents'];docLink:DocLink}) {
  const links = new Set(documents.map(doc=>doc.id))
  const citation = /\b(DOC[-‐‑‒–—−](?:\d{3}(?:[-‐‑‒–—−]R\d+)?|EXC[-‐‑‒–—−][\da-f]+|APR[-‐‑‒–—−][\w‐‑‒–—−-]+))(?:[\t \u00a0\u202f]+(?:§[\t \u00a0\u202f]*)?(\d+(?:\.\d+)*))?\b/g
  function transform(child:ElementContent):ElementContent[] {
    if(child.type==='element' && !['a','code','pre'].includes(child.tagName)){
      child.children=child.children.flatMap(transform)
    }
    if(child.type!=='text')return [child]
    const parts:ElementContent[]=[]
    let offset=0
    for(const match of child.value.matchAll(citation)){
      const id=match[1].replace(/[‐‑‒–—−]/g,'-')
      if(!links.has(id))continue
      const index=match.index
      parts.push({type:'text',value:child.value.slice(offset,index)},{
        type:'element',tagName:'span',properties:{citationId:id,citationSection:match[2]},
        children:[{type:'text',value:match[0]}],
      })
      offset=index+match[0].length
    }
    return [...parts,{type:'text',value:child.value.slice(offset)}]
  }
  return <div className="answer-markdown"><Markdown skipHtml disallowedElements={['img']}
    remarkPlugins={[remarkGfm]} rehypePlugins={[()=> (tree:Root)=>{
      for(const child of tree.children)if(child.type==='element')transform(child)
    }]} components={{span:({node,children})=>{
      const props=(node as Element|undefined)?.properties
      const id=props?.citationId
      return typeof id==='string' ? <span className="chat-citation">
        {docLink(id,String(children),typeof props?.citationSection==='string'?props.citationSection:undefined)}
      </span> : <span>{children}</span>
    }}}>{text}</Markdown></div>
}

function ContextPanel({questions,guided,docLink,id}: {questions:string[];guided:boolean;docLink:DocLink;id:string}) {
  const [query,setQuery]=useState('')
  const [turns,setTurns]=useState<ChatTurn[]>([])
  const [loading,setLoading]=useState(false)
  const [revealed,setRevealed]=useState(0)
  const input=useRef<HTMLTextAreaElement>(null)
  const thread=useRef<HTMLDivElement>(null)
  const follow=useRef(true)
  const length=turns.at(-1)?.answer?.answer.length ?? 0
  const writing=revealed<length
  const pending=loading||writing
  useEffect(()=>{
    if(!writing)return
    if(window.matchMedia('(prefers-reduced-motion: reduce)').matches){setRevealed(length);return}
    const timer=window.setInterval(()=>setRevealed(n=>Math.min(length,n+Math.max(5,Math.ceil(length/95)))),24)
    return ()=>window.clearInterval(timer)
  },[writing,length])
  useEffect(()=>{
    const box=thread.current
    if(box&&follow.current)box.scrollTop=box.scrollHeight
  },[turns,revealed])
  async function ask(task:string) {
    const question=task.trim()
    if(!question||pending)return
    follow.current=true
    setQuery('');setLoading(true);setRevealed(0)
    setTurns(items=>[...items,{question}])
    try {
      const response=await fetch('/api/context/query/stream',{
        method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({task:question,contract:question===questions[0]?MAIN:id}),
      })
      if(!response.ok){
        const problem=await response.json().catch(()=>null)
        throw new Error(typeof problem?.detail==='string'?problem.detail:'Não foi possível preparar a consulta.')
      }
      if(!response.body)throw new Error('A consulta não retornou dados.')
      const reader=response.body.pipeThrough(new TextDecoderStream()).getReader()
      let buffer=''
      let complete=false
      while(true){
        const {done,value}=await reader.read()
        if(done)break
        buffer+=value
        const lines=buffer.split('\n')
        buffer=lines.pop() || ''
        for(const line of lines){
          const event:QueryEvent=JSON.parse(line)
          if(event.type==='error')throw new Error(event.message)
          if(event.type==='answer')complete=true
          const change=event.type==='context'?{context:event}:{answer:event.answer}
          setTurns(items=>[...items.slice(0,-1),{...items[items.length-1],...change}])
        }
      }
      if(!complete)throw new Error('A consulta foi interrompida antes de retornar a resposta.')
    } catch(e) {
      setTurns(items=>[...items.slice(0,-1),{...items[items.length-1],error:(e as Error).message}])
    } finally {setLoading(false)}
  }
  return <section className="context-chat" aria-label="Consultas contextuais">
    <div className="chat-header"><h1>Consultas</h1>
      {turns.length>0 && <button className="btn" disabled={pending} onClick={()=>{setTurns([]);setQuery('');input.current?.focus()}}><Plus size={16}/> Nova consulta</button>}
    </div>
    {!turns.length ? <div className="chat-empty">
      <h2>Pergunte ao acervo jurídico</h2>
      <p>Consulte contratos, políticas e decisões e abra as fontes da resposta.</p>
      <div className="chat-prompts">{questions.slice(0,guided?1:3).map(q=><button key={q} onClick={()=>ask(q)}><FileText size={16}/>{q}</button>)}</div>
    </div> : <div className="chat-thread" ref={thread} aria-label="Histórico desta sessão" onScroll={e=>{
      const box=e.currentTarget
      follow.current=box.scrollHeight-box.scrollTop-box.clientHeight<80
    }}>
      <div className="chat-messages">{turns.map((turn,i)=>{
        const current=i===turns.length-1
        return <article className="chat-turn" key={i}>
          <h2 className="chat-question">{turn.question}</h2>
          <div className="chat-reply">
            {turn.answer ? <>
              <small>{turn.answer.provider} · {turn.answer.contract}</small>
              <div className={'chat-answer '+(current&&writing?'writing':'')}>
                <AnswerMarkdown text={current&&writing?turn.answer.answer.slice(0,revealed):turn.answer.answer}
                  documents={turn.answer.documents} docLink={docLink}/>
              </div>
              {(!current||!writing) && turn.answer.documents.length>0 && <section className="chat-sources" aria-label="Fontes consultadas">
                <h3>Fontes citadas</h3>
                <ul>{turn.answer.documents.map(doc=><li key={doc.id}><FileText size={15}/><div>
                  {docLink(doc.id,doc.title)}<small>{doc.id} · {doc.status}</small>
                </div></li>)}</ul>
              </section>}
            </> : turn.error ? <div className="alert error" role="alert">{turn.error}</div> :
              <small className="chat-wait" role="status">{turn.context?'Gerando resposta com as fontes recuperadas':'Buscando no acervo e no grafo'}</small>}
          </div>
          {turn.context && (!current||!writing) && <details className="disclosure chat-context-details">
            <summary>Como as fontes foram encontradas<ChevronDown size={16}/></summary>
            <ContextPath context={turn.context} docLink={docLink}/>
          </details>}
        </article>
      })}</div>
    </div>}
    <div className="chat-composer">
      <form onSubmit={e=>{e.preventDefault();ask(query)}}>
        <textarea ref={input} value={query} rows={2} maxLength={1500} onChange={e=>setQuery(e.target.value)}
          placeholder={turns.length?'Fazer outra pergunta':'Pergunte ao LexGraph'} aria-label="Pergunta" onKeyDown={e=>{
            if(e.key==='Enter'&&!e.shiftKey&&!e.nativeEvent.isComposing){e.preventDefault();ask(query)}
          }}/>
        <button className="btn primary" type="submit" disabled={pending||!query.trim()} aria-label="Enviar pergunta"><Send size={17}/></button>
      </form>
      <small>Use perguntas sem dados confidenciais. As consultas são processadas pelo NeuraLake.</small>
    </div>
  </section>
}
function Audit({revision}: {revision:number}) {
  const [entity,setEntity]=useState('')
  const [contract,setContract]=useState('')
  const [actor,setActor]=useState('')
  const [type,setType]=useState('')
  const query=new URLSearchParams({entity,contract,actor,type})
  const rows=useData<Row[]>('/audit?'+query,[],revision)
  return <><Heading title="Auditoria" description="Histórico das operações registradas pelo workspace."/><Card>
    <div className="filters">{[['Contrato',contract,setContract],['Entidade',entity,setEntity],['Usuário',actor,setActor],['Tipo de evento',type,setType]].map(([label,value,set])=>
      <input key={String(label)} aria-label={String(label)} placeholder={String(label)} value={String(value)} onChange={e=>(set as (v:string)=>void)(e.target.value)}/>)}</div>
    <Timeline rows={rows}/></Card></>
}
function Evaluation({revision,busy,run}: {revision:number;busy:boolean;run:(p:string,d:object,l:string)=>Promise<Row|undefined>}) {
  const result=useData<Row|null>('/evaluation/results',null,revision)
  const [k,setK]=useState(5)
  const groups=['textual','contextual'].map(mode=>({mode,rows:(result?.rows||[]).filter((r:Row)=>r.mode===mode)}))
  const sum=(rows:Row[],k:string)=>rows.reduce((a,r)=>a+Number(r[k]),0)
  const avg=(rows:Row[],k:string)=>sum(rows,k)/Math.max(rows.length,1)
  const pct=(v:number)=>(v*100).toFixed(1).replace('.',',')+'%'
  return <><Heading title="Avaliação do sistema" description="Experimento sobre dados sintéticos. Os resultados não representam validação em ambiente jurídico real."/>
    <div className="stack"><Card title="Busca textual × Context Engine" icon={<TestTube2 size={16}/>}>
      <div className="pad inline"><label className="inline">Documentos por consulta<input type="number" aria-label="Documentos por consulta" min="1" max="20" value={k} onChange={e=>setK(+e.target.value)}/></label>
      <button className="btn primary" disabled={busy||k<1||k>20} onClick={()=>run('/evaluation/run',{k},'Avaliação comparativa')}><Play size={16}/> Executar avaliação</button></div>
      {result&&<Table headers={['Modo','Precision@'+result.k,'Recall@'+result.k,'Relevantes','Obsoletos','Cobertura','Acertos','Tempo médio']}
      rows={groups.map(({mode,rows})=>[mode,pct(avg(rows,'precision')),pct(avg(rows,'recall')),sum(rows,'relevant'),sum(rows,'obsolete'),pct(avg(rows,'coverage')),sum(rows,'correct')+'/'+rows.length,avg(rows,'ms').toFixed(2)+' ms'])}/>}
    </Card>{result&&<Card title="Resultados por pergunta"><Table headers={['Pergunta','Modo','Esperados','Recuperados','Precision','Recall','Acerto','Tempo']}
    rows={result.rows.map((r:Row)=>[r.question,r.mode,r.expected.join(', '),r.documents.join(', '),pct(r.precision),pct(r.recall),r.correct?'Sim':'Não',r.ms+' ms'])}/></Card>}</div>
  </>
}
createRoot(document.getElementById('root')!).render(<App/>)


