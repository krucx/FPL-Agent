export function LoadError({ message, onRetry, label = "Could not load this section" }: { message: string; onRetry: () => void; label?: string }) {
  return <div className="inline-error" role="alert"><strong>{label}</strong><span>{message}</span><button type="button" className="button-secondary" onClick={onRetry}>Retry</button></div>;
}
