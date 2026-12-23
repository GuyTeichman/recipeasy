import { act } from '@testing-library/react';

/** A few rounds, as one round's answer can start the next step (a mutation's callbacks, a refetch). */
const ROUNDS = 5;

/**
 * Wait until the app has done all the work a user's action started: then "nothing was sent" means
 * nothing will be. A mutation sends its request some promise steps after the click, so that check
 * straight after the action passes whether or not a request is on its way.
 *
 * No clock is involved: a timer of 0 ms runs only once every promise step before it has run. What
 * waits for a real delay (a debounced save) is not covered; use fake timers for that.
 */
export async function settled(): Promise<void> {
  for (let round = 0; round < ROUNDS; round++) {
    await act(() => new Promise<void>((resolve) => setTimeout(resolve, 0)));
  }
}
