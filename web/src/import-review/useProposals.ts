import { keepPreviousData, useQueries } from '@tanstack/react-query';
import { apiError } from '../api/errors';
import { proposeImportVariant } from '../api/generated/recipeasy';
import type {
  Draft,
  ImportJobOut,
  VariantProposalIn,
  VariantProposalOut,
} from '../api/generated/recipeasy.schemas';
import type { Choices } from './choices';
import {
  NO_PAIRS,
  type Pairs,
  pairsBody,
  proposalSignature,
  restoredPairs,
  type StoredPair,
  storedPairs,
  tagsToCreate,
} from './variantProposal';

/**
 * Asking the server for each variant's patch (#275), with the cook's pairings, and keeping what the
 * cook says of the answer.
 */

const proposalKey = (jobId: string, version: string, body: VariantProposalIn) => [
  'variant-proposal',
  jobId,
  version,
  body,
];

/** A variant to propose: its draft, the base it is held against, and the cook's kept pairings. */
interface Asked {
  id: string;
  /** The version its draft or its base is at, so an edit asks again. */
  version: string;
  job: ImportJobOut | undefined;
  /** The base; null while none is picked. */
  against: Pick<VariantProposalIn, 'base_recipe_id' | 'base_import_id'> | null;
  stored: readonly StoredPair[];
  /** New tags the cook asked to create (`Choices.tags`). */
  tags: readonly string[];
}

const NOT_ASKED = {
  data: undefined,
  /** The proposal without the cook's pairings: what the server guessed by itself. */
  plain: undefined,
  error: null,
  /** The server refuses the cook's pairings, and not the draft without them. */
  pairsRefused: false,
  pairs: NO_PAIRS,
  working: false,
  /** The cook's pairings could not be looked up: the draft is missing, or not the one compared. */
  unread: false,
  /** How many of them no longer apply. */
  dropped: 0,
};

/**
 * Each variant's proposal with the cook's pairings. They are kept by what the lines are (#323), so
 * the proposal without them comes first, for the lines as they are now; with none kept, it is all.
 */
export function useProposals(asked: readonly Asked[]) {
  const query = ({ id, version, job, against, tags }: Asked, pairs: Pairs) => {
    const create = tagsToCreate(tags, job?.draft);
    const body: VariantProposalIn = {
      ...against,
      ...pairsBody(pairs),
      ...(create.length > 0 && { create_tags: create }),
    };
    return {
      queryKey: proposalKey(id, version, body),
      queryFn: ({ signal }: { signal: AbortSignal }) => proposeImportVariant(id, body, { signal }),
      enabled: against !== null,
      retry: false,
      staleTime: 0,
      // A re-pairing keeps the proposal on screen while the new one comes.
      placeholderData: keepPreviousData,
    };
  };
  const plain = useQueries({ queries: asked.map((item) => query(item, NO_PAIRS)) });
  const pairs = asked.map(({ job, stored }, i) => {
    const proposal = plain[i]?.isPlaceholderData ? undefined : plain[i]?.data;
    return stored.length > 0 && job?.draft && proposal?.draft_updated_at === job.updated_at
      ? restoredPairs(stored, job.draft, proposal)
      : NO_PAIRS;
  });
  const paired = useQueries({ queries: asked.map((item, i) => query(item, pairs[i]!)) });
  return asked.map((item, i) => {
    if (item.against === null) {
      return NOT_ASKED;
    }
    const [first, last] = [plain[i]!, paired[i]!];
    // Kept pairings are looked up in the draft the proposal was made from.
    const lookedUp =
      item.job?.draft != null && first.data?.draft_updated_at === item.job.updated_at;
    const applied = pairs[i]!.lines.size + pairs[i]!.steps.size;
    return {
      unread: item.stored.length > 0 && first.data !== undefined && !lookedUp,
      dropped: lookedUp ? item.stored.length - applied : 0,
      data: last.data,
      plain: first.data,
      error: first.error ?? last.error,
      pairsRefused:
        first.error === null && last.error !== null && apiError(last.error).status === 422,
      pairs: pairs[i]!,
      working:
        first.isFetching ||
        last.isFetching ||
        last.isPlaceholderData ||
        (last.data === undefined && !last.isError),
    };
  });
}

/**
 * The cook's tick on a proposal. It is for the pairings shown: any that no longer apply are let go,
 * so they are told of once.
 */
export const checkedChoice = (
  checked: boolean,
  pairs: Pairs,
  proposal: VariantProposalOut,
  draft: Draft,
): Partial<Choices> =>
  checked
    ? { accepted: proposalSignature(proposal), pairs: storedPairs(pairs, draft, proposal) }
    : { accepted: null };
