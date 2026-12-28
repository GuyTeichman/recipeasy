- `recipeasy-restore`, and so `go-back.sh`, on a data dir in a folder that isn't yours to write to (the root-owned
  `/mnt/ssd` of the Pi setup) now refuses at once, naming the folder and the fix, instead of a bare permission error
  (#562). The Pi setup now puts the data dir in a folder of its own (`/mnt/ssd/recipeasy/data`); `update.sh` warns
  before an update while a way back would fail, and docs/deploy.md says how to put an older setup right.
