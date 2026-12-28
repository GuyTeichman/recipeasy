# Overview

A single-user recipe store built around a structured data model: recipes compose from other recipes, variants are
patches on a base recipe, and search runs over the resolved result of both.

**Goals**

- Capture recipes from websites, PDFs, photos, and manual entry into one structured format.
- Convert units and scale recipes, including through nested sub-recipes.
- Keep variants in sync with their base while making each one separately searchable.
- Use it from a phone or a computer.
- Keep the data private, backed up, and exportable.

**Assumed out of scope for now**

- Public access, public sign-up, or separate libraries per person. A few accounts the owner creates share the one
  library behind a login (#47, built; below); public access stays out.
- Meal planning and nutrition data. (Shopping lists, for one recipe or across several, are in: #66.)
- A native mobile app; a web app installable on the phone covers access.
