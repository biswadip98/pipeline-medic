# Docker base image cannot be pulled

**ID:** RB-005

## Symptoms
- Lint and tests pass, then the image build fails early.
- `ERROR: docker.io/library/<image>:<tag>: not found`
- `failed to solve: <image>:<tag>: failed to resolve source metadata`
- `manifest unknown`

## Likely causes
- A typo in the image name or tag on a `FROM` line.
- A tag that does not exist, or was removed upstream.
- Registry outage, rate limit or missing credentials (different errors).

## Diagnosis
1. Find the exact image reference in the error.
2. Compare it with `FROM` lines in the service's `Dockerfile` and with the
   previous version of that file.
3. Compare with the other services that use the same language.
4. Verify a tag exists: `docker manifest inspect <image>:<tag>`
5. `toomanyrequests`, `unauthorized` or timeouts are not a bad tag.

## Safe fix
- Restore the last tag that built successfully, or correct the typo.
- Keep the same language major and minor version as the project requires
  (`requires-python`, `.nvmrc`).
- Build locally in the service folder: `docker build .`

## Do NOT
- Switch to `latest`.
- Change to an image from an unofficial publisher.
- Upgrade the language version as a side effect.
- Remove the build step from CI.

## Escalate when
- The correct tag was removed upstream and a new version must be chosen.
- The registry reports rate limits, authentication or outage.
- The failing image is private.
