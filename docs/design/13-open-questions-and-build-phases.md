# Open questions and build phases

The build ran in five phases, each usable on its own; all five are built. Open questions were tracked as decision issues under #1, phases as #2–#6. Work since then is tracked issue by issue.

**Open questions**

- [x] Which language is most comfortable: Python, TypeScript, or either? → Python (ADR-0001)
- [x] Is there an always-on device at home, or should this run on a rented server? (#8) → at home: the author's PC or a Raspberry Pi (ADR-0004), reached over HTTPS through Tailscale, from home or away, with plain HTTP on the host itself and an mkcert fallback that needs no Tailscale (#50, ADR-0005)
- [x] Does it need to work offline in the kitchen, or is a connection always available? (#9) → yes: the app and all recipes open offline (#51); a recipe written or edited offline is kept as a local draft on the device and uploaded by hand once the server answers, refused with a conflict view if the recipe was saved since (#106); see [Offline copy and local drafts](11-offline-copy-and-local-drafts.md)
- [x] Is anyone else going to use it, even read-only? (#10) → yes, a few people: accounts the owner creates, as owner or reader, behind a login (#47, built; see [Access](09-security-backup-and-safety.md))
- [x] Which diet and allergen tags matter enough to derive automatically? (#11) → see [Derived tags](06-search-and-filtering.md)
- [x] Should a variant be able to build on another variant? (#12) → not for now: a variant patches a base only (ADR-0003)
- [x] Front end: SvelteKit or React? (#7) — **React** (TypeScript, Vite); see ADR-0001.

**Build phases**

1. **Core.** Data model, manual entry, unit conversion, scaling, and the recipe view on phone and computer.
2. **Composition and variants.** Sub-recipe lines, patches, resolution, and stale-patch handling.
3. **Search.** Resolved table, derived tags, full-text search, and filters.
4. **Import.** Websites first, then PDFs and photos, with the review screen.
5. **Hardening and extras.** Backups (#48), export (#49), the offline copy and local drafts (#51, #106), home deployment over Tailscale (#50), the flow chart (#52) and accounts with sign-in (#47).
