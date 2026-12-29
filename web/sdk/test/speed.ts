/** A limit in milliseconds. The computers of GitHub are slower, and share their processors with others. */
export const atMost = (ms: number): number => (process.env.CI ? 4 * ms : ms);
