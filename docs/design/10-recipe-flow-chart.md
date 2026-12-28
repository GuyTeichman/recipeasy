# Recipe flow chart

Built in #52: the Cooking for Engineers chart, a second view of the step model with no new data, which is why steps
record their inputs from the start. It is picked in the ⋯ menu of a recipe or variant page (*Show as a flow chart*, kept
in the URL).

- Ingredients are the rows, in the order they are first used.
- Each step is a cell spanning the rows it combines; a step that uses an earlier step's output sits to its right.
- Oven temperature and time come from the step's own fields, the temperature in the chosen units.
- A sub-recipe appears as one row that opens into its own ingredients and steps (or its lines and written method, when
  its steps record no inputs).
- A second use of a line or step ("the rest of the milk", "½ of step 1") gets a row of its own, and the first use says
  which later steps take some too.
- Recipes whose steps have no inputs recorded show the written method only.
- Quantities in the chart use the same conversion, scaling, units and flags as the rest of the app. On a phone the chart
  scrolls sideways with the ingredient column fixed.
