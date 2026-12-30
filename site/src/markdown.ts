import { Marked, type Tokens } from 'marked';

const escape = (text: string) => text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
const unescape = (text: string) => text.replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&#39;|&apos;/g, "'").replace(/&quot;/g, '"').replace(/&amp;/g, '&');
export const plain = (text: string) => unescape(text.replace(/<[^>]+>/g, ' ').replace(/!?\[([^\]]*)\]\([^)]+\)/g, '$1').replace(/[`*#>|]/g, '').replace(/-{3,}/g, ' ')).replace(/\s+/g, ' ').trim();

/** A heading's anchor. The second heading with the same text on a page gets `-1`. */
function slugger() {
  const seen = new Map<string, number>();
  return (text: string) => {
    const slug = text.toLowerCase().replace(/[^\w\s-]/g, '').trim().replace(/\s/g, '-').replace(/-{2,}/g, '-');
    const count = seen.get(slug) ?? 0;
    seen.set(slug, count + 1);
    return count ? `${slug}-${count}` : slug;
  };
}

const COMMENT = '(?<comment>(?:^|(?<=\\s))#.*$)';
const STRING = `(?<string>"(?:\\\\.|[^"\\\\\\n])*"|'(?:\\\\.|[^'\\\\\\n])*')`;
const GRAMMAR: Record<string, RegExp> = {
  bash: new RegExp(`${COMMENT}|${STRING}|(?<word>(?<=\\s)--?[a-z][\\w-]*)`, 'gm'),
  toml: new RegExp(`${COMMENT}|${STRING}|(?<word>^\\[.*?\\])`, 'gm'),
  yaml: new RegExp(`${COMMENT}|${STRING}|(?<word>^[ \\-{]*[\\w-]+(?=:))`, 'gm'),
  ts: /(?<comment>\/\/.*$)|(?<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`[^`]*`)|(?<word>\b(?:import|export|from|const|let|type|interface|function|return|async|await|for|of|if|else|try|catch|as|new|null|undefined)\b)/gm,
};
GRAMMAR.tsx = GRAMMAR.css = GRAMMAR.ts;

/** Color the comments, the strings and the keywords or flags of a code block. Any other language stays plain. */
function paint(code: string, lang = '') {
  const grammar = GRAMMAR[lang];
  if (!grammar) return escape(code);
  let out = '';
  let at = 0;
  for (const match of code.matchAll(grammar)) {
    const kind = Object.entries(match.groups!).find(([, value]) => value !== undefined)![0];
    out += `${escape(code.slice(at, match.index))}<span class="tok-${kind}">${escape(match[0])}</span>`;
    at = match.index + match[0].length;
  }
  return out + escape(code.slice(at));
}

export type Heading = { title: string; id: string; depth: number };

/** A docs page as HTML, without its `# title`, and the headings the contents list shows. */
export function renderDoc(source: string, base: string) {
  const headings: Heading[] = [];
  const slug = slugger();
  let blocks = 0;
  const marked = new Marked({
    renderer: {
      heading(token: Tokens.Heading) {
        const html = this.parser.parseInline(token.tokens);
        if (token.depth > 3) return `<h${token.depth}>${html}</h${token.depth}>`;
        const title = plain(html);
        const id = slug(title);
        headings.push({ title, id, depth: token.depth });
        return `<h${token.depth} id="${id}">${html}<a class="heading-link" href="#${id}" aria-label="Link to ${escape(title)}">#</a></h${token.depth}>`;
      },
      // A short name stays on one line: a flag must not break at its dashes.
      codespan: ({ text }: Tokens.Codespan) => `<code${text.length <= 36 ? ' class="short"' : ''}>${escape(text)}</code>`,
      code({ text, lang }: Tokens.Code) {
        const id = `code-${blocks++}`;
        // A text diagram scrolls sideways, because wrapped lines break it.
        const diagram = /[│├└┌]/.test(text) ? ' diagram' : '';
        return `<div class="code-wrap${diagram}"><pre><code>${paint(text, lang)}</code></pre><button class="code-copy" type="button" data-code-id="${id}" aria-label="Copy code">Copy</button></div>`;
      },
      table(token: Tokens.Table) {
        const row = (cells: Tokens.TableCell[], tag: string) => `<tr>${cells.map(cell => `<${tag}>${this.parser.parseInline(cell.tokens)}</${tag}>`).join('')}</tr>`;
        return `<div class="table-scroll"><table><thead>${row(token.header, 'th')}</thead><tbody>${token.rows.map(cells => row(cells, 'td')).join('')}</tbody></table></div>`;
      },
    },
  });
  const html = (marked.parse(source
    .replace(/^# .+\n+/, '')
    .replace(/\]\(\.\.\/([a-z0-9-]+)\/?(#[^)]+)?\)/gi, (_match, target: string, hash = '') => `](${base}docs/${target === 'overview' ? '' : `${target}/`}${hash})`)) as string)
    .replace(/<a href="([^"]*\/screenshots\/[^"]+\.jpg)"[^>]*>/g, '<a class="shot-link" href="$1">');
  return { html, headings };
}

const lexer = new Marked();
/** A page as search sections: the text under each heading. A `#` inside a code block is not a heading. */
export function sections(source: string) {
  const slug = slugger();
  const out: { title: string; id: string; text: string }[] = [{ title: '', id: '', text: '' }];
  for (const token of lexer.lexer(source)) {
    if (token.type === 'heading' && token.depth === 1) continue;
    if (token.type === 'heading' && token.depth <= 3) {
      const title = plain(token.text);
      out.push({ title, id: slug(title), text: '' });
    } else out[out.length - 1].text += ` ${plain(token.raw)}`;
  }
  return out;
}
