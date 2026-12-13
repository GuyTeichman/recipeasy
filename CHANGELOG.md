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
- Scaling a recipe by a factor or to a target yield (e.g. 24 to 36 cookies, or 1 kg to 1500 g); quantities that do not scale cleanly (fractional eggs or egg ranges, leavening, tin size, unrecognised units) are flagged for review instead of silently changed, and every step is marked for review.
- Quantity display: metric weight, metric volume or as entered, with kitchen rounding (whole grams, g→kg above 1000 g, spoons and cups as ½ ⅓ ¼ ⅛ fractions, eggs whole or ½); an impossible conversion falls back to as entered with a note.
- Ingredient catalogue: create, edit, delete and look up ingredients (by name or alias) and a category hierarchy over a REST API, with conflicts (taken names, items in use, category cycles) refused clearly; seeded with 39 common baking ingredients whose densities and egg weights come from USDA FoodData Central.
- Recipe API: create, read, edit, delete and list recipes with their ingredient lines, steps, manual tags and metadata. Each line's quantity is normalised to grams or millilitres on save (left empty when that would need a guess); edits and reordering keep line and step ids; typed quantity text that disagrees with the quantity, a recipe containing itself through sub-recipes, and deleting a recipe another one uses are all refused clearly.
