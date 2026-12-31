import { useCallback, useRef, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router'
import { getRequest, listRequests, PAGE, type CustomerRequest, type RequestState } from '../api/requests.ts'
import { asApiError, useLoad } from '../api/useLoad.ts'
import { FormError } from '../components/Field.tsx'
import { ProblemPage } from '../components/ProblemPage.tsx'
import { productWords } from '../products/names.ts'
import { RequestCard } from '../requests/RequestCard.tsx'
import { age, placeOf, priceOf, STATES } from '../requests/words.ts'

export function RequestsPage() {
  const { id } = useParams()
  const navigate = useNavigate()
  const [query] = useSearchParams()
  const wanted = query.get('state')
  const state = STATES.find((s) => s.id === wanted)?.id ?? null
  const { data, error, reload } = useLoad(
    useCallback((s: AbortSignal) => listRequests(state, 0, PAGE, s), [state]),
  )
  const [more, setMore] = useState<{ of: typeof data; rows: CustomerRequest[]; end: boolean } | null>(null)
  const [problem, setProblem] = useState<string | null>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  const extra = more && more.of === data ? more : null
  const rows = data ? [...data.requests, ...(extra?.rows ?? [])] : []
  const listed = rows.find((r) => r.id === id)
  // The link in an email may lead to a request that is not in this part of the list.
  const alone = useLoad(
    useCallback(
      async (s: AbortSignal) => (id && data && !listed ? getRequest(id, s) : null),
      [id, data, listed],
    ),
  )
  if (error && !data) return <ProblemPage error={error} onRetry={reload} />
  const chosen = listed ?? (alone.data?.id === id ? alone.data : null)

  async function showMore() {
    setProblem(null)
    try {
      const next = await listRequests(state, rows.length)
      // One that arrived meanwhile moves the others down by one.
      const fresh = next.requests.filter((r) => !rows.some((x) => x.id === r.id))
      setMore({ of: data, rows: [...(extra?.rows ?? []), ...fresh], end: next.requests.length < PAGE })
    } catch (caught) {
      setProblem(asApiError(caught).message)
    }
  }

  const search = state ? `?state=${state}` : ''
  const counts = data?.counts
  const all = counts ? STATES.reduce((sum, s) => sum + counts[s.id], 0) : 0
  const filters: { id: RequestState | null; name: string; count: number }[] = [
    { id: null, name: 'All', count: all },
    ...STATES.map((s) => ({ id: s.id, name: s.name, count: counts?.[s.id] ?? 0 })),
  ]
  const canShowMore = data !== null && (extra ? !extra.end : data.requests.length === PAGE)
  return (
    <div className="page">
      <h1 ref={heading} tabIndex={-1}>Requests</h1>
      {!data && <p role="status">Loading…</p>}
      {data && all === 0 && (
        <section className="nothing">
          <h2>No requests yet</h2>
          <p>Customers send them from your request page or from the form on your website. Each one shows up here.</p>
        </section>
      )}
      {data && (all > 0 || chosen) && (
        <div className="requests">
          <div className="request-list">
            <nav aria-label="Show" className="filters">
              {filters.map((f) => (
                <Link key={f.name} to={`/requests${f.id ? `?state=${f.id}` : ''}`} aria-current={f.id === state ? 'true' : undefined}>
                  {f.name}, {f.count}
                </Link>
              ))}
            </nav>
            {rows.length === 0 ? (
              <p role="status">No request is in this state.</p>
            ) : (
              <div className="table-scroll">
                <table className="projects">
                  <thead>
                    <tr>
                      <th scope="col">Customer</th>
                      <th scope="col">Products</th>
                      <th scope="col">Status</th>
                      <th scope="col" className="right">Price</th>
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r) => {
                      const s = STATES.find((x) => x.id === r.state)!
                      return (
                        <tr key={r.id} className={r.id === id ? 'chosen' : ''}>
                          <td>
                            <Link to={`/requests/${r.id}${search}`} aria-current={r.id === id ? 'true' : undefined}>{r.contact_name}</Link>
                            <p className="soft">{placeOf(r)}</p>
                          </td>
                          <td>{productWords(r.products)}</td>
                          <td><span className={s.badge}>{s.name}</span></td>
                          <td className="right">
                            <span className="strong">{priceOf(r) ?? 'No price'}</span>
                            <p className="soft">{age(r.created_at)}</p>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
            <FormError message={problem} />
            {canShowMore && <button type="button" className="button plain" onClick={() => void showMore()}>Show older requests</button>}
          </div>
          {chosen ? (
            <RequestCard
              key={chosen.id}
              request={chosen}
              onErased={() => {
                void navigate(`/requests${search}`, { replace: true })
                reload()
                heading.current?.focus()
              }}
            />
          ) : (
            <p className="soft choose">
              {alone.error ? alone.error.message : 'Choose a request to see its details.'}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
