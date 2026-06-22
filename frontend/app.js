"use strict";

// --- element references ---
const searchInput = document.getElementById("search-input");
const suggestionsList = document.getElementById("suggestions");
const searchButton = document.getElementById("search-button");
const statusLine = document.getElementById("status");
const searchResult = document.getElementById("search-result");

const cachePrefixInput = document.getElementById("cache-prefix");
const cacheDebugButton = document.getElementById("cache-debug-button");
const cacheStatsButton = document.getElementById("cache-stats-button");
const cacheOutput = document.getElementById("cache-output");

// --- state ---
let suggestions = []; // current suggestion objects: {query, count}
let highlightedIndex = -1; // which suggestion is highlighted via the keyboard
let latestRequestId = 0; // guards against stale (out-of-order) responses

const DEBOUNCE_MS = 150;

// Call `fn` only after `delayMs` has passed with no further calls. This is what
// stops every keystroke from hitting the backend -- we wait until typing pauses.
function debounce(fn, delayMs) {
  let timer = null;
  return function (...args) {
    clearTimeout(timer);
    timer = setTimeout(() => fn.apply(this, args), delayMs);
  };
}

// --- fetch suggestions for the current prefix ---
async function fetchSuggestions(prefix) {
  // A monotonically increasing id. When a response arrives we only use it if it
  // is still the most recent request, so a slow earlier request can never
  // overwrite the results of a newer one.
  const requestId = ++latestRequestId;
  try {
    const response = await fetch(`/suggest?q=${encodeURIComponent(prefix)}`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    if (requestId !== latestRequestId) return; // superseded by a newer request
    suggestions = data.suggestions;
    renderSuggestions();
    setStatus("");
  } catch (error) {
    if (requestId !== latestRequestId) return;
    setStatus(`Error loading suggestions: ${error.message}`, true);
  }
}

// --- render the dropdown ---
function renderSuggestions() {
  suggestionsList.innerHTML = "";
  highlightedIndex = -1;

  if (suggestions.length === 0) {
    suggestionsList.hidden = true;
    return;
  }

  suggestions.forEach((suggestion, index) => {
    const item = document.createElement("li");
    item.className = "suggestion";
    item.setAttribute("role", "option");

    const querySpan = document.createElement("span");
    querySpan.className = "suggestion-query";
    querySpan.textContent = suggestion.query;

    const countSpan = document.createElement("span");
    countSpan.className = "suggestion-count";
    countSpan.textContent = suggestion.count.toLocaleString();

    item.append(querySpan, countSpan);

    // Use mousedown, not click, so selection fires before the input's blur
    // event hides the list.
    item.addEventListener("mousedown", (event) => {
      event.preventDefault();
      selectSuggestion(index);
    });

    suggestionsList.appendChild(item);
  });

  suggestionsList.hidden = false;
}

function updateHighlight() {
  const items = suggestionsList.querySelectorAll(".suggestion");
  items.forEach((item, index) => {
    item.classList.toggle("highlighted", index === highlightedIndex);
  });
}

function selectSuggestion(index) {
  const suggestion = suggestions[index];
  if (!suggestion) return;
  searchInput.value = suggestion.query;
  hideSuggestions();
  submitSearch(suggestion.query);
}

function hideSuggestions() {
  suggestions = [];
  highlightedIndex = -1;
  suggestionsList.hidden = true;
  suggestionsList.innerHTML = "";
}

// --- submit a search (POST /search) ---
async function submitSearch(query) {
  const trimmed = query.trim();
  if (!trimmed) return;
  setStatus("Searching…");
  try {
    const response = await fetch("/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: trimmed }),
    });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const data = await response.json();
    setStatus("");
    showSearchResult(`Server replied ${JSON.stringify(data)} — recorded "${trimmed}".`);
  } catch (error) {
    setStatus(`Search failed: ${error.message}`, true);
  }
}

// --- small UI helpers ---
function setStatus(message, isError = false) {
  statusLine.textContent = message;
  statusLine.classList.toggle("error", isError);
}

function showSearchResult(message) {
  searchResult.textContent = message;
  searchResult.hidden = false;
}

// --- debounced input handler ---
const onInput = debounce(() => {
  const prefix = searchInput.value.trim();
  if (!prefix) {
    hideSuggestions();
    setStatus("");
    return;
  }
  setStatus("Loading…");
  fetchSuggestions(prefix);
}, DEBOUNCE_MS);

searchInput.addEventListener("input", onInput);

// --- keyboard navigation ---
searchInput.addEventListener("keydown", (event) => {
  if (suggestionsList.hidden) {
    if (event.key === "Enter") submitSearch(searchInput.value);
    return;
  }

  switch (event.key) {
    case "ArrowDown":
      event.preventDefault();
      highlightedIndex = Math.min(highlightedIndex + 1, suggestions.length - 1);
      updateHighlight();
      break;
    case "ArrowUp":
      event.preventDefault();
      highlightedIndex = Math.max(highlightedIndex - 1, 0);
      updateHighlight();
      break;
    case "Enter":
      event.preventDefault();
      if (highlightedIndex >= 0) {
        selectSuggestion(highlightedIndex);
      } else {
        hideSuggestions();
        submitSearch(searchInput.value);
      }
      break;
    case "Escape":
      hideSuggestions();
      break;
  }
});

// Hide the dropdown shortly after the input loses focus (the delay lets a click
// on a suggestion register first).
searchInput.addEventListener("blur", () => {
  setTimeout(hideSuggestions, 100);
});

searchButton.addEventListener("click", () => submitSearch(searchInput.value));

// --- cache inspector ---
async function callCacheApi(path) {
  cacheOutput.textContent = "Loading…";
  try {
    const response = await fetch(path);
    const data = await response.json();
    cacheOutput.textContent = JSON.stringify(data, null, 2);
  } catch (error) {
    cacheOutput.textContent = `Error: ${error.message}`;
  }
}

cacheDebugButton.addEventListener("click", () => {
  const prefix = cachePrefixInput.value.trim();
  callCacheApi(`/cache/debug?prefix=${encodeURIComponent(prefix)}`);
});

cacheStatsButton.addEventListener("click", () => {
  callCacheApi("/cache/stats");
});
