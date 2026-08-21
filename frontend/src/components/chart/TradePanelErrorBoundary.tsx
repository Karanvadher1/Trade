import { Component, type ErrorInfo, type ReactNode } from "react";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

interface Props {
  children: ReactNode;
  title?: string;
}

interface State {
  hasError: boolean;
  message: string | null;
}

export class TradePanelErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: null };

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Trade panel error (chart unaffected):", error, info);
  }

  render() {
    if (this.state.hasError) {
      return (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">{this.props.title ?? "Trade"}</CardTitle>
          </CardHeader>
          <CardContent>
            <p className="text-sm text-muted-foreground">
              Trade panel failed to load. The chart above is unaffected.
            </p>
            {this.state.message && (
              <p className="text-xs text-red-400 mt-2">{this.state.message}</p>
            )}
            <button
              type="button"
              className="text-xs text-primary mt-3 underline"
              onClick={() => this.setState({ hasError: false, message: null })}
            >
              Retry
            </button>
          </CardContent>
        </Card>
      );
    }
    return this.props.children;
  }
}
