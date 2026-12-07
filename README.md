# Find the Krimpets

A static snack-finding site for GitHub Pages. GitHub Actions checks Target for the
configured products and ZIP code, then publishes a timestamped inventory snapshot.
Visitors can filter that snapshot; searches are not live or customized per visitor.

## Publish on GitHub Pages

1. Edit [config.py](config.py): set `ZIP_CODE` to a five-digit ZIP, `PRODUCTS` to
   the products to track, and `STORE_LIMIT` to the maximum number of Target
   preferred stores to check. These values and results will be public on the site.
2. Push the repository, including `target_api.py`, `generate_snapshot.py`,
   `site/`, and `.github/workflows/pages.yml`, to the `main` branch on GitHub.
3. In the repository's **Settings > Pages**, choose **GitHub Actions** as the
   build and deployment source. The repository and plan must support GitHub Pages.
4. Under **Actions > Scan and deploy**, run the workflow with **Run workflow**.
   The workflow also runs on pushes to `main` and approximately every six hours.
   Scheduled runs can be delayed by GitHub.

The Pages URL is shown in **Settings > Pages** and in the deploy job. For this
repository it is normally `https://cterpening.github.io/FindTheKrimpets/`.
GitHub may disable scheduled workflows in inactive public repositories; check
the Actions tab if updates stop.

## Local preview

Python 3.10 or later is required; the snapshot generator uses the standard
library and does not need Flask or Playwright. From the repository root:

```shell
python generate_snapshot.py
python -m http.server 8000 --directory site
```

Open `http://localhost:8000/`. Generating a snapshot contacts Target using the
configured ZIP and product names. The generated `site/data/inventory.json` is
local output and is not committed; the workflow generates it on each run.
To run focused tests without contacting Target:

```shell
python -m unittest discover -s tests
```

## Important limitations

- Target is the only supported retailer. Its unofficial endpoints may change,
  block requests, or fail. An incomplete scan is displayed on the site; check
  the Actions run logs for details.
- GitHub Pages cannot run Python on demand. A new ZIP or product requires a
  configuration change and another workflow run.
- Target returns preferred stores, not a verified radius search. Distances are
  not shown. `RADIUS_MILES`, `HEADLESS`, `SLOW_MODE_MS`, and
  `INCLUDE_STORE_LOCATIONS` are legacy local-app settings and do not affect the
  published site.
- Results are estimates, not guarantees. Product matches can be imperfect, and
  stock may change after the scan. Confirm with Target before traveling.
- The previous Flask app remains available as a legacy interface; it is not
  deployed to GitHub Pages. The included Dockerfile runs that Flask app, not the
  static Pages site.
