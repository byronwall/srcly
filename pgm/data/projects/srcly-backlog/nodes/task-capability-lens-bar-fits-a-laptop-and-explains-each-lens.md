---
id: task-capability-lens-bar-fits-a-laptop-and-explains-each-lens
label: Capability lens bar fits a laptop and explains each lens
type: task
status: implemented
parent: area-findings-structure-rules-eval-2026-12
metadata:
  implementation: "Lens picker grouped by question plus a lens strip above the map (LensBar.tsx). Real-repo audit on the Visual Notes snapshot: all 8 lenses reachable at 1280 and 1440 px, strip and toolbar never overflow, picker, Test gaps, strip and canvas move 0 px across every lens switch; menu fits a 1280x800 window; audit-states passes on the strip and the menu; capabilities e2e 9/9."
---
Byron, 2026-12-10, on Visual Notes at laptop width: "the top nav bar is just terrible. Having to scroll sideways to see stuff is just no good... I've got no hint that there's anything past the word risky." The bar is about 2,000 px wide; Layer, Quality, With, Owners and Test gaps are off-screen below 1920 px, with no scrollbar or fade, and a vertical wheel does not scroll it. Each lens needs a short explanation of what it shows and how to use it.

Done: every lens reachable at 1280 px without sideways scroll, each with a hover or popover explanation, the active lens and its color key always visible; screenshots at 1280 and 1440.
