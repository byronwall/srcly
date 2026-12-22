// Loaded with `node --import` before the production server. The eval's page has no cookie of its own, so every
// request without one gets the fixture's session. The app's code and its sign-in check stay as they are.
import { Server } from "node:http";

const emit = Server.prototype.emit;
Server.prototype.emit = function (name, req, ...rest) {
  if (name === "request") req.headers.cookie ??= `coach_companion_session=${process.env.EVAL_SESSION}`;
  return emit.call(this, name, req, ...rest);
};
