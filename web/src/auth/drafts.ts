/** Whose local drafts are whose (#47); the policy is in ./device.ts. */
import { canWrite, getSession, type Session } from './session';

/** Whether `session` may see and upload a draft written by `userId` (null: before there were accounts). */
export function draftVisible(
  draft: { userId: string | null },
  session: Session = getSession(),
): boolean {
  if (!session.authRequired) return true;
  if (session.user === null) return false;
  if (draft.userId === null) return canWrite(session);
  return draft.userId === session.user.id;
}

/** The account a new draft belongs to: whoever is signed in, or nobody while there are no accounts. */
export function draftOwner(): string | null {
  return getSession().user?.id ?? null;
}
