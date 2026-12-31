import { Link } from 'react-router'
import { useAuth } from '../auth/AuthProvider.tsx'
import { TEAM } from '../roles.ts'

export function NotFoundPage() {
  const { state } = useAuth()
  const works = state.kind === 'in' && TEAM.includes(state.me.user.role)
  return (
    <div className="page">
      <h1>There is nothing here</h1>
      <p>
        The address may be mistyped.{' '}
        {works ? <Link to="/projects">Go to your projects</Link> : <Link to="/">Go to the first page</Link>}
      </p>
    </div>
  )
}
