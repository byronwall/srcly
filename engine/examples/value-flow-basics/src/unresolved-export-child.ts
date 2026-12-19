// A child object handed out as the default export: an importer can write it.
const holder = { doc: { k: "OLD" } }; // @produces fu-export-child none proven @caveat fu-export-child mutable
export default (holder.doc);
export function readChild() {
  return holder.doc.k; // @trace fu-export-child backward holder.doc.k
}
