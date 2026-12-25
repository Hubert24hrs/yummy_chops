/** For what a page has to be able to trust. A browser that knows that it is offline would let a question wait without a word;
 * with this it fails at once, and the page can say so (`TryingAgain`). */
export const SAYS_SO = { networkMode: "always", refetchOnReconnect: true } as const;

/** For what has to ring, also in a tab that nobody looks at. There the usual second try after a failure would wait until
 * somebody does, and every later check with it. So each check works or fails by itself. */
export const KEEPS_ASKING = { ...SAYS_SO, refetchIntervalInBackground: true, retry: false } as const;
