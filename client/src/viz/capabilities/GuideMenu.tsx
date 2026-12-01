import { createSignal, For } from "solid-js";
import { BookOpen, ChevronDown } from "lucide-solid";
import Popover from "../../components/Popover";
import { OptionRow, PopoverPanel, PopoverSectionTitle } from "../../components/ui/PopoverPanel";

/**
 * The guide picker beside the area breadcrumb: each guide in `docs/capabilities/guides/` walks one
 * subsystem in its own order. Picking one shows its sections and dims the rest of the map.
 */
export default function GuideMenu(props: { guides: { id: string; title: string }[]; current: string | null; pick: (id: string | null) => void }) {
  const [open, setOpen] = createSignal(false);
  const title = () => props.guides.find((g) => g.id === props.current)?.title;
  const choose = (id: string | null) => {
    setOpen(false);
    props.pick(id);
  };
  return (
    <Popover
      isOpen={open()}
      onOpenChange={setOpen}
      placement="bottom-start"
      offset={{ x: 0, y: 6 }}
      trigger={(trigger) => (
        <button
          ref={trigger.ref}
          type="button"
          class="ml-2 flex h-7 min-w-0 max-w-[18rem] shrink items-center gap-1.5 rounded-md border px-2 text-[13px] transition-colors duration-150 hover:bg-[var(--plc-surface-hover)]"
          classList={{
            "border-[var(--plc-accent)] text-[var(--plc-accent)]": !!title(),
            "border-[var(--plc-border)] text-[var(--plc-on-muted)]": !title(),
          }}
          aria-haspopup="listbox"
          aria-expanded={open()}
          onClick={(e) => trigger.onClick(e)}
          data-guide-picker={props.current ?? ""}
        >
          <BookOpen size={14} class="shrink-0" aria-hidden="true" />
          <span class="truncate">{title() ?? `Guides · ${props.guides.length}`}</span>
          <ChevronDown size={13} class="shrink-0" aria-hidden="true" />
        </button>
      )}
    >
      <PopoverPanel class="w-[22rem] max-w-[92vw]">
        <PopoverSectionTitle class="px-1 pb-1">How it works, one subsystem at a time</PopoverSectionTitle>
        <div role="listbox" class="flex flex-col">
          <For each={props.guides}>
            {(g) => (
              <OptionRow role="option" aria-selected={g.id === props.current} selected={g.id === props.current} class="py-1.5 text-[13px]" onClick={() => choose(g.id === props.current ? null : g.id)} data-guide-option={g.id}>
                {g.title}
              </OptionRow>
            )}
          </For>
          <OptionRow role="option" aria-selected={!props.current} class="mt-1 border-t border-[var(--plc-border)] pt-1.5 text-[12px] text-[var(--plc-on-muted)]" onClick={() => choose(null)} data-guide-option="">
            The whole map, no guide
          </OptionRow>
        </div>
      </PopoverPanel>
    </Popover>
  );
}
