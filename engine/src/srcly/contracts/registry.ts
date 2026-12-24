import type { z } from "zod";
import { anchorGraphResultSchema } from "./anchor-graph";
import { fileExportsResultSchema } from "./file-exports";
import { fileFactsResultSchema } from "./file-facts";
import { fileSignalsResultSchema } from "./file-signals";
import { flowSignatureResultSchema } from "./flow-signature";
import { functionEffectsResultSchema } from "./function-effects";
import { gesturesResultSchema } from "./gestures";
import { propertyTargetsResultSchema } from "./property-targets";
import { helloResultSchema } from "./hello";
import { routeGraphResultSchema } from "./route-graph";
import { routePathResultSchema } from "./route-path";
import { routesResultSchema } from "./routes";
import { selectExpressionResultSchema, valueFlowResultSchema } from "./value-flow";
import { stateSignalsResultSchema } from "./state-signals";
import { statusResultSchema } from "./status";
import { symbolRefsResultSchema } from "./symbol-refs";

/**
 * Every op result the server and client read, by op name. `pnpm
 * emit-contracts` turns each into a JSON Schema for Python and a TypeScript
 * type for the client; `test/srcly/contracts-current.test.ts` keeps them current.
 */
export const CONTRACTS: { op: string; typeName: string; schema: z.ZodType }[] = [
  { op: "hello", typeName: "HelloResult", schema: helloResultSchema },
  { op: "status", typeName: "StatusResult", schema: statusResultSchema },
  { op: "routes", typeName: "RoutesResult", schema: routesResultSchema },
  { op: "routeGraph", typeName: "RouteGraphResult", schema: routeGraphResultSchema },
  { op: "selectExpression", typeName: "SelectExpressionResult", schema: selectExpressionResultSchema },
  { op: "valueFlow", typeName: "ValueFlowResult", schema: valueFlowResultSchema },
  { op: "anchorGraph", typeName: "AnchorGraphResult", schema: anchorGraphResultSchema },
  { op: "functionEffects", typeName: "FunctionEffectsResult", schema: functionEffectsResultSchema },
  { op: "fileExports", typeName: "FileExportsResult", schema: fileExportsResultSchema },
  { op: "routePath", typeName: "RoutePathResult", schema: routePathResultSchema },
  { op: "fileSignals", typeName: "FileSignalsResult", schema: fileSignalsResultSchema },
  { op: "flowSignature", typeName: "FlowSignatureResult", schema: flowSignatureResultSchema },
  { op: "symbolRefs", typeName: "SymbolRefsResult", schema: symbolRefsResultSchema },
  { op: "stateSignals", typeName: "StateSignalsResult", schema: stateSignalsResultSchema },
  { op: "fileFacts", typeName: "FileFactsResult", schema: fileFactsResultSchema },
  { op: "gestures", typeName: "GesturesResult", schema: gesturesResultSchema },
  { op: "propertyTargets", typeName: "PropertyTargetsResult", schema: propertyTargetsResultSchema },
];
