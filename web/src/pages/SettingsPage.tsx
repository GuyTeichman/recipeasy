import { useQueryClient } from '@tanstack/react-query';
import {
  getGetKitchenRegionSettingQueryKey,
  useGetKitchenRegionSetting,
  usePutKitchenRegionSetting,
} from '../api/generated/recipeasy';
import type { KitchenRegionSettingRegion } from '../api/generated/recipeasy.schemas';
import { BackupSettings } from '../backup/BackupSettings';
import { REGION_LABELS } from '../recipe/format';

type Choice = NonNullable<KitchenRegionSettingRegion> | 'unset';

const CHOICES: { value: Choice; label: string; hint: string }[] = [
  { value: 'unset', label: 'Not set', hint: 'Eggs are shown as each recipe gives them.' },
  { value: 'us', label: REGION_LABELS.us, hint: 'A large egg is about 50 g out of the shell.' },
  { value: 'eu', label: REGION_LABELS.eu, hint: 'A large egg is about 60 g, a medium one 51 g.' },
];

/** App-wide settings: the kitchen region (the eggs the cook buys) and backups. */
export function SettingsPage() {
  return (
    <>
      <h1>Settings</h1>
      <KitchenRegion />
      <BackupSettings />
    </>
  );
}

function KitchenRegion() {
  const queryClient = useQueryClient();
  const query = useGetKitchenRegionSetting();
  const mutation = usePutKitchenRegionSetting({
    mutation: {
      onSuccess: (saved) => {
        queryClient.setQueryData(getGetKitchenRegionSettingQueryKey(), saved);
        // Every recipe view reads the setting, so none of them is current any more.
        return queryClient.invalidateQueries();
      },
    },
  });
  const current: Choice | undefined = query.data && (query.data.region ?? 'unset');
  return (
    <section aria-labelledby="kitchen-region-heading" className="settings-section">
      <h2 id="kitchen-region-heading">Kitchen region</h2>
      <p className="muted">
        The eggs you buy. In metric weight, a recipe's eggs are then shown as your own when a whole
        number of them is within 5 % of what it needs: “≈ 3 medium Egg (150 g)”. Tap the amount to
        see what the recipe says. Nothing stored changes.
      </p>
      {query.isError && (
        <p role="alert" className="inline-error">
          Could not load the setting. Check that the server is running, then reload.
        </p>
      )}
      {current !== undefined && (
        <fieldset disabled={mutation.isPending}>
          <legend className="sr-only">Kitchen region</legend>
          {CHOICES.map((choice) => (
            <label key={choice.value} className="settings-choice">
              <input
                type="radio"
                name="kitchen-region"
                value={choice.value}
                checked={current === choice.value}
                onChange={() =>
                  mutation.mutate({
                    data: { region: choice.value === 'unset' ? null : choice.value },
                  })
                }
              />{' '}
              {choice.label} <span className="muted">{choice.hint}</span>
            </label>
          ))}
        </fieldset>
      )}
      {mutation.isError && (
        <p role="alert" className="inline-error">
          Could not save the kitchen region. Check that the server is running, then try again.
        </p>
      )}
    </section>
  );
}
