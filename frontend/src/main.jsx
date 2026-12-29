import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '@fontsource-variable/jetbrains-mono'
import '@fontsource-variable/inter'
import '@fontsource-variable/space-grotesk'
import './index.css'
import './components/layout/workspace.css'
import './components/layout/dashboard-enhancements.css'
import './components/layout/workspace-theme.css'
import App from './App.jsx'
import { preloadPage } from './config/pages'

// The page itself loads next to the session check, not after it.
void preloadPage(window.location.pathname)

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <App />
  </StrictMode>,
)
