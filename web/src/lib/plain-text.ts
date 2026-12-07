/** A recorded answer's words for a person: no markdown backticks, and "M&V" said in full. */
export const plain = (text: string): string => text.replace(/`([^`]*)`/g, "$1").replace(/\bM&V\b/g, "measurement and verification");
