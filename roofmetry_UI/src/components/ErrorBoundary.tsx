import { Component, type ReactNode } from 'react'
import { ApiError } from '../api/client.ts'
import { ProblemPage } from './ProblemPage.tsx'

/** A mistake in a screen shows a message, never a blank page. */
export class ErrorBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    const error = new ApiError(
      0,
      'screen_failed',
      'This page stopped working. Try again to load it anew.',
    )
    return <ProblemPage error={error} onRetry={() => window.location.reload()} />
  }
}
