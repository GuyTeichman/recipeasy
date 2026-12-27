- An export refused because photo files are missing names every recipe and variant whose photo is gone, not only
  the first three, so each can be fixed before exporting again (#358).
- The nightly backup's test restore checks each photo and original against its recorded hash where it lies in the
  backup, instead of copying the whole library out again, so a backup no longer needs twice its size in time and
  disk (#358).
