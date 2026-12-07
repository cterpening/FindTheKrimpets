"use strict";

const notice = document.querySelector("#notice");
const dashboard = document.querySelector("#dashboard");
const resultList = document.querySelector("#result-list");
const filter = document.querySelector("#status-filter");

const statusInfo = {
  IN_STOCK: ["In stock", "available"],
  LIMITED_STOCK: ["Limited stock", "limited"],
  DELIVERY_ONLY: ["Delivery only", "other"],
  OUT_OF_STOCK: ["Out of stock", "other"],
  NO_MATCH: ["No match found", "other"],
  UNKNOWN: ["Availability unknown", "other"],
  ERROR: ["Couldn't check", "error"],
};

const manualRetailers = [
  ["Walmart", "https://www.walmart.com/search?q="],
  ["Meijer", "https://www.meijer.com/shopping/search.html?text="],
  ["Kroger", "https://www.kroger.com/search?query="],
  ["CVS", "https://www.cvs.com/search?searchTerm="],
  ["Walgreens", "https://www.walgreens.com/search/results.jsp?Ntt="],
  ["Aldi", "https://www.aldi.us/store/aldi/search?search_term="],
  ["Costco", "https://www.costco.com/s?keyword="],
  ["Sam's Club", "https://www.samsclub.com/s/"],
  ["Giant Eagle", "https://www.gianteagle.com/"],
];

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text) node.textContent = text;
  return node;
}

function safeTargetUrl(value) {
  try {
    const url = new URL(value);
    if (url.protocol === "https:" && (url.hostname === "target.com" || url.hostname.endsWith(".target.com"))) {
      return url.href;
    }
  } catch {
    return null;
  }
  return null;
}

function showNotice(message) {
  notice.textContent = message;
  notice.hidden = false;
}

function addManualSearches(group, product) {
  const details = element("details", "manual-search");
  details.append(element("summary", "", "Search other retailers manually"));
  details.append(element("p", "", "These links do not check prices, stock, or nearby locations. Set your location on the retailer's site."));
  const links = element("div", "manual-links");
  for (const [name, prefix] of manualRetailers) {
    const link = element("a", "", name);
    link.href = name === "Giant Eagle" ? prefix : `${prefix}${encodeURIComponent(product)}`;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    link.setAttribute("aria-label", `${name === "Giant Eagle" ? "Visit" : "Search for " + product + " at"} ${name} (opens in a new tab)`);
    links.append(link);
  }
  details.append(links);
  group.append(details);
}

function renderResults(snapshot) {
  resultList.replaceChildren();
  const selected = filter.value;
  const rows = snapshot.results.filter((row) => {
    const available = row.status === "IN_STOCK" || row.status === "LIMITED_STOCK";
    return selected === "all" || (selected === "available" ? available : !available);
  });

  if (rows.length === 0 && selected !== "all") {
    resultList.append(element("p", "empty-state", "No results match this filter."));
    return;
  }

  const groups = new Map(selected === "all" ? snapshot.products.map(product => [product, []]) : []);
  for (const row of rows) {
    if (!groups.has(row.product)) groups.set(row.product, []);
    groups.get(row.product).push(row);
  }
  for (const [product, productRows] of groups) {
    const group = element("article", "product-group");
    const heading = element("div", "product-heading");
    const name = element("div");
    name.append(element("p", "product-kicker", "TRACKING"), element("h4", "", product));
    heading.append(name, element("span", "product-count", `${productRows.length} Target ${productRows.length === 1 ? "result" : "results"}`));
    group.append(heading);
    if (productRows.length === 0) {
      group.append(element("p", "no-target-result", "No Target results in this snapshot."));
    }
    for (const row of productRows) {
      const card = element("div", "store-row");
      const store = element("div", "store-info");
      const location = row.store_name || (row.pack_size ? `No store-specific ${row.pack_size}-pack result` : "No store-specific result");
      store.append(element("h5", "", `Target - ${location}`));
      if (row.address) store.append(element("p", "address", row.address));
      if (row.distance) store.append(element("p", "distance", `About ${row.distance} from ZIP center`));
      if (row.pack_size) store.append(element("p", "package-size", `${row.pack_size}-pack`));
      if (row.matched_product) store.append(element("p", "match", `Matched: ${row.matched_product}`));
      if (row.details) store.append(element("p", "details", row.details));
      const status = statusInfo[row.status] || ["Availability unknown", "other"];
      const action = element("div", "store-action");
      if (row.store_name) {
        action.append(element("span", row.price ? "price" : "price-unavailable", row.price || "Price unavailable"));
        if (row.price) action.append(element("span", "price-note", "Target listed price"));
      }
      action.append(element("span", `badge badge-${status[1]}`, status[0]));
      const url = safeTargetUrl(row.url);
      if (url) {
        const link = element("a", "result-link", "View at Target");
        link.href = url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.setAttribute("aria-label", `View ${product} at Target (opens in a new tab)`);
        action.append(link);
      }
      card.append(store, action);
      group.append(card);
    }
    addManualSearches(group, product);
    resultList.append(group);
  }
  if (groups.size === 0) resultList.append(element("p", "empty-state", "No products are configured."));
}

async function loadSnapshot() {
  try {
    const response = await fetch("data/inventory.json", { cache: "no-store" });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const snapshot = await response.json();
    const date = new Date(snapshot.generated_at);
    if (Number.isNaN(date.getTime()) || !Array.isArray(snapshot.results) || !Array.isArray(snapshot.products)
        || !["complete", "partial", "error"].includes(snapshot.scan_status)) {
      throw new Error("Invalid snapshot format");
    }
    document.querySelector("#snapshot-time").textContent = `Checked ${date.toLocaleString()}`;
    document.querySelector("#summary-zip").textContent = snapshot.zip_code;
    document.querySelector("#summary-products").textContent = snapshot.products.length;
    document.querySelector("#summary-radius").textContent = typeof snapshot.radius_miles === "number"
      ? `${snapshot.radius_miles} miles` : "Not specified";
    dashboard.hidden = false;
    const messages = [];
    if (snapshot.scan_status === "error") {
      messages.push("The latest scan failed. No inventory results are available; check the GitHub Actions run for details.");
    } else if (snapshot.scan_status === "partial") {
      messages.push("The latest scan was incomplete. Some products could not be checked; see the results and GitHub Actions run for details.");
    }
    if (Date.now() - date.getTime() > 12 * 60 * 60 * 1000) {
      messages.push("This snapshot is over 12 hours old. Scheduled scans may be delayed or have failed; check GitHub Actions.");
    }
    if (messages.length) showNotice(messages.join(" "));
    renderResults(snapshot);
    filter.addEventListener("change", () => renderResults(snapshot));
  } catch (error) {
    console.error("Could not load inventory snapshot:", error);
    document.querySelector("#snapshot-time").textContent = "Snapshot unavailable";
    showNotice("No inventory snapshot is available. Run the GitHub Actions workflow to create one, then reload this page.");
  }
}

loadSnapshot();
