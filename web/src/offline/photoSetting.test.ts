import { afterEach, describe, expect, it } from 'vitest';
import {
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
    const raw = JSON.stringify({ format: 1, on: true, paused: true, fullAtBytes: 5000 });
    expect(parsePhotoSetting(raw)).toEqual({ on: true, paused: true, fullAtBytes: 5000 });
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
    const raw = JSON.stringify({ format: 1, on: true, paused: 'no', fullAtBytes: -3 });
    expect(parsePhotoSetting(raw)).toEqual({ on: true, paused: false, fullAtBytes: null });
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
    });
    reloadPhotoSetting();
    expect(getPhotoSetting().on).toBe(true);
  });
});
