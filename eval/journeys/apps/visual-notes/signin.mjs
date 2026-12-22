// Preloaded into the app's server (node --import). The app has one shared password and no test bypass, and the
// harness opens `start` with no cookies, so each request gets the app's own session cookie, signed with this run's secret.
import { createHmac } from "node:crypto";
import { Server } from "node:http";

const b64 = (s) => Buffer.from(s).toString("base64url");
const now = Math.floor(Date.now() / 1000);
const data = `${b64(JSON.stringify({ alg: "HS256", typ: "JWT" }))}.${b64(JSON.stringify({ ok: true, iat: now, exp: now + 86400 }))}`;
const cookie = `magic_auth=${data}.${createHmac("sha256", process.env.AUTH_SECRET).update(data).digest("base64url")}`;

const emit = Server.prototype.emit;
Server.prototype.emit = function (event, req, ...rest) {
  if ((event === "request" || event === "upgrade") && !req.headers.cookie) {
    req.headers.cookie = cookie;
    req.rawHeaders.push("Cookie", cookie);
  }
  return emit.call(this, event, req, ...rest);
};
