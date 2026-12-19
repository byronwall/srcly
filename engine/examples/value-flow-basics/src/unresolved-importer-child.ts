import doc from "./unresolved-export-child";

export function bumpChild() {
  Object.assign(doc, { k: "NEW" });
}
