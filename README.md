# Find the Krimpets

A static snack-finding site for GitHub Pages. GitHub Actions checks Target's
preferred stores for the configured products, prices, and availability, then
publishes a timestamped snapshot. Visitors can filter it and use manual search
links for other retailers. Searches are not live or customized per visitor.

## Publish on GitHub Pages

1. Review [config.py](config.py): `ZIP_CODE`, `ZIP_COORDINATES`, and
   `RADIUS_MILES` define the search area. `PRODUCT_PACK_SIZES` maps each product
   to allowed pack counts; an empty tuple means no pack-size restriction.
   `STORE_LIMIT` caps the Target preferred-store lookup. These settings and
   results will be public on the site.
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

- Target is the only automatically checked retailer. Its unofficial endpoints
  may change, block requests, or fail. An incomplete scan is displayed on the
  site; check the Actions run logs for details. A rejection stops further Target
  requests in that scan.
- Walmart, Meijer, Kroger, CVS, Walgreens, Aldi, Costco, Sam's Club, and Giant
  Eagle links are manual searches. Their prices, availability, and nearby
  locations are not checked automatically. Some require a location, membership,
  or human verification.
- Kroger offers a free developer API, but its
  [terms](https://developer.kroger.com/terms) restrict public display and
  caching of returned content. It is not integrated into the public snapshot
  until the necessary permissions and cache requirements are verified.
- GitHub Pages cannot run Python on demand. A new ZIP or product requires a
  configuration change and another workflow run.
- Target's limited preferred-store list is filtered by straight-line distance
  from the approximate ZIP center, not driving distance; it may omit nearby
  stores. The coordinates for ZIP 46038 are from
  [Zippopotam.us](https://api.zippopotam.us/us/46038). Update both the ZIP and
  coordinates together if changing the area.
- A Target price is shown only when the response identifies the same store. It
  is a listed price, not a guarantee of shelf price or discounts. Matching is
  best-effort, and the search may omit a 12- or 24-pack even when one exists.
  Confirm the product, price, and availability before traveling.
- `HEADLESS`, `SLOW_MODE_MS`, and `INCLUDE_STORE_LOCATIONS` are legacy local-app
  settings and do not affect the published site.
- The previous Flask app remains available as a legacy interface; it is not
  deployed to GitHub Pages. The included Dockerfile runs that Flask app, not the
  static Pages site.
