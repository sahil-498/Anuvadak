import { createRoot } from 'react-dom/client'
import App from './App'
import './marketing.css'
const mount = document.getElementById('marketing-root')
if (mount) createRoot(mount).render(<App />)
