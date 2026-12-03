import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import type { OnNodesChange, XYPosition } from '@xyflow/react'
import {
  forceCollide, forceLink, forceManyBody, forceSimulation, forceX, forceY,
  type Simulation, type SimulationNodeDatum, type SimulationLinkDatum,
} from 'd3-force'

type LayoutNode = SimulationNodeDatum & XYPosition & {id:string; dragging:boolean}
type LayoutLink = SimulationLinkDatum<LayoutNode>
type LayoutPosition = {point:XYPosition; dragging:boolean}
type Layout = {
  root:string
  engine:Simulation<LayoutNode,LayoutLink>
  nodes:Map<string,LayoutNode>
  requestPaint:()=>void
  reducedMotion:MediaQueryList
}

export function useForceLayout(
  root:string,
  initial:Map<string,XYPosition>,
  edges:readonly {source:string;target:string}[],
) {
  const layout=useRef<Layout|null>(null)
  const [frame,setFrame]=useState<{initial:typeof initial; positions:Map<string,LayoutPosition>}>()

  useLayoutEffect(()=>{
    if(!initial.size)return
    const previous=layout.current?.root===root ? layout.current.nodes : undefined
    const nodes=new Map([...initial].map(([id,start]):[string,LayoutNode]=>{
      const position=previous?.get(id) || start
      return [id,{id,x:position.x,y:position.y,dragging:false}]
    }))
    const links=edges.map(({source,target})=>({source,target}))
    const largeLayout=nodes.size>=80
    const engine=forceSimulation([...nodes.values()]).stop()
      .alphaMin(.018)
      .alphaDecay(largeLayout?.1:.075)
      .velocityDecay(.38)
      .force('links',forceLink<LayoutNode,LayoutLink>(links).id(node=>node.id).distance(112).strength(.22))
      .force('charge',forceManyBody<LayoutNode>().strength(-185).distanceMin(22))
      .force('collision',forceCollide<LayoutNode>(node=>node.id===root?39:25))
      .force('x',forceX<LayoutNode>(0).strength(.026))
      .force('y',forceY<LayoutNode>(0).strength(.026))
    const reducedMotion=window.matchMedia('(prefers-reduced-motion: reduce)')
    const stepInterval=1000/(largeLayout?30:60)
    let lastStep=-Infinity
    let requested=0
    let moved=false
    let disposed=false
    let displayed=new Map<string,LayoutPosition>()

    function publish() {
      const next=new Map<string,LayoutPosition>()
      let changed=false
      for(const [id,node] of nodes) {
        const previous=displayed.get(id)
        if(previous && previous.dragging===node.dragging
          && Math.abs(previous.point.x-node.x)<.15 && Math.abs(previous.point.y-node.y)<.15) {
          next.set(id,previous)
        } else {
          next.set(id,{point:{x:node.x,y:node.y},dragging:node.dragging})
          changed=true
        }
      }
      if(changed) {
        displayed=next
        setFrame({initial,positions:next})
      }
    }

    function queueFrame() {
      if(!disposed&&!requested)requested=requestAnimationFrame(drawFrame)
    }

    function drawFrame(time:number) {
      requested=0
      const running=!reducedMotion.matches && engine.alpha()>=engine.alphaMin()
      const shouldTick=running && time-lastStep>=stepInterval-1
      if(shouldTick) {
        engine.tick()
        lastStep=time
      }
      if(moved||shouldTick)publish()
      moved=false
      if(!reducedMotion.matches && engine.alpha()>=engine.alphaMin()) {
        queueFrame()
      } else {
        for(const node of nodes.values()) {
          if(!node.dragging) {
            node.fx=null
            node.fy=null
          }
        }
      }
    }

    layout.current={root,engine,nodes,reducedMotion,requestPaint:()=>{
      moved=true
      queueFrame()
    }}
    engine.tick(60).alpha(0)
    publish()
    return ()=>{
      disposed=true
      if(requested)cancelAnimationFrame(requested)
    }
  },[root,initial,edges])

  const moveNodes=useCallback<OnNodesChange>(changes=>{
    const active=layout.current
    if(!active)return
    const moved=new Set<string>()
    for(const change of changes) {
      if(change.type!=='position'||!change.position)continue
      const node=active.nodes.get(change.id)
      if(!node)continue
      node.x=node.fx=change.position.x
      node.y=node.fy=change.position.y
      node.vx=node.vy=0
      node.dragging=!!change.dragging
      moved.add(node.id)
    }
    if(!moved.size)return
    // Keep the released node in place while the rest of the graph settles.
    // A later drag frees any earlier anchor so it can respond to the new movement.
    let dragging=false
    for(const node of active.nodes.values()) {
      if(node.dragging)dragging=true
      else if(!moved.has(node.id)) {
        node.fx=null
        node.fy=null
      }
    }
    const engine=active.engine.alpha(Math.max(active.engine.alpha(),.62)).alphaTarget(dragging?.24:0)
    if(active.reducedMotion.matches && !dragging)engine.tick(50).alpha(0)
    active.requestPaint()
  },[])

  return {positions:frame?.initial===initial?frame.positions:undefined,moveNodes}
}
