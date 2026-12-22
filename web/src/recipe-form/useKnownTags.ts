import { useListTags } from '../api/generated/recipeasy';
import type { TagNodeOut } from '../api/generated/recipeasy.schemas';
import { useOffline } from '../offline/connection';

/** The stored manual tags as far as known, for the recipe form's tag boxes (#316). */
export interface KnownTags {
  tags: readonly TagNodeOut[];
  /** The list is the server's, just read: a name missing from it is a new tag. */
  complete: boolean;
  /** The list could not be read, and no earlier copy is at hand. */
  failed: boolean;
  /** Read the list again: a refused save may mean it is out of date. */
  refresh: () => void;
}

const NO_TAGS: TagNodeOut[] = [];

/** The tag list. While it loads, or offline (a copy that may be old), it is not complete. */
export function useKnownTags(): KnownTags {
  const { data, isSuccess, isFetching, isLoadingError, refetch } = useListTags();
  const offline = useOffline();
  return {
    tags: data ?? NO_TAGS,
    complete: isSuccess && !isFetching && !offline,
    failed: isLoadingError,
    refresh: () => void refetch(),
  };
}
