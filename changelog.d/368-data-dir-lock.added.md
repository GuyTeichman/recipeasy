- Only one Recipeasy runs on a data dir at a time (#368): a second server exits with `another Recipeasy is running
  on <dir>`, and `recipeasy-restore` and `recipeasy-import` refuse while a server runs there. The lock is an empty
  `<data dir>.lock` file beside the data dir.
