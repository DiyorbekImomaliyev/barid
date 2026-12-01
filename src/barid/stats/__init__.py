"""Statistics and charts shared by M&V, federated learning and the exports.

:mod:`barid.stats.metrics` holds the ASHRAE Guideline 14 fit metrics and
:mod:`barid.stats.svg` the static SVG chart writer. They sit below the analytics packages so
that M&V and federated learning, which are independent of each other, score and draw the
same way without importing each other.
"""
