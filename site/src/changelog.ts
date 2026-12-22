/**
 * Turns the repository's CHANGELOG.md (written by release-please) into a docs page.
 * The site reads that file when it builds, so each release updates the page with no manual step.
 */
const intro = 'Every release of Srcly, newest first. This page is built from [`CHANGELOG.md`](https://github.com/byronwall/srcly/blob/main/CHANGELOG.md), which release-please writes when a release PR merges.';

export function changelogMarkdown(raw: string): string {
  const out = ['# Changelog', '', intro, ''];
  for (const line of raw.replace(/\r/g, '').split('\n')) {
    if (/^# /.test(line)) continue;
    // "## [1.27.0](compare-url) (2026-12-20)", or "## 0.1.0 (date)" for a release with no compare link.
    const release = line.match(/^## \[?([^\]\s()]+)\]?(?:\(([^)]+)\))? \((\d{4}-\d{2}-\d{2})\)\s*$/);
    if (release) {
      out.push(`## ${release[1]} (${release[3]})`, '');
      if (release[2]) out.push(`[Compare with the previous release](${release[2]})`, '');
      continue;
    }
    const section = line.match(/^### (.+)$/);
    if (section) {
      out.push(`**${section[1]}**`, '');
      continue;
    }
    // Keep the PR link; drop the commit link after it. A line with no PR link keeps its commit link.
    out.push(/\(\[#\d+\]\([^)]*\)\)/.test(line) ? line.replace(/ \(\[[0-9a-f]{7,40}\]\([^)]*\)\)\s*$/, '') : line);
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trimEnd() + '\n';
}
