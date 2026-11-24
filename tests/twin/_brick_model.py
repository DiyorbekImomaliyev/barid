"""A small, well-formed Brick model that exercises every mapping rule (shared by the Brick tests)."""

from __future__ import annotations

MODEL = """
@prefix brick: <https://brickschema.org/schema/Brick#> .
@prefix ref: <https://brickschema.org/schema/Brick/ref#> .
@prefix rec: <https://w3id.org/rec#> .
@prefix unit: <http://qudt.org/vocab/unit/> .
@prefix senaps: <http://senaps.io/schema/1.0/senaps#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix : <https://example.org/b1#> .

<https://example.org/b1> owl:imports <https://brickschema.org/schema/1.5/Brick> .

:site a brick:Site ; brick:hasPart :bldg .
:bldg a brick:Building ; rdfs:label "Building One" ; brick:hasPart :f1 ;
    brick:area [ brick:value "10000" ; brick:hasUnit unit:FT2 ] .
:f1 a brick:Floor ; brick:hasPart :z1 .
:z1 a brick:HVAC_Zone ; brick:hasPart :r1 ; brick:hasPoint :zt .
:r1 a rec:Classroom ; brick:area [ brick:value "50" ; brick:hasUnit unit:M2 ] .
:ch1 a brick:Chiller ; brick:feeds :pump .
:pump a brick:Chilled_Water_Pump ; brick:feeds :ahu1 .
:ch1 brick:feeds :ahu1 .
:ahu1 a brick:RTU ; brick:feeds :vav1 ; brick:hasPart :sf ; brick:hasPoint :sat .
:sf a brick:Supply_Fan ; brick:hasPoint :fan .
:vav1 a brick:VAV ; brick:feeds :z1 ; brick:regulates :z1 .
:m1 a brick:Building_Electrical_Meter ; brick:meters :bldg ; brick:hasUnit unit:KiloW-HR .
:sat a brick:Supply_Air_Temperature_Sensor ; brick:hasUnit unit:DEG_C ;
    ref:hasExternalReference [ ref:hasTimeseriesId "ts-sat" ] .
:fan a brick:Fan_Status ; brick:timeseries [ brick:hasTimeseriesId "ts-fan" ] .
:zt a brick:Zone_Air_Temperature_Sensor ; senaps:stream_id "ts-zt" .
:odd a brick:Speed_status ; brick:isPointOf :sf ; senaps:stream_id "ts-odd" .
:mystery a <https://example.org/vendor#Gizmo> ; brick:isPartOf :ahu1 .
:ahu1 brick:hasPart :untyped .
"""
