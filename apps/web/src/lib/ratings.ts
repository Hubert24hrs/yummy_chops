// A shop's rating as people read it. The lowest rating a customer can give is 1, so 0 means that nobody has rated the
// shop yet: it is new, not the worst one. (Not in a "use client" file: server pages use it too.)

/** "96%", as the app shows it. */
export const ratingPercent = (rating: number) => (rating > 0 ? `${Math.round(rating * 20)}%` : "New");
