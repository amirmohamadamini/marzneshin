import './validation-config'
import { StrictMode } from 'react'
import ReactDOM from 'react-dom/client'
import { RouterProvider, createHashHistory, createRouter } from '@tanstack/react-router'
import '@marzneshin/features/i18n'
import { AssetRecovery } from './asset-recovery'
import './fonts'
import './globals.css'

import { routeTree } from './routeTree.gen'

const hashHistory = createHashHistory()

const router = createRouter({ routeTree, history: hashHistory })

declare module '@tanstack/react-router' {
    interface Register {
        router: typeof router
    }
}

const rootElement = document.getElementById('app')!
if (!rootElement.innerHTML) {
    const root = ReactDOM.createRoot(rootElement)
    root.render(
        <StrictMode>
            <AssetRecovery />
            <RouterProvider router={router} />
        </StrictMode>,
    )
}
