/* @refresh reload */
import { render } from 'solid-js/web'
import { createEffect, createRoot, on } from 'solid-js'
import './index.css'
import App from './App.tsx'
import { loadMetricCatalog } from './utils/metricsStore'
import { explainByOutage, info, installConnectionWatch, recoveries } from './services/connection'

// Before the first request: every /api call reports whether the server answered.
installConnectionWatch()

const root = document.getElementById('root')

// Every metric surface reads the server's catalog, so it loads first. With the server away (a page loaded from
// the dev server, or a reload during an outage) the page waits for it and starts when it answers.
const boot = () =>
  loadMetricCatalog().then(
    () => {
      // `render` appends: clear a waiting message left by an earlier try.
      root!.replaceChildren()
      render(() => <App />, root!)
    },
    async (error: unknown) => {
      const outage = await explainByOutage(error)
      const message = document.createElement('div')
      message.style.cssText = 'margin:2rem;font:14px/1.5 system-ui;max-width:40rem'
      message.dataset.bootError = outage ? 'outage' : 'error'
      const line = document.createElement('p')
      line.style.color = '#b91c1c'
      line.textContent = outage
        ? "Srcly's server isn't answering. This page starts by itself when it does."
        : `Srcly couldn't load its metric catalog from the server: ${error instanceof Error ? error.message : String(error)}`
      message.append(line)
      const command = info()?.restart.command
      if (outage && command) {
        const label = document.createElement('p')
        label.textContent = 'Start it again:'
        const code = document.createElement('code')
        code.style.cssText = 'display:block;padding:6px 10px;background:#f1f5f9;border-radius:6px;font:12px ui-monospace,monospace;white-space:pre-wrap;overflow-wrap:anywhere'
        code.textContent = command
        message.append(label, code)
      }
      root!.replaceChildren(message)
      if (outage) {
        createRoot((dispose) =>
          createEffect(
            on(
              recoveries,
              () => {
                dispose()
                void boot()
              },
              { defer: true },
            ),
          ),
        )
      }
    }
  )

void boot()
