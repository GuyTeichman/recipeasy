import { useQueryClient } from '@tanstack/react-query';
import { checkServer } from '../api/errors';
import {
  getGetKitniyotSettingQueryKey,
  useGetKitniyotSetting,
  usePutKitniyotSetting,
} from '../api/generated/recipeasy';
import { LoadError } from '../api/LoadError';
import { SettingsRow } from '../pages/SettingsParts';
import { useQueuedSave } from '../pages/useQueuedSave';

const CHOICES = [
  {
    on: true,
    label: 'Exclude kitniyot',
    hint:
      'Ashkenazi custom: a recipe with rice or beans is not tagged Kosher for Passover. ' +
      'An ingredient not yet recorded as kitniyot or not can leave the tag unknown, so the Passover ' +
      'filter leaves the recipe out.',
  },
  {
    on: false,
    label: 'Allow kitniyot',
    hint: 'Sephardi custom: kitniyot do not count against the tag.',
  },
];

/** Whether Kosher for Passover also excludes kitniyot (#339); on by default. Radios keep each custom in view. */
export function KitniyotSettings() {
  const queryClient = useQueryClient();
  const query = useGetKitniyotSetting();
  const mutation = usePutKitniyotSetting({
    mutation: {
      onSuccess: (saved) => {
        queryClient.setQueryData(getGetKitniyotSettingQueryKey(), saved);
        // The server worked out every recipe's tags again: no page, search or tag filter is current.
        return queryClient.invalidateQueries();
      },
      // A save whose answer was lost may have reached the server and changed every tag all the same.
      onError: () => queryClient.invalidateQueries(),
    },
  });
  const save = useQueuedSave(
    'Kitniyot at Passover',
    (on: boolean) => mutation.mutateAsync({ data: { on } }),
    undefined,
    { stored: query.data?.on, updatedAt: query.dataUpdatedAt, refetch: query.refetch },
  );
  const current = save.wanted !== null ? save.wanted.value : query.data?.on;
  return (
    <SettingsRow
      headingId="kitniyot-heading"
      name="Kitniyot at Passover"
      choices
      line={
        <p className="muted">
          Whether Kosher for Passover also excludes kitniyot: rice, corn, legumes and some seeds.
        </p>
      }
      control={
        <>
          {query.isError && <LoadError what="the setting" inline />}
          {current !== undefined && (
            <fieldset>
              <legend className="sr-only">Kitniyot at Passover</legend>
              {CHOICES.map(({ on, label, hint }) => (
                <label key={label} className="settings-choice">
                  <input
                    type="radio"
                    name="kitniyot"
                    checked={current === on}
                    onChange={() => save.choose(on)}
                  />{' '}
                  {label} <span className="muted">{hint}</span>
                </label>
              ))}
            </fieldset>
          )}
          {/* Always mounted: a live region added together with its text is often not announced. */}
          <p role="status" className="live-status">
            {save.saving ? 'Working out every recipe’s tags again…' : ''}
          </p>
          {save.failed && (
            <p role="alert" className="notice notice-error">
              {checkServer('Could not save the setting')}
            </p>
          )}
        </>
      }
    />
  );
}
