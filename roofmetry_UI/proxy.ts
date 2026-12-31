import { Agent } from 'node:http'

/** Passes requests on to the backend, for `npm run dev` and the browser tests.
 *
 * Without an agent Vite asks the backend to close the connection after every answer. On
 * Node 24 an answer of about 64 KB or more then sometimes never ends: a photo or a PDF keeps
 * loading. Connections that stay open do not have this. They are dropped after 4 idle
 * seconds, before uvicorn closes them itself after 5. */
export const passOn = (target: string) => ({
  target,
  agent: new Agent({ keepAlive: true, timeout: 4000 }),
})
