# Publisher bundles

The [source index](publisher-bundles.json) maps canonical router IDs to upstream paths, versions, licenses and digests. This import adds 254 directories and accounts for two existing matches. Eight copies with identical files and permissions share canonical entries. Directory names select the implementation. The authored name can differ for a collision or a reserved name. The schema checker requires the original name and exact SKILL.md digest for such a mapping.

Each new bundle carries the publisher license in `LICENSE.publisher`. Keep it with the complete folder and retain any SKILL_LICENSES files. License terms for external services, models, data and downloads apply separately. The two existing Printing Press entries share [the publisher MIT notice](printing-press.LICENSE). The repository license does not replace the included terms.

## Reading the evidence

- `skillSha256` hashes the original SKILL.md bytes. `treeSha256` identifies the original distribution tree. It includes permissions, directories and all original files. `bundleSha256` covers the current files distributed by this repository, including notices and link fixes. The registry contract test recomputes it from sorted relative paths, a NUL separator, lowercase SHA-256 of each file and a newline.
- An archive digest identifies the response retrieved during review. Some vendor URLs are mutable. The installed source version and the archive version can differ. Use the per-bundle evidence for the actual content. In particular the original genomics release is 1.0.2. Entries labeled `versionedCacheOnly` matched that official versioned marketplace cache but differed from the newer archive. Structural biology files matched the served archive even though its version advanced. Flutter is pinned to the matching public revision.
- Open GSD entries are generated Codex adapters. The distribution integrity and source command paths identify the installer input. Referenced runtime files are listed under `runtimeFiles`. The original NotebookLM adapter differs from the matching wheel in frontmatter line order.
- The two OpenAlex variants have the same instructions but separate script implementations. The manifest validator checks script paths and bytes when identifying duplicates. Declared aliases must resolve to their canonical folder.

## Layout and dependencies

- The Android CLI bundle includes both original child documents as GUIDE.md. Their byte-identical standalone SKILL.md files live in the canonical folders recorded under `embedded`. This avoids nested discovery. Android CLI, preview and device sidecars are external.
- Six relative links preserve the chemistry publisher's underscore folder references. Keep the whole catalog and verify the links on the target filesystem. A checkout representing symlinks as text cannot satisfy those references. A single copied directory may also lack sibling bundles.
- Five SDK example links were corrected in two reference documents. Four Printing Press documents link to the pinned upstream repository for material outside its skills directory. The original and revised hashes are in `modified`. The Open Targets bundle provides an extensionless reference to the supplied Markdown guide.
- The existing Printing Press retro skill still refers to the library's original Printing Press version. The main document and phases 04 and 08 differ from the imported 4.33.5 copy. Select the namespaced IDs explicitly for that version. Existing names retain their meaning.
- The Xcode registry summary describes Swift package and project file edits. This keeps dependency security checks out of its automatic scope.
- GSD adapters need the publisher's Codex runtime layout. NotebookLM, Printing Press, Cloudflare, Flutter, Chrome DevTools and Google developer tools require their own native dependencies or services where specified. Maps uses remote subskills. Data Agent Kit configuration utilities, retired adapters and some specialist follow-on workflows are outside this import. A reference in a publisher document does not grant access or override router eligibility.
- No plugin settings, accounts, hooks, sidecars or credentials are installed by these catalog entries. Verify prerequisites and review the selected files before use.

## Updating a bundle

Check upstream packaging, redistribution terms and local data first. Compare all files and executable bits, keep source notices, and record any edits. Put the full bundle under `skills/<canonical-id>`. Add only unambiguous aliases in `scripts/registry/registry.config.json` and update the source index. Run `make registry-write`, `make registry-check`, `make schema`, `node --test scripts/registry/generate-registry.test.mjs`, `make test` and `make eval-check`. Review the resulting diff and test the canonical name through search, direct load and eligible routing in a fresh local state directory.
