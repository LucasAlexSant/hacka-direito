import { memo, useMemo, useRef, type KeyboardEvent } from 'react'
import {
  Background, Controls, MiniMap, ReactFlow, ViewportPortal,
  type Node, type NodeMouseHandler, type NodeProps, type XYPosition,
} from '@xyflow/react'
import { useForceLayout } from './useForceLayout'

export type GraphDotNode = Node<{label:string},'graphDot'>
type GraphLink = {id:string;source:string;target:string}
type GraphCanvasProps = {
  graphKey:string
  root:string
  compact:boolean
  initial:Map<string,XYPosition>
  templates:GraphDotNode[]
  links:GraphLink[]
  highlight:Set<string>
  showPath:boolean
  onSelect:(id:string)=>void
  onHover:(id:string)=>void
  onClear:()=>void
}

const GraphDot=memo(function GraphDot({data}:NodeProps<GraphDotNode>) {
  return <>
    <span className="graph-dot-circle" aria-hidden="true"/>
    <span className="graph-dot-label">{data.label}</span>
  </>
},(before,after)=>before.data===after.data)
const nodeTypes={graphDot:GraphDot}
const proOptions={hideAttribution:true}
const nodeColor=(node:GraphDotNode)=>node.style?.color || '#7b8794'

export function GraphCanvas({
  graphKey,root,compact,initial,templates,links,highlight,showPath,onSelect,onHover,onClear,
}:GraphCanvasProps) {
  const canvas=useRef<HTMLDivElement>(null)
  const {positions,moveNodes}=useForceLayout(root,initial,links)
  const nodes=useMemo(()=>templates.map(node=>{
    const placement=positions?.get(node.id)
    return placement?{...node,position:placement.point,dragging:placement.dragging}:node
  }),[positions,templates])
  const points=new Map(nodes.map(node=>[node.id,node.position.x.toFixed(2)+' '+node.position.y.toFixed(2)]))
  let dimmed='', related='', path=''
  // Pack all lines of a given style into a single shape instead of mounting an edge per link.
  for(const link of links) {
    const line='M'+points.get(link.source)+'L'+points.get(link.target)
    if(!highlight.has(link.id))dimmed+=line
    else if(showPath)path+=line
    else related+=line
  }
  const handlers=useMemo(()=>{
    const onNodeClick:NodeMouseHandler<GraphDotNode>=(_,node)=>onSelect(node.id)
    const onNodeMouseEnter:NodeMouseHandler<GraphDotNode>=(_,node)=>onHover(node.id)
    return {
      onNodeClick,onNodeMouseEnter,onNodeMouseLeave:()=>onHover(''),
      onKeyDown:(e:KeyboardEvent)=>{
        if(e.key!=='Enter'&&e.key!==' ')return
        const node=(e.target as HTMLElement).closest<HTMLElement>('.graph-dot')?.dataset.id
        if(node){e.preventDefault();onSelect(node)}
      },
      onViewportChange:({zoom}:{zoom:number})=>canvas.current?.style.setProperty('--graph-label-scale',String(Math.min(3,1/zoom))),
    }
  },[onHover,onSelect])
  const fitViewOptions=useMemo(()=>({padding:.18,maxZoom:compact?1:1.35}),[compact])
  return <div className={compact?'flow relative h-[240px] min-w-0 overflow-hidden':'flow relative h-[560px] min-w-0 overflow-hidden'} ref={canvas}>
    <ReactFlow<GraphDotNode> key={graphKey} nodes={nodes} nodeTypes={nodeTypes} nodesDraggable nodesConnectable={false}
      nodeDragThreshold={0} nodeClickDistance={4} selectNodesOnDrag={false} onNodesChange={moveNodes}
      colorMode="light" fitView fitViewOptions={fitViewOptions} minZoom={.08} maxZoom={2.5}
      onPaneClick={onClear} {...handlers} proOptions={proOptions}>
      <Background color="#dcd8cd" gap={22}/>
      <ViewportPortal>
        <svg className="graph-links" aria-hidden="true">
          {dimmed&&<path className="graph-edge-muted" d={dimmed}/>}
          {related&&<path className="graph-edge-related" d={related}/>}
          {path&&<path className="graph-edge-route" d={path}/>}
        </svg>
      </ViewportPortal>
      {!compact && <MiniMap<GraphDotNode> pannable zoomable nodeColor={nodeColor} nodeBorderRadius={16}/>}
      <Controls showInteractive={false}/>
    </ReactFlow>
  </div>
}
