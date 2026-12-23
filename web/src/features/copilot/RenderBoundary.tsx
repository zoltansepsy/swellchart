import { Component, type ReactNode } from 'react'

interface Props {
  /** What stands in for the children after they threw. */
  fallback: (error: Error) => ReactNode
  children: ReactNode
}

/** Keeps something that cannot be drawn from taking the rest of the app with it. */
export class RenderBoundary extends Component<Props, { error: Error | null }> {
  state: { error: Error | null } = { error: null }

  static getDerivedStateFromError(error: Error) {
    return { error }
  }

  render() {
    const { error } = this.state
    if (!error) return this.props.children
    return this.props.fallback(error)
  }
}
