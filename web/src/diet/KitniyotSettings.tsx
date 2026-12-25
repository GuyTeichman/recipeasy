import { useQueryClient } from '@tanstack/react-query';
import { checkServer } from '../api/errors';
import {
  getGetKitniyotSettingQueryKey,
  useGetKitniyotSetting,
  usePutKitniyotSetting,
} from '../api/generated/recipeasy';
import { LoadError } from '../api/LoadError';
import { SettingsRow } from '../pages/SettingsParts';

const CHOICES = [
  {
    on: true,
    label: 'Exclude kitniyot',
    hint: 'Ashkenazi custom: a recipe with rice or beans is not tagged Kosher for Passover.',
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
    },
  });
  const choose = (on: boolean) => {
    // Ignored while one is saving, not disabled: disabling drops the keyboard's focus (#477).
    if (mutation.isPending) return;
    mutation.mutate({ data: { on } });
  };
  return (
    <SettingsRow
      headingId="kitniyot-heading"
      name="Kitniyot at Passover"
      choices
      line={
        <p className="muted">
          Kitniyot are rice, corn, legumes (beans, soy, peanuts) and some seeds and spices. Choose
          whether the Kosher for Passover tag excludes them too. When you change this, every
          recipe&rsquo;s tags are worked out again. The tag still says what a recipe can be with
          suitable products: check the ones you buy.
        </p>
      }
      control={
        <>
          {query.isError && <LoadError what="the setting" inline />}
          {query.data && (
            <fieldset aria-busy={mutation.isPending}>
              <legend className="sr-only">Kitniyot at Passover</legend>
              {CHOICES.map(({ on, label, hint }) => (
                <label key={label} className="settings-choice">
                  <input
                    type="radio"
                    name="kitniyot"
                    checked={query.data.on === on}
                    onChange={() => choose(on)}
                  />{' '}
                  {label} <span className="muted">{hint}</span>
                </label>
              ))}
            </fieldset>
          )}
          {/* Always mounted: a live region added together with its text is often not announced. */}
          <p role="status" className="live-status">
            {mutation.isPending && 'Working out every recipe’s tags again…'}
          </p>
          {mutation.isError && (
            <p role="alert" className="inline-error">
              {checkServer('Could not save the setting')}
            </p>
          )}
        </>
      }
    />
  );
}
