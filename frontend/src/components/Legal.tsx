import type { ReactNode } from 'react'
import Markdown, { type Components } from 'react-markdown'
import remarkGfm from 'remark-gfm'
import type { Element, ElementContent, Root } from 'hast'
import { cn, type Row } from '../lib/utils'
import { levels } from '../lib/catalog'
import type { DocLink, SourceDoc } from '../lib/types'
import { Badge, Button, linkClass } from './ui'

export const sourceLink = (doc: SourceDoc, docLink: DocLink, label?: string) => doc.ref
  ? docLink(doc.ref.id, label ?? doc.title, doc.ref.section || undefined)
  : docLink(doc.id, label ?? doc.title)

export function LegalAlert({alert, docLink, openProcess, openContract, document, origin}: {alert: Row; docLink: DocLink;
  openProcess?: (id: string) => void; openContract?: (id: string) => void; document?: string; origin?: ReactNode}) {
  const level = levels[alert.level] || levels.info
  const links: ReactNode[] = [
    alert.process && openProcess && <Button key="process" variant="link" size="sm" onClick={() => openProcess(alert.process)}>Abrir processo</Button>,
    alert.contract && openContract && <Button key="contract" variant="link" size="sm" onClick={() => openContract(alert.contract)}>Abrir revisão do contrato</Button>,
    alert.norm && <span key="norm">{docLink(alert.norm, 'Abrir norma no acervo', alert.article)}</span>,
    alert.successor && <span key="successor">{docLink(alert.successor.id, 'Ver ' + alert.successor.short + ' · ' + alert.successor.article, alert.successor.article)}</span>,
    document && alert.section && <span key="section">{docLink(document, 'Ver trecho da peça', alert.section)}</span>,
  ].filter(Boolean)
  return <div className={cn('rounded-xl border-l-[3px] bg-paper px-4 py-3.5 ring-1 ring-line', level.accent)}>
    <div className="flex flex-wrap items-start justify-between gap-x-3 gap-y-2">
      <p className="font-semibold text-ink">{alert.title}</p>
      <div className="flex flex-wrap items-center gap-2">{origin}<Badge tone={level.tone}>{level.label}</Badge></div>
    </div>
    {alert.detail && <p className="mt-1.5 text-sm leading-relaxed text-ink-2">{alert.detail}</p>}
    {links.length > 0 && <div className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5">{links}</div>}
  </div>
}

// Aceita travessões e hífens Unicode nas citações, como nas respostas da IA.
const citation = /\b((?:DOC[‐-—−-](?:\d{3}(?:[‐-—−-]R\d+)?|EXC[‐-—−-][\da-f]+|APR[‐-—−-][\w‐-—−-]+|PROC[‐-—−-][\da-f]+))|LEX[‐-—−-]\d+)(?:[\t   ]+(?:§[\t   ]*)?(\d+(?:\.\d+)*))?\b/g

export function AnswerMarkdown({text, documents, docLink}: {text: string; documents: SourceDoc[]; docLink: DocLink}) {
  const links = new Map(documents.map(doc => [doc.id, doc]))
  function transform(child: ElementContent): ElementContent[] {
    if (child.type === 'element' && !['a', 'code', 'pre'].includes(child.tagName)) {
      child.children = child.children.flatMap(transform)
    }
    if (child.type !== 'text') return [child]
    const parts: ElementContent[] = []
    let offset = 0
    for (const match of child.value.matchAll(citation)) {
      const id = match[1].replace(/[‐-—−]/g, '-')
      if (!links.has(id)) continue
      const index = match.index
      parts.push({type: 'text', value: child.value.slice(offset, index)}, {
        type: 'element', tagName: 'span', properties: {citationId: id, citationSection: match[2]},
        children: [{type: 'text', value: match[0]}],
      })
      offset = index + match[0].length
    }
    return [...parts, {type: 'text', value: child.value.slice(offset)}]
  }
  const components: Components = {
    p: ({node, ...props}) => <p className="my-3 first:mt-0 last:mb-0" {...props}/>,
    h1: ({node, ...props}) => <h3 className="mt-6 mb-2 font-display text-xl font-medium text-ink first:mt-0" {...props}/>,
    h2: ({node, ...props}) => <h3 className="mt-6 mb-2 font-display text-xl font-medium text-ink first:mt-0" {...props}/>,
    h3: ({node, ...props}) => <h4 className="mt-5 mb-2 text-[15px] font-semibold text-ink first:mt-0" {...props}/>,
    h4: ({node, ...props}) => <h4 className="mt-4 mb-1.5 text-sm font-semibold text-ink first:mt-0" {...props}/>,
    ul: ({node, ...props}) => <ul className="my-3 list-disc space-y-1.5 pl-5 marker:text-faint" {...props}/>,
    ol: ({node, ...props}) => <ol className="my-3 list-decimal space-y-1.5 pl-5 marker:font-medium marker:text-mute" {...props}/>,
    li: ({node, ...props}) => <li className="pl-1" {...props}/>,
    strong: ({node, ...props}) => <strong className="font-semibold text-ink" {...props}/>,
    a: ({node, ...props}) => <a className={linkClass} target="_blank" rel="noreferrer" {...props}/>,
    blockquote: ({node, ...props}) => <blockquote className="my-4 border-l-2 border-gold/60 pl-4 text-mute italic" {...props}/>,
    code: ({node, ...props}) => <code className="rounded bg-sunk px-1 py-0.5 font-mono text-[0.88em] text-ink ring-1 ring-line" {...props}/>,
    pre: ({node, ...props}) => <pre className="my-4 overflow-x-auto rounded-xl bg-sunk p-4 font-mono text-[13px] leading-relaxed [&_code]:bg-transparent [&_code]:p-0 [&_code]:ring-0" {...props}/>,
    table: ({node, ...props}) => <div className="my-4 overflow-x-auto rounded-xl ring-1 ring-line"><table className="w-full border-collapse text-left text-sm" {...props}/></div>,
    th: ({node, ...props}) => <th className="border-b border-line bg-sunk px-3 py-2 text-xs font-semibold text-ink" {...props}/>,
    td: ({node, ...props}) => <td className="border-b border-line px-3 py-2 align-top" {...props}/>,
    span: ({node, children}) => {
      const props = (node as Element | undefined)?.properties
      const id = props?.citationId
      const source = typeof id === 'string' ? links.get(id) : undefined
      if (typeof id !== 'string') return <span>{children}</span>
      return <span className="inline">{source?.ref
        ? sourceLink(source, docLink, String(children))
        : docLink(id, String(children), typeof props?.citationSection === 'string' ? props.citationSection : undefined)}</span>
    },
  }
  return <div className="text-[15px] leading-[1.75] text-ink-2 [overflow-wrap:anywhere]">
    <Markdown skipHtml disallowedElements={['img']} remarkPlugins={[remarkGfm]} rehypePlugins={[() => (tree: Root) => {
      for (const child of tree.children) if (child.type === 'element') transform(child)
    }]} components={components}>{text}</Markdown>
  </div>
}
