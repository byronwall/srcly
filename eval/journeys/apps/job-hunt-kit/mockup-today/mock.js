/**
 * Today's Writing page on the saved screens, with no fix. Loaded before ../mockup/mock.js, which it tells to leave the fix out.
 * Date range works here, because on the real page it is the only way to see every answer. It changes the list in place, so typing keeps its focus.
 */
const DATES = { lumen: "2026-12-03", quill: "2026-12-06" }, NEWEST = "2026-12-06";
const day = (d) => new Date(`${d}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const page = async (n) => new DOMParser().parseFromString(await (await fetch(`/screens/${n}.html`)).text(), "text/html");
window.TODAY = {
  go(o) {
    const u = new URLSearchParams(location.search);
    for (const [k, v] of Object.entries(o)) v === null ? u.delete(k) : u.set(k, v);
    history.pushState(null, "", `/writing?${u}`);
    return this.render();
  },
  async render() {
    const u = new URLSearchParams(location.search), range = u.get("scope") === "range", from = range ? u.get("from") : NEWEST, to = range ? u.get("to") : NEWEST;
    const ids = Object.keys(DATES).filter((k) => DATES[k] >= from && DATES[k] <= to), sel = ids.includes(u.get("sel")) ? u.get("sel") : ids[0];
    const doc = await page(sel === "lumen" || ids.length > 1 ? `writing-all-${sel}` : "writing");
    for (const r of doc.querySelectorAll(".wr-row")) if (!ids.some((k) => r.id.includes(k))) r.parentElement.remove();
    doc.querySelector(".wr-prog .num").textContent = `0/${ids.length}`;
    doc.querySelector(".wr-scope-label").textContent = from !== to ? `${day(from)} – ${day(to)}` : `${day(from)}${range ? "" : " · newest"}`;
    if (!sel) doc.querySelector(".wr-detail-in").innerHTML = `<p class="muted wr-pick-one">Pick an answer on the left.</p>`;
    document.querySelector(".wr-wrap").replaceWith(doc.querySelector(".wr-wrap"));
    this.wire();
    return ids.length;
  },
  /** The scope popover: what mock.js opens, with today's three choices. */
  scope(el) {
    const u = new URLSearchParams(location.search), on = u.get("scope") === "range", [newest, range] = el.querySelectorAll(".seg"), dates = el.querySelector(".wr-range"), [a, b] = dates.querySelectorAll("input");
    const draw = (n, isRange) => {
      for (const [x, y] of [[newest, !isRange], [range, isRange]]) { x.classList.toggle("on", y); x.setAttribute("aria-pressed", y); }
      dates.hidden = !isRange;
      dates.style.display = isRange ? "" : "none";
      el.querySelector(".wr-sc-stats").textContent = `${n} postings · ${n} with recorded answers · ${n} blocks · 0 drafts`;
    };
    const set = async (from, to) => { a.value = from; b.value = to; draw(await this.go({ scope: "range", from, to, sel: null }), true); };
    a.value = u.get("from") ?? NEWEST;
    b.value = u.get("to") ?? NEWEST;
    draw(document.querySelectorAll(".wr-row").length, on);
    newest.onclick = async () => draw(await this.go({ scope: null, sel: null }), false);
    range.onclick = () => set(a.value, b.value);
    a.onchange = () => a.value && set(a.value, b.value < a.value ? a.value : b.value);
    b.onchange = () => b.value && set(a.value > b.value ? b.value : a.value, b.value);
  },
};
addEventListener("popstate", () => window.TODAY.render());
if (location.search.includes("scope=range")) addEventListener("load", () => window.TODAY.render());
