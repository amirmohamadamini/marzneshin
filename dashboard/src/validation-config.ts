// Configure Zod before route modules create schemas under the dashboard CSP.
import { config } from 'zod'

config({ jitless: true })
