import { afterEach, describe, expect, it, vi } from 'vitest';
import {
  followPhotoSettingInOtherTabs,
  getPhotoSetting,
  parsePhotoSetting,
  PHOTO_SETTING_KEY,
  PHOTOS_OFF,
  reloadPhotoSetting,
  updatePhotoSetting,
} from './photoSetting';

afterEach(() => {
  localStorage.clear();
  reloadPhotoSetting();
});

describe('parsePhotoSetting', () => {
  it('reads what was stored', () => {
    const raw = JSON.stringify({
      format: 1,
      on: true,
      paused: true,
      fullAtBytes: 5000,
      wifiOnly: true,
    });
    expect(parsePhotoSetting(raw)).toEqual({
      on: true,
      paused: true,
      fullAtBytes: 5000,
      wifiOnly: true,
    });
  });

  it('reads a value stored before Wi-Fi only as downloading on any connection', () => {
    const raw = JSON.stringify({ format: 1, on: true, paused: false, fullAtBytes: null });
    expect(parsePhotoSetting(raw)).toEqual({
      on: true,
      paused: false,
      fullAtBytes: null,
      wifiOnly: false,
    });
  });

  it.each([
    ['nothing stored', null],
    ['not JSON', '{on: true'],
    ['not an object', '"on"'],
    ['a newer format', JSON.stringify({ format: 2, on: true })],
    ['on that is not a boolean', JSON.stringify({ format: 1, on: 'yes' })],
  ])('is off for %s', (_, raw) => {
    expect(parsePhotoSetting(raw)).toEqual(PHOTOS_OFF);
  });

  it('keeps what it can of a damaged value', () => {
    const raw = JSON.stringify({
      format: 1,
      on: true,
      paused: 'no',
      fullAtBytes: -3,
      wifiOnly: 'yes',
    });
    expect(parsePhotoSetting(raw)).toEqual({
      on: true,
      paused: false,
      fullAtBytes: null,
      wifiOnly: false,
    });
  });
});

describe('the stored setting', () => {
  it('is off on a device that never chose', () => {
    expect(getPhotoSetting()).toEqual(PHOTOS_OFF);
  });

  it('is written to this device, under its own key', () => {
    updatePhotoSetting((setting) => ({ ...setting, on: true }));
    expect(JSON.parse(localStorage.getItem(PHOTO_SETTING_KEY)!)).toEqual({
      format: 1,
      on: true,
      paused: false,
      fullAtBytes: null,
      wifiOnly: false,
    });
    reloadPhotoSetting();
    expect(getPhotoSetting().on).toBe(true);
  });
});

describe('another tab', () => {
  it("changing the setting reaches this tab, and only that key's changes do", () => {
    const changed = vi.fn<() => void>();
    const unfollow = followPhotoSettingInOtherTabs(changed);
    const on = JSON.stringify({ format: 1, on: true, paused: true, fullAtBytes: null });
    // What the other tab wrote, then the event this tab gets for it.
    localStorage.setItem(PHOTO_SETTING_KEY, on);
    window.dispatchEvent(new StorageEvent('storage', { key: 'recipeasy.other', newValue: '1' }));
    expect(changed).not.toHaveBeenCalled();
    window.dispatchEvent(new StorageEvent('storage', { key: PHOTO_SETTING_KEY, newValue: on }));
    expect(changed).toHaveBeenCalledTimes(1);
    expect(getPhotoSetting()).toEqual({
      on: true,
      paused: true,
      fullAtBytes: null,
      wifiOnly: false,
    });
    unfollow();
  });
});
