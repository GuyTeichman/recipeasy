import { QueryClient, QueryClientProvider, useMutation } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { fakeApi } from './fakeApi';
import { settled } from './settled';

function SaveButton() {
  const save = useMutation({ mutationFn: () => fetch('/api/thing', { method: 'PUT' }) });
  return <button onClick={() => save.mutate()}>Save</button>;
}

it('waits for a request that a click started but had not sent yet', async () => {
  const calls = fakeApi({ 'PUT /api/thing': () => [200, {}] });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <SaveButton />
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));

  // Not sent yet: asserting "no write" here would pass although one is on its way.
  expect(calls).toEqual([]);
  await settled();
  expect(calls.map((c) => c.method)).toEqual(['PUT']);
});
