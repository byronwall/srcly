# Changelog

## [1.33.0](https://github.com/byronwall/srcly/compare/v1.32.0...v1.33.0) (2027-01-02)


### Features

* **findings:** find property-test targets in Python ([#1355](https://github.com/byronwall/srcly/issues/1355)) ([b8cdf7f](https://github.com/byronwall/srcly/commit/b8cdf7f3abcc8e51553381f29465c7d2158e8157))
* **mutate:** find the untested clause, table entry, error and argument ([#1361](https://github.com/byronwall/srcly/issues/1361)) ([543e675](https://github.com/byronwall/srcly/commit/543e6756741ccc72443421fca51cb75ab490891b))
* **mutate:** mutate a whole file, stop when you like and carry on later ([#1354](https://github.com/byronwall/srcly/issues/1354)) ([9fefdd8](https://github.com/byronwall/srcly/commit/9fefdd8fe09fc21a8b47e78a4719b1e70eeacbb0))
* **mutate:** see the gaps now and confirm the ones that matter later ([#1357](https://github.com/byronwall/srcly/issues/1357)) ([c1281ba](https://github.com/byronwall/srcly/commit/c1281ba657c87784f6a9d608ae25e915c0594b8e))
* **mutate:** show which survivors matter, remember decisions and compare after new tests ([#1359](https://github.com/byronwall/srcly/issues/1359)) ([240c2ab](https://github.com/byronwall/srcly/commit/240c2ab0d95bb8bc0742b6a81daa72b25c326757))
* **mutate:** verdicts you can trust on a broken, flaky or crashing test suite ([#1353](https://github.com/byronwall/srcly/issues/1353)) ([fa04f8f](https://github.com/byronwall/srcly/commit/fa04f8f23cd62cbfff95a120f44cccb1a546f13f))


### Bug Fixes

* **findings:** say when a comment hides type errors ([#1318](https://github.com/byronwall/srcly/issues/1318)) ([38bfc04](https://github.com/byronwall/srcly/commit/38bfc0441fe03f8284ff88eb62b62481a405a95d))
* **mutate:** check functions that also run while a module loads ([#1364](https://github.com/byronwall/srcly/issues/1364)) ([ea4f0e8](https://github.com/byronwall/srcly/commit/ea4f0e88b3147f59adbab7aeecc3a26c1b0a3027))
* **mutate:** four small faults in --resume, Ctrl+C and the pytest command ([#1365](https://github.com/byronwall/srcly/issues/1365)) ([bafaae9](https://github.com/byronwall/srcly/commit/bafaae9b71dbd80566d1199f174f58caad7e3b15))
* **mutate:** give no verdict that the tests did not give ([#1358](https://github.com/byronwall/srcly/issues/1358)) ([35b703f](https://github.com/byronwall/srcly/commit/35b703f05a7443e37ddae66ba736c58393468716))
* **mutate:** keep a failure that the tests gave before they hung ([#1362](https://github.com/byronwall/srcly/issues/1362)) ([4933c53](https://github.com/byronwall/srcly/commit/4933c53d068741ee79d225a4cad4346bc58a8273))
* **mutate:** no slow start when the tests use worker processes ([#1360](https://github.com/byronwall/srcly/issues/1360)) ([5e9519b](https://github.com/byronwall/srcly/commit/5e9519bfe6e2bf66ef408f4cce509195255e9935))


### Performance Improvements

* **mutate:** read only the imports of the language you mutate ([#1363](https://github.com/byronwall/srcly/issues/1363)) ([2e91a7d](https://github.com/byronwall/srcly/commit/2e91a7d779196744b7915f5ad658183dac825f42))
* **mutate:** the same verdicts with less waiting around each test run ([#1356](https://github.com/byronwall/srcly/issues/1356)) ([9644f19](https://github.com/byronwall/srcly/commit/9644f19c28f0df82b4bda9890bfcfe9ed62528a0))

## [1.32.0](https://github.com/byronwall/srcly/compare/v1.31.0...v1.32.0) (2026-12-30)


### Features

* **mutate:** run only the statements a change touches ([#1239](https://github.com/byronwall/srcly/issues/1239)) ([e719d87](https://github.com/byronwall/srcly/commit/e719d878000ba0e7e649488729b0b275342e3b05))


### Bug Fixes

* **client:** stop showing stale, hidden or cleared state in the map, data flow and code views ([#1244](https://github.com/byronwall/srcly/issues/1244)) ([a806f15](https://github.com/byronwall/srcly/commit/a806f152c7a9d3859f4c9d7718046e8ff333844c))
* correct five server faults in capabilities, deps, findings and complexity ([#1245](https://github.com/byronwall/srcly/issues/1245)) ([c85188a](https://github.com/byronwall/srcly/commit/c85188a018e5976c831568bfd378f1e322c21990))
* **dataflow:** check again when a package link or its types change ([#1246](https://github.com/byronwall/srcly/issues/1246)) ([73fb9d5](https://github.com/byronwall/srcly/commit/73fb9d5639003550d931fd170dcf6aebb223cb9a))
* **dataflow:** keep live JSON.stringify fallbacks and list dropped optional calls ([#1253](https://github.com/byronwall/srcly/issues/1253)) ([af50b79](https://github.com/byronwall/srcly/commit/af50b79eec826eecd2c3224e8ae9b59a10902da8))
* **dataflow:** name the true origins and stops of awaited Python values ([#1254](https://github.com/byronwall/srcly/issues/1254)) ([33a8e72](https://github.com/byronwall/srcly/commit/33a8e72bde950ba7d0b0f358d007b333a82983fe))
* **dataflow:** run again when an install, a package's types or an outside tsconfig changes ([#1287](https://github.com/byronwall/srcly/issues/1287)) ([1646d7b](https://github.com/byronwall/srcly/commit/1646d7b6c15a39a3b893698f624d3715d8402965))
* **dataflow:** run the saved data-flow checks again when srcly's own code changes ([#1263](https://github.com/byronwall/srcly/issues/1263)) ([dbc6e89](https://github.com/byronwall/srcly/commit/dbc6e8913c3ebfefab066f9d92e63394d70e8311))
* **dataflow:** trace a number at the cursor, not the Python call around it ([#1264](https://github.com/byronwall/srcly/issues/1264)) ([87c9461](https://github.com/byronwall/srcly/commit/87c946101f3db518211e19e75a43ecda7e5908ec))
* **findings:** delete no file of a Nuxt project, and keep what its modules load by folder ([#1268](https://github.com/byronwall/srcly/issues/1268)) ([f0ffabd](https://github.com/byronwall/srcly/commit/f0ffabdca4d03cbdb31a4a6501cc2490c46068e2))
* **findings:** drop saved property targets when srcly's own code changes ([#1269](https://github.com/byronwall/srcly/issues/1269)) ([e4aae21](https://github.com/byronwall/srcly/commit/e4aae21b4e2b6981b2d3f688b4fe6ee676fc80a7))
* **findings:** keep a guard that only a weak equality calls dead ([#1285](https://github.com/byronwall/srcly/issues/1285)) ([9850830](https://github.com/byronwall/srcly/commit/98508308dc09bb15bdd6a0ccffc1e7fcc53133d1))
* **findings:** keep the files Nuxt loads by folder out of the dead-file list ([#1262](https://github.com/byronwall/srcly/issues/1262)) ([2736117](https://github.com/byronwall/srcly/commit/273611747b6c4df17a5ecf6ad92ac66cc31f2d51))
* **findings:** never delete a file in srcly fix ([#1286](https://github.com/byronwall/srcly/issues/1286)) ([690ee28](https://github.com/byronwall/srcly/commit/690ee2823f151aa746324ff096c51eddc8423ab8))
* **findings:** report a dead guard only when a check proves the value ([#1247](https://github.com/byronwall/srcly/issues/1247)) ([a99eac0](https://github.com/byronwall/srcly/commit/a99eac02131c5bc1aeafbd7d7403ef77b4c2f774))
* **findings:** run the checks again on a rescan when a file they read has changed ([#1273](https://github.com/byronwall/srcly/issues/1273)) ([f6197af](https://github.com/byronwall/srcly/commit/f6197af29b6e88bec3d420ceb098a7a5f423fa7e))
* **findings:** show 0 only when tsc or ESLint looked and found none ([#1252](https://github.com/byronwall/srcly/issues/1252)) ([9be90ef](https://github.com/byronwall/srcly/commit/9be90efc66678d45aa385f422a84cbb29c7a89e4))
* **findings:** show N/A, not 0, for what was not checked ([#1249](https://github.com/byronwall/srcly/issues/1249)) ([6f17427](https://github.com/byronwall/srcly/commit/6f174274565799750eeb6c1e1770fad3f1e16823))
* **findings:** show new findings after an install in a workspace or during a run ([#1276](https://github.com/byronwall/srcly/issues/1276)) ([9b170e7](https://github.com/byronwall/srcly/commit/9b170e74e4caae1fe7718f0d7a4502f5a5e6834a))
* **findings:** show the open scan's own checks in the code viewer ([#1248](https://github.com/byronwall/srcly/issues/1248)) ([d775df4](https://github.com/byronwall/srcly/commit/d775df4dc47c16b95bb75fc2d47b5a63a6f18834))
* **findings:** stop listing live files as dead ([#1238](https://github.com/byronwall/srcly/issues/1238)) ([c899599](https://github.com/byronwall/srcly/commit/c89959977e70856b90015b7fa19b2a47c0fd2eba))
* **journeys:** follow an open map over a server stream, and draw no ring on a cropped shot ([#1265](https://github.com/byronwall/srcly/issues/1265)) ([22b09fc](https://github.com/byronwall/srcly/commit/22b09fc47f1ecbdd7b470e301851a277c824614a))
* **mutate:** count only proof that saw the undo ([#1240](https://github.com/byronwall/srcly/issues/1240)) ([d340a7a](https://github.com/byronwall/srcly/commit/d340a7a3f3d51554bb42711955a1034d367e246a))
* **mutate:** read brackets only before the declaration on an --at line ([#1243](https://github.com/byronwall/srcly/issues/1243)) ([a720e79](https://github.com/byronwall/srcly/commit/a720e793d9dd645b6d5b5f41792ad4b2a6e8a043))
* **mutate:** stop what a test leaves running after its process ends ([#1282](https://github.com/byronwall/srcly/issues/1282)) ([ceffeba](https://github.com/byronwall/srcly/commit/ceffeba69ea5dcaf759e7792596454252fbba3a4))
* **packages:** read tshy.exports in explain --packages and findings ([#1266](https://github.com/byronwall/srcly/issues/1266)) ([a21ad58](https://github.com/byronwall/srcly/commit/a21ad58f126dd29af0568b5324b673c860dd6c23))
* **refs:** find the calls of a method on a typed object ([#1289](https://github.com/byronwall/srcly/issues/1289)) ([6aa2b94](https://github.com/byronwall/srcly/commit/6aa2b9449bb7848f2617e159335437d1288b7264))
* **refs:** keep a caller when a file is edited during a cold refs ([#1284](https://github.com/byronwall/srcly/issues/1284)) ([51e9d5b](https://github.com/byronwall/srcly/commit/51e9d5becdd9d3072556eaf020c415957c74bc2d))
* **refs:** keep checker references when a repo has a default import TypeScript made up ([#1283](https://github.com/byronwall/srcly/issues/1283)) ([03afc9c](https://github.com/byronwall/srcly/commit/03afc9c30178c39e0cb9879c06f8ec7e08581b69))
* **report:** stop wrong and misread numbers in report, explain and compare ([#1250](https://github.com/byronwall/srcly/issues/1250)) ([71d320e](https://github.com/byronwall/srcly/commit/71d320ed19c4cb40a56580d3287517d40e67f1b2))
* say why an ignored folder scan is empty, and map tshy and excluded files in explain --packages ([#1260](https://github.com/byronwall/srcly/issues/1260)) ([27f4c28](https://github.com/byronwall/srcly/commit/27f4c280b6cb705155fb3faa0794adb77bc0c7ae))
* **scan:** end running scans before the interpreter exits ([#1281](https://github.com/byronwall/srcly/issues/1281)) ([e9a9841](https://github.com/byronwall/srcly/commit/e9a9841f341113454bdffa3caa0a186d666ad5de))
* **scan:** refuse a file as the folder to analyze ([#1275](https://github.com/byronwall/srcly/issues/1275)) ([c60b86e](https://github.com/byronwall/srcly/commit/c60b86eca62ea36f1b9916c4d85a8b31287e4a29))
* **symbols:** find Python uses through call results, module variables and names that a package binds ([#1280](https://github.com/byronwall/srcly/issues/1280)) ([4c47d5a](https://github.com/byronwall/srcly/commit/4c47d5adab3f7312bda254923be9885f68baf9cf))
* **symbols:** find uses through unpacked fields, generic bases and star re-exports in Python ([#1274](https://github.com/byronwall/srcly/issues/1274)) ([c2414c8](https://github.com/byronwall/srcly/commit/c2414c8d7c2d0d291bc965038e204fa8a21e974c))
* **symbols:** follow a Python expression's annotations to find its class ([#1288](https://github.com/byronwall/srcly/issues/1288)) ([8635b5b](https://github.com/byronwall/srcly/commit/8635b5b034b97c60dcd4cec0a55e8c58db4e6b1f))
* **symbols:** follow typed Python fields to their class, and list wrapped components in Flows ([#1261](https://github.com/byronwall/srcly/issues/1261)) ([063d2fb](https://github.com/byronwall/srcly/commit/063d2fbd63bd6326ecc28012d531d32b814ebeef))
* **symbols:** resolve self inside a function nested in a Python method ([#1271](https://github.com/byronwall/srcly/issues/1271)) ([68ae2c8](https://github.com/byronwall/srcly/commit/68ae2c8bc7d4268dda223a773e3dde1c33bf19d6))
* **symbols:** stop false Python references through function results, packages, stubs and external modules ([#1278](https://github.com/byronwall/srcly/issues/1278)) ([76049be](https://github.com/byronwall/srcly/commit/76049be75da4dad2cd50c6149e0c2792642ebdaf))
* **symbols:** stop guessing a known object's method, and list wrapped components in Flows ([#1251](https://github.com/byronwall/srcly/issues/1251)) ([00dc68e](https://github.com/byronwall/srcly/commit/00dc68edfc93e23d12417a19ee5ac2dc0115dbb6))
* write the product name as srcly, in lowercase ([#1304](https://github.com/byronwall/srcly/issues/1304)) ([677cc8c](https://github.com/byronwall/srcly/commit/677cc8c18e67a9168a497e031006ca190fff9dda))


### Performance Improvements

* **findings:** read only the files that share a function name in duplicate-helper ([#1277](https://github.com/byronwall/srcly/issues/1277)) ([9bd5207](https://github.com/byronwall/srcly/commit/9bd52077fc3dd75581ff67ecba81eb10061183a4))
* **findings:** run each check in its own worker process and stop them on Ctrl+C ([#1270](https://github.com/byronwall/srcly/issues/1270)) ([84bda13](https://github.com/byronwall/srcly/commit/84bda1386b8b4e87c8ced28b894e39e31dbeeb55))
* **refs:** build the engine's Program while Python reads the files ([#1279](https://github.com/byronwall/srcly/issues/1279)) ([bef8d79](https://github.com/byronwall/srcly/commit/bef8d79676cd2816024e9b52eb388c79e5ef8303))
* **scan:** build the page one file at a time ([#1272](https://github.com/byronwall/srcly/issues/1272)) ([18b7f8c](https://github.com/byronwall/srcly/commit/18b7f8cb26147977593fc0797ae279a3c8ca17c2))


### Documentation

* put every guide and reference page on the site ([#1314](https://github.com/byronwall/srcly/issues/1314)) ([35fe01c](https://github.com/byronwall/srcly/commit/35fe01cfcafd44dd0065d7808598e27897a96803))
* **site:** generate the command, rule and metric reference, with one search ([#1315](https://github.com/byronwall/srcly/issues/1315)) ([528573d](https://github.com/byronwall/srcly/commit/528573db6254978d31abe9900a78f90fa56c6793))
* **site:** rewrite the guides around what the reader wants to do ([#1316](https://github.com/byronwall/srcly/issues/1316)) ([c2eac1e](https://github.com/byronwall/srcly/commit/c2eac1efc84c35e4dde52da1256e5ee815e9595a))

## [1.31.0](https://github.com/byronwall/srcly/compare/v1.30.0...v1.31.0) (2026-12-24)


### Features

* **journeys:** draw each move as before, click and after ([#1207](https://github.com/byronwall/srcly/issues/1207)) ([6a05df5](https://github.com/byronwall/srcly/commit/6a05df52c55d9759d99a3a433c647427dc4d87c6))
* **journeys:** lay out the Controls board: sticky objects, examples, a clear selection ([#1210](https://github.com/byronwall/srcly/issues/1210)) ([5b13201](https://github.com/byronwall/srcly/commit/5b13201fd821eb353c1e91ff4cd07d926c2fa547))
* **journeys:** list the gestures in the code and name the ones that changed ([#1213](https://github.com/byronwall/srcly/issues/1213)) ([b90ed17](https://github.com/byronwall/srcly/commit/b90ed17431e9a43fec3b8e6011a0cbf4681885a8))
* **journeys:** open a finding on what to fix, tied to its windows ([#1209](https://github.com/byronwall/srcly/issues/1209)) ([a944523](https://github.com/byronwall/srcly/commit/a94452388f47e922d243613a6f2ceb07ec45268b))
* **journeys:** say what each letter means, one letter per result ([#1208](https://github.com/byronwall/srcly/issues/1208)) ([f55a2a9](https://github.com/byronwall/srcly/commit/f55a2a9979490841f1d14c3fe69575ca974d892a))


### Bug Fixes

* **findings:** run at most 4 checkers at once so a scan stops timing out ([#1205](https://github.com/byronwall/srcly/issues/1205)) ([a44bd34](https://github.com/byronwall/srcly/commit/a44bd34a7aac5fad63deb69e6a7fe6ff2b272000))
* **scan:** end the workers when their scan is killed ([#1225](https://github.com/byronwall/srcly/issues/1225)) ([74ed23f](https://github.com/byronwall/srcly/commit/74ed23fadb3bf8d724a02affe9fb7bdc93009a56))
* **scan:** keep one deeply nested file from stopping the scan ([#1224](https://github.com/byronwall/srcly/issues/1224)) ([0a2aaac](https://github.com/byronwall/srcly/commit/0a2aaacddd72a2d30782b90057229e4ef265ea9b))


### Performance Improvements

* **scan:** fork the workers from a server with the analyzers loaded ([#1222](https://github.com/byronwall/srcly/issues/1222)) ([46e6c2e](https://github.com/byronwall/srcly/commit/46e6c2e19a35ec7299b06bade09cec3048cf59f3))
* **scan:** let the workers write the tree JSON ([#1220](https://github.com/byronwall/srcly/issues/1220)) ([b800a92](https://github.com/byronwall/srcly/commit/b800a9242f9028b5f67780b3f892c0cb0172ce71))
* **scan:** visit only the syntax nodes that are counted ([#1221](https://github.com/byronwall/srcly/issues/1221)) ([b9d0c79](https://github.com/byronwall/srcly/commit/b9d0c7900307bb7a33e2b5f6d831858e4876ad64))
* **server:** build a big page tree in a process that exits ([#1226](https://github.com/byronwall/srcly/issues/1226)) ([bc30738](https://github.com/byronwall/srcly/commit/bc307389238ef6799fa13e16037f00e4d1c5a401))


### Documentation

* **journeys:** ask the map skill for state titles that say what is on screen ([#1211](https://github.com/byronwall/srcly/issues/1211)) ([f7ffd32](https://github.com/byronwall/srcly/commit/f7ffd324db3d7c39e1d142deeeb5e8b96570b040))

## [1.30.0](https://github.com/byronwall/srcly/compare/v1.29.0...v1.30.0) (2026-12-24)


### Features

* **mutate:** list the edits of a change that no test notices (--undo) ([#1204](https://github.com/byronwall/srcly/issues/1204)) ([6bf0662](https://github.com/byronwall/srcly/commit/6bf066201f87635a2c5c82021869df5ede2a9300))


### Bug Fixes

* **dataflow:** name awaited library calls and skip constant keys in Python traces ([#1202](https://github.com/byronwall/srcly/issues/1202)) ([8b14933](https://github.com/byronwall/srcly/commit/8b14933f54f078e663df4cb3a6c2419c8f63d607))

## [1.29.0](https://github.com/byronwall/srcly/compare/v1.28.0...v1.29.0) (2026-12-23)


### Features

* **colors:** rank colors against the whole repo, or this view ([#1140](https://github.com/byronwall/srcly/issues/1140)) ([e077d40](https://github.com/byronwall/srcly/commit/e077d402b3b6bcd6ed9258fb8292e0f2f9b011b4))
* find writes where an older answer replaces a newer one ([#1156](https://github.com/byronwall/srcly/issues/1156)) ([9779750](https://github.com/byronwall/srcly/commit/97797501912d107002715e1f9b9bbb727f4ed3a9))
* **findings:** clear the folder, click its path, step up with Escape ([#1141](https://github.com/byronwall/srcly/issues/1141)) ([d7425ba](https://github.com/byronwall/srcly/commit/d7425ba72212325502d454139329501b68e7ca52))
* **findings:** list data-flow findings by type ([#1142](https://github.com/byronwall/srcly/issues/1142)) ([c2a3ef7](https://github.com/byronwall/srcly/commit/c2a3ef78e4b5a6cdb761774f74fd89856aa404c6))
* **findings:** turn any rule off with srcly rules, and add three UI rules ([#1191](https://github.com/byronwall/srcly/issues/1191)) ([4330678](https://github.com/byronwall/srcly/commit/4330678d1239a7a523c192bf34c95ae25eef0ad5))
* **journeys:** compare a power user's walk apart ([#1180](https://github.com/byronwall/srcly/issues/1180)) ([0a2a5ef](https://github.com/byronwall/srcly/commit/0a2a5ef96eb2845acf687fa31a0a4483819b9682))
* **journeys:** draw every state of a dense app ([#1181](https://github.com/byronwall/srcly/issues/1181)) ([ef4717b](https://github.com/byronwall/srcly/commit/ef4717bee2dac28e567f255ee95fa1039fcce2b5))
* **journeys:** find where the panes of a dense app disagree ([#1179](https://github.com/byronwall/srcly/issues/1179)) ([e164d57](https://github.com/byronwall/srcly/commit/e164d57d11cf8e5fb484d7815687495f3e752a01))
* **journeys:** lay every gesture on a board, one letter a result ([#1198](https://github.com/byronwall/srcly/issues/1198)) ([571aea1](https://github.com/byronwall/srcly/commit/571aea1d0fa3468fa75e0de798665bb358198057))
* **journeys:** lay out every gesture pane by pane ([#1183](https://github.com/byronwall/srcly/issues/1183)) ([0430a70](https://github.com/byronwall/srcly/commit/0430a70a15ba2b7a39bbad52207889a61dfa5cea))
* **journeys:** name a gesture that changes its meaning from pane to pane ([#1193](https://github.com/byronwall/srcly/issues/1193)) ([da3747e](https://github.com/byronwall/srcly/commit/da3747e239098cca7760f59ce606195ed86f6130))
* **journeys:** show a regular and a power user on one scale ([#1196](https://github.com/byronwall/srcly/issues/1196)) ([45a4142](https://github.com/byronwall/srcly/commit/45a4142cbb86620fc275a5a07ce1179e70b588c2))
* **journeys:** show every window as its screenshot, and the way there ([#1197](https://github.com/byronwall/srcly/issues/1197)) ([6e5c22d](https://github.com/byronwall/srcly/commit/6e5c22d8188a00d0cd1baa0dfa52f95f0439a434))


### Bug Fixes

* bring back Astro, Svelte and Vue analysis, which 1.28.0 announced but did not contain ([#1177](https://github.com/byronwall/srcly/issues/1177)) ([d287352](https://github.com/byronwall/srcly/commit/d287352029caacfac6bda54695f2278ab741c68b))
* **client:** keep the typed folder and picked function when a check ends ([#1189](https://github.com/byronwall/srcly/issues/1189)) ([55a5f1d](https://github.com/byronwall/srcly/commit/55a5f1d0d0fbc79829810f423a5b6891e48d6803))
* count switch cases, logical assignments and bare parameters in TypeScript ([#1165](https://github.com/byronwall/srcly/issues/1165)) ([dfae25a](https://github.com/byronwall/srcly/commit/dfae25ac49a3ba9e924670d97cbc74ad3abf421a))
* **dataflow:** keep a crashed engine's last error output ([#1190](https://github.com/byronwall/srcly/issues/1190)) ([6953d46](https://github.com/byronwall/srcly/commit/6953d46715b383e55f247e1995338b589a402e88))
* **dataflow:** recheck saved facts when a package's types change ([#1164](https://github.com/byronwall/srcly/issues/1164)) ([ee52491](https://github.com/byronwall/srcly/commit/ee52491926fc3a07ff01d45a6bf7cec7cf6c161f))
* **engine:** follow helpers and row lookups in the late-answer rule ([#1163](https://github.com/byronwall/srcly/issues/1163)) ([9879095](https://github.com/byronwall/srcly/commit/98790957e62042099ed6b3e741b8c0c8a8107a74))
* **explain:** give each function a selector that finds it again ([#1168](https://github.com/byronwall/srcly/issues/1168)) ([8b440d3](https://github.com/byronwall/srcly/commit/8b440d35b365ebe522cf5b1a5ef0936ba6ab0421))
* **findings:** count only what tsc, ESLint and Ruff checked ([#1175](https://github.com/byronwall/srcly/issues/1175)) ([125adf7](https://github.com/byronwall/srcly/commit/125adf75aff0af58a8f70582a018065eb81973dd))
* **findings:** follow command tables, pages and started scripts in unreachable-file ([#1174](https://github.com/byronwall/srcly/issues/1174)) ([5c7aafe](https://github.com/byronwall/srcly/commit/5c7aafedc038bcb82c14200a2895cd446b0bc0c2))
* **findings:** keep files published through dist/esm or dist/cjs off the dead list ([#1194](https://github.com/byronwall/srcly/issues/1194)) ([7c1355b](https://github.com/byronwall/srcly/commit/7c1355bb6af73d3dec9cf1e67209604e9ed11cf8))
* **findings:** keep live guards out of dead-nullish-fallback ([#1170](https://github.com/byronwall/srcly/issues/1170)) ([4242749](https://github.com/byronwall/srcly/commit/42427491c12af4b127a2075b8e8bb08216f237b6))
* **findings:** leave ordered and pooled loops out of await-in-loop ([#1172](https://github.com/byronwall/srcly/issues/1172)) ([b65eaab](https://github.com/byronwall/srcly/commit/b65eaab41928653296dd87936562f25ee1fc37ac))
* **findings:** show N/A for a level no checker read, and the last scan's checks in the viewer ([#1167](https://github.com/byronwall/srcly/issues/1167)) ([8066957](https://github.com/byronwall/srcly/commit/80669571d5894cdf7fafa9961dfb080a9aab084b))
* **findings:** stop duplicate advice that cannot work ([#1171](https://github.com/byronwall/srcly/issues/1171)) ([7e4b98e](https://github.com/byronwall/srcly/commit/7e4b98e39ecedf1692c3cf85deda691b6271405a))
* **graph:** stop a graph's camera when the graph closes ([#1192](https://github.com/byronwall/srcly/issues/1192)) ([9b4932a](https://github.com/byronwall/srcly/commit/9b4932ae2389efc0700a0bc30701acf7db8ff10a))
* keep an older folder answer from replacing a newer one ([#1155](https://github.com/byronwall/srcly/issues/1155)) ([56e66e0](https://github.com/byronwall/srcly/commit/56e66e0c54ecaa26003cef21d981aaea9f4f26b6))
* **mutate:** say only what a control proves, and give every changed function a row ([#1176](https://github.com/byronwall/srcly/issues/1176)) ([6a29e06](https://github.com/byronwall/srcly/commit/6a29e0622b59a675a46954b6c7b60c89e94376ab))
* name repeated map keys and wrong groups, and keep the server chip off the header tabs ([#1195](https://github.com/byronwall/srcly/issues/1195)) ([4987677](https://github.com/byronwall/srcly/commit/4987677f7347933d1ce53008aba48a118d8ff84e))
* **refs:** find uses in template strings, typed reads and forward names ([#1169](https://github.com/byronwall/srcly/issues/1169)) ([9e788ca](https://github.com/byronwall/srcly/commit/9e788ca9037ecdbabd3c8977a4cbc94da00e3a33))
* say when a scanned folder is ignored by Git ([#1166](https://github.com/byronwall/srcly/issues/1166)) ([0ceb37d](https://github.com/byronwall/srcly/commit/0ceb37d20892caa103d6df5606bdaa941d58ceb1))
* say when the Symbols panel leaves out callers in tests ([#1161](https://github.com/byronwall/srcly/issues/1161)) ([b8b572c](https://github.com/byronwall/srcly/commit/b8b572c6193034023687343f8260cc58219a733d))
* **scan:** open the right function when siblings share a name ([#1139](https://github.com/byronwall/srcly/issues/1139)) ([c7a1e81](https://github.com/byronwall/srcly/commit/c7a1e81be0add1411b01bdb7364f84add87caf95))
* show the name of the References button in the treemap panel ([#1159](https://github.com/byronwall/srcly/issues/1159)) ([92f3de9](https://github.com/byronwall/srcly/commit/92f3de9f4ccd8df73a551f8c76cfa9437b74f505))
* show the treemap at once after a first scan ([#1162](https://github.com/byronwall/srcly/issues/1162)) ([47a1bcc](https://github.com/byronwall/srcly/commit/47a1bcc0749a36869ad9157df9471eb0710e1d79))
* wrap long paths in the code viewer's findings ([#1158](https://github.com/byronwall/srcly/issues/1158)) ([31a26ce](https://github.com/byronwall/srcly/commit/31a26ce3000e9342a0796903a7e4d1262eafb0c7))


### Documentation

* **journeys:** map srcly's own window, state by state ([#1182](https://github.com/byronwall/srcly/issues/1182)) ([66b1724](https://github.com/byronwall/srcly/commit/66b172410eb60cf678dc3af7fa98573238e2176d))
* **journeys:** map the basic jobs of a first scan ([#1160](https://github.com/byronwall/srcly/issues/1160)) ([53ce36f](https://github.com/byronwall/srcly/commit/53ce36fe2908b2a866cd9311d68220e85bbc4c57))
* **journeys:** plan maps that describe a whole window ([#1178](https://github.com/byronwall/srcly/issues/1178)) ([03a74cf](https://github.com/byronwall/srcly/commit/03a74cf76d1c8090ff1d99d368c41024eb0cdb7a))
* **journeys:** retire the whole-viewport plan ([#1184](https://github.com/byronwall/srcly/issues/1184)) ([0b986fe](https://github.com/byronwall/srcly/commit/0b986fe88ec3186e7f2e364391d1bc46dfad9bac))
* license srcly under MIT ([#1151](https://github.com/byronwall/srcly/issues/1151)) ([99b8772](https://github.com/byronwall/srcly/commit/99b8772dc70cd57187d1a282653a9332e8f3db18))

## [1.28.0](https://github.com/byronwall/srcly/compare/v1.27.0...v1.28.0) (2026-12-22)


### Features

* analyze Svelte and Vue components with the region scanner ([#1104](https://github.com/byronwall/srcly/issues/1104)) ([40c1248](https://github.com/byronwall/srcly/commit/40c12483ab16dc90a311f247100ade8cc573598d))
* Astro in Change Lens, code highlighting and docs ([#1101](https://github.com/byronwall/srcly/issues/1101)) ([2c55e6d](https://github.com/byronwall/srcly/commit/2c55e6defdb2f300c45d3348f567b9f955d3dbf7))
* **client:** one data-flow check, with calculating and N/A reasons ([#1092](https://github.com/byronwall/srcly/issues/1092)) ([cbc8c49](https://github.com/byronwall/srcly/commit/cbc8c490f9f21d976631341ce717fd7601edd104))
* **client:** start list in the Data flow tab ([#1093](https://github.com/byronwall/srcly/issues/1093)) ([1e117e9](https://github.com/byronwall/srcly/commit/1e117e9b1bfbe4ced6035678b547472b1aa7ffcd))
* **engine:** fileFacts, the route-free file metrics ([#1090](https://github.com/byronwall/srcly/issues/1090)) ([2af2177](https://github.com/byronwall/srcly/commit/2af2177e423f36ed4de5b127a4c3edf2db40ab88))
* **findings:** a Findings view with ranked rows and one click to the code ([#1109](https://github.com/byronwall/srcly/issues/1109)) ([a4a41c2](https://github.com/byronwall/srcly/commit/a4a41c28c777bf80dc597ec264351118c0b5e1ec))
* **findings:** a picked rule's tree column, with each finding counted once ([#1110](https://github.com/byronwall/srcly/issues/1110)) ([dc8c222](https://github.com/byronwall/srcly/commit/dc8c222e52dfd892427768322477b1baf1d6d002))
* **findings:** data-flow findings in the same ranked list ([#1111](https://github.com/byronwall/srcly/issues/1111)) ([876317f](https://github.com/byronwall/srcly/commit/876317ffbfa73a5682c833e221ace3eaa0845d36))
* **findings:** reach the Findings view from Hot Spots, the 2x2 and the code view ([#1112](https://github.com/byronwall/srcly/issues/1112)) ([dc4ff8f](https://github.com/byronwall/srcly/commit/dc4ff8fccd622c8c0f2b777809cbad46b8ca0f0f))
* **journeys:** frame a page's parts; list controls in proposed boxes ([#1099](https://github.com/byronwall/srcly/issues/1099)) ([d3691a1](https://github.com/byronwall/srcly/commit/d3691a1089844e67babffe5ec5303cad352a35a9))
* **server:** analyze .astro files with a region scanner ([#1100](https://github.com/byronwall/srcly/issues/1100)) ([4032a2e](https://github.com/byronwall/srcly/commit/4032a2e4f91c732ee183f1d44c5108ee727d370b))
* **server:** data-flow facts run after each scan and in srcly report ([#1091](https://github.com/byronwall/srcly/issues/1091)) ([b64362a](https://github.com/byronwall/srcly/commit/b64362afd7752a4b1a1ed139df86401dc5b084c8))
* **site:** add a Changelog page built from CHANGELOG.md ([#1118](https://github.com/byronwall/srcly/issues/1118)) ([a2ae1cb](https://github.com/byronwall/srcly/commit/a2ae1cb7f44d99ee67ceca02367a39797c4c2800))


### Bug Fixes

* **ci:** approve only the release PR's own runs ([#1103](https://github.com/byronwall/srcly/issues/1103)) ([29bd7b4](https://github.com/byronwall/srcly/commit/29bd7b495f08429292a32c2fcc351d4e3fd8fa18))
* **engine:** impossible defenses need a non-null proof ([#1089](https://github.com/byronwall/srcly/issues/1089)) ([ce16b19](https://github.com/byronwall/srcly/commit/ce16b195a2db39d88092ba2b7b64b76ffc3e542e))
* **findings:** one coverage projection per scan, so no surface reads a false 0 ([#1113](https://github.com/byronwall/srcly/issues/1113)) ([1cd1846](https://github.com/byronwall/srcly/commit/1cd18466bdb284e21f6e17693f5172af73504a01))
* **journeys:** lay the graph out in one row so it reads at Fit ([#1087](https://github.com/byronwall/srcly/issues/1087)) ([04b7b7d](https://github.com/byronwall/srcly/commit/04b7b7d8853e6d0e8e4ea66da9e2b24231621a25))


### Documentation

* plan for findings as a surface of their own ([#1108](https://github.com/byronwall/srcly/issues/1108)) ([e89b4ac](https://github.com/byronwall/srcly/commit/e89b4ac4615cb2a2bdd1d98c65a161fa7cd8a9d8))
* refresh the README and its screenshots ([#1116](https://github.com/byronwall/srcly/issues/1116)) ([9a9fa27](https://github.com/byronwall/srcly/commit/9a9fa27e2d5035d8c128349291f03f19839d681c))
* retire the findings-surface plan ([#1114](https://github.com/byronwall/srcly/issues/1114)) ([771cb08](https://github.com/byronwall/srcly/commit/771cb082df088d38f90e4774a2b52f03a42b47f6))
* **site:** calm colors, current data and true copy on the landing page ([#1117](https://github.com/byronwall/srcly/issues/1117)) ([bcfa05d](https://github.com/byronwall/srcly/commit/bcfa05d30d3583eb4d12b40411fcb61a7f46b5d9))

## [1.27.0](https://github.com/byronwall/srcly/compare/v1.26.0...v1.27.0) (2026-12-20)


### Features

* **code:** mark the color metric when a file opens ([#1077](https://github.com/byronwall/srcly/issues/1077)) ([7e68aa3](https://github.com/byronwall/srcly/commit/7e68aa3a0d027410e1b09232e357946259d32812))
* **color:** Changes and Compare flag only notable values ([#1068](https://github.com/byronwall/srcly/issues/1068)) ([47c8143](https://github.com/byronwall/srcly/commit/47c8143c740feff74c93886c73d24e40bed848e2))
* **color:** Color picker and key in one strip at the top ([#1071](https://github.com/byronwall/srcly/issues/1071)) ([940e96e](https://github.com/byronwall/srcly/commit/940e96ed2c5cb510cf132bcf0014c668f91c891c))
* **color:** Graph view, tooltips and inspector read the signal model ([#1067](https://github.com/byronwall/srcly/issues/1067)) ([1af8c07](https://github.com/byronwall/srcly/commit/1af8c078a1736b8dcf9929e58d79520ddaedcd25))
* **color:** one hue per category view, only where it matters ([#1069](https://github.com/byronwall/srcly/issues/1069)) ([25ce114](https://github.com/byronwall/srcly/commit/25ce1147d8107b82e4ac4619df88c11f36686eb1))
* **color:** one signal model for the treemap, sidebar and Hot Spots ([#1066](https://github.com/byronwall/srcly/issues/1066)) ([df64bba](https://github.com/byronwall/srcly/commit/df64bbaf4ca20df46a83ec514f87bf46fe5b8a7e))
* **layout:** every view's right panel runs the full height ([#1083](https://github.com/byronwall/srcly/issues/1083)) ([2eec718](https://github.com/byronwall/srcly/commit/2eec7189cd81ebb23b7746be3025a173e106286b))
* **metrics:** pin metrics in the Color picker ([#1079](https://github.com/byronwall/srcly/issues/1079)) ([2f80ce2](https://github.com/byronwall/srcly/commit/2f80ce274ffba507d42c88558cb58d9f599f9632))
* **nav:** view tabs in the top row, the path only where it means something ([#1082](https://github.com/byronwall/srcly/issues/1082)) ([521914d](https://github.com/byronwall/srcly/commit/521914d459ff76eb2afa9dee0a47d7eaead79b9a))
* **treemap:** Mondrian art styles and the calm color plan ([#1065](https://github.com/byronwall/srcly/issues/1065)) ([b02a844](https://github.com/byronwall/srcly/commit/b02a84465916977a5222742ea6490553d19c1c56))
* **treemap:** smaller hover card with pinned metrics only ([#1080](https://github.com/byronwall/srcly/issues/1080)) ([c65f4e9](https://github.com/byronwall/srcly/commit/c65f4e9119c1d45ffd80bb4bb792ebf70a251336))
* **viewer:** run the missing data-flow checks from the code viewer ([#1021](https://github.com/byronwall/srcly/issues/1021)) ([e00b0ff](https://github.com/byronwall/srcly/commit/e00b0ff151523a5a818a6fdd076bb40e616dd8a2))


### Bug Fixes

* **affected:** a test link that check would not resolve is not a test to run ([#1009](https://github.com/byronwall/srcly/issues/1009)) ([4715057](https://github.com/byronwall/srcly/commit/471505700707851f71ee155acf1f5c06ccaf634c))
* **boundaries:** follow a barrel's files that run code at load ([#1026](https://github.com/byronwall/srcly/issues/1026)) ([3b23e4e](https://github.com/byronwall/srcly/commit/3b23e4eb4f01bbf3e346aa35c99ba889e99bd0b6))
* **boundaries:** one finding per written import, and a folded reach names only its path's targets ([#960](https://github.com/byronwall/srcly/issues/960)) ([5c4fda3](https://github.com/byronwall/srcly/commit/5c4fda3692e2377153f2a79a6fd83cc71c3077b1))
* **cache:** serve a cached result only while srcly's code, file modes and every read are unchanged ([#936](https://github.com/byronwall/srcly/issues/936)) ([0f47cf2](https://github.com/byronwall/srcly/commit/0f47cf266900f05b61420a3daa2d1074069df491))
* **capabilities:** a claimed file emptied to 0 LOC still counts as touched ([#992](https://github.com/byronwall/srcly/issues/992)) ([8aaaa47](https://github.com/byronwall/srcly/commit/8aaaa47d7ce9e6fbc67f0ae8a26772500f10e495))
* **capabilities:** a deleted subtree test names each child that inherited it ([#1008](https://github.com/byronwall/srcly/issues/1008)) ([33c5960](https://github.com/byronwall/srcly/commit/33c59602181636019dfba3d6609b4e167ede45ee))
* **capabilities:** a Test gaps pick on a narrow view leaves the shared spot clickable ([#989](https://github.com/byronwall/srcly/issues/989)) ([f08ce4f](https://github.com/byronwall/srcly/commit/f08ce4f7505e105af25cc75a61742d67097ff059))
* **capabilities:** Blast shows n/a, not 0 importers, for a file the parser cannot read ([#990](https://github.com/byronwall/srcly/issues/990)) ([d3d4b36](https://github.com/byronwall/srcly/commit/d3d4b36de4c9c545d17a3c591c1e573d7cee2c36))
* **capabilities:** credit a test only through the barrel it imports ([#988](https://github.com/byronwall/srcly/issues/988)) ([a8bfb99](https://github.com/byronwall/srcly/commit/a8bfb99333d2b6c5a7a06348a255a02fdc7d74ea))
* **capabilities:** lock describe --apply where fcntl is missing ([#1022](https://github.com/byronwall/srcly/issues/1022)) ([dac3914](https://github.com/byronwall/srcly/commit/dac391406dbd15ba237cc488053e91f3c0bf1198))
* **capabilities:** suggest --write keeps a |+ scalar's blank lines and edits the area ([#1003](https://github.com/byronwall/srcly/issues/1003)) ([2cfb30d](https://github.com/byronwall/srcly/commit/2cfb30d60fccf88c3b41193e343f19a4ca49be38))
* **capabilities:** suggest reads co-change history inside checked-out submodules ([#1005](https://github.com/byronwall/srcly/issues/1005)) ([1f36c38](https://github.com/byronwall/srcly/commit/1f36c38daf1159a635d4fe15521883d8a0580b0b))
* **capabilities:** Test gaps leaves out code in a submodule instead of plotting it at zero churn ([#991](https://github.com/byronwall/srcly/issues/991)) ([8d2bd7b](https://github.com/byronwall/srcly/commit/8d2bd7bcc0f3f940c46dc54bc7bb8dbbc0087ebb))
* **capabilities:** the With lens refuses a shallow clone like History ([#996](https://github.com/byronwall/srcly/issues/996)) ([fd29008](https://github.com/byronwall/srcly/commit/fd290081ee18f5925eb39a1f2dc4420d8870e80b))
* **capabilities:** treat CODEOWNERS as configuration ([1081dc8](https://github.com/byronwall/srcly/commit/1081dc82afc26557e6e24a46081fc7d79283e8c6))
* **dataflow:** say how to measure data-flow metrics when they are N/A ([#1078](https://github.com/byronwall/srcly/issues/1078)) ([eec6263](https://github.com/byronwall/srcly/commit/eec62638d6b868fe5c85d7f126389c75ff2d2859))
* **dataflow:** treat an engine reply after the total deadline as a timeout ([#974](https://github.com/byronwall/srcly/issues/974)) ([d6ad7f6](https://github.com/byronwall/srcly/commit/d6ad7f69d0e42844f1f669bc6be0ada81ba72361))
* **deps:** read an import() path past a comment, as the mock reader does ([#979](https://github.com/byronwall/srcly/issues/979)) ([0e72ae0](https://github.com/byronwall/srcly/commit/0e72ae0fcffeb866bab042ab7a06641cb85819ea))
* **deps:** under verbatimModuleSyntax an inline type import is a load, not a type edge ([#964](https://github.com/byronwall/srcly/issues/964)) ([6c1fcbe](https://github.com/byronwall/srcly/commit/6c1fcbedda0a1af3abd3e6ecbefe1504f3506205))
* **describe:** reject stale path spellings when applying summaries ([f305a82](https://github.com/byronwall/srcly/commit/f305a82dd79bb30615766969cf1c3f4bcf212695))
* **engine:** a document.cookie or location write is an external effect ([#980](https://github.com/byronwall/srcly/issues/980)) ([66a6e75](https://github.com/byronwall/srcly/commit/66a6e754d690410ee73363bbfa206569dc7c580b))
* **engine:** a file added since the build that nothing imports makes the Program stale ([#1012](https://github.com/byronwall/srcly/issues/1012)) ([dbfdb06](https://github.com/byronwall/srcly/commit/dbfdb0664c3628f8e7ee612cfe7b239f59d87c8a))
* **engine:** a string helper that only slices or searches is no parser ([#973](https://github.com/byronwall/srcly/issues/973)) ([c732a6b](https://github.com/byronwall/srcly/commit/c732a6b21cca7c3e5dde66294b9ca533fff9e4c7))
* **engine:** account for mutations through shared store branches ([585e637](https://github.com/byronwall/srcly/commit/585e6377d7673948a271f97a86f30a9baa3cea50))
* **engine:** bind an app's files through its own tsconfig under a root config ([#976](https://github.com/byronwall/srcly/issues/976)) ([40f9268](https://github.com/byronwall/srcly/commit/40f92687bc37885e9f3e76f53c299396a5dcbeb6))
* **engine:** bind state writes to their actual receiver ([172c505](https://github.com/byronwall/srcly/commit/172c505c012089a9b1e56b48305772c7e44f13d9))
* **engine:** keep awaited store values distinct from promises ([02725a7](https://github.com/byronwall/srcly/commit/02725a747c8ffe4d959b23fecd1f3c9bcaffde8d))
* **engine:** keep state files when Windows root spelling changes ([c2d0ee4](https://github.com/byronwall/srcly/commit/c2d0ee488caf028cf770efc46503c5d613e4c7b8))
* **engine:** later writes through ??=, ! and pattern lets keep the producer open ([#967](https://github.com/byronwall/srcly/issues/967)) ([a9e5465](https://github.com/byronwall/srcly/commit/a9e54651608cdbb8d895c0f62d6111715cb8fef8))
* **engine:** the Program hash covers what a fresh build reads ([#1034](https://github.com/byronwall/srcly/issues/1034)) ([576f7bd](https://github.com/byronwall/srcly/commit/576f7bdc2e369d96b6c57211e8438c83a58ddada))
* **findings:** a binding used through its default export is not never used ([#1033](https://github.com/byronwall/srcly/issues/1033)) ([aa3955c](https://github.com/byronwall/srcly/commit/aa3955cd7d1ce2e1c18e122efe901292df4cc14c))
* **findings:** a catch that only clears state and rethrows hides an unread allSettled ([#956](https://github.com/byronwall/srcly/issues/956)) ([c58028f](https://github.com/byronwall/srcly/commit/c58028ffcc0baf51437df2219a0dc4e25e2bc6da))
* **findings:** a declaration change under node_modules misses the type-checked rules' cache ([#948](https://github.com/byronwall/srcly/issues/948)) ([cac8c1f](https://github.com/byronwall/srcly/commit/cac8c1fe7069d4a201dc7fdd5f0fa3776aee9f9d))
* **findings:** a file git restore would skip or rewrite is not high confidence ([#1006](https://github.com/byronwall/srcly/issues/1006)) ([c6192e5](https://github.com/byronwall/srcly/commit/c6192e5cec13ffc7ebb8f734597f3f45b9cc601b))
* **findings:** a finding counts on every file it names, in a folder scan and in a capability's top finding ([#1002](https://github.com/byronwall/srcly/issues/1002)) ([6180717](https://github.com/byronwall/srcly/commit/618071781369da318189b30db4faeb182c3f0565))
* **findings:** a mistyped tsc code reads unknown, not a clean 0 ([#986](https://github.com/byronwall/srcly/issues/986)) ([f25aeee](https://github.com/byronwall/srcly/commit/f25aeee5b94088bcff56f5f29efd8780c3b9521f))
* **findings:** a package.json script holding // no longer crashes reachability ([#955](https://github.com/byronwall/srcly/issues/955)) ([9c1daf2](https://github.com/byronwall/srcly/commit/9c1daf2ee0ee23ce7ae967ff60f894e9a107081d))
* **findings:** an import of another file with the same module name is not a use of this one ([#1004](https://github.com/byronwall/srcly/issues/1004)) ([c776180](https://github.com/byronwall/srcly/commit/c776180889eb8488308200fbc3313e24a96b237a))
* **findings:** await-in-loop knows delegates destructured from a transaction client ([#963](https://github.com/byronwall/srcly/issues/963)) ([02c5b8c](https://github.com/byronwall/srcly/commit/02c5b8c3b0a52dc2644de524313a7620e629f0fe))
* **findings:** built-in TypeScript rules check .mts and .cts files ([#970](https://github.com/byronwall/srcly/issues/970)) ([d5d7786](https://github.com/byronwall/srcly/commit/d5d7786744fa7adfc54f0622af575c471cabb102))
* **findings:** comment-restates-code keeps facts the code lacks and reads tokens once ([#971](https://github.com/byronwall/srcly/issues/971)) ([59f51a0](https://github.com/byronwall/srcly/commit/59f51a0f0f8519e5769a546ebcc83948f02164c7))
* **findings:** copied-type-cast reads one producer per operand ([#966](https://github.com/byronwall/srcly/issues/966)) ([01ae386](https://github.com/byronwall/srcly/commit/01ae386b26a5dd880a0f88e98c22e7091b17ec6b))
* **findings:** duplicate-helper says when copies differ only in their numbers ([#984](https://github.com/byronwall/srcly/issues/984)) ([b173f53](https://github.com/byronwall/srcly/commit/b173f5354a454de556d4f000eef3d8549ce06607))
* **findings:** judge each public name of an export on its own ([#985](https://github.com/byronwall/srcly/issues/985)) ([f949c7b](https://github.com/byronwall/srcly/commit/f949c7bd4537082a3ab12bcfbc465599621ccb57))
* **findings:** name a rule's run status, never a clean 0 for a rule that did not run ([#932](https://github.com/byronwall/srcly/issues/932)) ([5d3bfb3](https://github.com/byronwall/srcly/commit/5d3bfb37a06a484049e6859881098f79f29e5e01))
* **findings:** never cache a confidence tier under an index it did not read ([#939](https://github.com/byronwall/srcly/issues/939)) ([692cb0b](https://github.com/byronwall/srcly/commit/692cb0badffaf606ebf2157ca840a7dbb89018b1))
* **findings:** rerun ESLint when a file its config imports changes ([#952](https://github.com/byronwall/srcly/issues/952)) ([eb35203](https://github.com/byronwall/srcly/commit/eb35203f32950f96eb104e66bb697c37194d574d))
* **findings:** run a nested flat ESLint config on its own folder ([#1025](https://github.com/byronwall/srcly/issues/1025)) ([42144ec](https://github.com/byronwall/srcly/commit/42144ecd89fbeeb7a3a7adc1209bcf76497c6f9b))
* **findings:** skip tsc, ESLint and ruff configs in git-ignored folders ([#965](https://github.com/byronwall/srcly/issues/965)) ([469de73](https://github.com/byronwall/srcly/commit/469de739495fe3a66fa1425de616a5e4bbaa68d7))
* **findings:** tier a hit below a nested repo against that repo's index ([#972](https://github.com/byronwall/srcly/issues/972)) ([77655c7](https://github.com/byronwall/srcly/commit/77655c76962930f1ea2be77ca44c5969f5e6c8d4))
* **findings:** untested-property-target is partial when code sits outside every tsconfig ([#977](https://github.com/byronwall/srcly/issues/977)) ([e5fed3e](https://github.com/byronwall/srcly/commit/e5fed3e4087ac28f1d333bea6f3724b922345e33))
* **fix:** fill an ignored folder the copy already holds, so generated files beside a linked venv reach the checks ([#1007](https://github.com/byronwall/srcly/issues/1007)) ([b4ebe42](https://github.com/byronwall/srcly/commit/b4ebe42c38ea52967b1f797a620b9af21028f141))
* **fix:** spell the scan root as on disk so a low-confidence note does not raise ([#962](https://github.com/byronwall/srcly/issues/962)) ([dede681](https://github.com/byronwall/srcly/commit/dede681974a177d751886364f783d579174e5566))
* **flows:** a class with no constructor of its own costs no hop ([#994](https://github.com/byronwall/srcly/issues/994)) ([3aab1f5](https://github.com/byronwall/srcly/commit/3aab1f50fcc604aa819b92f027cd666aae3eb676))
* **flows:** a constructor row names its constructor's line and shows it in the excerpt ([#995](https://github.com/byronwall/srcly/issues/995)) ([0c52e16](https://github.com/byronwall/srcly/commit/0c52e162acfbe341bfbe9122da25ac2fecbdef82))
* **flows:** a mixin's super().__init__() reaches the next class in the MRO ([#959](https://github.com/byronwall/srcly/issues/959)) ([eb86831](https://github.com/byronwall/srcly/commit/eb86831caaa5889f180b9c0590cd7aa19b59cb09))
* **flows:** a nested helper that calls itself shows a recursion row under its holder ([#993](https://github.com/byronwall/srcly/issues/993)) ([331f3c6](https://github.com/byronwall/srcly/commit/331f3c6833eee2c7bf366ca9bd640b57e154f54d))
* **flows:** export default memo(...) and an anonymous default class get Flows rows ([#997](https://github.com/byronwall/srcly/issues/997)) ([6b22d18](https://github.com/byronwall/srcly/commit/6b22d18b3621df060e794573088746fb00f521e3))
* **flows:** keep the current group when old requests finish ([cf2ec52](https://github.com/byronwall/srcly/commit/cf2ec52a587f2702621a0f6d33f49e14ddd888f1))
* **history:** a move that leaves a re-export behind keeps the file's history at its new path ([#975](https://github.com/byronwall/srcly/issues/975)) ([db58649](https://github.com/byronwall/srcly/commit/db586491097e250f016de298a2982e08a74b1f9b))
* **history:** a rewritten file counts its real edit, not every line deleted and added ([#1010](https://github.com/byronwall/srcly/issues/1010)) ([fb39ab6](https://github.com/byronwall/srcly/commit/fb39ab66b6a13d2d0fca3ca0060dd72db3af0b37))
* **history:** credit case-only renames to the spelling on disk ([f623646](https://github.com/byronwall/srcly/commit/f6236469f21aa181d3132c62384e15f6e6abd5fc))
* **history:** read renames dated before the window so an in-window edit keeps its file ([#978](https://github.com/byronwall/srcly/issues/978)) ([5b21d2a](https://github.com/byronwall/srcly/commit/5b21d2ac9cdbc278455ffc604fef7f3420c0887e))
* **hotspots:** two-line rows, one-line scope header, readable Top metric ([#1075](https://github.com/byronwall/srcly/issues/1075)) ([ed7a3bc](https://github.com/byronwall/srcly/commit/ed7a3bc4058b2455dbb904afc6dc0b24a344f9e9))
* **impact:** keep the trace when the bound uses fail ([#968](https://github.com/byronwall/srcly/issues/968)) ([7d8307f](https://github.com/byronwall/srcly/commit/7d8307f503d5438322a62e5a22ff795b931f7903))
* **impact:** list references for a file outside the TypeScript program ([#1017](https://github.com/byronwall/srcly/issues/1017)) ([f0a3855](https://github.com/byronwall/srcly/commit/f0a38556459d180457cdeb15655c3e8a3f860e4a))
* **impact:** list References for a type alias or interface, as refs does ([#957](https://github.com/byronwall/srcly/issues/957)) ([a86696c](https://github.com/byronwall/srcly/commit/a86696ce528f55587da1e09a72f1908593a5f514))
* **impact:** select a quoted type member and count T["k"] as its use ([#961](https://github.com/byronwall/srcly/issues/961)) ([7ebc09a](https://github.com/byronwall/srcly/commit/7ebc09a72d7846c4a027f39e0e6314f3781a1fbf))
* **inspector:** one row of icon actions, one-line Inside rows ([#1074](https://github.com/byronwall/srcly/issues/1074)) ([cb46c33](https://github.com/byronwall/srcly/commit/cb46c339d836404b2b6778bc9301963a9905a055))
* **mutate:** catch installs through the copy's venv links and blame the test command only when certain ([#953](https://github.com/byronwall/srcly/issues/953)) ([f6604b0](https://github.com/byronwall/srcly/commit/f6604b018ca6933b4092b481bb35972c9b62add2))
* **mutate:** every exit writes its receipt and the planned --replay records ([#934](https://github.com/byronwall/srcly/issues/934)) ([1072002](https://github.com/byronwall/srcly/commit/1072002548ef41fd6b5a14df1238238a60f4f2aa))
* **mutate:** finish cold when the warm Vitest worker cannot restart after a timeout ([#942](https://github.com/byronwall/srcly/issues/942)) ([9d1a11f](https://github.com/byronwall/srcly/commit/9d1a11fadf7259e155aa6ff75c1719e2ff8103ae))
* **mutate:** keep tool caches in the copy's own node_modules, and stop cleanly when a folder vanishes mid-copy ([#951](https://github.com/byronwall/srcly/issues/951)) ([5bc2176](https://github.com/byronwall/srcly/commit/5bc2176468b481472ba8ec257a8b7c3cd5e22f9d))
* **mutate:** kill the tests and remove the copy when srcly itself is killed ([#940](https://github.com/byronwall/srcly/issues/940)) ([8d2a803](https://github.com/byronwall/srcly/commit/8d2a803df0dabd2b067e7cf57f86faef872c92aa))
* **reachability:** a function's call to itself is no own-file use ([#1032](https://github.com/byronwall/srcly/issues/1032)) ([ceb4de7](https://github.com/byronwall/srcly/commit/ceb4de7a734dc6bb1eb2c03e8bcc5ce3f30d96da))
* **reachability:** read ssrLoadModule paths a script builds from strings ([#1031](https://github.com/byronwall/srcly/issues/1031)) ([c7a969c](https://github.com/byronwall/srcly/commit/c7a969c877842445e252e54262915e0de3d5f85e))
* **reach:** keep injected, base-href, glob-page and quoted-path scripts out of unreachable-file ([#958](https://github.com/byronwall/srcly/issues/958)) ([a32b7ff](https://github.com/byronwall/srcly/commit/a32b7ff697695d259b481cd3d9898f5dfa8286c2))
* **report:** empty files are one copies row, and the copy check is linear ([#982](https://github.com/byronwall/srcly/issues/982)) ([39334ae](https://github.com/byronwall/srcly/commit/39334aec212d30623dc251e9a90a695f4c2668cb))
* **report:** keep file links distinct from their targets ([f5058ab](https://github.com/byronwall/srcly/commit/f5058abf200ca21f5e86973142bf89c98c55af8e))
* **shape:** a moved and edited file counts its edit, not all its lines as new and deleted ([#983](https://github.com/byronwall/srcly/issues/983)) ([179d6b7](https://github.com/byronwall/srcly/commit/179d6b739c25de380498945c2b1d1a04bdc63b16))
* **shape:** an untracked file that vanishes mid-run counts as gone, not as a traceback ([#969](https://github.com/byronwall/srcly/issues/969)) ([aaf4a59](https://github.com/byronwall/srcly/commit/aaf4a5927678d1586df845d8296ce5214172e50e))
* **shape:** count the week preset back from --head, not from today ([#987](https://github.com/byronwall/srcly/issues/987)) ([cf6ef6b](https://github.com/byronwall/srcly/commit/cf6ef6bf29f63a85b71003b78f1b63fa4b64a9e9))
* **state-signals:** a test folder at the top of the scanned folder is skipped too ([#1014](https://github.com/byronwall/srcly/issues/1014)) ([444d47b](https://github.com/byronwall/srcly/commit/444d47b671218afee0f0c1e40d9aa2602670927f))
* **state:** an identical refresh keeps the viewer's marks, and a restore with an old mtime drops them ([#998](https://github.com/byronwall/srcly/issues/998)) ([f842e60](https://github.com/byronwall/srcly/commit/f842e60db2d024c8dab1fe9d6bca60ebca35d1f6))
* **state:** follow rejected waits and bind busy resets to their request ([a8c926c](https://github.com/byronwall/srcly/commit/a8c926cdc1a7f01ac3bced1ea7abcb223fc90b08))
* **tree:** give the color column's chip its own space ([#1076](https://github.com/byronwall/srcly/issues/1076)) ([38deb55](https://github.com/byronwall/srcly/commit/38deb55d9b0f7bfc8b092b99904248fbdd5c2db1))
* **treemap:** remove the Open/Zoom toolbar; ⌘-click opens a file's code ([#1073](https://github.com/byronwall/srcly/issues/1073)) ([c7c1d1c](https://github.com/byronwall/srcly/commit/c7c1d1cfae55bde4290112fe14f16f793e6d6f99))
* **treemap:** the color key stays on one line; the dots key gives way first ([#1084](https://github.com/byronwall/srcly/issues/1084)) ([8c2b54d](https://github.com/byronwall/srcly/commit/8c2b54d18fa3ffa34f779f09c987218fdf490c15))
* **web:** restore the same server and keep the selected journey ([f517809](https://github.com/byronwall/srcly/commit/f51780956da05be1df01414c0eea3c947512fcd9))


### Performance Improvements

* **findings:** find each file's export specifiers in one walk, not one per export ([#1020](https://github.com/byronwall/srcly/issues/1020)) ([66f540d](https://github.com/byronwall/srcly/commit/66f540dc76c8a50744c81e2f587158fe97afe46e))
* **findings:** read each test file once when checking which tests name a function ([#1041](https://github.com/byronwall/srcly/issues/1041)) ([5b3c480](https://github.com/byronwall/srcly/commit/5b3c480ee84534e852fe5e162b5c63635925f6e1))
* **history:** read -B only for the commits where it changes the diff ([#1018](https://github.com/byronwall/srcly/issues/1018)) ([0fa2b8d](https://github.com/byronwall/srcly/commit/0fa2b8d1d7fa352c3d3a0042227acb26e6fff788))
* **history:** read each commit's diff once, not again for the first-parent line ([#1013](https://github.com/byronwall/srcly/issues/1013)) ([087d80d](https://github.com/byronwall/srcly/commit/087d80d6e4d02f2d12b98d0d524bdc9e236dde7b))
* **hotspots:** skip the checks and Git activity when the metric reads neither ([#1035](https://github.com/byronwall/srcly/issues/1035)) ([6e4a7fe](https://github.com/byronwall/srcly/commit/6e4a7fe6386c061921edde91b582a8b69c610bf5))
* **packages:** read the GitHub workflows once per repository, not once per package ([#1000](https://github.com/byronwall/srcly/issues/1000)) ([fa42924](https://github.com/byronwall/srcly/commit/fa429247dfcaa9ae86bfe6e971a9f5d6fecb6590))
* **server:** run findings in a child process so requests stop waiting on the GIL ([#1023](https://github.com/byronwall/srcly/issues/1023)) ([d8cab40](https://github.com/byronwall/srcly/commit/d8cab401a531f5f6d57b2477dcd78e765da04357))
* **viewer:** paint the top of a large file before the rest is highlighted ([#1019](https://github.com/byronwall/srcly/issues/1019)) ([e622b6a](https://github.com/byronwall/srcly/commit/e622b6af723d8b901d9b230289626a00c47d40c9))


### Documentation

* **analysis:** say how each Lizard reader counts a closure ([#999](https://github.com/byronwall/srcly/issues/999)) ([b8bca0f](https://github.com/byronwall/srcly/commit/b8bca0f77f543e40310f5d7ad9d1c97400b97080))

## [1.26.0](https://github.com/byronwall/srcly/compare/v1.25.0...v1.26.0) (2026-12-18)


### Features

* **journeys:** path card, mark key and readable columns in All scenarios ([#930](https://github.com/byronwall/srcly/issues/930)) ([0259792](https://github.com/byronwall/srcly/commit/02597929d3fa3e4680331027a14b833b136d0af9))
* **journeys:** show a step strip under each path in All scenarios ([#929](https://github.com/byronwall/srcly/issues/929)) ([ca719a7](https://github.com/byronwall/srcly/commit/ca719a7451d0bdf1b2840f7b1dbe181524943323))


### Bug Fixes

* **impact:** count columns in UTF-16 units, as the engine does ([#926](https://github.com/byronwall/srcly/issues/926)) ([8573b9c](https://github.com/byronwall/srcly/commit/8573b9c9763c8862edd9272cdafa83e44c99c798))
* **journeys:** align path odds with their step strip and darken plain step marks ([#931](https://github.com/byronwall/srcly/issues/931)) ([8da80dc](https://github.com/byronwall/srcly/commit/8da80dcf99f6b122685bb79b7890de5dfbeb784a))

## [1.25.0](https://github.com/byronwall/srcly/compare/v1.24.0...v1.25.0) (2026-12-18)


### Features

* **capabilities:** copy a first-map drafting prompt ([#897](https://github.com/byronwall/srcly/issues/897)) ([673d191](https://github.com/byronwall/srcly/commit/673d19110503e4137d9e5263835c85d15d9df265))
* **client:** say when the server is gone or slow, and recover without a reload ([#903](https://github.com/byronwall/srcly/issues/903)) ([9508a12](https://github.com/byronwall/srcly/commit/9508a1216e56271f5d24545f4a5fc3c4b2fc8631))
* **journeys:** check steps, an observer's checkpoint that is shown but not scored ([#914](https://github.com/byronwall/srcly/issues/914)) ([3e471f6](https://github.com/byronwall/srcly/commit/3e471f6232aaf96b702201d5645ccbd10d705cfd))
* **journeys:** put the selected step's detail under its card ([#915](https://github.com/byronwall/srcly/issues/915)) ([3ea450f](https://github.com/byronwall/srcly/commit/3ea450fe594549e5a79abe92019a31f50adcb3cb))
* **journeys:** record a test result for an expectation and show it as pass, fail or stale ([#923](https://github.com/byronwall/srcly/issues/923)) ([41b7d82](https://github.com/byronwall/srcly/commit/41b7d82e5a83006b62b652e2a8cb9651e5e15fa0))
* **journeys:** size work that adds no screen, counted once across uses ([#920](https://github.com/byronwall/srcly/issues/920)) ([5a330a2](https://github.com/byronwall/srcly/commit/5a330a234ac831397ddbc07a77fa29568e707b16))
* **packages:** detect each package's formatter and advise when none is found ([#921](https://github.com/byronwall/srcly/issues/921)) ([f45874b](https://github.com/byronwall/srcly/commit/f45874b2ebf84dfe1ae9ca058ee079d183ff8eba))
* **viewer:** export marks, Exported filter and Refs column in the outline ([#913](https://github.com/byronwall/srcly/issues/913)) ([dcbb8fe](https://github.com/byronwall/srcly/commit/dcbb8fe5290110d64918a8cf1edfaa531708387f))
* **viewer:** labeled Outline trigger, Lines and CCN in the outline ([#911](https://github.com/byronwall/srcly/issues/911)) ([68831ec](https://github.com/byronwall/srcly/commit/68831ec42384bcbcbb2e03bd99aae1450a2740d6))
* **web:** fold repeated anonymous scopes in the Tree into summary rows ([#899](https://github.com/byronwall/srcly/issues/899)) ([bc85ca4](https://github.com/byronwall/srcly/commit/bc85ca4d7c54228331a63bb7653a436b962d5a3a))
* **web:** zoom and Up target in the breadcrumb, Open/Zoom chip on the selected tile ([#898](https://github.com/byronwall/srcly/issues/898)) ([97b7633](https://github.com/byronwall/srcly/commit/97b76333e6346630a4be34d1442af73c1633a64f))


### Bug Fixes

* **changes:** give each callback that explain measures its own chunk ([#907](https://github.com/byronwall/srcly/issues/907)) ([0759f50](https://github.com/byronwall/srcly/commit/0759f5035c011b832b03b4d1b311654b2f78be7b))
* **compare:** --out still prints the summary; ?compare=pr:&lt;n&gt; uses the PR's head ([#902](https://github.com/byronwall/srcly/issues/902)) ([0c8f7a0](https://github.com/byronwall/srcly/commit/0c8f7a030254a7c00d676a67e2f73b1d06e884b7))
* **compare:** a PR's base is the newest base tip its head contains ([#910](https://github.com/byronwall/srcly/issues/910)) ([15fbda0](https://github.com/byronwall/srcly/commit/15fbda0e33ba0bbfd8cb2573185a1942ace6c0b5))
* **compare:** list generated and vendored files without a verdict ([#904](https://github.com/byronwall/srcly/issues/904)) ([5e26aa1](https://github.com/byronwall/srcly/commit/5e26aa1508384d9bd2d14046b3a95466a376e49a))
* **compare:** list PRs without check status, look up a typed PR number ([#912](https://github.com/byronwall/srcly/issues/912)) ([fde3c5e](https://github.com/byronwall/srcly/commit/fde3c5ec7ab19db09bc9b73149dfa6457f94e3a9))
* **findings:** dead-nullish-fallback stops trusting values it cannot prove ([#918](https://github.com/byronwall/srcly/issues/918)) ([4a01321](https://github.com/byronwall/srcly/commit/4a01321deee00a7b35b2f2e3d73255f7cc8a9bcc))
* **findings:** keep a run with a failed tool in the cache ([#906](https://github.com/byronwall/srcly/issues/906)) ([ece81af](https://github.com/byronwall/srcly/commit/ece81af7ae33b7fc0caa35955226f9de48b5fe08))
* **findings:** run the project's own ruff under its config, and name the version ([#922](https://github.com/byronwall/srcly/issues/922)) ([a699a11](https://github.com/byronwall/srcly/commit/a699a11b7a81f68c1649fcd076fcf52dfbb5b8d0))
* **fix:** a failed write puts every file back, and a delete rechecks while held ([#900](https://github.com/byronwall/srcly/issues/900)) ([70c7d20](https://github.com/byronwall/srcly/commit/70c7d2041f1a3c92a87bb7a56bc6f63c74c16f12))
* **impact:** list the calls of a value anchor that discard their result ([#924](https://github.com/byronwall/srcly/issues/924)) ([3fd20eb](https://github.com/byronwall/srcly/commit/3fd20eb0338244fd13c86753a4ed2972e2fcf40f))
* **journeys:** a review stamp covers proposals and the code steps cite ([#916](https://github.com/byronwall/srcly/issues/916)) ([cfd9dcf](https://github.com/byronwall/srcly/commit/cfd9dcfd85b97e2454c3c1ae109fdf69eafae017))
* **journeys:** unscored paths, via typos, proposal cycles and unscored scaffolds ([#909](https://github.com/byronwall/srcly/issues/909)) ([cc53d6f](https://github.com/byronwall/srcly/commit/cc53d6fdbbaca944421835426f92b30409c524f1))
* **metrics:** name why each TypeScript data-flow metric is N/A ([#919](https://github.com/byronwall/srcly/issues/919)) ([082daad](https://github.com/byronwall/srcly/commit/082daadf29047d04fbcd8e3ab3a53203ce187a30))
* **mutate:** the copy names itself, never the checkout ([#894](https://github.com/byronwall/srcly/issues/894)) ([5a2b625](https://github.com/byronwall/srcly/commit/5a2b62594035601a516a93e1f34591e093c98692))
* **python:** count each lambda as one function ([#925](https://github.com/byronwall/srcly/issues/925)) ([99f120e](https://github.com/byronwall/srcly/commit/99f120ec26c88c2f6987d77fffce7006ff226bff))
* **viewer:** metric marks name the scope they count for ([#905](https://github.com/byronwall/srcly/issues/905)) ([23a6dd2](https://github.com/byronwall/srcly/commit/23a6dd2425194295da93d5ab5e72cded8ca69c59))
* **web:** keep Hot Spots paths and rows stable, explain empty Files in a function ([#895](https://github.com/byronwall/srcly/issues/895)) ([28d69e1](https://github.com/byronwall/srcly/commit/28d69e14fea1444f97dca16547a57808516f38d9))
* **web:** Treemap tooltip follows the pointer; Files visibility survives auto-fold views ([#896](https://github.com/byronwall/srcly/issues/896)) ([05c473d](https://github.com/byronwall/srcly/commit/05c473dea119b55b62c8441834c398ef7c92f5a2))


### Performance Improvements

* **journeys:** one map load shared by the list, the file index and the open map ([#908](https://github.com/byronwall/srcly/issues/908)) ([4f3901c](https://github.com/byronwall/srcly/commit/4f3901cf230827569f20be30307a2463fa54622a))
* **viewer:** one highlight job per outline pick, reuse the whole-file highlight ([#917](https://github.com/byronwall/srcly/issues/917)) ([6d47397](https://github.com/byronwall/srcly/commit/6d4739757587ad879fa9bf0aefdbea16eaaee4bc))

## [1.24.0](https://github.com/byronwall/srcly/compare/v1.23.1...v1.24.0) (2026-12-18)


### Features

* **capabilities:** concept footprint and measured proposals ([#859](https://github.com/byronwall/srcly/issues/859)) ([b096fe6](https://github.com/byronwall/srcly/commit/b096fe68088c261fc315b9b1feafaf8aa4ddf790))
* **journeys:** a proposal costs what it uses, and a build order ([#851](https://github.com/byronwall/srcly/issues/851)) ([5ba24fc](https://github.com/byronwall/srcly/commit/5ba24fc2f5366adc1c000e5c387ea2a6278323ce))
* **journeys:** hidden and told tags on a step, and after-launch figures on a path ([#858](https://github.com/byronwall/srcly/issues/858)) ([a1f394d](https://github.com/byronwall/srcly/commit/a1f394d4dc91c5b54cfcca2acc2a40c69adef71a))
* **journeys:** label-not-found check ([#849](https://github.com/byronwall/srcly/issues/849)) ([38f27b6](https://github.com/byronwall/srcly/commit/38f27b6212793f0e50d61ccdc98c8014a16fb566))
* **journeys:** step outcomes and code cites ([#848](https://github.com/byronwall/srcly/issues/848)) ([e2e43d2](https://github.com/byronwall/srcly/commit/e2e43d2db84efe887eaac4b2167eb243cce93037))
* **journeys:** view URL in show/check, quote-it hints in capabilities check, srcly-journeys skill ([#855](https://github.com/byronwall/srcly/issues/855)) ([d8e4902](https://github.com/byronwall/srcly/commit/d8e490225cd2fab5e55113d2a982b56f02b85fea))


### Bug Fixes

* **journeys:** gap-name is a warning, not a hint ([#850](https://github.com/byronwall/srcly/issues/850)) ([26c1114](https://github.com/byronwall/srcly/commit/26c11143be015917de34c44f32ffd5f978d0f51d))
* **mutate:** give each parallel test run one scan worker ([#860](https://github.com/byronwall/srcly/issues/860)) ([451066d](https://github.com/byronwall/srcly/commit/451066d0d3222ba22823bf4cfaadc76e86566d2f))
* **survey:** survey the base's corpus on both sides, skip when the engine is unchanged ([#857](https://github.com/byronwall/srcly/issues/857)) ([fe6803b](https://github.com/byronwall/srcly/commit/fe6803bfe22583fd492b4d4b5e82932be39fbbf7))

## [1.23.1](https://github.com/byronwall/srcly/compare/v1.23.0...v1.23.1) (2026-12-17)


### Bug Fixes

* **reachability:** cover all Next.js special files, only under app/ or src/app/ ([#843](https://github.com/byronwall/srcly/issues/843)) ([cb435c1](https://github.com/byronwall/srcly/commit/cb435c1fc43c4c3c79b09fedc534df520e69d774))
* **reachability:** treat Next.js app-router files as entries ([#833](https://github.com/byronwall/srcly/issues/833)) ([f25444c](https://github.com/byronwall/srcly/commit/f25444cc5afdbc16acc9a80a7a4800ba67099c54))

## [1.23.0](https://github.com/byronwall/srcly/compare/v1.22.1...v1.23.0) (2026-12-16)


### Features

* **journeys:** map an app's screens, scenarios and proposals ([#840](https://github.com/byronwall/srcly/issues/840)) ([4a794e5](https://github.com/byronwall/srcly/commit/4a794e564d543db69c24fc61b0f9d0a4eadca637))

## [1.22.1](https://github.com/byronwall/srcly/compare/v1.22.0...v1.22.1) (2026-12-15)


### Bug Fixes

* **changes:** net mode diffs the endpoints, not merged commits ([#830](https://github.com/byronwall/srcly/issues/830)) ([61ee8c1](https://github.com/byronwall/srcly/commit/61ee8c1225661f50c1ba8666214576838e57356a))
* **mutate:** count pytest.fail as an asserted kill ([#831](https://github.com/byronwall/srcly/issues/831)) ([514bf60](https://github.com/byronwall/srcly/commit/514bf603908f4829c0bc088ca7e196e7fdeb8137))
* **mutate:** write the receipt before the report and record the srcly commit ([#829](https://github.com/byronwall/srcly/issues/829)) ([3497a72](https://github.com/byronwall/srcly/commit/3497a72d99b878f86219f0b9424c1c5e169683b9))

## [1.22.0](https://github.com/byronwall/srcly/compare/v1.21.0...v1.22.0) (2026-12-11)


### Features

* **mutate:** run bun test as a cold runner ([#812](https://github.com/byronwall/srcly/issues/812)) ([e547495](https://github.com/byronwall/srcly/commit/e547495c6004dc05923632cc395b715e10a066b5))


### Bug Fixes

* **mutate:** --changed on a one-function diff no longer crashes the text report ([#811](https://github.com/byronwall/srcly/issues/811)) ([8f07512](https://github.com/byronwall/srcly/commit/8f075128d67c64b8c2a7d938a3d5df2c5d57637f))
* **mutate:** map every test that ran a line on Python 3.14 ([#790](https://github.com/byronwall/srcly/issues/790)) ([b79c0f0](https://github.com/byronwall/srcly/commit/b79c0f0ad5152add97c950cf1780f3e6e986b179))


### Documentation

* **mutate:** use generic examples in the mutation docs, comments and tests ([#809](https://github.com/byronwall/srcly/issues/809)) ([fcd1ef3](https://github.com/byronwall/srcly/commit/fcd1ef3b2c728e9060396b7acf23c1c99887a269))

## [1.21.0](https://github.com/byronwall/srcly/compare/v1.20.0...v1.21.0) (2026-12-11)


### Features

* **capabilities:** label a change vertical, horizontal or mixed from its area × layer cells ([#768](https://github.com/byronwall/srcly/issues/768)) ([1d6f384](https://github.com/byronwall/srcly/commit/1d6f3847c8c93b4075d56d808ce83eb8171072df))
* **capabilities:** local change-shape label and a lens picker that fits a laptop ([#788](https://github.com/byronwall/srcly/issues/788)) ([d3817d9](https://github.com/byronwall/srcly/commit/d3817d9e41ff4f698dcdc8b1f3e795dd604509e5))
* **findings:** boundary, duplicate-helper and import-cycle give the finding a person acts on ([#787](https://github.com/byronwall/srcly/issues/787)) ([242b403](https://github.com/byronwall/srcly/commit/242b403236fa9372f902d6af3f2625dca5b526e3))
* **findings:** declared import boundaries ([#775](https://github.com/byronwall/srcly/issues/775)) ([19416ad](https://github.com/byronwall/srcly/commit/19416adb3773e90d6d0b3a4c90f05bcce356502b))
* **findings:** duplicate-helper ([#776](https://github.com/byronwall/srcly/issues/776)) ([26b25d4](https://github.com/byronwall/srcly/commit/26b25d49fadfaa0fc3f61881f02a3165b5eb6592))
* **findings:** import-cycle ([#777](https://github.com/byronwall/srcly/issues/777)) ([284e972](https://github.com/byronwall/srcly/commit/284e972836473f40e122279d9231f65719239144))
* **findings:** list rule findings in report and explain; cap act-first per rule ([#786](https://github.com/byronwall/srcly/issues/786)) ([5685de4](https://github.com/byronwall/srcly/commit/5685de4af7887513cd5220dbe85b00bd312b132c))
* **mutate:** order operators by how often their survivors are real gaps ([#782](https://github.com/byronwall/srcly/issues/782)) ([7b497d1](https://github.com/byronwall/srcly/commit/7b497d1c1c09b285fe62689d85372103601b888c))
* **mutate:** run caller-written mutants with srcly's guarantees ([#779](https://github.com/byronwall/srcly/issues/779)) ([c59ae06](https://github.com/byronwall/srcly/commit/c59ae06440e73beb3e81e33a972f1f302d3cc6ec))
* **mutate:** statement and literal operators beyond conditions ([#780](https://github.com/byronwall/srcly/issues/780)) ([2f9dd90](https://github.com/byronwall/srcly/commit/2f9dd90e8e45ddaf8118680494b84da929c6da76))
* **mutate:** strong and weak kills, low-signal tags, ranked survivors ([#784](https://github.com/byronwall/srcly/issues/784)) ([4a6445c](https://github.com/byronwall/srcly/commit/4a6445c8dfd33d5f8ddbc8eaef83e21f868d2d84))


### Bug Fixes

* **findings:** a folder scan lists what the repo scan lists, plus 8 reachability and package-model fixes ([#767](https://github.com/byronwall/srcly/issues/767)) ([fc66f00](https://github.com/byronwall/srcly/commit/fc66f00b32229c1dccdb4fcf386a92aafbf910d8))
* **findings:** check a hit below a folder with no git against its own repo's index ([#735](https://github.com/byronwall/srcly/issues/735)) ([a2203f0](https://github.com/byronwall/srcly/commit/a2203f03ec2db7c40ab3942b05f24fa496c6eafe))
* **findings:** delete only files whose bytes git can restore ([#725](https://github.com/byronwall/srcly/issues/725)) ([12489ce](https://github.com/byronwall/srcly/commit/12489ce50a22b4a9a7728c8b7f30665a5e150300))
* **findings:** treat every unreachable hit as low when git cannot read the index ([#729](https://github.com/byronwall/srcly/issues/729)) ([dda17e8](https://github.com/byronwall/srcly/commit/dda17e8b16d6e2b6c3ea421e7bc0dec14a192db2))
* **fix:** keep saves made during fix --write, and the exports declaration output needs ([#764](https://github.com/byronwall/srcly/issues/764)) ([2eeea84](https://github.com/byronwall/srcly/commit/2eeea84d004d63b7cfe820af8230e84215641f75))
* **mutate:** a mutant inside a multi-line statement runs that statement's tests ([#783](https://github.com/byronwall/srcly/issues/783)) ([0325839](https://github.com/byronwall/srcly/commit/0325839b6bdc743f5ab75437c51c82694d112699))
* **mutate:** give an ignored venv by any name its own folder of links in the copy ([#734](https://github.com/byronwall/srcly/issues/734)) ([c68df85](https://github.com/byronwall/srcly/commit/c68df85b81b90e8ee62afaa482f28d724c2f6c8d))
* **mutate:** give the copy its own .venv folder so uv cannot empty the checkout's ([#726](https://github.com/byronwall/srcly/issues/726)) ([2da6f73](https://github.com/byronwall/srcly/commit/2da6f737977ff7f2a5e2f22dcc3128e68945c5f8))
* **mutate:** keep test runs out of the checkout and report only test files that ran ([#766](https://github.com/byronwall/srcly/issues/766)) ([0a9fb3c](https://github.com/byronwall/srcly/commit/0a9fb3c9086d98ccf52516c73cdd75836352fc9f))
* **mutate:** point environment paths into the checkout at the copy ([#730](https://github.com/byronwall/srcly/issues/730)) ([58d27ae](https://github.com/byronwall/srcly/commit/58d27ae0aaec75cd136026daf7bf490cc831ecf0))
* **mutate:** point leading env words of the test command at the copy ([#736](https://github.com/byronwall/srcly/issues/736)) ([6a56f04](https://github.com/byronwall/srcly/commit/6a56f04f5d9bcbca997a5d10df2ab9e2dc9a3e7b))


### Performance Improvements

* **mutate:** one warm session per diff (--changed) and a warm Vitest path as sound as cold ([#785](https://github.com/byronwall/srcly/issues/785)) ([9512a54](https://github.com/byronwall/srcly/commit/9512a54dda453eec2d99f2646a1601a46373939c))
* **mutate:** warm pytest session that runs when conftest imports the project ([#781](https://github.com/byronwall/srcly/issues/781)) ([b4b9e4a](https://github.com/byronwall/srcly/commit/b4b9e4a9b669e729bbc399484f5b019b24163747))


### Documentation

* shape the Test Atlas with a two-repo manual pilot ([#500](https://github.com/byronwall/srcly/issues/500)) ([d708743](https://github.com/byronwall/srcly/commit/d7087436114c0d7293ba49bfe149cee54eeae71d))

## [1.20.0](https://github.com/byronwall/srcly/compare/v1.19.0...v1.20.0) (2026-12-08)


### Features

* **cli:** srcly eval against stored hand labels, and srcly commands ([#701](https://github.com/byronwall/srcly/issues/701)) ([15e5018](https://github.com/byronwall/srcly/commit/15e5018da27d892a7f7ddd429c28ce140c67fc64))
* **findings:** a confidence tier per finding; fix acts only on high ([#709](https://github.com/byronwall/srcly/issues/709)) ([4686bc2](https://github.com/byronwall/srcly/commit/4686bc2c8b35a15f7478f28bf025ef8e2cca7062))
* **findings:** rank findings by stakes and print an act-first list ([#711](https://github.com/byronwall/srcly/issues/711)) ([9e8a86f](https://github.com/byronwall/srcly/commit/9e8a86f7324b285d9f674cb1f54d305ff806b39b))
* **fix:** --write verifies each fix with the package's own checks ([#708](https://github.com/byronwall/srcly/issues/708)) ([c9db0c9](https://github.com/byronwall/srcly/commit/c9db0c97ad107fadc229accc0b2dfc83d88930bf))
* **mutate:** check the checkout around each run, and pick tests through callers ([#706](https://github.com/byronwall/srcly/issues/706)) ([4b0c897](https://github.com/byronwall/srcly/commit/4b0c897412c3c13878616ed0224320343688f84d))
* **packages:** one package model; tsc skips uninstalled packages; partial totals ([#703](https://github.com/byronwall/srcly/issues/703)) ([905d676](https://github.com/byronwall/srcly/commit/905d676a27d3d79da642cd8a1ebdea7d080406f1))
* **path,impact:** answer tool tables, store actions and type fields, with a by-name fallback ([#707](https://github.com/byronwall/srcly/issues/707)) ([7efc6e5](https://github.com/byronwall/srcly/commit/7efc6e5d5e84f4fc898e0b097dca0bde1c7faf75))


### Bug Fixes

* **findings:** count files that are run, not imported, as reachable ([#705](https://github.com/byronwall/srcly/issues/705)) ([452887c](https://github.com/byronwall/srcly/commit/452887cc666d22fc3d9042bd92edb519f602b410))
* **findings:** keep a published library's API out of the export rules ([#700](https://github.com/byronwall/srcly/issues/700)) ([f56d5ff](https://github.com/byronwall/srcly/commit/f56d5ff48bf8c5fa887efe85d84f43f0fc43b315))
* **findings:** keep export on a type that declaration output needs ([#704](https://github.com/byronwall/srcly/issues/704)) ([e97f268](https://github.com/byronwall/srcly/commit/e97f26827393d5e9c25e01c04c0c8b169d655230))
* **markdown:** count real data URLs, not any "data:" text ([#697](https://github.com/byronwall/srcly/issues/697)) ([7825c4a](https://github.com/byronwall/srcly/commit/7825c4a0c55255fae3bdbd31d0062b1ea93e1875))
* **mutate:** never install through the copy's links into the checkout ([#699](https://github.com/byronwall/srcly/issues/699)) ([0163252](https://github.com/byronwall/srcly/commit/016325272cbe3d64741d4809911c7e8fd16d5259))


### Performance Improvements

* **symbols:** save the symbol index with the scan ([#710](https://github.com/byronwall/srcly/issues/710)) ([0fe48da](https://github.com/byronwall/srcly/commit/0fe48daa202010e0ab34dd787d374ffcb2cf63e4))

## [1.19.0](https://github.com/byronwall/srcly/compare/v1.18.0...v1.19.0) (2026-12-08)


### Features

* **findings:** untested-property-target names the property a pure function should keep ([#668](https://github.com/byronwall/srcly/issues/668)) ([37e3c15](https://github.com/byronwall/srcly/commit/37e3c15b5c61aa0bd36fcef8b129b092c3d27472))
* **mutate:** srcly mutate --at &lt;file&gt;:&lt;symbol&gt; -- &lt;test command&gt; ([#691](https://github.com/byronwall/srcly/issues/691)) ([55e8490](https://github.com/byronwall/srcly/commit/55e8490db4753d13fe06f7dedf4c5423460d9e52))


### Bug Fixes

* **findings:** keep names a package entry re-exports through export * ([#658](https://github.com/byronwall/srcly/issues/658)) ([005abd6](https://github.com/byronwall/srcly/commit/005abd679ec6ce14a313ab491b95131b3057799a))
* **python:** count elif and conditional expressions as CCN decision points ([#669](https://github.com/byronwall/srcly/issues/669)) ([1d8213c](https://github.com/byronwall/srcly/commit/1d8213ce49cfd9166b1b4ed8db727bbc019af99b))

## [1.18.0](https://github.com/byronwall/srcly/compare/v1.17.0...v1.18.0) (2026-12-07)


### Features

* **cli:** srcly path maps what an MCP tool reaches for a question ([#665](https://github.com/byronwall/srcly/issues/665)) ([a3c2483](https://github.com/byronwall/srcly/commit/a3c2483bce320f3952cda037deba86eec87c7bb3))
* **findings:** add comment-restates-code, a low-rank comment that repeats the next line ([#663](https://github.com/byronwall/srcly/issues/663)) ([9fb09f9](https://github.com/byronwall/srcly/commit/9fb09f9a5454f9563c32566687011992704fb19f))
* **findings:** add dead-nullish-fallback, a ?? or ?. the type checker says never runs ([#660](https://github.com/byronwall/srcly/issues/660)) ([eb9db6b](https://github.com/byronwall/srcly/commit/eb9db6b503d61315e43e8cd198b406a1db211351))
* **findings:** add parent-then-children, child rows written outside the parent's transaction ([#661](https://github.com/byronwall/srcly/issues/661)) ([b8081b8](https://github.com/byronwall/srcly/commit/b8081b8fda8d8e31ad319f3497c8457532e13c46))
* **findings:** add settled-result-ignored, an allSettled whose failures nobody reads ([#659](https://github.com/byronwall/srcly/issues/659)) ([e734e84](https://github.com/byronwall/srcly/commit/e734e841d8afa63ccf8839df37681cfcb145a116))
* **findings:** add silent-catch-effect, an empty catch around a write or outside call ([#662](https://github.com/byronwall/srcly/issues/662)) ([6621032](https://github.com/byronwall/srcly/commit/6621032210e46a794cafbd9c4ca10d9727bb9593))
* **flows:** preview merges, room for code and read from here in the flow reader ([#641](https://github.com/byronwall/srcly/issues/641)) ([fc7aa61](https://github.com/byronwall/srcly/commit/fc7aa613ad6ca73044053a6de98a698b93a145c3))
* **flows:** read one flow as one scroll in call order ([#639](https://github.com/byronwall/srcly/issues/639)) ([debb54c](https://github.com/byronwall/srcly/commit/debb54ce39ef9da596e5f08827fbd60a5262ce24))


### Bug Fixes

* **dataflow:** a call through a name that holds a function is a use of that name ([#666](https://github.com/byronwall/srcly/issues/666)) ([38db9d8](https://github.com/byronwall/srcly/commit/38db9d8257245b46a43ae8727c4a98c53fc9008b))
* **findings:** leave await-in-loop loops that are serial on purpose ([#654](https://github.com/byronwall/srcly/issues/654)) ([9d0d77f](https://github.com/byronwall/srcly/commit/9d0d77f1f556358209d91d9cc62188c0b6766e49))
* **findings:** reach browser-extension files and documented scripts ([#653](https://github.com/byronwall/srcly/issues/653)) ([257a1f5](https://github.com/byronwall/srcly/commit/257a1f50241696b73cb4b01706a41d49f1cafd1d))
* **findings:** run srcly's TS rules beside a project tsc ([#652](https://github.com/byronwall/srcly/issues/652)) ([a1d9f21](https://github.com/byronwall/srcly/commit/a1d9f218812881da17b4c05cd76fa9ecd0596132))
* **findings:** say what fix skipped, split test-only exports, add findings --summary ([#655](https://github.com/byronwall/srcly/issues/655)) ([0211568](https://github.com/byronwall/srcly/commit/0211568437593673dbd9ba0726523abf941b4959))
* **findings:** the effect rules read one promise-flow pass ([#664](https://github.com/byronwall/srcly/issues/664)) ([4d98ed0](https://github.com/byronwall/srcly/commit/4d98ed065ce25f335e0ae4a0c418f0d28b9ebf34))
* **flows:** follow default arrows, arrow fields, constructors and self-recursion ([#651](https://github.com/byronwall/srcly/issues/651)) ([f6a4c6e](https://github.com/byronwall/srcly/commit/f6a4c6e0b310a9f54a6b543723b0154d81252bc9))
* **impact:** list the references and wait longer on a large project ([#656](https://github.com/byronwall/srcly/issues/656)) ([0f251b1](https://github.com/byronwall/srcly/commit/0f251b1e0620d6234ab1f8ad390f7c3b6d5a49e1))
* **report:** keep Prisma schemas out of ranked code and merge byte-identical files ([#640](https://github.com/byronwall/srcly/issues/640)) ([9ba758c](https://github.com/byronwall/srcly/commit/9ba758cf79c7a53fb404499f7758775e49ea7589))

## [1.17.0](https://github.com/byronwall/srcly/compare/v1.16.0...v1.17.0) (2026-12-04)


### Features

* **capabilities:** count the Blast lens for a selected file ([#627](https://github.com/byronwall/srcly/issues/627)) ([84dcb9f](https://github.com/byronwall/srcly/commit/84dcb9f5cbcb18d311bd92829e11be0a5a2e6b85))
* **capabilities:** show unclaimed code in the Tests, Test gaps and With lenses ([#626](https://github.com/byronwall/srcly/issues/626)) ([8222fda](https://github.com/byronwall/srcly/commit/8222fda4bce010881b36685d37c45e5b9c2cc479))
* **flows:** Flows view, every entry's call tree as a flows × files grid ([#631](https://github.com/byronwall/srcly/issues/631)) ([5116487](https://github.com/byronwall/srcly/commit/5116487924c83c3b58407227dfcbd15aa6741688))
* **flows:** pick a file, hover cards, search, order and keys in the Flows view ([#632](https://github.com/byronwall/srcly/issues/632)) ([bae9d9f](https://github.com/byronwall/srcly/commit/bae9d9fd5ec99536eb3171aa974a191da823bf37))
* **refs:** list the capabilities touched and the tests to run ([#624](https://github.com/byronwall/srcly/issues/624)) ([9498f81](https://github.com/byronwall/srcly/commit/9498f81bdd0aac953f6396b6a3ee9f99df955bf0))


### Bug Fixes

* **flows:** craft pass on the Flows view ([#634](https://github.com/byronwall/srcly/issues/634)) ([1535ff9](https://github.com/byronwall/srcly/commit/1535ff9389681273a21f1507c90e965a92be9ada))

## [1.16.0](https://github.com/byronwall/srcly/compare/v1.15.0...v1.16.0) (2026-12-01)


### Features

* **capabilities:** a Layer lens from srcly.toml [layers] ([#603](https://github.com/byronwall/srcly/issues/603)) ([33d1271](https://github.com/byronwall/srcly/commit/33d1271038877a33531f063b3b002114faf9117a))
* **capabilities:** a parent tile shows its children before you drill in ([#526](https://github.com/byronwall/srcly/issues/526)) ([#581](https://github.com/byronwall/srcly/issues/581)) ([0e32e1d](https://github.com/byronwall/srcly/commit/0e32e1d19d67f4263f51e348710a7999e4ccfe5d))
* **capabilities:** a Test gaps 2x2 and a time window on Changes ([#605](https://github.com/byronwall/srcly/issues/605)) ([d3ae0b7](https://github.com/byronwall/srcly/commit/d3ae0b7ab43623a535332040f0cafe847fe69e0d))
* **capabilities:** an Ownership lens over a history window ([#604](https://github.com/byronwall/srcly/issues/604)) ([719839e](https://github.com/byronwall/srcly/commit/719839ee96de38abe744c3d24ccd091ef7e52e07))
* **capabilities:** capability edges from the import graph, link rings and a Links view ([#563](https://github.com/byronwall/srcly/issues/563)) ([edcf7b8](https://github.com/byronwall/srcly/commit/edcf7b8de1ede94fa0dfa843492aa846e82c9838))
* **capabilities:** claim and suggest commands that write explicit paths ([#571](https://github.com/byronwall/srcly/issues/571)) ([0fcb091](https://github.com/byronwall/srcly/commit/0fcb0915f87d9cdec6b343282cdbc9aa0c19b7cc))
* **capabilities:** CODEOWNERS entries in the history input ([#586](https://github.com/byronwall/srcly/issues/586)) ([79ebe0f](https://github.com/byronwall/srcly/commit/79ebe0f41c0b39e1c30f02b0fdc46fb672e7567e))
* **capabilities:** Color by Blast radius ([#564](https://github.com/byronwall/srcly/issues/564)) ([532f62e](https://github.com/byronwall/srcly/commit/532f62e4cc8a97a3c3cc11dbe6d28b0bafa07439))
* **capabilities:** Color by Changes with, partners of the selection from first-parent history ([#565](https://github.com/byronwall/srcly/issues/565)) ([bef4cff](https://github.com/byronwall/srcly/commit/bef4cfffaf29f6a35f7ef29b7231d8666d04cde6))
* **capabilities:** Color by Risk, the worst function and findings per 1,000 LOC ([#566](https://github.com/byronwall/srcly/issues/566)) ([ea8bcfc](https://github.com/byronwall/srcly/commit/ea8bcfce3db90f58d3bfaeeedeaae0b8e9cf4f64))
* **capabilities:** each count on the lens switch says what it counts ([#562](https://github.com/byronwall/srcly/issues/562)) ([e6bfe61](https://github.com/byronwall/srcly/commit/e6bfe61810b7c2236faa4e530829e994dd2ebabd))
* **capabilities:** each file's own description in the map, the rail and a file card ([#531](https://github.com/byronwall/srcly/issues/531)) ([#575](https://github.com/byronwall/srcly/issues/575)) ([f3c6da8](https://github.com/byronwall/srcly/commit/f3c6da83b5202d4ef4490a30f644f832dc15c0d6))
* **capabilities:** guides that walk one subsystem, checked against the map, with a picker ([#527](https://github.com/byronwall/srcly/issues/527)) ([#577](https://github.com/byronwall/srcly/issues/577)) ([5232565](https://github.com/byronwall/srcly/commit/52325655fb531423f1a5bdcf7a12c68496d075ed))
* **capabilities:** history input per file and author over a window ([#585](https://github.com/byronwall/srcly/issues/585)) ([eb8972d](https://github.com/byronwall/srcly/commit/eb8972df119b96e8f0d4259a441c8a41a816bffd))
* **capabilities:** honest code totals, a named loading state, a start without a map, and how it works ([#557](https://github.com/byronwall/srcly/issues/557)) ([5ddf9b3](https://github.com/byronwall/srcly/commit/5ddf9b366386f3595e71082092b7c7e8e5037ced))
* **capabilities:** identifier claims: declaration tiles, Assign in the inspector, claim file::name ([#529](https://github.com/byronwall/srcly/issues/529)) ([#582](https://github.com/byronwall/srcly/issues/582)) ([5284347](https://github.com/byronwall/srcly/commit/52843477d293be1bb6b29c2786fa60a3419aa34d))
* **capabilities:** Map health in the rail lists capabilities with no front door and shared code ([#567](https://github.com/byronwall/srcly/issues/567)) ([759dec2](https://github.com/byronwall/srcly/commit/759dec20b43b03735da94531d1a63550f5fbbc07))
* **capabilities:** map-quality warnings and a Next fixes list ([#572](https://github.com/byronwall/srcly/issues/572)) ([06a2089](https://github.com/byronwall/srcly/commit/06a2089aca7ff33ab764b390947dadc677452a9d))
* **capabilities:** order: keeps an authored order on the map ([#528](https://github.com/byronwall/srcly/issues/528)) ([#579](https://github.com/byronwall/srcly/issues/579)) ([e87a596](https://github.com/byronwall/srcly/commit/e87a59686575f703e63a103ebf0054e29abca56f))
* **capabilities:** scope: subtree tests that children inherit ([#570](https://github.com/byronwall/srcly/issues/570)) ([119841f](https://github.com/byronwall/srcly/commit/119841fd41d83e16bea49ee8d276a70ca5eff061))
* **capabilities:** Size by LOC, complexity, functions or files ([#530](https://github.com/byronwall/srcly/issues/530)) ([#580](https://github.com/byronwall/srcly/issues/580)) ([f04556f](https://github.com/byronwall/srcly/commit/f04556f4cce080c9336e7ec8c2c631ccba9424ad))
* **capabilities:** srcly describe and generated file summaries, marked stale when the file changes ([#533](https://github.com/byronwall/srcly/issues/533)) ([#576](https://github.com/byronwall/srcly/issues/576)) ([6431f15](https://github.com/byronwall/srcly/commit/6431f15822f0d91861c4ade2d6262bfca1541baf))
* **capabilities:** state untested with a required reason ([#569](https://github.com/byronwall/srcly/issues/569)) ([09aaad2](https://github.com/byronwall/srcly/commit/09aaad278f5bb39f61e65c02e9312b3189e75810))
* capability facts in report, explain, compare and changes ([#559](https://github.com/byronwall/srcly/issues/559)) ([9891167](https://github.com/byronwall/srcly/commit/9891167b75d8e103dfe5c48c9a40e6c8ae844119))
* **config:** srcly.toml [classes] overrides and [layers] LOC ([#584](https://github.com/byronwall/srcly/issues/584)) ([22287de](https://github.com/byronwall/srcly/commit/22287deee0861206f4192d5571b301c50146b1d4))
* **engine:** stateSignals binds through the checker; guards in other files count ([#517](https://github.com/byronwall/srcly/issues/517)) ([fa91072](https://github.com/byronwall/srcly/commit/fa91072b6c6ca5076983ceeda7a2e99cda2ab27c))
* **engine:** stateSignals finds implicit state machines (rules A, B, C) ([#516](https://github.com/byronwall/srcly/issues/516)) ([92cb637](https://github.com/byronwall/srcly/commit/92cb637dcd93da97bd8caa964f9ff25af202a76b))
* **state:** srcly state, report.md work packet, and code-viewer marks for implicit state machines ([#518](https://github.com/byronwall/srcly/issues/518)) ([e8d44b5](https://github.com/byronwall/srcly/commit/e8d44b56006f1a2042db9dea8dc2158072451088))


### Bug Fixes

* **capabilities:** untested and inherited tests read apart from No test, and a Map quality lens ([#602](https://github.com/byronwall/srcly/issues/602)) ([1d88013](https://github.com/byronwall/srcly/commit/1d88013be92fbebe9cbdf8611f5795a8f551ed60))
* **engine:** place store path writes by one key reader and caveat writes through shared objects ([#560](https://github.com/byronwall/srcly/issues/560)) ([5c8eb2a](https://github.com/byronwall/srcly/commit/5c8eb2a952dc1a237b63b5b1f945a161d078fe3b))
* four checkers report N/A or the written name instead of a wrong answer ([#521](https://github.com/byronwall/srcly/issues/521), [#522](https://github.com/byronwall/srcly/issues/522), [#523](https://github.com/byronwall/srcly/issues/523), [#525](https://github.com/byronwall/srcly/issues/525)) ([#558](https://github.com/byronwall/srcly/issues/558)) ([3a20772](https://github.com/byronwall/srcly/commit/3a2077241b67b338b0c4876cae8e24b9c701d74b))
* srcly &lt;path&gt; opens on that path; warn about a missing client and unignored output ([#552](https://github.com/byronwall/srcly/issues/552)) ([10f2774](https://github.com/byronwall/srcly/commit/10f2774a7144ac5dbb60339926bccaf9f2f0df0b))
* **state:** one index of state accesses; Rule B checks every way out; marks come from the tree's own run ([#561](https://github.com/byronwall/srcly/issues/561)) ([c78f747](https://github.com/byronwall/srcly/commit/c78f747fbc35f2f945dacf240897c7324e70dc36))


### Performance Improvements

* undo the capabilities slowdown from the Nov 30 sweep ([#607](https://github.com/byronwall/srcly/issues/607)) ([f6a23f6](https://github.com/byronwall/srcly/commit/f6a23f6664414f3bacbac40a79ee9f79d78a4743))

## [1.15.0](https://github.com/byronwall/srcly/compare/v1.14.0...v1.15.0) (2026-11-30)


### Features

* **capabilities:** capability treemap view in srcly ([#503](https://github.com/byronwall/srcly/issues/503)) ([2432577](https://github.com/byronwall/srcly/commit/24325776b7fbabc6e6e84a2f70fa57faaad0f45e))
* **capabilities:** check and size docs/capabilities area files ([#502](https://github.com/byronwall/srcly/issues/502)) ([0c8db8b](https://github.com/byronwall/srcly/commit/0c8db8b5033560452214be7e87423abb775ddccc))
* **capabilities:** Color by Changes shows how much of each capability changed since main ([#508](https://github.com/byronwall/srcly/issues/508)) ([7039368](https://github.com/byronwall/srcly/commit/7039368ada1014213217b10f526f4bd6a98a60b1))
* **capabilities:** one breadcrumb, drill into files, grouped file lists and test outlines ([#507](https://github.com/byronwall/srcly/issues/507)) ([e623b8f](https://github.com/byronwall/srcly/commit/e623b8f171a0efa23e8e9d0065739507d76a21e8))
* **capabilities:** one color per lens, counts on the switch, and a cached map ([#510](https://github.com/byronwall/srcly/issues/510)) ([c6c620d](https://github.com/byronwall/srcly/commit/c6c620d172be849bd05110fc2cf298dcfad30570))
* **capabilities:** weak tests first, hover cards and search in the capability view ([#504](https://github.com/byronwall/srcly/issues/504)) ([13b7520](https://github.com/byronwall/srcly/commit/13b752024b3bc3f06ac5dfd4833a2f4a8919d192))
* **code-view:** the code view is a place in the URL ([#514](https://github.com/byronwall/srcly/issues/514)) ([11254fc](https://github.com/byronwall/srcly/commit/11254fc1968e98b2256a3949fe5f0853274947d3))
* **scatter:** the 2×2 uses the treemap's click model and inspector ([#515](https://github.com/byronwall/srcly/issues/515)) ([46e6b19](https://github.com/byronwall/srcly/commit/46e6b1966f51bb49bd697578dc3156f120b70006))
* **treemap:** a click selects into a right inspector shared with Capabilities; double-click or ⌘-click acts ([#512](https://github.com/byronwall/srcly/issues/512)) ([46f0859](https://github.com/byronwall/srcly/commit/46f08595d9a339eca3a4d6f909127ddda07c949b))


### Bug Fixes

* **capabilities:** one click selects, ⌘-click or double-click acts, own files get tiles, and a way back to the top ([#511](https://github.com/byronwall/srcly/issues/511)) ([aff6437](https://github.com/byronwall/srcly/commit/aff64373f59e58e8c6d22a6c3c4a4bf9ec7deb95))
* **ui:** every control shows a hover, a pressed state, a whole focus ring, and the hand cursor ([#513](https://github.com/byronwall/srcly/issues/513)) ([80aa636](https://github.com/byronwall/srcly/commit/80aa63691004d21b88811e578fafd00845ddd4b1))


### Documentation

* retire the checker-bound symbol index plan ([#496](https://github.com/byronwall/srcly/issues/496)) ([77dc8cf](https://github.com/byronwall/srcly/commit/77dc8cfb6bb26f5190ea7204a3b663216a963306))
* shape the srcly capability atlas ([dd1885c](https://github.com/byronwall/srcly/commit/dd1885ce6a93974f149d4aef33d6fef867b5e99f))

## [1.14.0](https://github.com/byronwall/srcly/compare/v1.13.0...v1.14.0) (2026-11-28)


### Features

* **cli:** srcly findings lists findings by rule with a count ([#485](https://github.com/byronwall/srcly/issues/485)) ([4346716](https://github.com/byronwall/srcly/commit/4346716aeb4e8d5f489012893ed82f019e824e85))
* **cli:** srcly refs lists every declaration of a name and its callers ([#482](https://github.com/byronwall/srcly/issues/482)) ([bb5c94c](https://github.com/byronwall/srcly/commit/bb5c94ca95b7fd7d25be0b25e8c7982fd081de36))
* **findings:** copied-type-cast flags a cast onto a same-name copy of the value's type ([#490](https://github.com/byronwall/srcly/issues/490)) ([9dfcb7f](https://github.com/byronwall/srcly/commit/9dfcb7f85671ce81f73a9d8272349fa246529cbd))
* **findings:** duplicate-type flags a local copy of an exported object type ([#483](https://github.com/byronwall/srcly/issues/483)) ([62bfe6c](https://github.com/byronwall/srcly/commit/62bfe6c3f39befe10f0fb23a81056af799e4e43b))
* **symbols:** bind TypeScript references with the engine's checker ([#487](https://github.com/byronwall/srcly/issues/487)) ([d344b5f](https://github.com/byronwall/srcly/commit/d344b5f5df8a64c2b9c211cf67799ccf4e38768d))


### Bug Fixes

* **flow:** a later write the walk cannot follow keeps the first value unsure ([#481](https://github.com/byronwall/srcly/issues/481)) ([fbb499a](https://github.com/byronwall/srcly/commit/fbb499a0cedcab2d88b86c65db5b95ff0bf0dd4c))
* **flow:** a write-effect model by state keeps writes through other names from giving a sure producer ([#489](https://github.com/byronwall/srcly/issues/489)) ([73dd6d6](https://github.com/byronwall/srcly/commit/73dd6d6598c1e3576c073e763ab721c034e3c72d))
* **flow:** caveat every write spelling; stop at compound-write operands ([#478](https://github.com/byronwall/srcly/issues/478)) ([beead39](https://github.com/byronwall/srcly/commit/beead39aef77f34261e78eb41850363ccecb92ff))
* **symbols:** refs find inline type imports, re-exported imports, and split type/value names ([#486](https://github.com/byronwall/srcly/issues/486)) ([f0fd3da](https://github.com/byronwall/srcly/commit/f0fd3da8cedc3f9e37e6d9d48567f0c3c8490b86))

## [1.13.0](https://github.com/byronwall/srcly/compare/v1.12.0...v1.13.0) (2026-11-25)


### Features

* Change Lens on real history, with docs ([#411](https://github.com/byronwall/srcly/issues/411)) ([4727bd5](https://github.com/byronwall/srcly/commit/4727bd56c9dc845ba02920c27db8e12ccdff7e65))
* **changelens:** color new chunks by their complexity in the delta lens ([#416](https://github.com/byronwall/srcly/issues/416)) ([9b62ec9](https://github.com/byronwall/srcly/commit/9b62ec92c3ae84c6061b1bc69dab48dfacc699c8))
* **changelens:** read main history when the checkout is off main ([#414](https://github.com/byronwall/srcly/issues/414)) ([6e34ba6](https://github.com/byronwall/srcly/commit/6e34ba6c5c9f992803dae9827d4c8c6b4145ff88))
* **changes:** show every committed path with exact source evidence ([#457](https://github.com/byronwall/srcly/issues/457)) ([11fcf04](https://github.com/byronwall/srcly/commit/11fcf04855a1786cfb3b6aabbf443f0aeaaf22e6))
* **client:** Change Lens review panel components ([#409](https://github.com/byronwall/srcly/issues/409)) ([a88eb89](https://github.com/byronwall/srcly/commit/a88eb8922ffbe66e7993455f9ec518078fa068b8))
* **client:** Changes view with Only edits and In repo maps ([#410](https://github.com/byronwall/srcly/issues/410)) ([4ab3d69](https://github.com/byronwall/srcly/commit/4ab3d69da3bc497cb2791202d073b2a52ca89fb7))
* **cli:** srcly trace and srcly impact, data flow from the terminal ([#402](https://github.com/byronwall/srcly/issues/402)) ([42850b9](https://github.com/byronwall/srcly/commit/42850b94c57a2f63d1c6aa2bdb906183b916201a))
* **compare:** data-flow changes for each changed function ([#406](https://github.com/byronwall/srcly/issues/406)) ([9cbbf69](https://github.com/byronwall/srcly/commit/9cbbf6937bb0186d317f78df43f51c93f19e1af1))
* **dataflow:** 58 Solid patterns, router ends and model rows ([#404](https://github.com/byronwall/srcly/issues/404)) ([8800022](https://github.com/byronwall/srcly/commit/8800022f2ff3f7fa352b192e8aff087deff9e5ff))
* **dataflow:** finish M7 with relay findings, retire tsx-dataflow-integration ([#415](https://github.com/byronwall/srcly/issues/415)) ([f445fee](https://github.com/byronwall/srcly/commit/f445feeef303be3b56e2eb93ec62d251516fc917))
* **dataflow:** Python pattern catalog and five Python rules ([#403](https://github.com/byronwall/srcly/issues/403)) ([655efc0](https://github.com/byronwall/srcly/commit/655efc087d0e1f1fe3c7fd0189c49d4e00d75a3d))
* **engine:** cell rows for library state, one state per call ([#432](https://github.com/byronwall/srcly/issues/432)) ([35be83a](https://github.com/byronwall/srcly/commit/35be83a11ae1d6d7bcb33c8ef99f98caa34cfe2c))
* **engine:** constructor functions, JSON values and module lets ([#420](https://github.com/byronwall/srcly/issues/420)) ([9ae61b8](https://github.com/byronwall/srcly/commit/9ae61b85053b01dc5fbe6dd761112544a69163f4))
* **engine:** fileSignals op for data-flow metrics, findings and work packets ([#398](https://github.com/byronwall/srcly/issues/398)) ([252092b](https://github.com/byronwall/srcly/commit/252092bb44078aab0f72b5a65f4e1f11b905e1ba))
* **engine:** keyed-store rows for context, the query cache and Storage ([#435](https://github.com/byronwall/srcly/issues/435)) ([61bd57f](https://github.com/byronwall/srcly/commit/61bd57f80ee1b19ec109f6105f6d4dd92e840d86))
* **engine:** per-call contexts for closures and class fields ([#430](https://github.com/byronwall/srcly/issues/430)) ([f0a6d2b](https://github.com/byronwall/srcly/commit/f0a6d2b1c944d47690a32edbe731136bd04d49a0))
* **engine:** props cross spread, lazy, HOC and Dynamic components ([#417](https://github.com/byronwall/srcly/issues/417)) ([1779c9e](https://github.com/byronwall/srcly/commit/1779c9eca28e22409f8556e5cb052db93d5c7aa6))
* **engine:** Python scope, closures, partial and library rows ([#418](https://github.com/byronwall/srcly/issues/418)) ([40cd9a6](https://github.com/byronwall/srcly/commit/40cd9a689b167c2262e9e7627b3cfa70f7bfe463))
* **engine:** React imperative handles, external stores and class state as rows ([#477](https://github.com/byronwall/srcly/issues/477)) ([86ab42f](https://github.com/byronwall/srcly/commit/86ab42f04c32b4f0219b10b249c6f8db265f1b3d))
* **engine:** React Query select, cache and invalidate ([#423](https://github.com/byronwall/srcly/issues/423)) ([2200570](https://github.com/byronwall/srcly/commit/2200570b1ebbde68a162118bb1a9cba9a1170b40))
* **engine:** Solid submissions, resource mutate and context actions ([#424](https://github.com/byronwall/srcly/issues/424)) ([0ec51ec](https://github.com/byronwall/srcly/commit/0ec51ece3b480cb7496d0f0eb1f276cc17a61c3e))
* **engine:** type-signature hints at package calls with no row ([#436](https://github.com/byronwall/srcly/issues/436)) ([bb2eb8e](https://github.com/byronwall/srcly/commit/bb2eb8e6797cb2429e2e6f55b1cdd42e33eeec32))
* **engine:** zustand middleware, slices and store API ([#419](https://github.com/byronwall/srcly/issues/419)) ([b430beb](https://github.com/byronwall/srcly/commit/b430beb5644462a9b725f0ea2e86189f44f5725f))
* **flow:** keep the selected field question with its evidence ([#458](https://github.com/byronwall/srcly/issues/458)) ([2e0bce2](https://github.com/byronwall/srcly/commit/2e0bce2ca67a6b94a23c7621de64f8b904ce17c4))
* **flow:** name a field's producer on the trace question ([#474](https://github.com/byronwall/srcly/issues/474)) ([acad344](https://github.com/byronwall/srcly/commit/acad344f3de9e9c66940b44b321f6470be7a98d3))
* **flow:** show producer candidates with caveats instead of a proven claim ([#475](https://github.com/byronwall/srcly/issues/475)) ([d4c6129](https://github.com/byronwall/srcly/commit/d4c6129785909a0ff9a098c40e1060666d4f74d2))
* **server:** Change Lens engine, API and srcly changes ([#408](https://github.com/byronwall/srcly/issues/408)) ([0db5cec](https://github.com/byronwall/srcly/commit/0db5cec91a59c495123b7cc71979c77c43156d1a))
* **site:** redesign the landing page around srcly's own treemap ([#391](https://github.com/byronwall/srcly/issues/391)) ([744216f](https://github.com/byronwall/srcly/commit/744216f71fcbde58a419730ac3973a71f4ad776a))
* **site:** search, an interactive hero and agent files ([#392](https://github.com/byronwall/srcly/issues/392)) ([c5f1434](https://github.com/byronwall/srcly/commit/c5f1434a2c5a3a0d871116465338bab94b71b4ec))
* srcly report --dataflow, data-flow metrics and code-viewer marks ([#399](https://github.com/byronwall/srcly/issues/399)) ([f0d3384](https://github.com/byronwall/srcly/commit/f0d3384fff865016b82225e5be2c6d7e979e0812))


### Bug Fixes

* **changes:** count Git paths in the commit rail ([39de804](https://github.com/byronwall/srcly/commit/39de80404c6bacf0a798e738dc7b54de31b6d98a))
* **changes:** offer committed range for nonstructural working-tree edits ([391b923](https://github.com/byronwall/srcly/commit/391b9234be2418a161ee5fcf5b0a52c9ed37e1df))
* **changes:** open source at the selected revision ([#452](https://github.com/byronwall/srcly/issues/452)) ([61f2079](https://github.com/byronwall/srcly/commit/61f20791d20242fca1ebd9bd1cd66490fdc234fe))
* **compare:** keep the path filter in the URL ([#471](https://github.com/byronwall/srcly/issues/471)) ([ba9c38e](https://github.com/byronwall/srcly/commit/ba9c38e1da617b7666dcb6357ae55fafde74a2c4))
* **dataflow:** a hook's result holds only what its row names ([#405](https://github.com/byronwall/srcly/issues/405)) ([731517f](https://github.com/byronwall/srcly/commit/731517ff25c6a1cadd54d4da1cba234a273b85ab))
* **dataflow:** collect local callback prop sites on demand ([#456](https://github.com/byronwall/srcly/issues/456)) ([b882bc7](https://github.com/byronwall/srcly/commit/b882bc7f8b20be474dbea4d4d8fc3ebf91d4871e))
* **dataflow:** let a first backward trace finish its caller catalog ([#473](https://github.com/byronwall/srcly/issues/473)) ([90f1118](https://github.com/byronwall/srcly/commit/90f11186330fd004cf324e2f5b8c3c03206c5a3d))
* **dataflow:** wait for a function before requesting effects ([#450](https://github.com/byronwall/srcly/issues/450)) ([5c1b671](https://github.com/byronwall/srcly/commit/5c1b671355d0f4eb1d75ac25fe3660919219463c))
* **effects:** name a callee with no implementation instead of calling it Closed ([#472](https://github.com/byronwall/srcly/issues/472)) ([3581950](https://github.com/byronwall/srcly/commit/3581950ee2e48b971dfc6da1d05ea0752ee76c3b))
* **effects:** report writes through parameter aliases ([#451](https://github.com/byronwall/srcly/issues/451)) ([f0a4c51](https://github.com/byronwall/srcly/commit/f0a4c51ff5d3169a1bbee86a853fbb758eb74a3d))
* **engine:** stop four false oks in typed user code ([#427](https://github.com/byronwall/srcly/issues/427)) ([94ab4d3](https://github.com/byronwall/srcly/commit/94ab4d3083616c5fc6417b21e2a0484ad2269286))
* **findings:** explain when ESLint ignores the selected scope ([#448](https://github.com/byronwall/srcly/issues/448)) ([818ec72](https://github.com/byronwall/srcly/commit/818ec721d00a6c22a9d5c6aeaa92e622adfed9d8))
* **flow:** caveat replaced callees, component props and self-writing methods ([#476](https://github.com/byronwall/srcly/issues/476)) ([1daf504](https://github.com/byronwall/srcly/commit/1daf504d8b06b0d50697ef492c87db581ac6a285))
* **flow:** guard frontier trace actions and clear stale anchors ([#449](https://github.com/byronwall/srcly/issues/449)) ([e18d84f](https://github.com/byronwall/srcly/commit/e18d84f4f60129a29949749f0d7b1dc2a97185f4))
* **flow:** keep the ledger a view of the graph, and probe every selection ([#467](https://github.com/byronwall/srcly/issues/467)) ([6170105](https://github.com/byronwall/srcly/commit/6170105e045d60962a595f788688fae29b9e9057))
* **flow:** make the ledger and the graph agree on every expression ([#465](https://github.com/byronwall/srcly/issues/465)) ([a3a5daf](https://github.com/byronwall/srcly/commit/a3a5daf9b33af9288fbbce0027f5fbe54500e60e))
* **flow:** open ledger witnesses that live in another file ([#470](https://github.com/byronwall/srcly/issues/470)) ([399befe](https://github.com/byronwall/srcly/commit/399befef66fa35398510902a6158f969fd77d9f3))
* **flow:** project ledger proof to the public contract ([c1339d7](https://github.com/byronwall/srcly/commit/c1339d784712e0a14ce9c2001e758849879164de))
* **flow:** scope exploration context to the selected root ([#453](https://github.com/byronwall/srcly/issues/453)) ([2cad365](https://github.com/byronwall/srcly/commit/2cad365de77c9e6c9ed6eb0c0a05b9cb3c774edc))
* **flow:** switch from Symbols when tracing source ([74a4c69](https://github.com/byronwall/srcly/commit/74a4c690aa01f6eef2907e60a6a1fc2cf78c486e))
* **scan:** share tracked source visibility across views ([#455](https://github.com/byronwall/srcly/issues/455)) ([86057bf](https://github.com/byronwall/srcly/commit/86057bff1fc5806b3479ee9066c7459a7ab4e8be))
* **site:** build before Playwright starts the preview server ([#413](https://github.com/byronwall/srcly/issues/413)) ([919b881](https://github.com/byronwall/srcly/commit/919b8819bebba9f1ba42181f4fa3616bed283198))
* **survey:** keep the gate's worktree out of the temp dir, and name corpus edits ([#466](https://github.com/byronwall/srcly/issues/466)) ([d734f7d](https://github.com/byronwall/srcly/commit/d734f7dd1c2bf94ff9b8e78087898a3cfde91ba9))


### Documentation

* **agents:** add a library intake rule for the data-flow engine ([#428](https://github.com/byronwall/srcly/issues/428)) ([7bf5957](https://github.com/byronwall/srcly/commit/7bf59573890f4a6d343f8d61da7407f9ac879497))
* capture initial intent from the srcly UX review ([#447](https://github.com/byronwall/srcly/issues/447)) ([283d8bd](https://github.com/byronwall/srcly/commit/283d8bd9874411ac7a4ca6b5b0c81e22e10efec9))
* data-flow reports in the skill, site and code map ([#400](https://github.com/byronwall/srcly/issues/400)) ([e17633f](https://github.com/byronwall/srcly/commit/e17633fba9a88c940977074bdb0bb0dcdd9446fe))
* **dataflow:** retire the library models intent plan ([#439](https://github.com/byronwall/srcly/issues/439)) ([a4d2a8e](https://github.com/byronwall/srcly/commit/a4d2a8e04b4b4f1a346695c3daa56240e6a57716))
* **dataflow:** retire the robustness and JS/React/Solid intent plans ([#464](https://github.com/byronwall/srcly/issues/464)) ([7399bbe](https://github.com/byronwall/srcly/commit/7399bbef77e61dee760973bcd5641eb5a4c52f3f))
* **research:** audit library-specific code in the data-flow engine ([#421](https://github.com/byronwall/srcly/issues/421)) ([6658301](https://github.com/byronwall/srcly/commit/6658301167aee0fd92c0daa6e241805c53b5129d))
* **research:** review and revised plan for library models ([#422](https://github.com/byronwall/srcly/issues/422)) ([da98322](https://github.com/byronwall/srcly/commit/da9832215fd6cb5b6262c0201ed4ea16ae0d72bf))
* **research:** save two tsx-data-flow evaluation docs ([#396](https://github.com/byronwall/srcly/issues/396)) ([63cc7e7](https://github.com/byronwall/srcly/commit/63cc7e7292366bcc003bd62b7bd58d9a71965a04))
* shape complete change inventory and field evidence ([#454](https://github.com/byronwall/srcly/issues/454)) ([978a965](https://github.com/byronwall/srcly/commit/978a9657dc3499dd01ada6e602ded81a7728662d))
* **ux:** shape the next evidence and review slices ([37362d9](https://github.com/byronwall/srcly/commit/37362d97e9eda6b4026dc8c4b8f9303e906b981f))

## [1.12.0](https://github.com/byronwall/srcly/compare/v1.11.0...v1.12.0) (2026-11-13)


### Features

* **site:** add illustrated product tour and practical guides ([#372](https://github.com/byronwall/srcly/issues/372)) ([0bfb05b](https://github.com/byronwall/srcly/commit/0bfb05bab5bc4193c84ab816eba3ff91b689e62e))
* **site:** add public landing page and user guides ([#371](https://github.com/byronwall/srcly/issues/371)) ([c9e87be](https://github.com/byronwall/srcly/commit/c9e87be08d0e179eba1b1b6d809dc36896743e07))


### Documentation

* retire compare-ref-picker ([#376](https://github.com/byronwall/srcly/issues/376)) ([eba78b6](https://github.com/byronwall/srcly/commit/eba78b648b623c9a7a60ace865f57e7ac1f20c12))
* retire dataflow-logic-visibility ([#387](https://github.com/byronwall/srcly/issues/387)) ([3f57d8b](https://github.com/byronwall/srcly/commit/3f57d8b2f2c587b664d1c56d7c42fb9c8ccd77e9))
* retire dependency-and-treemap-quick-fixes ([#378](https://github.com/byronwall/srcly/issues/378)) ([a279af8](https://github.com/byronwall/srcly/commit/a279af858e0c8975bfb7f3cf5d3ab587bf6d9e73))
* retire dependency-graph-legibility ([#375](https://github.com/byronwall/srcly/issues/375)) ([0f14552](https://github.com/byronwall/srcly/commit/0f14552bfee6cd5e5b919d631b331ed4dc20f3d1))
* retire dependency-view ([#379](https://github.com/byronwall/srcly/issues/379)) ([8fc0387](https://github.com/byronwall/srcly/commit/8fc0387eb0eafcb617cdb5b3ac2ae46c58abac5e))
* retire git-activity ([#384](https://github.com/byronwall/srcly/issues/384)) ([5d33775](https://github.com/byronwall/srcly/commit/5d33775f8fd5ef2f613019218027b982db79b769))
* retire imported-quality-evidence ([#390](https://github.com/byronwall/srcly/issues/390)) ([c51ab7a](https://github.com/byronwall/srcly/commit/c51ab7aeb9c1c3ab50d4f4ccb11cb279c678dd46))
* retire metric-portfolio ([#383](https://github.com/byronwall/srcly/issues/383)) ([250b889](https://github.com/byronwall/srcly/commit/250b88953db1ad62d71edc6940073fdc40c52a19))
* retire metric-system-overhaul ([#381](https://github.com/byronwall/srcly/issues/381)) ([5cee33c](https://github.com/byronwall/srcly/commit/5cee33c7a6a565a8f28d925cdfb2572a04e74db0))
* retire metric-trust ([#382](https://github.com/byronwall/srcly/issues/382)) ([799be56](https://github.com/byronwall/srcly/commit/799be56106381ccd894a00d0c3db9884dc3dfb2d))
* retire pr-compare ([#380](https://github.com/byronwall/srcly/issues/380)) ([0e4cea1](https://github.com/byronwall/srcly/commit/0e4cea1a9190968044b87133c51ebcf2e6c0c779))
* retire python-dataflow ([#386](https://github.com/byronwall/srcly/issues/386)) ([b6b406c](https://github.com/byronwall/srcly/commit/b6b406c8fcf4942a65ff3af826e03e84d4d6b856))
* retire symbol-graph ([#385](https://github.com/byronwall/srcly/issues/385)) ([3d58c36](https://github.com/byronwall/srcly/commit/3d58c36dd86d9465a97ab7ae2d12506dd9f2ee50))
* retire unified-navigation ([#377](https://github.com/byronwall/srcly/issues/377)) ([c73f5b1](https://github.com/byronwall/srcly/commit/c73f5b1e0e5c01f81785ea54e11976438689aa6e))
* set true statuses for partly shipped initiatives ([#388](https://github.com/byronwall/srcly/issues/388)) ([0a1c113](https://github.com/byronwall/srcly/commit/0a1c1133f30445ccbfa11c5c1322de78d026e3f8))

## [1.11.0](https://github.com/byronwall/srcly/compare/v1.10.0...v1.11.0) (2026-11-05)


### Features

* **cli:** explain and report show what the analysis rests on; milestone 2 results ([#343](https://github.com/byronwall/srcly/issues/343)) ([0389887](https://github.com/byronwall/srcly/commit/03898873423e5a6ce26bdce77c34328c4c4bf2ca))
* **cli:** explain takes start-at values, shows branch shape and tests that name a symbol ([#345](https://github.com/byronwall/srcly/issues/345)) ([2ddf77f](https://github.com/byronwall/srcly/commit/2ddf77f30417a5a82bd005cdb761f914594194bb))
* **cli:** size-budget ratchet in srcly report and srcly check --ratchet ([#360](https://github.com/byronwall/srcly/issues/360)) ([c1bb9da](https://github.com/byronwall/srcly/commit/c1bb9da2be22729c7ecab7fa8a12ce80a148ba6c))
* **cli:** srcly fix applies safe fixes, starting with export, unreachable files and Solid cleanup ([#356](https://github.com/byronwall/srcly/issues/356)) ([3a73b99](https://github.com/byronwall/srcly/commit/3a73b9909484d4ba584e344d137cced1904bfe50))
* **findings:** await-in-loop flags awaits that run one by one in a loop ([#359](https://github.com/byronwall/srcly/issues/359)) ([dad17e0](https://github.com/byronwall/srcly/commit/dad17e0fbd35637001ca92e8a75fbbee46a347c2))
* **findings:** reachability findings from the TS import graph ([#355](https://github.com/byronwall/srcly/issues/355)) ([af2405c](https://github.com/byronwall/srcly/commit/af2405c5c56b9efc9748ead40b1dc361fa8bdb81))
* **findings:** run a project's ast-grep rule pack from .srcly/rules ([#361](https://github.com/byronwall/srcly/issues/361)) ([149b45a](https://github.com/byronwall/srcly/commit/149b45aaaa749a5e15288c4806a10cd75492d373))
* **scan:** cognitive complexity, ranked beside CCN ([#351](https://github.com/byronwall/srcly/issues/351)) ([b506861](https://github.com/byronwall/srcly/commit/b5068619aea36086f339fb6871778541d820df5b))
* **symbols:** dead and hub overlays ([#354](https://github.com/byronwall/srcly/issues/354)) ([5a8a9c3](https://github.com/byronwall/srcly/commit/5a8a9c38d486ede411339a129172bb8eadd3e35f))
* **symbols:** HTTP seam between client requests and server routes ([#358](https://github.com/byronwall/srcly/issues/358)) ([6c11522](https://github.com/byronwall/srcly/commit/6c1152280305bfa89ad707443a0d06692b92e724))
* **symbols:** path between two symbols ([#353](https://github.com/byronwall/srcly/issues/353)) ([2781c87](https://github.com/byronwall/srcly/commit/2781c8787d665a377c42e1cb28bd3e118641335d))
* **symbols:** Python extractor for the symbol index ([#349](https://github.com/byronwall/srcly/issues/349)) ([5250188](https://github.com/byronwall/srcly/commit/5250188f7fb0563efc03dd5077e6246bd2aa6183))
* **symbols:** symbol reference index and neighbourhood API ([#348](https://github.com/byronwall/srcly/issues/348)) ([4db0cd8](https://github.com/byronwall/srcly/commit/4db0cd8dfedb2c852f75121c35d7adf5f0cb8c46))
* **symbols:** Symbols mode in the graph view ([#352](https://github.com/byronwall/srcly/issues/352)) ([dfd0560](https://github.com/byronwall/srcly/commit/dfd0560a529dcdde49e2d04ec5fc554eb17f0874))


### Bug Fixes

* **cli:** explain says when a lookup is not what was asked; test leads need the module import ([#347](https://github.com/byronwall/srcly/issues/347)) ([0e4fc2b](https://github.com/byronwall/srcly/commit/0e4fc2bb161359b73933448f25aa54f10b16cc59))
* **report:** stylesheets are their own file class, counted but not ranked ([#350](https://github.com/byronwall/srcly/issues/350)) ([be7f1db](https://github.com/byronwall/srcly/commit/be7f1dbf43df3fc1da6875b6edfa23abefc7ddaa))
* **scan:** analyze JS with tree-sitter, not lizard ([#344](https://github.com/byronwall/srcly/issues/344)) ([2daab2d](https://github.com/byronwall/srcly/commit/2daab2d54d74a29aee84b3cc1700b7f2d8c19f45))

## [1.10.0](https://github.com/byronwall/srcly/compare/v1.9.0...v1.10.0) (2026-11-04)


### Features

* **cli:** scoped explain, reused analysis and code-only findings for agent audits ([#339](https://github.com/byronwall/srcly/issues/339)) ([f56791f](https://github.com/byronwall/srcly/commit/f56791fcb9167c5eb55acc1770864f36303be01f))


### Bug Fixes

* **cli:** every explain, hotspots and compare state reads as a sentence with a next step ([#341](https://github.com/byronwall/srcly/issues/341)) ([bb56f62](https://github.com/byronwall/srcly/commit/bb56f620eac43fcd645bb78c1d3949a0d9b2e9a5))
* **dataflow:** a query's data holds the fetched value, its status does not ([#336](https://github.com/byronwall/srcly/issues/336)) ([4989f0f](https://github.com/byronwall/srcly/commit/4989f0f4bf427b161cbe72081cc0277283b89f96))
* **dataflow:** a Solid store path writes its own field ([#332](https://github.com/byronwall/srcly/issues/332)) ([6f7fbb0](https://github.com/byronwall/srcly/commit/6f7fbb02848e0551ef542fcd511aa73b1dd512bd))
* **dataflow:** bind standard callback parameters by role and drop ignored returns ([#331](https://github.com/byronwall/srcly/issues/331)) ([174466d](https://github.com/byronwall/srcly/commit/174466d5154f1a5bf35f8c8b0a54087a3326eeec))
* **dataflow:** keep every relation between two boxes, and share the assumed rule with the ledger ([#337](https://github.com/byronwall/srcly/issues/337)) ([a89b0d2](https://github.com/byronwall/srcly/commit/a89b0d209be3bd2649e25a0005cf5ce531928632))
* **dataflow:** read the nearest context provider, or the default ([#333](https://github.com/byronwall/srcly/issues/333)) ([8b87dbf](https://github.com/byronwall/srcly/commit/8b87dbf2be323d37df70163f3f2d69bf0842f498))
* **dataflow:** route setters, literal and computed keys, and call/apply/bind ([#334](https://github.com/byronwall/srcly/issues/334)) ([1357b98](https://github.com/byronwall/srcly/commit/1357b9843002cfe33c1a03d91b7976f83f25e1da))
* **dataflow:** Solid For and Index hand each item to their render callback ([#335](https://github.com/byronwall/srcly/issues/335)) ([86013a2](https://github.com/byronwall/srcly/commit/86013a27c50349f47c58d8364b22769c6e9d3b78))
* keep unavailable metrics out of compare verdicts and stdout clean for agents ([#338](https://github.com/byronwall/srcly/issues/338)) ([1b056b4](https://github.com/byronwall/srcly/commit/1b056b415ce59b489d61d956978f03e2be5739ca))


### Documentation

* **dataflow:** research JavaScript React and Solid gaps ([#315](https://github.com/byronwall/srcly/issues/315)) ([705ae2f](https://github.com/byronwall/srcly/commit/705ae2fb9d5c4fd570d9646c05dba1dc61be3a6d))
* plan evidence-first agent reporting ([#311](https://github.com/byronwall/srcly/issues/311)) ([0fb7c6d](https://github.com/byronwall/srcly/commit/0fb7c6d59f9a3d965c4ff70a1a9572d4b8678896))

## [1.9.0](https://github.com/byronwall/srcly/compare/v1.8.0...v1.9.0) (2026-11-02)


### Features

* **dataflow:** analyze a loose project or one with no config, and name the null-proof limit ([#329](https://github.com/byronwall/srcly/issues/329)) ([3863309](https://github.com/byronwall/srcly/commit/3863309b3b51c90c750c16e69ebd49f9ba169694))


### Bug Fixes

* **dataflow:** a changed model row misses the result cache ([#325](https://github.com/byronwall/srcly/issues/325)) ([228a9d3](https://github.com/byronwall/srcly/commit/228a9d3e479255b26960dfbb456530abb0d9074b))
* **dataflow:** a dropped DOM query is a read, not a page write ([#324](https://github.com/byronwall/srcly/issues/324)) ([7f99cdd](https://github.com/byronwall/srcly/commit/7f99cddd7dc51285c416e743dd8e0226e7fcc7b5))
* **dataflow:** a native method's writes come from the method, not its caller ([#321](https://github.com/byronwall/srcly/issues/321)) ([8e8757f](https://github.com/byronwall/srcly/commit/8e8757f6091fcf132662f2244e78e4e3b0667ead))
* **dataflow:** a props view holds fields, in key and merge order ([#327](https://github.com/byronwall/srcly/issues/327)) ([700a7a9](https://github.com/byronwall/srcly/commit/700a7a931e7bf29adfa74a9c1e774322bfbc9e63))
* **dataflow:** a React effect has no value, and mutate is not mutateAsync ([#318](https://github.com/byronwall/srcly/issues/318)) ([8ca916e](https://github.com/byronwall/srcly/commit/8ca916e81d1b0ca41a711b9768085c0293bee76d))
* **dataflow:** give each Solid call its own kind of result ([#319](https://github.com/byronwall/srcly/issues/319)) ([94ac8d2](https://github.com/byronwall/srcly/commit/94ac8d2498c28c771e98df8b0db6b344fd892a6d))
* **dataflow:** judge each side of a trace by its own gaps ([#320](https://github.com/byronwall/srcly/issues/320)) ([b9077e0](https://github.com/byronwall/srcly/commit/b9077e0d24abda5e8fe705987dd35f21f44bf622))
* **dataflow:** keep a promise's outcomes on separate channels ([#328](https://github.com/byronwall/srcly/issues/328)) ([59820a3](https://github.com/byronwall/srcly/commit/59820a3f39d41c0f10f77ed8a90e54356202d4e0))
* **dataflow:** open a jsconfig project and its .mjs roots ([#317](https://github.com/byronwall/srcly/issues/317)) ([3633113](https://github.com/byronwall/srcly/commit/3633113fd0aa5a5c49d5199828b32a68a6cd6aec))
* **dataflow:** read createResource's overload per call, and only its fetcher's return ([#326](https://github.com/byronwall/srcly/issues/326)) ([3b5558b](https://github.com/byronwall/srcly/commit/3b5558b29e6f28ff453cec76454c4c91dcabef72))
* **dataflow:** run the reducer when a dispatch is handed down ([#322](https://github.com/byronwall/srcly/issues/322)) ([a05d424](https://github.com/byronwall/srcly/commit/a05d424b7382b29bbd9a8aecba140e86efe60603))
* **graph:** cancel camera work when a trace view unmounts ([#313](https://github.com/byronwall/srcly/issues/313)) ([f47736b](https://github.com/byronwall/srcly/commit/f47736bf0f548e3dbf4ba33cf7416a8fce38ae31))


### Performance Improvements

* **dataflow:** collect evidence on demand and defer classification ([#312](https://github.com/byronwall/srcly/issues/312)) ([4605a47](https://github.com/byronwall/srcly/commit/4605a47d5304de2cb0926e48d8ffb49d627b4a26))
* **dataflow:** remove repeated work from anchor traces ([#309](https://github.com/byronwall/srcly/issues/309)) ([e07cc51](https://github.com/byronwall/srcly/commit/e07cc510087b5c028273cad785b97ee36c6c3b35))

## [1.8.0](https://github.com/byronwall/srcly/compare/v1.7.0...v1.8.0) (2026-10-30)


### Features

* **dataflow:** trace a value through a zustand store ([#304](https://github.com/byronwall/srcly/issues/304)) ([cde9417](https://github.com/byronwall/srcly/commit/cde9417364480d5e3478dd4ae885d40db5b51d6e))


### Bug Fixes

* **dataflow:** bind a prop to its read through mergeProps and splitProps ([#296](https://github.com/byronwall/srcly/issues/296)) ([a19f19a](https://github.com/byronwall/srcly/commit/a19f19af46d391f4b4d5533ac7c29d500f2ea095))
* **dataflow:** carry a compound field write, and drop a page handler's return ([#301](https://github.com/byronwall/srcly/issues/301)) ([70e5ea1](https://github.com/byronwall/srcly/commit/70e5ea11f8ad16f9ad4e2cd6c087b7e9e55e0914))
* **dataflow:** carry a state updater's return into the state ([#285](https://github.com/byronwall/srcly/issues/285)) ([135615d](https://github.com/byronwall/srcly/commit/135615db098ffe5b8ec02d9acd660fb3098d3459))
* **dataflow:** choose the survey's TypeScript as the server does ([#293](https://github.com/byronwall/srcly/issues/293)) ([018748b](https://github.com/byronwall/srcly/commit/018748bd0086484660b6ba5256ff381b88b4ab10))
* **dataflow:** end a binding that only decides branches at the binding ([#305](https://github.com/byronwall/srcly/issues/305)) ([317dd46](https://github.com/byronwall/srcly/commit/317dd464bc840a87c22296b5758a2a50d7c166cf))
* **dataflow:** end a callback call at the module's API, and start a library-filled parameter ([#299](https://github.com/byronwall/srcly/issues/299)) ([b479466](https://github.com/byronwall/srcly/commit/b479466f6e24c6f755e95061e29ccc6d84805ef6))
* **dataflow:** end a computed object key in place, and model createSelector ([#298](https://github.com/byronwall/srcly/issues/298)) ([d7f09db](https://github.com/byronwall/srcly/commit/d7f09dbfe24e537f044056e6a1df46d63b608202))
* **dataflow:** end a value at a library function called under a local name ([#286](https://github.com/byronwall/srcly/issues/286)) ([52973a7](https://github.com/byronwall/srcly/commit/52973a781236ca49f13f57ff38b61fb3bc3bd02f))
* **dataflow:** end a value at any DOM call made for its effect ([#284](https://github.com/byronwall/srcly/issues/284)) ([dd20a02](https://github.com/byronwall/srcly/commit/dd20a02f70f2bf8c3fb85ad44fb53d2707daf2de))
* **dataflow:** end a value nothing reads at its binding, never read ([#295](https://github.com/byronwall/srcly/issues/295)) ([fa166b1](https://github.com/byronwall/srcly/commit/fa166b18e857a3be8b579537eefd14c01937255f))
* **dataflow:** end an unread exported value at its export ([#282](https://github.com/byronwall/srcly/issues/282)) ([ffbc58b](https://github.com/byronwall/srcly/commit/ffbc58b84862551ed72d36e5739a8d306e4411a5))
* **dataflow:** hand a value back through a callback the library supplied ([#300](https://github.com/byronwall/srcly/issues/300)) ([81b4f96](https://github.com/byronwall/srcly/commit/81b4f9681a04da6fdafcd1551e0cb8b639b586e4))
* **dataflow:** judge a returned call by its own function's call sites ([#287](https://github.com/byronwall/srcly/issues/287)) ([95f82ba](https://github.com/byronwall/srcly/commit/95f82baf58fe0672a7fc0c8c7699876d65bb7ccf))
* **dataflow:** keep a dropped write in a module cache its file reads back ([#297](https://github.com/byronwall/srcly/issues/297)) ([c929c5e](https://github.com/byronwall/srcly/commit/c929c5e68e4a3559f33b6ba6bada546609f5f70c))
* **dataflow:** land a backward trace at an empty {} or [] ([#288](https://github.com/byronwall/srcly/issues/288)) ([2554a2c](https://github.com/byronwall/srcly/commit/2554a2c59075a59199da7333a3b1ca5d966a8bd6))
* **dataflow:** restore the thrown-value end that [#212](https://github.com/byronwall/srcly/issues/212) reverted ([#281](https://github.com/byronwall/srcly/issues/281)) ([af17db9](https://github.com/byronwall/srcly/commit/af17db9bacfa877f916c4a887d70e9d19fdfd7f6))
* **dataflow:** run a function read straight from a context ([#302](https://github.com/byronwall/srcly/issues/302)) ([5dafa03](https://github.com/byronwall/srcly/commit/5dafa03fe7493c48c4d4e14f80ac8e566b1ae8a9))
* **dataflow:** stop counting a fetch's response body as a stop ([#283](https://github.com/byronwall/srcly/issues/283)) ([8e00cf6](https://github.com/byronwall/srcly/commit/8e00cf678e481f60c725640fe17d33b9df7d252c))
* **dataflow:** stop naming a callback prop's call a database write ([#294](https://github.com/byronwall/srcly/issues/294)) ([39e3489](https://github.com/byronwall/srcly/commit/39e34897c39cf612f70328ab0746fe3e60175c99))
* **dataflow:** widen the anchor graph's limits, and narrow them before refusing a graph ([#292](https://github.com/byronwall/srcly/issues/292)) ([b614a4f](https://github.com/byronwall/srcly/commit/b614a4fb8630b523f33394d1afd34a76e091c4c5))


### Documentation

* **dataflow:** measure everyday-pattern coverage with a pattern catalog ([#289](https://github.com/byronwall/srcly/issues/289)) ([e6ac784](https://github.com/byronwall/srcly/commit/e6ac78409878fa012538f90bb2a12258cc17cfb5))
* **dataflow:** record round 2 of the pattern-coverage work ([#306](https://github.com/byronwall/srcly/issues/306)) ([6b8f1f7](https://github.com/byronwall/srcly/commit/6b8f1f7ddf3080c7544433f1c169c6e3e0147b00))

## [1.7.0](https://github.com/byronwall/srcly/compare/v1.6.0...v1.7.0) (2026-10-29)


### Features

* **cli:** print a startup banner with version and runtime details ([#261](https://github.com/byronwall/srcly/issues/261)) ([ae325f9](https://github.com/byronwall/srcly/commit/ae325f936a8a1f7de7f4d2191651212e8145e6c5))
* **dataflow:** a discarded library call writes into a closure's, a parameter's or an element's receiver ([#262](https://github.com/byronwall/srcly/issues/262)) ([37975c5](https://github.com/byronwall/srcly/commit/37975c5d99fefac91766e55208b6ce4dcde186d4))
* **dataflow:** a receiver write lands in its field, and a void callback's push is a write ([#271](https://github.com/byronwall/srcly/issues/271)) ([ca8866e](https://github.com/byronwall/srcly/commit/ca8866e9bcaca2f5dc98a99028a4d7f0068fdb08))
* **dataflow:** a useReducer dispatch runs its reducer ([#264](https://github.com/byronwall/srcly/issues/264)) ([0a7fa67](https://github.com/byronwall/srcly/commit/0a7fa679971de5366c5ad83f60afdfb99075db95))
* **dataflow:** draw one box per symbol in an anchor trace ([#268](https://github.com/byronwall/srcly/issues/268)) ([f0e1f9f](https://github.com/byronwall/srcly/commit/f0e1f9f8cd09db4397f33da3253c93ecfa7c4faf))
* **dataflow:** emitters, timers, delegating generators and fetch reads ([#275](https://github.com/byronwall/srcly/issues/275)) ([0692ca2](https://github.com/byronwall/srcly/commit/0692ca254b135ba128bab831b37c812143c6661a))
* **dataflow:** enter constructors, getters and generators ([#266](https://github.com/byronwall/srcly/issues/266)) ([24e2c67](https://github.com/byronwall/srcly/commit/24e2c678b20ae402638335c3548f01bafa5ac3a3))
* **dataflow:** enter the function a caller hands in through a parameter or prop ([#260](https://github.com/byronwall/srcly/issues/260)) ([562d834](https://github.com/byronwall/srcly/commit/562d834e9090ed8dc821934d50972a4e8ade9d17))
* **dataflow:** fold a route's data trace by component and group route gaps ([#273](https://github.com/byronwall/srcly/issues/273)) ([fdf1414](https://github.com/byronwall/srcly/commit/fdf14143d47b6f479f0100edfcee25a76ee6eb80))
* **dataflow:** link each function to what it calls, reads and writes ([#279](https://github.com/byronwall/srcly/issues/279)) ([fbe36c0](https://github.com/byronwall/srcly/commit/fbe36c07d39d32767d0acfeaf124e6519f903d84))
* **dataflow:** name each function's role in a data-flow trace ([#274](https://github.com/byronwall/srcly/issues/274)) ([1fdabd3](https://github.com/byronwall/srcly/commit/1fdabd300f0c07212d41801d8130bd1499a89aa3))
* **dataflow:** name traces that land through an assumed library step `assumed` ([#210](https://github.com/byronwall/srcly/issues/210)) ([9cb0931](https://github.com/byronwall/srcly/commit/9cb0931490dfddbef2b2d2102b24d4720c08821e))
* **dataflow:** name what happens along an edge and draw state as state ([#272](https://github.com/byronwall/srcly/issues/272)) ([15b2c8e](https://github.com/byronwall/srcly/commit/15b2c8e7bf5bd3626acd2d6440621bc66b6e7c24))
* **dataflow:** open a symbol view on its main path and grow it by depth ([#278](https://github.com/byronwall/srcly/issues/278)) ([ac1047a](https://github.com/byronwall/srcly/commit/ac1047ac78fd6d7730e74e7a556cdc1f70aa8da3))
* **dataflow:** read TypeScript origins and terminals from library model rows ([#211](https://github.com/byronwall/srcly/issues/211)) ([75226dd](https://github.com/byronwall/srcly/commit/75226dd60a5d1afe2354cb315a46ef1b88442e29))
* **dataflow:** setters and context methods as handlers, paired both ways ([#270](https://github.com/byronwall/srcly/issues/270)) ([29bb55c](https://github.com/byronwall/srcly/commit/29bb55c31574571c22070111a160241ca1bb58c8))


### Bug Fixes

* **dataflow:** a namespace import's read reaches the export it names ([#263](https://github.com/byronwall/srcly/issues/263)) ([0181b45](https://github.com/byronwall/srcly/commit/0181b4568f61462eedb0c07302f897f49c41ef98))
* **dataflow:** a Show or Match when decides a branch, not a DOM attribute ([#257](https://github.com/byronwall/srcly/issues/257)) ([054e0b2](https://github.com/byronwall/srcly/commit/054e0b21532303861ed55aab09dc0b537bfda456))
* **dataflow:** an action's return reaches its call sites, not its useAction ([#258](https://github.com/byronwall/srcly/issues/258)) ([432a0ca](https://github.com/byronwall/srcly/commit/432a0ca6ade3fc992942c068b0ce30139e2516ca))
* **dataflow:** prove nothing from a call's being imported ([#213](https://github.com/byronwall/srcly/issues/213)) ([5529a4c](https://github.com/byronwall/srcly/commit/5529a4c116d7913ed1b5f1a62cdce6ca9305585d))


### Documentation

* **dataflow:** plan showing logic, not only components, in TS/TSX data flow ([#265](https://github.com/byronwall/srcly/issues/265)) ([c52e995](https://github.com/byronwall/srcly/commit/c52e995040802ab1a039a81dbf2d4e345d33daac))

## [1.6.0](https://github.com/byronwall/srcly/compare/v1.5.0...v1.6.0) (2026-10-28)


### Features

* **dataflow:** file and folder anchors for Python ([#231](https://github.com/byronwall/srcly/issues/231)) ([da2d8e8](https://github.com/byronwall/srcly/commit/da2d8e83fa6af53e154705da35933b083b7ed8c8))
* **dataflow:** fold a large trace into one box per function ([#224](https://github.com/byronwall/srcly/issues/224)) ([edaa1ec](https://github.com/byronwall/srcly/commit/edaa1ec7f28a629f2ed4b6c35bed16e0019003b7))
* **dataflow:** one direction control in anchor mode ([#228](https://github.com/byronwall/srcly/issues/228)) ([91bb444](https://github.com/byronwall/srcly/commit/91bb444e1674e7da5499201858157e4cc63e8802))
* **dataflow:** open a page route on its data, with its render tree one click away ([#252](https://github.com/byronwall/srcly/issues/252)) ([f370d05](https://github.com/byronwall/srcly/commit/f370d057202985bc0ec0c34cda60f2ab37ba83fd))
* **dataflow:** point a TypeScript root to the Python apps inside it ([#218](https://github.com/byronwall/srcly/issues/218)) ([e18f0fe](https://github.com/byronwall/srcly/commit/e18f0fe09a694c7278c31c81c9c929a659c35ab1))
* **dataflow:** trace from a selected box in one click ([#225](https://github.com/byronwall/srcly/issues/225)) ([eb831cb](https://github.com/byronwall/srcly/commit/eb831cb8699bd999567fafa981a4e02cc56d1cb9))
* **dataflow:** trace values into Celery tasks ([#233](https://github.com/byronwall/srcly/issues/233)) ([b47efb8](https://github.com/byronwall/srcly/commit/b47efb89d248978765c5da045e161ee09be6fff9))


### Bug Fixes

* **dataflow:** a Python trace through unmodelled library code is not ok ([#223](https://github.com/byronwall/srcly/issues/223)) ([079fc86](https://github.com/byronwall/srcly/commit/079fc865772ba01ba99bb786ca19157cf3442cf6))
* **dataflow:** bind a JSX spread to the component's props, and see through memo ([#240](https://github.com/byronwall/srcly/issues/240)) ([0ae3bfc](https://github.com/byronwall/srcly/commit/0ae3bfc565f9655b265be82a5e09d6570df47933))
* **dataflow:** bind Match and any when to its callback child ([#236](https://github.com/byronwall/srcly/issues/236)) ([6eef49e](https://github.com/byronwall/srcly/commit/6eef49e29afc12747f8fb439ae430d39f1be716c))
* **dataflow:** bind wrapped and dynamic components, and data hooks' options ([#250](https://github.com/byronwall/srcly/issues/250)) ([6d4b18d](https://github.com/byronwall/srcly/commit/6d4b18de3d17be56ef37d444a20ad2c7ed8b7b8a))
* **dataflow:** call through query, action, useAction and other function wrappers ([#239](https://github.com/byronwall/srcly/issues/239)) ([ab4da02](https://github.com/byronwall/srcly/commit/ab4da02022f02f874b53a48d7a4141f1b7c61bd9))
* **dataflow:** carry a value kept in a member to wherever the member is read ([#247](https://github.com/byronwall/srcly/issues/247)) ([a7c719b](https://github.com/byronwall/srcly/commit/a7c719b52182e5e6652ce0a65067a13a912b1284))
* **dataflow:** carry a value out of a closure through the closure's own calls ([#249](https://github.com/byronwall/srcly/issues/249)) ([4ea93cd](https://github.com/byronwall/srcly/commit/4ea93cd10d761bd760ef2c22cf7031f2e14d8e06))
* **dataflow:** carry a value through a field assignment to the field's reads ([#244](https://github.com/byronwall/srcly/issues/244)) ([fc26126](https://github.com/byronwall/srcly/commit/fc2612669ee9e1a1e91372d0c01ade57e3a92e72))
* **dataflow:** carry an awaited call's value through the await ([#237](https://github.com/byronwall/srcly/issues/237)) ([7fcaa78](https://github.com/byronwall/srcly/commit/7fcaa78897e4a0797fadebeccccca3024c1f44f7))
* **dataflow:** end a Python trace at a SQLAlchemy session write ([#222](https://github.com/byronwall/srcly/issues/222)) ([7ff22b3](https://github.com/byronwall/srcly/commit/7ff22b390646fbe79eb1a3e436c249f50ea3b952))
* **dataflow:** find Python routes on router subclasses and nested mounts ([#221](https://github.com/byronwall/srcly/issues/221)) ([d87721f](https://github.com/byronwall/srcly/commit/d87721fd61aab862355910a0c0be68d3249693a3))
* **dataflow:** hand a resource's source value to its fetcher ([#243](https://github.com/byronwall/srcly/issues/243)) ([a087f67](https://github.com/byronwall/srcly/commit/a087f67912f515aa73801ad9cdddb4654909ea87))
* **dataflow:** let a Python app's first build finish ([#219](https://github.com/byronwall/srcly/issues/219)) ([5a34ea6](https://github.com/byronwall/srcly/commit/5a34ea6e25070556ae440c76bac6e2eca03a9e2f))
* **dataflow:** model the standard library instead of assuming it ([#246](https://github.com/byronwall/srcly/issues/246)) ([f458bc9](https://github.com/byronwall/srcly/commit/f458bc9606e9b4e8b037fa5e6daa41fd15901fa8))
* **dataflow:** model what Solid, React and router calls do with values ([#245](https://github.com/byronwall/srcly/issues/245)) ([1d63c2a](https://github.com/byronwall/srcly/commit/1d63c2a0750ad0253b23538e5dee074f5e10d478))
* **dataflow:** name an inline function's frame by where it is written ([#253](https://github.com/byronwall/srcly/issues/253)) ([4a16097](https://github.com/byronwall/srcly/commit/4a16097b659b9df6d9b4dc937e9d69c151457a2c))
* **dataflow:** name database reads and writes, Prisma's first ([#238](https://github.com/byronwall/srcly/issues/238)) ([fe53ff6](https://github.com/byronwall/srcly/commit/fe53ff6e55565f49eac05b672d90eba80bfdee87))
* **dataflow:** name what the browser holds where the program reads or writes it ([#248](https://github.com/byronwall/srcly/issues/248)) ([59d9bf4](https://github.com/byronwall/srcly/commit/59d9bf41e722e7d1e2af1fb8218a7dea2f5e6ab1))
* **dataflow:** never call the standard library "outside the program" ([#254](https://github.com/byronwall/srcly/issues/254)) ([99ea47b](https://github.com/byronwall/srcly/commit/99ea47b18486fc28361d7daacd5d9b30143c6974))
* **dataflow:** start a page's input at the router's URL reads ([#242](https://github.com/byronwall/srcly/issues/242)) ([768686d](https://github.com/byronwall/srcly/commit/768686d9e671cafdb399fb25620f0b1b34ce72bf))
* **dataflow:** start a value at the DOM event its element's handler receives ([#241](https://github.com/byronwall/srcly/issues/241)) ([35ed109](https://github.com/byronwall/srcly/commit/35ed10939354beb0ff5fc839371988605665553a))
* **dataflow:** use value words and no 404s on a Python root ([#220](https://github.com/byronwall/srcly/issues/220)) ([88296c3](https://github.com/byronwall/srcly/commit/88296c374bbc16fdbce6688dc3f1ddec65899d34))
* **dataflow:** walk a component's own state when it is anchored by name ([#251](https://github.com/byronwall/srcly/issues/251)) ([af90ead](https://github.com/byronwall/srcly/commit/af90ead4163c405b871f0ac21093dd764a7e17cc))
* **dataflow:** walk a function anchor's body, so its stops make it partial ([#227](https://github.com/byronwall/srcly/issues/227)) ([1392027](https://github.com/byronwall/srcly/commit/1392027da174333d95ae66cde5ca17fea5c88c75))
* **dataflow:** walk into closures, and stop honestly at a callback's return ([#232](https://github.com/byronwall/srcly/issues/232)) ([4307f7e](https://github.com/byronwall/srcly/commit/4307f7e735d5bd7710b0b76a24d5233a830c9e72))


### Documentation

* move the data-flow backlog into an in-repo Product Grid ([#215](https://github.com/byronwall/srcly/issues/215)) ([78a841e](https://github.com/byronwall/srcly/commit/78a841ea832fcba859e1f39bd6ccf224ad877019))
* Python data-flow audit, round 6 ([#235](https://github.com/byronwall/srcly/issues/235)) ([d3f1b43](https://github.com/byronwall/srcly/commit/d3f1b4368b237224bab6cb29f61f848244dfc523))
* Python data-flow audit, rounds 4 and 5 ([#230](https://github.com/byronwall/srcly/issues/230)) ([287be40](https://github.com/byronwall/srcly/commit/287be40605dd64351a4c798a31a13e8f3232d1ad))
* Python data-flow usability audit, three rounds ([#217](https://github.com/byronwall/srcly/issues/217)) ([db9dc98](https://github.com/byronwall/srcly/commit/db9dc980e3da8375410819be61fe409f70891174))
* TSX data-flow audit on visual-notes, round 1, the gap sweep and round 2 ([#255](https://github.com/byronwall/srcly/issues/255)) ([ee8a771](https://github.com/byronwall/srcly/commit/ee8a771ce94fb59573492445d0f5fa2411ad83c8))

## [1.5.0](https://github.com/byronwall/srcly/compare/v1.4.1...v1.5.0) (2026-10-26)


### Features

* **client:** add a 2x screenshot script with a scan-ready signal, and per-worktree e2e ports ([#194](https://github.com/byronwall/srcly/issues/194)) ([15a90d9](https://github.com/byronwall/srcly/commit/15a90d94280efd595bfee9f0b8331182eb3ef1d7))
* **dataflow:** fold the file tree in Data flow on a narrow window ([#156](https://github.com/byronwall/srcly/issues/156)) ([05fdaf0](https://github.com/byronwall/srcly/commit/05fdaf0ae3dd571e75c6864ca117295f628dae12))
* **dataflow:** give Python classes a data flow through fields and annotations ([#172](https://github.com/byronwall/srcly/issues/172)) ([9f64fbe](https://github.com/byronwall/srcly/commit/9f64fbe02bde4a7776cf626ed6a24ab24d87e9c6))
* **dataflow:** give Python ORM models fields declared by assigned field instances ([#189](https://github.com/byronwall/srcly/issues/189)) ([2d2549a](https://github.com/byronwall/srcly/commit/2d2549a07f787c9d5795f33f6fc7a617150c58ba))
* **dataflow:** label a frontier box by why the trace stops ([#158](https://github.com/byronwall/srcly/issues/158)) ([6f8f6c7](https://github.com/byronwall/srcly/commit/6f8f6c7b931df6fb524e869f0f25fe33ba37bb5c))
* **dataflow:** load library models as data rows, and read transforms from kind traits ([#206](https://github.com/byronwall/srcly/issues/206)) ([2235466](https://github.com/byronwall/srcly/commit/2235466004ec21a9b2c706ae0e50f5ab09de6da6))
* **dataflow:** move key hints into the legend and drop build numbers from the status bar ([#157](https://github.com/byronwall/srcly/issues/157)) ([334095f](https://github.com/byronwall/srcly/commit/334095fe1980577aa39dfc14cc4c22944dae728e))
* **dataflow:** pair Python calls by invocation ([#166](https://github.com/byronwall/srcly/issues/166)) ([a49673a](https://github.com/byronwall/srcly/commit/a49673a55730c4a50ddb71e55467a1a1c3a00f6d))
* **dataflow:** say what each side of an anchor trace holds and where it stops ([#152](https://github.com/byronwall/srcly/issues/152)) ([541da09](https://github.com/byronwall/srcly/commit/541da090edd63fe3b97ce135eee71ce53d43c3c5))
* **dataflow:** say why nothing is drawn and offer to try again ([#160](https://github.com/byronwall/srcly/issues/160)) ([3c1a26d](https://github.com/byronwall/srcly/commit/3c1a26d4e6eeea919fa2683c49e617ae74b39fc8))


### Bug Fixes

* **dataflow:** anchor a default-exported function by its own name ([#178](https://github.com/byronwall/srcly/issues/178)) ([5ac5302](https://github.com/byronwall/srcly/commit/5ac5302691ebf6649f10bf505e12f15763d7ed19))
* **dataflow:** anchor any Python def or class by name ([#164](https://github.com/byronwall/srcly/issues/164)) ([6b76d50](https://github.com/byronwall/srcly/commit/6b76d5003a38f8369565288b233ce3f6217f1dcf))
* **dataflow:** apply external-code and branch-test ends to Python ([#177](https://github.com/byronwall/srcly/issues/177)) ([ad3a40c](https://github.com/byronwall/srcly/commit/ad3a40ce48127c2c6c8d7038a8b9f2c47a241881))
* **dataflow:** begin and end Python values where the code does ([#199](https://github.com/byronwall/srcly/issues/199)) ([718bed7](https://github.com/byronwall/srcly/commit/718bed725682ee55fb74027af25c9bb4024c4b28))
* **dataflow:** bind destructured and optional props, and walk a classified call as the call ([#186](https://github.com/byronwall/srcly/issues/186)) ([f1f6065](https://github.com/byronwall/srcly/commit/f1f6065429cb4ad465dbe6c12e16fa7af3b1d444))
* **dataflow:** bind prop reads inside closures and string-literal props to the caller ([#159](https://github.com/byronwall/srcly/issues/159)) ([8d4dfbf](https://github.com/byronwall/srcly/commit/8d4dfbfe2b00eaa373bac2104aad692c4476c637))
* **dataflow:** call a trace ok only when no step assumes what library code does ([#183](https://github.com/byronwall/srcly/issues/183)) ([ded4051](https://github.com/byronwall/srcly/commit/ded40514f938ea0033d1ef8b6d5c598957ab2289))
* **dataflow:** carry a reactive state pair's setter value to its getter's reads ([#182](https://github.com/byronwall/srcly/issues/182)) ([3fc3e1c](https://github.com/byronwall/srcly/commit/3fc3e1c767ded881bbc9b770265fae08cbdbbe0e))
* **dataflow:** carry values past four kinds of dead end ([#167](https://github.com/byronwall/srcly/issues/167)) ([9827ab3](https://github.com/byronwall/srcly/commit/9827ab30d7a6688c95289a5b40f28a8b2bee000c))
* **dataflow:** end a thrown value at the throw ([#207](https://github.com/byronwall/srcly/issues/207)) ([52a7cbd](https://github.com/byronwall/srcly/commit/52a7cbd9c448a2157f7ea04898dbeb1ab8385e98))
* **dataflow:** enter a first-party method through this ([#176](https://github.com/byronwall/srcly/issues/176)) ([7d57bfd](https://github.com/byronwall/srcly/commit/7d57bfdf0fcdb542be982c7173876b8f661b28b5))
* **dataflow:** enter a Python function a framework decorator registers ([#185](https://github.com/byronwall/srcly/issues/185)) ([1ce1516](https://github.com/byronwall/srcly/commit/1ce1516976334757c966593ed16c13f3c9e4e6ae))
* **dataflow:** fill a FastAPI dependency parameter from its function, and enter a function handed to outside code ([#204](https://github.com/byronwall/srcly/issues/204)) ([9089869](https://github.com/byronwall/srcly/commit/9089869dafecc7af7073d19592f6b13fff30a83d))
* **dataflow:** fold a class's annotated uses by file ([#208](https://github.com/byronwall/srcly/issues/208)) ([df4d71c](https://github.com/byronwall/srcly/commit/df4d71c75408a6c2fb3833aac92d3e5c8d8a8979))
* **dataflow:** give each side of an anchor trace only its own end ([#155](https://github.com/byronwall/srcly/issues/155)) ([7c3e535](https://github.com/byronwall/srcly/commit/7c3e53583ab2aa1d0480f79e4e1f59a36a0cf1ec))
* **dataflow:** hand a library call's receiver to the function it is given ([#184](https://github.com/byronwall/srcly/issues/184)) ([b93bde7](https://github.com/byronwall/srcly/commit/b93bde711a2d37fb8b423621916dda398bf2f0d2))
* **dataflow:** keep a discarded library call's arguments in a receiver its function declares ([#175](https://github.com/byronwall/srcly/issues/175)) ([727bcf1](https://github.com/byronwall/srcly/commit/727bcf143072329e884d5e8e5b54292c3504f3db))
* **dataflow:** know a library call by its import's module and export name ([#209](https://github.com/byronwall/srcly/issues/209)) ([59ba4ec](https://github.com/byronwall/srcly/commit/59ba4ec40bcaa58525211eb0b6f3877b5b3e5c5a))
* **dataflow:** land a function's field reads through its argument, not one by one ([#163](https://github.com/byronwall/srcly/issues/163)) ([24f0475](https://github.com/byronwall/srcly/commit/24f04752915d567ba3b31d5731b35f658940215f))
* **dataflow:** let a read see every assignment that can reach it ([#173](https://github.com/byronwall/srcly/issues/173)) ([2568bc7](https://github.com/byronwall/srcly/commit/2568bc721ecd1855fcc70120909dcf9ab9cb3539))
* **dataflow:** name a budget-exhausted omission when a route slice hits its limit ([#161](https://github.com/byronwall/srcly/issues/161)) ([4068e12](https://github.com/byronwall/srcly/commit/4068e12fd879c9b46fec59bfda31ab43fcea77b0))
* **dataflow:** name where every partial trace stops ([#169](https://github.com/byronwall/srcly/issues/169)) ([798cdf6](https://github.com/byronwall/srcly/commit/798cdf697a6cb6243c95720ea3c474f276f82bb2))
* **dataflow:** pack array elements and spreads, and bind for…of to each element ([#174](https://github.com/byronwall/srcly/issues/174)) ([931dd3d](https://github.com/byronwall/srcly/commit/931dd3d12b7ab55afcca8c81084c680b07557c66))
* **dataflow:** pair a call with the one function its value is, through objects, bindings and aliases ([#198](https://github.com/byronwall/srcly/issues/198)) ([ecd5d7b](https://github.com/byronwall/srcly/commit/ecd5d7b7ea1791cbc5fb24b6999feb42ed708e76))
* **dataflow:** read a computed key as a partial read of its receiver ([#171](https://github.com/byronwall/srcly/issues/171)) ([138966e](https://github.com/byronwall/srcly/commit/138966e8a8c431efe6530e80302fc02fb49ed096))
* **dataflow:** read a state pair's factory and getter calls as framework-modelled, not assumed ([#188](https://github.com/byronwall/srcly/issues/188)) ([9ce06f9](https://github.com/byronwall/srcly/commit/9ce06f913ce45d6f128372262923e6fd66e975c8))
* **dataflow:** render a factory or alias component at the JSX tag that names it ([#180](https://github.com/byronwall/srcly/issues/180)) ([d53201c](https://github.com/byronwall/srcly/commit/d53201c184e07e605d47f2d53d66ac446d680aaa))
* **dataflow:** spend a trace's size limits only on fields it reads and places it draws ([#197](https://github.com/byronwall/srcly/issues/197)) ([7e902d2](https://github.com/byronwall/srcly/commit/7e902d2ae53ce8e1de64ae6ca53410afe90ae78b))
* **dataflow:** spend slices on value relations only, at limits and budgets sized to real code ([#168](https://github.com/byronwall/srcly/issues/168)) ([bae653d](https://github.com/byronwall/srcly/commit/bae653d293790a0f9acb639a62c002460ca2557d))
* **dataflow:** start a Python request at the request and end its response at the return ([#181](https://github.com/byronwall/srcly/issues/181)) ([ec59c8c](https://github.com/byronwall/srcly/commit/ec59c8c1dd36ed141272b1ccdef496f0c25e06b2))
* **dataflow:** stop four false ends the fixture annotations surfaced ([#202](https://github.com/byronwall/srcly/issues/202)) ([bd6da4c](https://github.com/byronwall/srcly/commit/bd6da4c436b8061fd27568c6eb69257f2d5c1ca2))
* **dataflow:** stop the engine holding a second Program and bound what it keeps ([#165](https://github.com/byronwall/srcly/issues/165)) ([0daf01e](https://github.com/byronwall/srcly/commit/0daf01e89eb8dce2f13436326652f55eb673899a))
* **dataflow:** trace a declaration's own params and returns, and name each frontier ([#151](https://github.com/byronwall/srcly/issues/151)) ([58198e9](https://github.com/byronwall/srcly/commit/58198e95365c4a975e955e48ad523ae97f86687b))
* **dataflow:** trust the slice's call pairing instead of R7 at every helper ([#170](https://github.com/byronwall/srcly/issues/170)) ([18eaccf](https://github.com/byronwall/srcly/commit/18eaccf0c67ed1d4363f0c3fed22e56dc185b215))


### Performance Improvements

* **dataflow:** let the checker truncate the type text facts carry ([#193](https://github.com/byronwall/srcly/issues/193)) ([0db70a4](https://github.com/byronwall/srcly/commit/0db70a4e12e53e3cb459b2e5761562457d24ee65))
* shrink the analysis tree payload ~95x on the wire ([#179](https://github.com/byronwall/srcly/issues/179)) ([1be355b](https://github.com/byronwall/srcly/commit/1be355b1702b43122254d4f046ed8a8d0e4c68a6))


### Documentation

* **dataflow:** plan library models as data rows shared by both collectors ([#203](https://github.com/byronwall/srcly/issues/203)) ([add067c](https://github.com/byronwall/srcly/commit/add067c991fc5f104d23900667b053caebd9ee6e))

## [1.4.1](https://github.com/byronwall/srcly/compare/v1.4.0...v1.4.1) (2026-10-25)


### Bug Fixes

* **dataflow:** bundle the data-flow engine into the wheel ([#149](https://github.com/byronwall/srcly/issues/149)) ([64afd44](https://github.com/byronwall/srcly/commit/64afd445b45e9d613dfb74fd6547e16e48bb1529))

## [1.4.0](https://github.com/byronwall/srcly/compare/v1.3.0...v1.4.0) (2026-10-25)


### Features

* **dataflow:** a Recent menu of the anchors and routes traced in this tab ([#138](https://github.com/byronwall/srcly/issues/138)) ([f4f7b6c](https://github.com/byronwall/srcly/commit/f4f7b6cff4e457d2398cea0fdb9a6153e7684aa3))
* **dataflow:** an edit under an open graph shows Source changed, and Refresh rebuilds ([#127](https://github.com/byronwall/srcly/issues/127)) ([2c9012e](https://github.com/byronwall/srcly/commit/2c9012e83d9481a5e3222f30e44f9677b76edb0a))
* **dataflow:** anchor mode traces a value from the code viewer, backward or forward ([#116](https://github.com/byronwall/srcly/issues/116)) ([38ee44b](https://github.com/byronwall/srcly/commit/38ee44b233dcd7cd4a2ff4337134bb739c2c26d2))
* **dataflow:** draw the route's backbone first, before the program-wide evidence ([#130](https://github.com/byronwall/srcly/issues/130)) ([35ecea6](https://github.com/byronwall/srcly/commit/35ecea61e090978e8309afbcf0940cdb7363f799))
* **dataflow:** explain a lit edge, step by step, in the inspector ([#136](https://github.com/byronwall/srcly/issues/136)) ([3260ec7](https://github.com/byronwall/srcly/commit/3260ec70c0531b0a4c70090736ccad80a5169e7a))
* **dataflow:** file and folder anchors, one box per export, traced on demand ([#139](https://github.com/byronwall/srcly/issues/139)) ([28c4d14](https://github.com/byronwall/srcly/commit/28c4d148e8a6e0b84157a6a93c9dbddbbd30d252))
* **dataflow:** inspector rail with the route overview and the selected box in full ([#112](https://github.com/byronwall/srcly/issues/112)) ([19ac395](https://github.com/byronwall/srcly/commit/19ac3956a9a4c1cdf0532fb37e9e8f70d752c662))
* **dataflow:** kind marks, tints, status strokes and flow counts on route graph boxes ([#110](https://github.com/byronwall/srcly/issues/110)) ([c6af7e8](https://github.com/byronwall/srcly/commit/c6af7e8b24f2cb02c63ef80b714de024f826e538))
* **dataflow:** origin selection lights proven destinations ([#108](https://github.com/byronwall/srcly/issues/108)) ([b822a0a](https://github.com/byronwall/srcly/commit/b822a0a7f2232b93c903eb013855a29fcd81d10f))
* **dataflow:** Python roots open in Data flow mode through a language host ([#120](https://github.com/byronwall/srcly/issues/120)) ([0fea6a7](https://github.com/byronwall/srcly/commit/0fea6a77c04110a0ab75ce6fa1ea2a9eb5852076))
* **dataflow:** reach emphasis on any box, field path labels and edge proof cards ([#111](https://github.com/byronwall/srcly/issues/111)) ([34617b1](https://github.com/byronwall/srcly/commit/34617b171fd931389792ef5681cdb2c8b2a122fb))
* **dataflow:** Return restores a place as it was left: camera, selection, metric, filters ([#137](https://github.com/byronwall/srcly/issues/137)) ([405f1aa](https://github.com/byronwall/srcly/commit/405f1aa2173031d948a7e6c1bf6c24b784029a37))
* **dataflow:** route graph backbone in Data flow mode ([#107](https://github.com/byronwall/srcly/issues/107)) ([108fe59](https://github.com/byronwall/srcly/commit/108fe59f68a6b1784783628688f85f6262586d46))
* **dataflow:** trace a FastAPI handler from the route picker, code viewer and import graph ([#122](https://github.com/byronwall/srcly/issues/122)) ([f1af880](https://github.com/byronwall/srcly/commit/f1af880094d9fd1a81ea9238f05c8dd1e23d7156))
* **dataflow:** trace a symbol from the import graph or the treemap ([#117](https://github.com/byronwall/srcly/issues/117)) ([ed7534a](https://github.com/byronwall/srcly/commit/ed7534a6e177c3c3308f18d0c7e16cf78fb5218d))
* **dataflow:** up to three anchors on one canvas, with the boxes their traces share marked ([#142](https://github.com/byronwall/srcly/issues/142)) ([b8f7ab1](https://github.com/byronwall/srcly/commit/b8f7ab1908e83860cb84e801b36c7bcfc3e8f8ec))
* **dataflow:** value-flow ledger proof in the code viewer rail ([#109](https://github.com/byronwall/srcly/issues/109)) ([55d6553](https://github.com/byronwall/srcly/commit/55d6553534d5c944c414d3490d836d22b16a4e66))
* **dataflow:** what a function touches, in the code viewer rail and the inspector ([#135](https://github.com/byronwall/srcly/issues/135)) ([58c3a45](https://github.com/byronwall/srcly/commit/58c3a45305fe3d98d61cbeb2a200b351d17cdc3e))
* **engine:** anchorGraph traces a value from any expression, backward or forward ([#114](https://github.com/byronwall/srcly/issues/114)) ([c74922c](https://github.com/byronwall/srcly/commit/c74922c849dda77e7f43678e881272ebf6002b4b))
* **engine:** functionEffects says what a function touches ([#134](https://github.com/byronwall/srcly/issues/134)) ([0eabad9](https://github.com/byronwall/srcly/commit/0eabad91bc7b550058038d287f74a2ff11b15e2a))
* **engine:** Python evidence provider from ast and mypy, with FastAPI routes ([#119](https://github.com/byronwall/srcly/issues/119)) ([d1e9264](https://github.com/byronwall/srcly/commit/d1e92641dba8f0b509f995b071c74e2b6f6345f6))
* **engine:** stdio protocol and tier-1 session ([#105](https://github.com/byronwall/srcly/issues/105)) ([4445742](https://github.com/byronwall/srcly/commit/4445742274311c62cbf511e332e890249e45aece))
* **server:** POST /api/dataflow/anchor-graph serves the engine's anchor graph ([#115](https://github.com/byronwall/srcly/issues/115)) ([11726e1](https://github.com/byronwall/srcly/commit/11726e14b07523eb09d905c681902e48382806a2))
* **server:** python owns a lazy data-flow engine child ([#106](https://github.com/byronwall/srcly/issues/106)) ([701176b](https://github.com/byronwall/srcly/commit/701176bb08be4173f910bb89f72deb627451a898))


### Bug Fixes

* **dataflow:** draw the flow marks in palette tokens, and mix the box tint over the surface token ([#140](https://github.com/byronwall/srcly/issues/140)) ([711e7ec](https://github.com/byronwall/srcly/commit/711e7ec5ddf387c0242ce0a984a03085c86e75fe))
* **dataflow:** field labels sit beside their edge where they cover no box ([#141](https://github.com/byronwall/srcly/issues/141)) ([9737377](https://github.com/byronwall/srcly/commit/9737377c5c7687c98edaeab8356b5db33999a62c))
* **engine:** a dead end in an anchor walk is a frontier, not the end of a path ([#124](https://github.com/byronwall/srcly/issues/124)) ([add131f](https://github.com/byronwall/srcly/commit/add131fc8a02922d6bcd4045303fb5bdd272fadd))
* **engine:** declaration anchors never mark found-by-syntax links proven ([#123](https://github.com/byronwall/srcly/issues/123)) ([5bae413](https://github.com/byronwall/srcly/commit/5bae413e2670856a25acafeeb161778da85e83ee))
* **engine:** route graph status per box, not per route ([#121](https://github.com/byronwall/srcly/issues/121)) ([b7f74e5](https://github.com/byronwall/srcly/commit/b7f74e51c30253f4489223bc35e4e46cdfbf3b0a))
* **engine:** two calls of one helper never join ([#132](https://github.com/byronwall/srcly/issues/132)) ([791beb3](https://github.com/byronwall/srcly/commit/791beb37aee10c3fe24d823223e62f195ca2e311))
* **scan:** skip .playwright-mcp and other tool output folders ([#146](https://github.com/byronwall/srcly/issues/146)) ([b13ba94](https://github.com/byronwall/srcly/commit/b13ba9430fa00b92894d5407c213e4aa450ff2e0))


### Performance Improvements

* **engine:** measure a Program scoped to one route and keep it off ([#133](https://github.com/byronwall/srcly/issues/133)) ([02fd77e](https://github.com/byronwall/srcly/commit/02fd77e9b225858b216036e8cb0d1e65ff178c43))
* **engine:** phase profiler for tier 1, fact collection, route totality and anchors ([#128](https://github.com/byronwall/srcly/issues/128)) ([1e05611](https://github.com/byronwall/srcly/commit/1e056117312f436c7f57ec35c666708b9903fc80))
* **engine:** remember paths, symbol ids and type text during fact collection ([#129](https://github.com/byronwall/srcly/issues/129)) ([ec5181e](https://github.com/byronwall/srcly/commit/ec5181e0de1ee522ebf3c8d0a65e8748dff90203))
* **engine:** serve a reopened root from a result cache keyed by the Program's hash ([#131](https://github.com/byronwall/srcly/issues/131)) ([20f7b7b](https://github.com/byronwall/srcly/commit/20f7b7bda40184c71234d1e7345e17c36eef3a86))


### Documentation

* **dataflow:** robustness initiative ([#118](https://github.com/byronwall/srcly/issues/118)) ([d4c9a27](https://github.com/byronwall/srcly/commit/d4c9a278e4a3999de31be2653667a81c79d2b744))
* intent, shape, and plan for merging tsx-data-flow into srcly ([#101](https://github.com/byronwall/srcly/issues/101)) ([87c7af4](https://github.com/byronwall/srcly/commit/87c7af4259aafa5005b4d699d615f9ee7f76274d))

## [1.3.0](https://github.com/byronwall/srcly/compare/v1.2.0...v1.3.0) (2026-10-21)


### Features

* **2x2:** presets, points and reset join the view toolbar ([#97](https://github.com/byronwall/srcly/issues/97)) ([c308bd3](https://github.com/byronwall/srcly/commit/c308bd3249dc324a642229eb6be1c95fd2892b4c))
* **graph:** Shift-click expands in place, with a steady layout ([#91](https://github.com/byronwall/srcly/issues/91)) ([edc8c72](https://github.com/byronwall/srcly/commit/edc8c72c137791469abfaa3963ea8ba16015b604))
* **nav:** arrow keys move through the view switch and sidebar tabs ([#96](https://github.com/byronwall/srcly/issues/96)) ([5c52efb](https://github.com/byronwall/srcly/commit/5c52efbdd623e0238b10b03106c674b95395eb92))
* **nav:** split the header into where-you-are and how-you-look rows ([#95](https://github.com/byronwall/srcly/issues/95)) ([c2f3738](https://github.com/byronwall/srcly/commit/c2f373892977c88a9e005f33a70c881a51acc9aa))


### Bug Fixes

* **graph:** one frame per opened folder, even across columns ([#92](https://github.com/byronwall/srcly/issues/92)) ([aea1015](https://github.com/byronwall/srcly/commit/aea1015258f56dd45b8e175f7288e2fef3abc6cf))
* **treemap:** show the scanned folder's name instead of "root" ([#98](https://github.com/byronwall/srcly/issues/98)) ([312095f](https://github.com/byronwall/srcly/commit/312095f8fb63e74c20a94e4a0823c272f331f1ae))

## [1.2.0](https://github.com/byronwall/srcly/compare/v1.1.0...v1.2.0) (2026-10-20)


### Features

* **graph:** expand folders in place to explore dependencies at mixed scales ([#84](https://github.com/byronwall/srcly/issues/84)) ([5df41ab](https://github.com/byronwall/srcly/commit/5df41ab74217d61757f602d4b8aa2af878e9f854))
* **graph:** go-to palette for any folder, file or symbol ([#88](https://github.com/byronwall/srcly/issues/88)) ([e9bb0d1](https://github.com/byronwall/srcly/commit/e9bb0d1a2318cba48c46c9a27481c421a1f4727c))
* **graph:** keyboard navigation, shortcut sheet and modifier clicks ([#87](https://github.com/byronwall/srcly/issues/87)) ([c4a99ec](https://github.com/byronwall/srcly/commit/c4a99ec0b7a130179fd641a9dd8b9c90a4314715))
* **graph:** show link counts and folder contents on every box ([#86](https://github.com/byronwall/srcly/issues/86)) ([601b938](https://github.com/byronwall/srcly/commit/601b9389fbc7887b4da84ce9acbbaba63e58bad3))

## [1.1.0](https://github.com/byronwall/srcly/compare/v1.0.0...v1.1.0) (2026-10-19)


### Features

* **graph:** isolate a symbol inside a focused file ([#81](https://github.com/byronwall/srcly/issues/81)) ([0e2bedd](https://github.com/byronwall/srcly/commit/0e2bedd89e8ecb724c9280f7adaf813dde2859ac))
* **graph:** keep box text readable when zoomed out ([#82](https://github.com/byronwall/srcly/issues/82)) ([6868ecc](https://github.com/byronwall/srcly/commit/6868ecca81be92156e70fb811fb9ed281b59d3fd))

## [1.0.0](https://github.com/byronwall/srcly/compare/v0.3.0...v1.0.0) (2026-10-16)


### ⚠ BREAKING CHANGES

* **metrics:** cut misleading metrics, add comment noise and component metrics ([#74](https://github.com/byronwall/srcly/issues/74))

### Features

* **activity:** show Git change frequency and churn per file ([#76](https://github.com/byronwall/srcly/issues/76)) ([7b4fcf7](https://github.com/byronwall/srcly/commit/7b4fcf70275a3d92e63dc398f9d7812a1bfbb40a))
* **deps:** taller info boxes, hub badges, softer tint, fewer crossings ([#64](https://github.com/byronwall/srcly/issues/64)) ([15c5a80](https://github.com/byronwall/srcly/commit/15c5a80c24e94725a82e0599523520b03340f2c2))
* **explorer:** denser, collapsible sidebar with an always-on color column ([#62](https://github.com/byronwall/srcly/issues/62)) ([c05da24](https://github.com/byronwall/srcly/commit/c05da247c842788ffdb5d41b4ac753760edc1714))
* **explorer:** link sidebar and treemap hover ([#65](https://github.com/byronwall/srcly/issues/65)) ([6b9d023](https://github.com/byronwall/srcly/commit/6b9d02342e9d2b534e0e61619d0f9038228f4790))
* **findings:** run lint and type checks with zero config ([#78](https://github.com/byronwall/srcly/issues/78)) ([fa0aca5](https://github.com/byronwall/srcly/commit/fa0aca5b615ae3995bacfbd5cd9493af082e8c02))
* **metrics:** cut misleading metrics, add comment noise and component metrics ([#74](https://github.com/byronwall/srcly/issues/74)) ([4e03d4a](https://github.com/byronwall/srcly/commit/4e03d4a4ba5bd12a144c09f7c56c95d265c47260))
* **metrics:** serve one metric catalog and a single-metric hot-spot list ([#75](https://github.com/byronwall/srcly/issues/75)) ([a6b24ea](https://github.com/byronwall/srcly/commit/a6b24eadf2bac9281ca1e6e35e4123311af69b0a))
* **metrics:** tune defaults from a four-repo pilot ([#79](https://github.com/byronwall/srcly/issues/79)) ([128903f](https://github.com/byronwall/srcly/commit/128903fdf57e60854bcc15e19780a1f3f6f1b28d))
* **scatter:** add named 2x2 metric presets ([#77](https://github.com/byronwall/srcly/issues/77)) ([95d7466](https://github.com/byronwall/srcly/commit/95d746697e42b9d49d52b5fc8bbc22db5f357a37))
* **treemap:** denser, richer hover cards ([#63](https://github.com/byronwall/srcly/issues/63)) ([3da6da6](https://github.com/byronwall/srcly/commit/3da6da6f8b920d3210ab5f8fbd62c60843a8154a))
* **viewer:** mark the lines behind each metric in the code viewer ([#70](https://github.com/byronwall/srcly/issues/70)) ([530f0d4](https://github.com/byronwall/srcly/commit/530f0d47afad876d76ce52bce1a194e41fc997bd))


### Bug Fixes

* **compare:** wait for a pick before running ([#72](https://github.com/byronwall/srcly/issues/72)) ([498fba1](https://github.com/byronwall/srcly/commit/498fba1dd2f6284df8edcd2ff4a339157eeea2fd))
* **metrics:** separate zero from N/A and name max-complexity witnesses ([#73](https://github.com/byronwall/srcly/issues/73)) ([fe8efc9](https://github.com/byronwall/srcly/commit/fe8efc94e40a1a06454c4c91e837edb82490a561))
* **scan:** count else-if chains as one nesting level ([#71](https://github.com/byronwall/srcly/issues/71)) ([939638e](https://github.com/byronwall/srcly/commit/939638eed585d9b0ee89bcff50be0b8c6155e593))
* **treemap:** color LOC and size by scales that fit their range ([#66](https://github.com/byronwall/srcly/issues/66)) ([a4ceb1d](https://github.com/byronwall/srcly/commit/a4ceb1d67911c4c52a5eb12bb15356e583b2759c))


### Documentation

* plan metric system overhaul as stacked PRs ([#69](https://github.com/byronwall/srcly/issues/69)) ([0253f73](https://github.com/byronwall/srcly/commit/0253f735f7a5aaf0eaec57cd490afcd64fdb9df5))
* review metric quality and plan complementary evidence ([#42](https://github.com/byronwall/srcly/issues/42)) ([2de0501](https://github.com/byronwall/srcly/commit/2de0501511c191204d6328b885032fdb1a984902))

## [0.3.0](https://github.com/byronwall/srcly/compare/v0.2.0...v0.3.0) (2026-10-15)


### Features

* **code-viewer:** one metrics table with only the metrics that apply ([#57](https://github.com/byronwall/srcly/issues/57)) ([26b66cb](https://github.com/byronwall/srcly/commit/26b66cbc2659a86b4a654d5d3467ee7faf35baaa))
* **compare:** compare another worktree's files on disk as the head ([#54](https://github.com/byronwall/srcly/issues/54)) ([f7a4d39](https://github.com/byronwall/srcly/commit/f7a4d39174339424b53221c979937f13af9662a0))
* **compare:** picker over open PRs, worktrees and branches ([#52](https://github.com/byronwall/srcly/issues/52)) ([54f596a](https://github.com/byronwall/srcly/commit/54f596a2edbab2b2d9b9ff52a1b26a6a554de510))
* **compare:** resolve pr:&lt;n&gt; refs through a gh seam, with phase timings ([#47](https://github.com/byronwall/srcly/issues/47)) ([4de9f89](https://github.com/byronwall/srcly/commit/4de9f896b334c28ab29d02efebe6dc4cf936f6a2))
* **compare:** step through a PR commit by commit ([#59](https://github.com/byronwall/srcly/issues/59)) ([30a412c](https://github.com/byronwall/srcly/commit/30a412c3b24d370fd93aa018cc88bb83bd8047f9))
* **deps:** drop graph side headers and add a legend ([#48](https://github.com/byronwall/srcly/issues/48)) ([9e5c3c1](https://github.com/byronwall/srcly/commit/9e5c3c11389e5539292ebda47adfc6caea34ea30))
* **deps:** group neighbors by package, then file, in labeled frames ([#58](https://github.com/byronwall/srcly/issues/58)) ([2eccad7](https://github.com/byronwall/srcly/commit/2eccad76b02ff452a1cfd78258d5d68ca189496d))
* **deps:** pack mid-level dependency views to the viewport's shape ([#50](https://github.com/byronwall/srcly/issues/50)) ([9c6f368](https://github.com/byronwall/srcly/commit/9c6f368be0aea2088be67a4847c22727ea3440ad))
* **deps:** spread edge bundles by their edge count ([#61](https://github.com/byronwall/srcly/issues/61)) ([eaf30a2](https://github.com/byronwall/srcly/commit/eaf30a227bc561bb7507ddb0d2c8bfcca6cfd2b0))
* **deps:** tint dependency boxes with the treemap's color and show LOC ([#60](https://github.com/byronwall/srcly/issues/60)) ([07ba975](https://github.com/byronwall/srcly/commit/07ba975632bee5843e2628ec2269d85ef5a3418b))
* **deps:** two-line boxes with visibly different, size-aware folders ([#56](https://github.com/byronwall/srcly/issues/56)) ([f1d8cea](https://github.com/byronwall/srcly/commit/f1d8cea22013aa638d4b638558908cf56898cb50))
* **nav:** one location for treemap zoom and graph focus, with real Back ([#45](https://github.com/byronwall/srcly/issues/45)) ([af2a0be](https://github.com/byronwall/srcly/commit/af2a0be92e94c6a03adf811c5725e6de4590dbd2))
* **nav:** one Treemap | Graph switch and visible node actions ([#55](https://github.com/byronwall/srcly/issues/55)) ([0e0381c](https://github.com/byronwall/srcly/commit/0e0381cf5f418f1f5278af3946f4d0480c3a769e))
* **nav:** refresh and compare keep the repo; History dropdown ([#49](https://github.com/byronwall/srcly/issues/49)) ([d2b65c9](https://github.com/byronwall/srcly/commit/d2b65c906c0d0df88e63d6b277f68f316adb0b68))
* **treemap:** dark mono labels, a stronger color ramp, tighter tiles and a richer tooltip ([#51](https://github.com/byronwall/srcly/issues/51)) ([34868e4](https://github.com/byronwall/srcly/commit/34868e4c0e02df8c3882daf0f9eb3c9fd2ac1592))


### Bug Fixes

* **deps:** open graph symbols in the app's code viewer and clear stale hover ([#46](https://github.com/byronwall/srcly/issues/46)) ([6e7f82b](https://github.com/byronwall/srcly/commit/6e7f82bf654c21e0dcbd8546f48dbe6ac9ef6044))
* **ui:** one popover open at a time, placed before paint, with origin-aware motion ([#53](https://github.com/byronwall/srcly/issues/53)) ([385243c](https://github.com/byronwall/srcly/commit/385243c419b608c2ad6de70e71e6f403149f6d7f))


### Documentation

* **intent:** shape and plan four follow-up initiatives from 2026-10-15 voiceover ([#43](https://github.com/byronwall/srcly/issues/43)) ([1042dd2](https://github.com/byronwall/srcly/commit/1042dd2ce99086fdfc2f646ec48ef08d7831a3db))

## [0.2.0](https://github.com/byronwall/srcly/compare/v0.1.34...v0.2.0) (2026-10-15)


### Features

* **client:** keep loading state until the treemap paints; add Rescan ([#25](https://github.com/byronwall/srcly/issues/25)) ([67fbee5](https://github.com/byronwall/srcly/commit/67fbee5c91aa103b667638a0679202618ee35f62))
* **compare:** before/after dependency graphs on one shared layout ([#41](https://github.com/byronwall/srcly/issues/41)) ([1bfd977](https://github.com/byronwall/srcly/commit/1bfd977b433a0e4a744907be298274b137ab1c27))
* **compare:** compare mode UI with focused changed-files table ([#39](https://github.com/byronwall/srcly/issues/39)) ([efdf22c](https://github.com/byronwall/srcly/commit/efdf22c22f86d12ad7318da374a8c031bfe1a8a5))
* **compare:** side-by-side treemaps on one shared layout ([#40](https://github.com/byronwall/srcly/issues/40)) ([9051baf](https://github.com/byronwall/srcly/commit/9051baf0ab340d2486a6d81952ccda202c7a0793))
* **compare:** srcly compare CLI with commit snapshots and metric deltas ([#38](https://github.com/byronwall/srcly/issues/38)) ([b52b359](https://github.com/byronwall/srcly/commit/b52b35987623d5e6ef55b2bc0d4026504aa8e7e2))
* **deps:** language-neutral dependency graph endpoint with full TS resolution ([#16](https://github.com/byronwall/srcly/issues/16)) ([aa3ed35](https://github.com/byronwall/srcly/commit/aa3ed35e7f92f63f3cc054dba58b2f864f1b27b6))
* **deps:** multi-scale dependency view with custom grid layout ([#14](https://github.com/byronwall/srcly/issues/14)) ([6687816](https://github.com/byronwall/srcly/commit/66878164d4aa7a7ede3fa531ef0db05e53bfb5db))
* **deps:** Python dependency graph ([#18](https://github.com/byronwall/srcly/issues/18)) ([7cb67eb](https://github.com/byronwall/srcly/commit/7cb67eb40b5d5f0f5798514757588aaf30c894d6))
* **deps:** symbol-level focus with function-level usage ([#21](https://github.com/byronwall/srcly/issues/21)) ([88a48f1](https://github.com/byronwall/srcly/commit/88a48f17246bef7858f63beed455e0f8051a3279))
* **server:** cache analyses in the user cache dir until files change ([#24](https://github.com/byronwall/srcly/issues/24)) ([f9cc6bd](https://github.com/byronwall/srcly/commit/f9cc6bd4496032f6da5080d98f25dee674968494))


### Bug Fixes

* **cache:** fingerprint the files discovery lists, not the whole tree ([#34](https://github.com/byronwall/srcly/issues/34)) ([27b66cd](https://github.com/byronwall/srcly/commit/27b66cdd24c83de2df3c2b4576eaf099b9ff9de5))
* **metrics:** make file complexity the max CCN, like folders ([#20](https://github.com/byronwall/srcly/issues/20)) ([de05d36](https://github.com/byronwall/srcly/commit/de05d36124ff5efe3f2139588555f1b128cb4294))
* **metrics:** stop counting the (imports) scope as a function ([#35](https://github.com/byronwall/srcly/issues/35)) ([83dcbf4](https://github.com/byronwall/srcly/commit/83dcbf40879ca06ab07cdfcf365b5c0ccb7608a4))
* pin tree-sitter below 0.26 to stop analysis crashes ([#12](https://github.com/byronwall/srcly/issues/12)) ([bbcbc39](https://github.com/byronwall/srcly/commit/bbcbc39ddfdac783d8e47e437d656f0d9bd1921a))
* **scan:** build the tree in path order so repeat scans match ([#32](https://github.com/byronwall/srcly/issues/32)) ([b72c1a6](https://github.com/byronwall/srcly/commit/b72c1a6ffb7ad2fd21540e6487a15260a3617a27))
* **scan:** bump lizard to stop the Go tokenizer hang ([#17](https://github.com/byronwall/srcly/issues/17)) ([972a995](https://github.com/byronwall/srcly/commit/972a9959b24a9a065d415bb24cc3c60dc154bd66))
* **scan:** cap analyzed file size and line-count files lizard can't parse ([#33](https://github.com/byronwall/srcly/issues/33)) ([af30a51](https://github.com/byronwall/srcly/commit/af30a51f4fdbe8ce1d659eb43a03d2f458e89755))
* **scan:** discover files with git and skip binaries and bundles ([#19](https://github.com/byronwall/srcly/issues/19)) ([eb6dfa7](https://github.com/byronwall/srcly/commit/eb6dfa7c1451f0b5da4ccc9fe1b125a98b2159c0))
* **scan:** keep lizard's sys.path entry out of spawned workers ([#29](https://github.com/byronwall/srcly/issues/29)) ([11d098c](https://github.com/byronwall/srcly/commit/11d098c86ecd9a6cab595cf7db3a5742bef92ca3))
* **scan:** keep timed-out and failed files in the tree ([#15](https://github.com/byronwall/srcly/issues/15)) ([f18c621](https://github.com/byronwall/srcly/commit/f18c62158d2224c391ab8a70c446e3560342d6b8))
* **server:** share scans across endpoints and encode results off the event loop ([#23](https://github.com/byronwall/srcly/issues/23)) ([f068019](https://github.com/byronwall/srcly/commit/f068019aa941fa9d7c3387e47b04e6f185991f4b))


### Documentation

* **compare:** intent, shape, and plan for PR compare mode ([#37](https://github.com/byronwall/srcly/issues/37)) ([1bd29cb](https://github.com/byronwall/srcly/commit/1bd29cb0cba76f616325d7db586acd2d2343a8a8))

## [0.1.34](https://github.com/byronwall/srcly/compare/v0.1.33...v0.1.34) (2026-10-05)


### Bug Fixes

* restore canvas treemap zoom animations ([a6e209d](https://github.com/byronwall/srcly/commit/a6e209d9039ffa31e3416bd6157d5bc71a2bedb4))
