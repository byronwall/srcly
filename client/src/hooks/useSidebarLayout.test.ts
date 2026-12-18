// @vitest-environment jsdom
import { createRoot, createSignal } from "solid-js";
import { afterEach, describe, expect, it } from "vitest";
import { useSidebarLayout } from "./useSidebarLayout";

// Data flow folds the file tree on a narrow window without overwriting the
// collapsed state the user chose.
describe("the sidebar's auto-collapse", () => {
  afterEach(() => window.localStorage.clear());

  const mount = () =>
    createRoot((dispose) => {
      const [narrow, setNarrow] = createSignal(false);
      const sidebar = useSidebarLayout();
      sidebar.autoCollapse(narrow);
      return { sidebar, setNarrow, dispose };
    });

  it("folds while the condition holds and reopens afterwards, remembering nothing", () => {
    const { sidebar, setNarrow, dispose } = mount();
    setNarrow(true);
    expect(sidebar.collapsed()).toBe(true);
    expect(window.localStorage.getItem("srcly.sidebar.collapsed")).toBeNull();
    setNarrow(false);
    expect(sidebar.collapsed()).toBe(false);
    dispose();
  });

  it("restores the stored preference; a choice made while folded lasts for that visit only", () => {
    const { sidebar, setNarrow, dispose } = mount();
    setNarrow(true);
    sidebar.setCollapsed(false);
    sidebar.setCollapsed(true);
    setNarrow(false);
    expect(sidebar.collapsed()).toBe(false);
    expect(window.localStorage.getItem("srcly.sidebar.collapsed")).toBeNull();
    // A collapse made outside the folding view is remembered through a fold.
    sidebar.setCollapsed(true);
    setNarrow(true);
    sidebar.setCollapsed(false);
    setNarrow(false);
    expect(sidebar.collapsed()).toBe(true);
    dispose();
  });
});
