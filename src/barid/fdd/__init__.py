"""Fault detection: portable rules bound through the graph, judged in code, written as faults.

* ``queries/rules/<id>.cypher`` binds a rule to equipment by Brick topology (the graph decides
  what applies where);
* :mod:`barid.fdd.rules` holds the conditions, with NISTIR 7365 (APAR) thresholds from
  :mod:`barid.fdd.config`;
* :mod:`barid.fdd.writer` records each fault case as a ``Fault`` node linked to its
  equipment, its rule and every downstream zone.
"""
