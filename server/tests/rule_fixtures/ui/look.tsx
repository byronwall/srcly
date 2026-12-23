// Each line that must be found ends with `want:` and the rule. Every other line must stay quiet.
export function Tabs(props) {
  return (
    <div>
      <button class={cx("px-2", tab() === t.id ? "font-semibold text-blue-600" : "text-gray-600")} /> {/* want: weight-on-select */}
      <button class={tab() === "files" ? "font-bold" : "font-normal"} /> {/* want: weight-on-select */}
      <button classList={{ "font-medium": on(), "bg-blue-50": on() }} /> {/* want: weight-on-select */}
      <button className={`px-2 ${isActive && "font-bold"}`} /> {/* want: weight-on-select */}
      <button class="text-sm aria-selected:font-semibold" /> {/* want: weight-on-select */}
      <button class="data-[state=active]:font-semibold" /> {/* want: weight-on-select */}
      <text style={{ fontWeight: selected ? 600 : 400 }} /> {/* want: weight-on-select */}
      <Box css={{ _selected: { fontWeight: "semibold" } }} /> {/* want: weight-on-select */}
      <Box css={{ "&[aria-selected=true]": { fontWeight: "medium" } }} /> {/* want: weight-on-select */}
      <Text fontWeight={activeId() === item.id ? "medium" : "normal"} /> {/* want: weight-on-select */}
      {/* The same weight in both states */}
      <button class={tab() === t.id ? "font-medium text-blue-600" : "font-medium text-gray-600"} />
      <button class="font-medium aria-selected:font-medium" />
      <button class={active() ? "bg-blue-50" : "bg-white"} />
      {/* Not a selection: a severity, a variant, the end of a path */}
      <span class={f.severity === "error" ? "font-semibold" : ""} />
      <h3 class={props.compact ? "text-xs" : "text-sm font-semibold"} />
      <a class={crumb.at === scope() ? "font-semibold" : ""} />
      <button class="hover:underline aria-[selected=false]:font-light" />
      {/* The item's width does not follow its text */}
      <button class={cx("w-full px-2", on() ? "font-semibold" : "")} />
      <button class="flex-1 basis-0 aria-checked:font-semibold" />
      {/* srcly: ui-ok - the row has a fixed width */}
      <button class={on() ? "font-semibold" : ""} />

      <h4 class="text-xs uppercase tracking-wide">Files</h4> {/* want: all-caps-label */}
      <h4 style={{ "text-transform": "uppercase" }} /> {/* want: all-caps-label */}
      <Text textTransform="uppercase" /> {/* want: all-caps-label */}
      <p class="first-letter:uppercase">sentence</p>
      <p title="write it in uppercase letters">uppercase</p>

      <div class="border-l-4 border-blue-500 pl-3" /> {/* want: left-accent */}
      <li class="border-b border-gray-200 border-l-2" classList={{ "border-l-[var(--accent)]": props.selected }} /> {/* want: left-accent */}
      <div style={{ borderLeft: "3px solid #2563eb" }} /> {/* want: left-accent */}
      <Box borderLeftWidth="2px" borderLeftColor="red.9" /> {/* want: left-accent */}
      <div class="border-l-2 border-gray-200 pl-3" />
      <div class="border-l border-blue-500" />
      <div class="rounded border border-l-4 border-blue-500" />
      <div style={{ borderLeft: "2px solid var(--border)" }} />
    </div>
  );
}
const label = "text-xs font-semibold uppercase"; // want: all-caps-label
const callout = "border-l-4 border-red-500 pl-3"; // want: left-accent
const prose = "uppercase words in a sentence, and font-bold too";
