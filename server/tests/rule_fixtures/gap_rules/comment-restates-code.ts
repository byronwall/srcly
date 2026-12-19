// comment-restates-code: a one-line comment whose words all appear in the
// identifiers of the next line. A line that ends in "flagged" is a finding;
// every other comment here is a skip case.

export function load(id: string) {
  // get the user by id // flagged
  const user = getUserById(id);
  // save user settings // flagged
  saveUserSettings(user.settings);
  // Return the formatted title // flagged
  return formatTitle(user.title);
}

export function reasons(id: string) {
  // skip the cache because it is stale after a write
  const user = getUserById(id);
  // must save settings first
  saveUserSettings(user.settings);
  // TODO: save user settings in one call
  saveUserSettings(user.settings);
  // retry once, the API drops the first request after a deploy
  return fetchUser(id);
}

export function moreWords(id: string) {
  // load the account record that billing reads later
  const account = loadAccount(id);
  // one word
  return account;
}

// Skip: comments that head a list of keys.
export const LIMITS = {
  // max upload size
  maxUploadSize: 10,
  // retry count
  retryCount: 3,
};

export interface Options {
  // page size
  pageSize: number;
}

// Skip: a header over a run of exports.
// user queries
export const getUserQuery = () => 1;
export const listUserQueries = () => 2;

// user queries
export const userQueries = () => 3;

export function divider() {
  // ---- inline edit ----
  const openInlineEdit = () => 1;
  return openInlineEdit;
}

export function block() {
  // a comment over another comment
  // load the user
  const user = getUserById("1");
  return user;
}

// Codex round 1 repros.
export function factsAndNeighbours(times: number) {
  // Retry request 3 times
  retryRequest(times);
  // R29 render prop
  renderProp(times);
  /** Settings live in local storage. */
  // Load settings
  loadSettings();
  // Load settings
  loadSettings(); // reads the cache

  // Parse input // flagged
  parse_input(times);
  // Parse HTML input // flagged
  parseHTMLInput(times);
  return null;
}

export function showPending() {
  // Show pending
  return show("pending");
}

// Codex round 2 repros (#748): a fact the code does not state, and tokens the code does state.
export function factsTheCodeLacks(point: Point, user: User) {
  // Snap X to grid
  snap_to_grid(point);
  // Load settings 離線
  load_settings();
  // Return false // flagged
  if (!point) return false;
  // Format user // flagged
  return `${formatUser(user)} at ${point}`;
}
