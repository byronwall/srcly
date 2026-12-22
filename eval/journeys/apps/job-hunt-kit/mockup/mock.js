/** Makes the saved screens clickable. The fix is `more()` and All dates; the rest copies what the app does today. ../mockup-today/mock.js sets TODAY, which leaves the fix out. */
const at = new URLSearchParams(location.search), all = at.get("scope") === "all", $ = (s, el = document) => el.querySelector(s);
const go = (o) => { if (window.TODAY) return TODAY.go(o); const u = new URLSearchParams({ ...(all ? { scope: "all" } : {}), ...Object.fromEntries(at), ...o }); for (const [k, v] of Object.entries(o)) if (v === null) u.delete(k); location.href = `/writing?${u}`; };

function more() {
  const line = document.createElement("div");
  line.className = "wr-more";
  line.innerHTML = all
    ? `<span>Every date is shown, <b>Dec 3 – Dec 6</b></span><button class="text-btn">Newest date only</button>`
    : `<span>Only Dec 6 is shown. <b>1 more</b> on other dates</span><button class="text-btn">Show all dates</button>`;
  $("button", line).onclick = () => go({ scope: all ? null : "all", ...(all ? { sel: null } : {}) });
  $(".wr-top").append(line);
}

let open;
const close = () => { open?.el.remove(); open?.by.setAttribute("aria-expanded", "false"); open = undefined; };
async function pop(name, by) {
  if (open?.by === by) return close();
  close();
  const box = document.createElement("div");
  box.innerHTML = await (await fetch(`/screens/pop-${name}.html`)).text();
  const el = box.firstElementChild;
  document.body.append(el);
  el.showPopover();
  by.setAttribute("aria-expanded", "true");
  open = { el, by };
  const r = by.getBoundingClientRect();
  Object.assign(el.style, { left: `${Math.min(r.left, innerWidth - el.offsetWidth - 8)}px`, top: `${r.bottom + 4}px` });
  if (!name.startsWith("scope")) return;
  if (window.TODAY) return TODAY.scope(el);
  $(".wr-range", el)?.remove();
  const [newest, range] = el.querySelectorAll(".seg"), every = newest.cloneNode();
  every.textContent = "All dates";
  newest.after(every);
  for (const b of [newest, range, every]) { const on = b === (all ? every : newest); b.classList.toggle("on", on); b.setAttribute("aria-pressed", on); }
  newest.onclick = () => go({ scope: null, sel: null });
  every.onclick = () => go({ scope: "all" });
}
document.addEventListener("pointerdown", (e) => { if (open && !open.el.contains(e.target) && !open.by.contains(e.target)) close(); }, true);
addEventListener("keydown", (e) => e.key === "Escape" && close());

function wire() {
  if (all) $(".wr-scope-label").textContent = "All dates";
  if (!window.TODAY) more();
  // Today's list is drawn again under an open popover, so its button is a new element.
  if (open?.el.isConnected && open.el.matches(".wr-scope-pop")) { open.by = $(".wr-scope-btn"); open.by.setAttribute("aria-expanded", "true"); }
  $(".wr-scope-btn").onclick = (e) => pop(all || window.TODAY ? "scope-all" : "scope", e.currentTarget);
  for (const a of document.querySelectorAll(".claim-ref")) a.onclick = (e) => { e.preventDefault(); void pop(a.textContent.trim(), a); };
  const rows = [...document.querySelectorAll(".wr-row")], tabs = [...document.querySelectorAll(".wr-tabs .tab")], list = $(".wr-rows"), none = document.createElement("p");
  for (const r of rows) r.onclick = () => go({ sel: r.id.includes("lumen") ? "lumen" : "quill" });
  none.className = "pad muted";
  none.innerHTML = `Nothing matches. <button class="text-btn">Reset the filters</button>`;
  list.after(none);
  const search = $(".wr-list .filter-input");
  let tab = tabs[0];
  // Every piece in the data is a written answer, so a tab or a search only shows or hides rows.
  const draw = () => {
    const q = search.value.trim().toLowerCase(), hit = rows.filter((r) => `${$(".wr-q", r).textContent} ${$(".wr-meta", r).textContent}`.toLowerCase().includes(q));
    const n = (t) => (/Letters|Emails|Uncertain/.test(t.textContent) ? 0 : hit.length);
    for (const t of tabs) { t.classList.toggle("on", t === tab); $(".count", t).textContent = n(t); }
    rows.forEach((r) => (r.parentElement.hidden = !n(tab) || !hit.includes(r)));
    none.hidden = !!n(tab);
  };
  for (const t of tabs) t.onclick = () => { tab = t; draw(); };
  search.oninput = draw;
  $("button", none).onclick = () => { tab = tabs[0]; search.value = ""; draw(); };
  draw();
}
if (window.TODAY) TODAY.wire = wire;
if ($(".wr-list")) wire();
