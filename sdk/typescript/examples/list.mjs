import { FlowForgeClient } from '../dist/index.js'

const client = new FlowForgeClient(
  process.env.FLOWFORGE_URL ?? 'http://127.0.0.1:8000',
  process.env.FLOWFORGE_WORKSPACE,
  process.env.FLOWFORGE_API_KEY,
)
for (const workflow of (await client.workflows()).items) {
  console.log(workflow.id, workflow.name)
}
