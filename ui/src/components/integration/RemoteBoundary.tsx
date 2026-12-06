import { Component, type ReactNode } from "react";

interface RemoteBoundaryProps {
  fallback: ReactNode;
  children: ReactNode;
}

/** Shows the fallback when the remote throws while it renders. A new key resets it. */
export class RemoteBoundary extends Component<
  RemoteBoundaryProps,
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    console.error("Remote failed to render:", error);
  }

  render() {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}
