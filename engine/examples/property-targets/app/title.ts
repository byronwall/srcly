// Round trip: the encoder takes the decoder's result spread over its parameters.
type ParsedTitle = { description: string; tags: string[] };

const TAG = /(^|\s)#([A-Za-z0-9_-]+)/g;

export const formatTitle = (description: string, tags: string[]) => {
  const text = description.trim();
  if (tags.length === 0) return text;
  return text ? `${text} ${tags.map((tag) => `#${tag}`).join(" ")}` : tags.map((tag) => `#${tag}`).join(" ");
};

// @property round-trip partner=formatTitle @finding
export const parseTitle = (value: string): ParsedTitle => {
  const tags: string[] = [];
  const seen = new Set<string>();
  const description = value
    .replace(TAG, (_match, prefix: string, tag: string) => {
      if (!seen.has(tag.toLowerCase())) {
        seen.add(tag.toLowerCase());
        tags.push(tag);
      }
      return prefix;
    })
    .trim();
  return { description, tags };
};
