import { useEffect, useState, useSyncExternalStore } from 'react'
import { request } from '../api/client.ts'
import { getProject, type ProjectDetail } from '../api/projects.ts'
import { findStore, keepStore, leaveStore } from './openStores.ts'
import { EditorStore, type Saved, type Version } from './store.ts'
import { readOutline, readResult } from './types.ts'

export const versionOf = (project: ProjectDetail): Version => ({
  outline: readOutline(project.outline),
  result: readResult(project.result),
  revision: project.revision,
  status: project.status,
})

function makeStore(project: ProjectDetail): EditorStore {
  const path = `/api/projects/${project.id}`
  return new EditorStore(versionOf(project), {
    save: (revision, outline) =>
      request<Saved>(`${path}/outline`, { method: 'PUT', json: { revision, outline } }),
    load: async () => versionOf(await getProject(project.id)),
  })
}

const screens = new Map<EditorStore, number>()

/** The drawing of the open project. */
export function useStore(project: ProjectDetail) {
  const [store] = useState(() => {
    const kept = findStore(project.id)
    return kept?.unsaved ? kept : makeStore(project)
  })
  useEffect(() => {
    keepStore(project.id, store)
    screens.set(store, (screens.get(store) ?? 0) + 1)
    return () => {
      screens.set(store, screens.get(store)! - 1)
      leaveStore(project.id, store, () => screens.get(store)! > 0)
    }
  }, [project.id, store])
  return { store, state: useSyncExternalStore(store.subscribe, store.get) }
}
