/**
 * The terms the product needs, each defined once per screen, on the term itself. Help lists them all
 *, so a definition is written once.
 */
export const GLOSSARY = {
  measured: "Counted from the building's meters over the days shown. Not a projection.",
  estimate: "A projection from the meters and the timetable. Barid measures the real figure once a fix applies.",
  verified: "The state of a fix whose measured saving has a likely range above zero, checked against the same days without the fix (ASHRAE Guideline 14).",
  "guideline 14": "ASHRAE Guideline 14, the industry standard for measuring energy savings. Barid's model of the old use must pass its accuracy test.",
  "likely range": "Where the true figure lies, nine times in ten. If the range includes zero, the saving is not proven yet.",
  "closed day": "A weekend or holiday, when the campus is shut. On a break day with no classes, cooling should stay near a closed day's level.",
  "room group": "Rooms cooled together by one control, to one target temperature. A room group can hold one room or several.",
  "air unit": "An air handling unit: fans and a cooling coil that blow cooled air to one or more room groups.",
  "cooling station": "Where a building takes chilled water from the campus plant and meters it.",
  "cooling plant": "The central plant that chills water for every building on the campus.",
  timetable: "When a unit is meant to run: the class timetable on teaching days, a shorter one on break days.",
  electricity:
    "Every energy figure is the electricity the cooling plant used to make a building's cooling. The meters measure cooling; Barid converts it at the plant's electricity per ton of cooling, which Help states for the site.",
  "work order": "A task for the site team. Barid writes it; a person carries it out. Barid never changes equipment itself.",
  "break day": "A teaching break: the campus is open but there are no classes, so empty rooms need no cooling.",
} as const;

export type GlossaryTerm = keyof typeof GLOSSARY;
