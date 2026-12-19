# FlowForge AI console screenshots

Playwright captured these views from the running loopback HTTPS stack. The demo signed up a synthetic account, published three sample graphs, and ran all three through the Celery workers. The dashboard and timeline display persisted state from those runs. The AI studio used an environment without provider credentials.

| Console view | Screenshot |
| --- | --- |
| Executive dashboard | [Dashboard](dashboard.png) |
| React Flow canvas | [Workflow builder](workflow-builder.png) |
| Execution timeline and task inspection | [Execution monitor](execution-monitor.png) |
| AI configuration and prompt history | [AI Workflow Studio](ai-studio.png) |
| Curated workflow gallery | [Template marketplace](template-marketplace.png) |
| Light theme at 390 px | [Mobile dashboard](dashboard-light-mobile.png) |

To recapture, install Chromium with `npm --prefix frontend exec -- playwright install chromium`. Set `FLOWFORGE_SCREENSHOT_URL` to the origin of a disposable local stack with signup open, then run `node frontend/scripts/capture-release.mjs` from the repository root. Set `FLOWFORGE_SCREENSHOT_LOCAL_CA=1` for a disposable HTTPS stack with a local CA. [Capture script](../../frontend/scripts/capture-release.mjs)
