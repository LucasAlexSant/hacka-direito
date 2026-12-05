import { lazy, Suspense, type ComponentProps } from 'react'

// O grafo usa @xyflow/react, uma biblioteca grande. Carregada só quando a visão de rede aparece na sala ou na revisão.
const NetworkView = lazy(() => import('../pages/Graph').then(m => ({default: m.NetworkView})))

export function LazyNetworkView(props: ComponentProps<typeof NetworkView>) {
  return <Suspense fallback={<p role="status" className="text-sm text-mute">Carregando o grafo…</p>}>
    <NetworkView {...props}/>
  </Suspense>
}
