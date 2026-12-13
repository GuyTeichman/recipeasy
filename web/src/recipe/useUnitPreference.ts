import { useCallback, useState } from 'react';
import { DisplayPreference } from '../api/generated/recipeasy.schemas';

export const UNIT_PREFERENCE_KEY = 'recipeasy.units';

function isPreference(value: unknown): value is DisplayPreference {
  return Object.values(DisplayPreference).includes(value as DisplayPreference);
}

/** The stored preference; metric weight when none is stored, the stored one is unknown, or storage is off. */
export function readUnitPreference(): DisplayPreference {
  try {
    const stored = localStorage.getItem(UNIT_PREFERENCE_KEY);
    return isPreference(stored) ? stored : DisplayPreference.metric_weight;
  } catch {
    // Storage can throw (disabled, private mode); the default is still usable.
    return DisplayPreference.metric_weight;
  }
}

/** The user's unit preference, remembered in localStorage across visits. */
export function useUnitPreference(): [DisplayPreference, (next: DisplayPreference) => void] {
  const [preference, setPreference] = useState(readUnitPreference);
  const update = useCallback((next: DisplayPreference) => {
    setPreference(next);
    try {
      localStorage.setItem(UNIT_PREFERENCE_KEY, next);
    } catch {
      // Not remembered, but still applied for this visit.
    }
  }, []);
  return [preference, update];
}
