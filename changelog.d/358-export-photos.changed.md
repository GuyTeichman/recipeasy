- An export refused because photo files are missing is shown on the Settings page, beside Export everything, instead
  of a raw error page: one line for each recipe and variant whose photos are gone, every one of them, linked to it,
  and how to fix them (#358).
- The nightly backup's test restore checks each photo and original against its recorded hash where it lies in the
  backup, instead of copying the whole library out again, so a backup no longer needs twice its size in time and
  disk (#358).
