# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/) (pre-1.0: minor = features, patch = fixes).

## [Unreleased]

### Added
- Project scaffold: FastAPI backend with a health endpoint, CI, secret scanning.
- Settings read `.env` and resolve the data dir from the repo root, whatever the working directory.
- Contribution rules and workflow: PR-only `main`, issue/PR templates, release process.
- Unit model: weight, volume (US and UK cups, pints and fl oz kept distinct) and counted units, normalised to grams or millilitres; volume↔weight via density and counts via weight per item, with an explicit error when either is missing.
- Quantity display: metric weight, metric volume or as entered, with kitchen rounding (whole grams, g→kg above 1000 g, spoons and cups as ½ ⅓ ¼ ⅛ fractions, eggs whole or ½); an impossible conversion falls back to as entered with a note.
- Ingredient catalogue: create, edit, delete and look up ingredients (by name or alias) and a category hierarchy over a REST API, with conflicts (taken names, items in use, category cycles) refused clearly; seeded with 39 common baking ingredients whose densities and egg weights come from USDA FoodData Central.
