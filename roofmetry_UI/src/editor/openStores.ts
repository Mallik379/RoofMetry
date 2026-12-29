/** Drawings with changes that are not saved yet outlive their screen: they go on saving
 * after the person has left the page, and are found again when the project is reopened. */
import type { EditorStore } from './store.ts'

const open = new Map<string, EditorStore>()

const warn = (event: BeforeUnloadEvent) => {
  if ([...open.values()].some((store) => store.unsaved)) event.preventDefault()
}

export function keepStore(id: string, store: EditorStore): void {
  if (open.size === 0) window.addEventListener('beforeunload', warn)
  open.set(id, store)
}

export const findStore = (id: string): EditorStore | undefined => open.get(id)

function drop(id: string): void {
  open.delete(id)
  if (open.size === 0) window.removeEventListener('beforeunload', warn)
}

/** The screen is closed: save the rest now, and forget the drawing once it is safe. */
export function leaveStore(id: string, store: EditorStore, isOpen: () => boolean): void {
  const dropIfSafe = () => {
    if (isOpen() || store.unsaved || open.get(id) !== store) return
    stop()
    drop(id)
  }
  const stop = store.subscribe(dropIfSafe)
  void store.saveNow().then(dropIfSafe)
}

/** Saves everything; false when something could not be saved within the time. */
export async function saveAll(withinMs = 5000): Promise<boolean> {
  const all = Promise.all([...open.values()].map((store) => store.saveNow()))
  await Promise.race([all, new Promise((done) => setTimeout(done, withinMs))])
  return ![...open.values()].some((store) => store.unsaved)
}

/** The person is signed out: nothing more can be saved for them. */
export function forgetAll(): void {
  for (const [id, store] of open) {
    store.close()
    drop(id)
  }
}
