# Documentation site: owner steps

The docs live in `docs-site/` and are published at https://docs.sakha.dev by the Docs workflow (`.github/workflows/docs.yml`). You do three things once.

## 1. Point the name at GitHub (Cloudflare)

In Cloudflare DNS for `sakha.dev`, add a record:

- Type: `CNAME`
- Name: `docs`
- Target: `sakha-ai.github.io`
- Proxy status: DNS only (grey cloud)

Keep it grey. GitHub issues the certificate itself, and the orange proxy blocks that.

## 2. Turn on Pages (GitHub)

In the repository, open Settings, then Pages. Set Source to GitHub Actions. When GitHub shows the certificate is ready (this can take some minutes after the DNS record exists), tick Enforce HTTPS.

## 3. First deploy

Nothing to run. The first push to `main` that touches `docs-site/**` builds and deploys the site. Pull requests only build it, so a broken page is caught before merge.

## If something is wrong

- The Docs check fails on a pull request: open the run log, the Astro error names the page.
- The site shows a GitHub 404: check step 2, the Source must be GitHub Actions.
- The certificate does not appear: check that the record is grey and points at `sakha-ai.github.io`.
