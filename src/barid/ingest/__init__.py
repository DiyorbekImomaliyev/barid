"""The live feed: readings on the wire, the gate each one passes, and the series it lands in.

A building (or the twin standing in for one) publishes one reading per message
(:mod:`barid.ingest.wire`) over MQTT (:mod:`barid.ingest.mqtt`) or into a replay file
(:mod:`barid.ingest.replay`). The gate (:mod:`barid.ingest.gate`) checks each reading against the
graph's streams, drops duplicates and places it in event time; accepted readings become durable
Parquet segments beside the store's series, refused ones dead letters with a reason
(:mod:`barid.ingest.segments`); stream health and the live state go into the graph
(:mod:`barid.ingest.derive`). Fault detection and the inbox then run on the series as in a batch
build; :mod:`barid.live` wires the parts together.
"""
