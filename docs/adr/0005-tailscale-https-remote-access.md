# ADR-0005: HTTPS through Tailscale, remote access accepted, mkcert fallback

- **Status:** accepted
- **Date:** 2026-12-18
- **Supersedes:** part of [ADR-0004](0004-home-hosting.md): its "home network only" and "no remote
  editing" points, and its open choice of HTTPS method. The rest of ADR-0004 (host at home, the PC
  or a Pi, data on an SSD, no login for now) stands.

## Context

ADR-0004 put the server on the home network only, with no remote editing, and left the way to get
an HTTPS certificate to #50. HTTPS is needed because the phone's offline copy (#51) runs in a
service worker, which browsers run only over HTTPS or on `localhost`, and because the login planned
in #47 needs secure cookies. The author decided the method on #50 (2026-12-18).

## Decision

- **HTTPS through Tailscale** (the free Personal plan). The phone reaches the server at
  `https://<machine>.<tailnet>.ts.net`; `tailscale serve` on the host holds a real certificate that
  renews itself and passes requests to Recipeasy on `127.0.0.1`. Recipeasy itself holds no
  certificate in this setup, and trusts `X-Forwarded-Proto` only from the host itself.
- **Remote access is accepted.** Tailscale also reaches the server away from home, so the phone can
  read and save recipes from anywhere on the tailnet. Nothing is exposed to the public internet.
  Local drafts (#106) are still needed for when the server is out of reach, and upload whenever it
  answers, not only at home.
- **Recipeasy never depends on Tailscale for its data** (the author's requirement):
  - It always serves plain HTTP on `127.0.0.1`, so the host can always open it.
  - The data dir and its backups (#48) stay on the host and the backup drives; neither goes through
    Tailscale.
  - A tested fallback needs no Tailscale: a local certificate authority (mkcert) installed on the
    phone, with Recipeasy serving HTTPS itself when `RECIPEASY_TLS_CERT` and `RECIPEASY_TLS_KEY` are
    set. Switching is configuration only, with no code change. That fallback is home-network only.
- How to set up either is in [`docs/deploy.md`](../deploy.md).

## Alternatives considered

- **mkcert as the main method:** no third party, but the CA must be installed and trusted on every
  phone, and it reaches the server only at home. Kept as the fallback.
- **An owned domain with a DNS-01 certificate** pointing at the private address: a real certificate
  with no app on the phone, but it needs a domain, DNS API credentials on the host and renewal
  plumbing, for no gain over Tailscale's.

## Consequences

- The phone needs the Tailscale app, signed in to the tailnet.
- With remote access, "on the home network" is no longer the boundary: anyone on the tailnet can
  reach the app. While there is one user that is the author's own devices. Giving anyone else
  access means the login of #47 first.
- If Tailscale goes away, the phone loses its HTTPS until the mkcert fallback is set up; no data is
  lost (deploy.md, *If Tailscale goes away*).
