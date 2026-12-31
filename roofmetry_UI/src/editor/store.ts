/** The drawing of one project: undo and redo, and saving by itself. No React in here. */
import { ApiError } from '../api/client.ts'
import type { Outline, Result } from './types.ts'

export interface Saved {
  revision: number
  result: Result | null
  status: 'draft' | 'confirmed'
}

export interface Version extends Saved {
  outline: Outline
}

export interface Backend {
  save: (revision: number, outline: Outline) => Promise<Saved>
  load: () => Promise<Version>
}

/** saved: nothing to do. waiting: a change will be saved in a moment. saving: under way.
 * retrying: the server did not answer. conflict: changed elsewhere, a person must decide.
 * refused: the server does not accept this drawing; the next change is tried again. */
export type SaveState = 'saved' | 'waiting' | 'saving' | 'retrying' | 'conflict' | 'refused'

export interface StoreState extends Version {
  save: SaveState
  message: string | null
  canUndo: boolean
  canRedo: boolean
}

export const SAVE_AFTER_MS = 500
const RETRY_MS = [1000, 2000, 5000, 10_000]
const MAX_STEPS = 200

/** The same text for the same content, whatever the order of the keys. */
const canonical = (value: unknown): string =>
  JSON.stringify(value, (_, v: unknown) =>
    v && typeof v === 'object' && !Array.isArray(v)
      ? Object.fromEntries(Object.entries(v).sort(([a], [b]) => (a < b ? -1 : 1)))
      : v,
  )

/** Is `stored` what the server made of `sent`? It only drops notes on edges that are gone. */
export function isStoredForm(sent: Outline, stored: Outline): boolean {
  const kept = Object.entries(sent.edge_notes).filter(([key]) => key in stored.edge_notes)
  return canonical({ ...sent, edge_notes: Object.fromEntries(kept) }) === canonical(stored)
}

export class EditorStore {
  private current: StoreState
  private past: Outline[] = []
  private future: Outline[] = []
  private mergeKey: string | null = null
  private savedOutline: Outline
  private timer: ReturnType<typeof setTimeout> | undefined
  private running: Promise<void> | null = null
  private failures = 0
  private closed = false
  private listeners = new Set<() => void>()

  constructor(
    version: Version,
    private readonly backend: Backend,
  ) {
    this.savedOutline = version.outline
    this.current = { ...version, save: 'saved', message: null, canUndo: false, canRedo: false }
  }

  // --- for React's useSyncExternalStore ---

  get = (): StoreState => this.current

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener)
    return () => this.listeners.delete(listener)
  }

  private set(part: Partial<StoreState>): void {
    this.current = {
      ...this.current,
      ...part,
      canUndo: this.past.length > 0,
      canRedo: this.future.length > 0,
    }
    for (const listener of this.listeners) listener()
  }

  // --- changing ---

  get unsaved(): boolean {
    return this.current.outline !== this.savedOutline
  }

  /** Changes the drawing. Changes in a row with the same `merge` key, such as the
   * movements of one drag, are one step for undo. */
  change(next: (outline: Outline) => Outline, merge: string | null = null): void {
    const before = this.current.outline
    const outline = next(before)
    if (outline === before) return
    if (merge === null || merge !== this.mergeKey) {
      this.past.push(before)
      if (this.past.length > MAX_STEPS) this.past.shift()
    }
    this.mergeKey = merge
    this.future = []
    this.show(outline)
  }

  /** The drag or the typing is over; the next change is its own step. */
  endMerge(): void {
    this.mergeKey = null
  }

  undo = (): void => this.travel(this.past, this.future)
  redo = (): void => this.travel(this.future, this.past)

  private travel(from: Outline[], to: Outline[]): void {
    const outline = from.pop()
    if (!outline) return
    to.push(this.current.outline)
    this.mergeKey = null
    this.show(outline)
  }

  private show(outline: Outline): void {
    this.set({ outline })
    if (this.current.save === 'conflict') return // saving cannot work before that is settled
    this.failures = 0
    if (!this.running) this.set({ save: 'waiting', message: null })
    this.saveIn(SAVE_AFTER_MS)
  }

  // --- saving: one request at a time ---

  private saveIn(ms: number): void {
    clearTimeout(this.timer)
    if (!this.closed) this.timer = setTimeout(() => void this.saveNow(), ms)
  }

  /** Saves what is not saved yet. Resolves when that has worked or failed. */
  async saveNow(): Promise<void> {
    clearTimeout(this.timer)
    while (this.running) await this.running
    if (!this.unsaved || this.closed || this.current.save === 'conflict') return
    this.running = this.sendOnce()
    await this.running
  }

  private async sendOnce(): Promise<void> {
    const { outline, revision } = this.current
    this.set({ save: 'saving', message: null })
    try {
      this.accept(outline, await this.backend.save(revision, outline))
    } catch (error) {
      await this.failed(outline, revision, error)
    } finally {
      this.running = null
    }
  }

  private accept(outline: Outline, { revision, result, status }: Saved): void {
    this.failures = 0
    this.savedOutline = outline
    // Only these three: the drawing on the screen is the person's, never the server's.
    this.set({ revision, result, status, save: this.unsaved ? 'waiting' : 'saved', message: null })
    if (this.unsaved) this.saveIn(SAVE_AFTER_MS)
  }

  private async failed(outline: Outline, revision: number, error: unknown): Promise<void> {
    const known = error instanceof ApiError ? error : null
    if (known?.code === 'revision_conflict') {
      // An earlier try may have been stored although its answer never arrived.
      const now = await this.backend.load().catch(() => null)
      if (now && now.revision === revision + 1 && isStoredForm(outline, now.outline)) {
        return this.accept(outline, now)
      }
      return this.set({ save: 'conflict', message: known.message })
    }
    if (known && known.status >= 400 && known.status < 500 && known.status !== 429) {
      return this.set({ save: 'refused', message: known.message })
    }
    const wait = RETRY_MS[Math.min(this.failures, RETRY_MS.length - 1)]!
    this.failures++
    this.set({ save: 'retrying', message: null })
    this.saveIn(wait)
  }

  /** A value from the site changes the warnings, not the drawing. When the drawing was changed
   * in the meantime, the answer to its own save has the newer result. */
  showResult(result: Result): void {
    if (this.current.save === 'saved' && !this.unsaved) this.set({ result })
  }

  /** Shows a version from the server. Steps before it cannot be undone. */
  replace(version: Version): void {
    clearTimeout(this.timer)
    this.past = []
    this.future = []
    this.mergeKey = null
    this.failures = 0
    this.savedOutline = version.outline
    this.set({ ...version, save: 'saved', message: null })
  }

  async loadNewer(): Promise<void> {
    this.replace(await this.backend.load())
  }

  /** Asks the server for something about exactly what is on the screen, after saving it. Null
   * when that is not possible now; the state then says why. */
  async act<T>(send: (revision: number) => Promise<T>): Promise<T | null> {
    await this.saveNow()
    if (this.unsaved || this.current.save !== 'saved') return null
    const { revision } = this.current
    try {
      return await send(revision)
    } catch (error) {
      if (!(error instanceof ApiError) || error.code !== 'revision_conflict') throw error
      if (this.current.revision !== revision) throw error
      this.set({ save: 'conflict', message: error.message })
      return null
    }
  }

  async confirm<T>(send: (revision: number) => Promise<T>): Promise<T | null> {
    let confirmed = -1
    const answer = await this.act((revision) => send((confirmed = revision)))
    // A change made in the meantime is a new draft already.
    if (answer !== null && this.current.revision === confirmed && !this.unsaved) {
      this.set({ status: 'confirmed' })
    }
    return answer
  }

  /** The person chose to give up what is not saved. */
  close(): void {
    this.closed = true
    clearTimeout(this.timer)
  }
}
