/**
 * A date-and-time field in Nigerian time (UTC+1 all year), like every time on the pages, also on a device that is set to
 * another country's time.
 */

/** What the field shows for a moment (milliseconds). */
export const lagosField = (ms: number): string => new Date(ms + 36e5).toISOString().slice(0, 16);

/** The moment that somebody picked in it (milliseconds); not a number while it is empty. */
export const fromLagosField = (value: string): number => new Date(`${value}+01:00`).getTime();
