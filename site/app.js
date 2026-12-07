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

function renderResults(snapshot) {
  resultList.replaceChildren();
  const selected = filter.value;
  const rows = snapshot.results.filter((row) => {
    const available = row.status === "IN_STOCK" || row.status === "LIMITED_STOCK";
    return selected === "all" || (selected === "available" ? available : !available);
  });

  if (rows.length === 0) {
    resultList.append(element("p", "empty-state", "No results match this filter."));
    return;
  }

  const groups = new Map();
  for (const row of rows) {
    if (!groups.has(row.product)) groups.set(row.product, []);
    groups.get(row.product).push(row);
  }
  for (const [product, productRows] of groups) {
    const group = element("article", "product-group");
    const heading = element("div", "product-heading");
    const name = element("div");
    name.append(element("p", "product-kicker", "TRACKING"), element("h4", "", product));
    heading.append(name, element("span", "product-count", `${productRows.length} ${productRows.length === 1 ? "result" : "results"}`));
    group.append(heading);
    for (const row of productRows) {
      const card = element("div", "store-row");
      const store = element("div", "store-info");
      store.append(element("h5", "", row.store_name || "No store-specific result"));
      if (row.address) store.append(element("p", "address", row.address));
      if (row.matched_product) store.append(element("p", "match", `Matched: ${row.matched_product}`));
      if (row.details) store.append(element("p", "details", row.details));
      const status = statusInfo[row.status] || ["Availability unknown", "other"];
      const action = element("div", "store-action");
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
    resultList.append(group);
  }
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
    document.querySelector("#summary-limit").textContent = `Up to ${snapshot.store_limit}`;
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
