import { createRoot } from 'react-dom/client'
import '@fontsource-variable/inter'
import '@fontsource-variable/newsreader'
import '@xyflow/react/dist/style.css'
import './style.css'
import { App } from './App'

createRoot(document.getElementById('root')!).render(<App/>)
