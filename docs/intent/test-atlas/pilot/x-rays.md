# Four test X-rays

**Legend:** → executes · ║ substitution boundary · ⋯ not exercised here. “Real” is local unless stated.

### Srcly S3: deleted code opens at base; missing response refuses fallback

```text
FIRST       Chromium → built UI → API over loopback → Git in generated repo
ASSERT      Request names the base SHA; content includes the deleted function.
THEN        Chromium → built UI ║ intercepted /api/files/content → synthetic 404
ASSERT      “Source unavailable”; no code content; requests equal [base SHA].
UNKNOWN     What the actual API would return if Git could not read that object.
```

Pair with S2, which creates real history and dirty disk contents, but substitutes one Git read inside the service to assert no historical evidence/diff. Together these are complementary; neither proves a natural missing-object round trip all the way through the UI.

### Srcly S7: stale generation is a named response

```text
            pytest → FastAPI TestClient (ASGI, no socket) → router/registry
                  ║ fake engine child via real subprocess and stdio
ASSERT      Route request with old expectedGeneration replies “stale”, generation 1.
UNKNOWN     Whether the real analyzer detected a source change or rebuilt correctly.
```

S8 extends this fake-engine scenario across refresh. S9 uses a real engine but checks a different claim. S16 is the live source-edit and refresh witness; it does not assert the stale wire reply for an obsolete generation. S10 intercepts an anchor failure; it is not a browser witness for a natural stale generation.

### Draftably D4: host switches appearance without relayout

```text
            Playwright → browser over loopback → built editor / viewer
            → fixture page turns dark → live computed styles and geometry readback
ASSERT      Color changes as expected; compare geometry against the light state.
UNKNOWN     Production hosting; other browser engines if run with “chromium”.
```

D1 checks repaint geometry in the compiler/model layer. D3 can check title contrast on real SVGs without checking live CSS. These are cheaper and answer different questions.

### Draftably D9: a package consumer can lay out without a DOM

```text
            Local tarball → fresh consumer install → Node ESM imports
            → real layout and route call, no DOM → output and embedded fonts
PREPARES    Static browser fixture; D13 separately launches the real browser.
UNKNOWN     Actual npm publication, CDN, or a deployed documentation host.
```

D5 is the counterexample to “an element test mounts the editor”: its imported mount is mocked. D13 runs a separate browser command; D10 is a separate host-consumer job, not a stage of D9. See the [matrix](matrix.md) for source and limits.
