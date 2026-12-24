import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'

import '@/index.css'
import { App } from '@/app/App'
import { fetchEarly } from '@/app/earlyData'
import { registerServiceWorker } from '@/pwa/registerServiceWorker'

const root = document.getElementById('root')
if (!root) throw new Error('Missing #root element')

fetchEarly()

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
)

registerServiceWorker()
