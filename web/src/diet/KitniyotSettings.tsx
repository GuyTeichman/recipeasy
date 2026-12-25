import { useQueryClient } from '@tanstack/react-query';
import { checkServer } from '../api/errors';
import {
  getGetKitniyotSettingQueryKey,
  useGetKitniyotSetting,
  usePutKitniyotSetting,
} from '../api/generated/recipeasy';
import { LoadError } from '../api/LoadError';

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

/** Whether Kosher for Passover also excludes kitniyot (#339); on by default. */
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
  return (
    <section aria-labelledby="kitniyot-heading" className="settings-section">
      <h2 id="kitniyot-heading">Kitniyot at Passover</h2>
      <p className="muted">
        Kitniyot are rice, corn, legumes (beans, soy, peanuts) and some seeds and spices. Choose
        whether the Kosher for Passover tag excludes them too. When you change this, every
        recipe&rsquo;s tags are worked out again. The tag still says what a recipe can be with
        suitable products: check the ones you buy.
      </p>
      {query.isError && <LoadError what="the setting" inline />}
      {query.data && (
        <fieldset disabled={mutation.isPending}>
          <legend className="sr-only">Kitniyot at Passover</legend>
          {CHOICES.map(({ on, label, hint }) => (
            <label key={label} className="settings-choice">
              <input
                type="radio"
                name="kitniyot"
                checked={query.data.on === on}
                onChange={() => mutation.mutate({ data: { on } })}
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
    </section>
  );
}
