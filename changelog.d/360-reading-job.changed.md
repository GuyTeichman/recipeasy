- Reading an import with a model runs on the server as a background job (#360): the review follows it, through a reload
  or a phone that slept, and holds the import until it ends. A failed reading says why on the import, and **Try again**
  reads a reply that had already arrived without sending or paying for it again.
- On a Raspberry Pi, the service now waits up to 120 s for Recipeasy to stop (#360), so a reading or a backup can
  end first. `update.sh` doesn't reinstall the service unit, so on a Pi set up earlier, run once:
  `sudo mkdir -p /etc/systemd/system/recipeasy.service.d && printf '[Service]\nTimeoutStopSec=120\n' | sudo tee
  /etc/systemd/system/recipeasy.service.d/stop-timeout.conf && sudo systemctl daemon-reload` (see docs/deploy.md,
  *Updating*).
