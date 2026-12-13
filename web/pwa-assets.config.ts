import { defineConfig, minimal2023Preset } from '@vite-pwa/assets-generator/config';

// Generates the PNG icons the web app manifest and iOS need from public/favicon.svg (npm run icons).
// The padding around the maskable and Apple icons is the icon's own background colour, so the tile
// reads as one shape however the phone crops it.
const background = '#b5482f';

export default defineConfig({
  headLinkOptions: { preset: '2023' },
  preset: {
    ...minimal2023Preset,
    maskable: { ...minimal2023Preset.maskable, resizeOptions: { background } },
    apple: { ...minimal2023Preset.apple, resizeOptions: { background } },
  },
  images: ['public/favicon.svg'],
});
