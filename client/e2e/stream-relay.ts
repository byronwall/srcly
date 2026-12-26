// A stopped server ends the streams it has open; request routing cannot. A journeys map holds one open, so a test
// that takes the server away sends that stream through a relay of its own and cuts it there.
import http from "node:http";
import type { AddressInfo } from "node:net";
import type { Page } from "@playwright/test";

/** Route the map's event stream through a relay; call before the page opens. Returns the cut. */
export async function relayStream(page: Page, appUrl: string): Promise<() => void> {
  const relay = http.createServer((req, res) => {
    const up = http.get(new URL(req.url!, appUrl), (from) => {
      res.writeHead(from.statusCode!, from.headers);
      from.pipe(res);
    });
    up.on("error", () => res.destroy());
    res.on("close", () => up.destroy());
  });
  await new Promise<void>((done) => relay.listen(0, "localhost", done));
  const port = (relay.address() as AddressInfo).port;
  await page.route(/\/api\/journeys\/events/, (route) => {
    const url = new URL(route.request().url());
    url.port = String(port);
    return route.continue({ url: url.href });
  });
  page.once("close", () => {
    relay.closeAllConnections();
    relay.close();
  });
  return () => relay.closeAllConnections();
}
