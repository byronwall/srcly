import { toggled } from "./helpers";
import { create } from "./runtime";

type Store = { hidden: string[]; hide: (id: string) => void; reset: () => void };

export const useStore = create<Store>((set) => ({
  hidden: [],
  hide: (id) => set((state) => ({ hidden: toggled(state.hidden, id) })),
  reset: () => set({ hidden: [] }),
}));
