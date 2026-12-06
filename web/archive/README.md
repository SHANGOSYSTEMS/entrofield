# Archived web demo

`index.html` is the former ENTROFIELD web demo (Simulation / Architecture /
Framework views), archived on 27 November 2026.

It was removed from the published repo because its generator could not
reliably reproduce the server's graph: across repeated runs it produced
varying edge counts, occasional degree-cap violations on Z4 nodes, and
occasionally disconnected components, while the server (`entrofield.py`)
deterministically builds 320 nodes / 650 edges, connected, with all
degree caps enforced. A demo that contradicts the code is worse than
no demo.

On 28 November 2026 its visible labels were shifted to SAR search-theory
training language (tabs, tools, toggles, panels, tooltips, footers, and the
Architecture / Method views), and a banner was added stating it is an
archived pre-SAR demo. Handler ids, JS logic, and the demo's own numbers
were not changed: it still builds its own 370-node map and is not
connected to the server. The numbers in its tables are the demo's own
pre-SAR specification, not the server's counts.

Do not ship this file as the demo. It is kept here for reference only.
