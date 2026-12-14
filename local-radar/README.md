# Local Radar — Seattle–Tacoma

A zero-paid-API starter for a personalized, mobile-friendly local events dashboard with GitHub Actions collection and Cloudflare Pages hosting.

## Install

1. Upload these **files and folders** into the root of the `Charlies54/local-radar` GitHub repository (not the ZIP itself). GitHub's web upload may omit empty directories but all included folders contain files. The easiest robust method is to unzip and commit using GitHub Desktop.
2. In GitHub, go to **Actions > Update events > Run workflow**.
3. Connect the repository in Cloudflare **Workers & Pages > Create application > Pages > Connect to Git**, with no build command and output directory `public`.
4. Check `public/status.json` for the crawl status.

**Important:** `config/sources.json` intentionally contains zero feeds. This starter displays no fabricated events. Configure permitted HTTPS RSS/Atom feeds with explicit JSON-LD `Event` data to collect real listings. Many RSS feeds do not provide this and need custom adapters. The project is scaffolding, not yet comprehensive event discovery.

The static site is public even if you later make the repository private. Browser bookmarks are stored locally. GitHub scheduled jobs can run late; daylight saving changes the local execution time.
