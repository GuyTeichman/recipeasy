"""The lock that keeps photo and original files in step with a backup's copy of the database (#48).

A backup copies the database, then copies every file that copy refers to. A delete committed in between would
remove a file the copy still refers to, and the snapshot would be incomplete. So a backup holds this lock from
its database copy to its last file, and every delete of a photo or original file (and the start-up sweeps)
takes it too: a delete waits, at most for one backup's copy, and never races it. It is per process: the app's
own backups (the nightly one and "Back up now") are covered; `recipeasy-backup` run by hand beside a running
server is not, and fails the run naming the file if that rare race happens, rather than keeping a bad snapshot.
"""

import threading

files_lock = threading.Lock()
