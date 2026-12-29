import { Link } from 'react-router'

export function NotFoundPage() {
  return (
    <div className="page">
      <h1>There is nothing here</h1>
      <p>
        The address may be mistyped. <Link to="/projects">Go to your projects</Link>
      </p>
    </div>
  )
}
