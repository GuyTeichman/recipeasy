import { useHealth } from '../api/generated/recipeasy';

/** Placeholder start page until the recipe screens exist; shows whether the backend answers. */
export function HomePage() {
  return (
    <>
      <h1>Recipeasy</h1>
      <p>Your recipes will live here.</p>
      <ServerStatus />
    </>
  );
}

function ServerStatus() {
  // Fail fast: a status badge that waits out three retries with backoff (~7 s) is no use; reload to re-check.
  const health = useHealth({ query: { retry: false } });
  let label: string;
  let state: 'checking' | 'connected' | 'unreachable';
  if (health.isPending) {
    [label, state] = ['Server: checking…', 'checking'];
  } else if (health.data?.status === 'ok') {
    [label, state] = ['Server: connected', 'connected'];
  } else {
    [label, state] = ['Server: unreachable', 'unreachable'];
  }
  return (
    <p className="server-status" data-state={state} role="status">
      {label}
    </p>
  );
}
