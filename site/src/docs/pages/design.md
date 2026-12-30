# Design decisions

Seven choices shape srcly. Each one has a cost.

## Run on your machine

srcly reads a repository that you already have, and keeps the scan in your own cache folder. There is no account and no upload. **The cost:** you keep a terminal open while you use the app, and a teammate has to run their own scan.

## Keep the map calm

If every tile has a color, no tile stands out. srcly colors about 8% of the code and leaves the rest pale. A small value never turns red, even in a clean repository. **The cost:** the map does not show small differences between ordinary files. Hot Spots does.

<figure><a href="/srcly/screenshots/hotspots.jpg" target="_blank" rel="noreferrer"><img src="/srcly/screenshots/hotspots.jpg" alt="Complexity-ranked srcly files, led by viewModel.ts at CCN 135" width="1440" height="900" loading="lazy" /></a><figcaption>srcly's own repository at revision <code>6aa2b944</code>. The worst function, <code>buildViewModel</code>, has complexity 135.</figcaption></figure>

## Go down to the function

A file is too big a unit. One bad function in a 2,000-line file needs a different fix than 2,000 bad lines. The map goes down to functions and the functions inside them, and a folder's complexity names the function that sets it. **The cost:** a large repository has tens of thousands of tiles, so srcly draws only what fits.

## Never show a missing value as zero

When a checker crashes, "0 findings" looks like good news. srcly shows N/A with the reason, leaves the file out of the ranking, and reports lost coverage apart from real improvement. **The cost:** you see N/A more often than you like, and a clean result needs a complete setup.

## Keep imports and values apart

An import says that one file needs another. It does not say that a value moves between them. srcly has a graph for each, and labels how sure it is of each link. **The cost:** two graphs to learn, and a trace that says "partial" where another tool would draw a guess.

## Make data flow optional

Data flow needs Node.js, and it knows a limited set of language features and libraries. The rest of srcly works without it. **The cost:** some views say N/A until Node.js is there.

## Give agents the same facts

The commands and the app read the same scan. An agent and a person who look at one function see the same number. Each answer also says which commit it read and which checks ran, so an old or partial result is easy to spot. **The cost:** a feature often needs two forms, a picture and text.

For how the code is organized, see the [Code map](../code-map/).
