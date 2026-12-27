// `item?.from === ids[0]` makes TypeScript drop the null of `item`, though both sides can be missing.
type Row = { from: string; to: string; kids: string };
type Holder = { readonly row?: Row };

export function needed<K extends string>(item: Row | undefined, ids: string[], key: K, holder: Holder) {
  const same = item?.from === ids[0];
  const out = [
    item?.from === ids[0] && item?.to,
    ids[0] === item?.from && item?.to,
    item?.from !== ids[0] || item?.to,
    item?.from === ids[0] ? (item?.to ?? "none") : "",
    item?.from === ids[0] && item?.to === ids[1] && item?.kids,
    (item?.from === "a" || item?.from === ids[0]) && item?.to,
    item?.from === key && item?.to, // `K` can be undefined
    holder.row?.from === ids[0] && holder.row?.to,
    same && item?.to,
  ];
  switch (item?.from) {
    case "b":
    case ids[0]:
      out.push(item?.to);
  }
  if (item?.from !== ids[0]) return out;
  const to = item?.to;
  return [...out, to ?? "none"];
}

export function neededToo(item: Row | undefined, ids: string[], holder: Holder) {
  const same = holder.row?.from === ids[0];
  if (same) return holder.row?.to;
  switch (item?.from) {
    case ids[1]:
      return item?.to;
  }
  if (item?.from === ids[2]) ids.pop();
  else return "";
  return item?.to;
}

const PAIR: readonly [string, string] = ["a", "b"];
export function dead(item: Row | undefined, ids: string[], id: string | null) {
  const has = !!item;
  const out = [
    item?.from === "a" && item?.to, // flagged
    "a" === item?.from && item?.to, // flagged
    item?.from === PAIR[0] && item?.to, // flagged
    item?.from === id && item?.to, // flagged
    has && item?.to, // flagged
    item?.from === ids[0] && item!.to && item.kids?.length, // flagged
  ];
  switch (item?.from) {
    case "a":
    case "b":
      return item?.to; // flagged
  }
  if (!item) return out;
  const known = item.from === ids[0];
  return known && item?.to; // flagged
}
