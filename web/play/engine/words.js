/* What went wrong, in words for somebody who plays. The errors that this page makes itself have
   such words. Those of the browser and of the emulators have others, which are for the console. */

/* The words of an error, without a full stop at their end, or `otherwise`. */
export const reason = (error, otherwise = "") =>
  error?.constructor === Error && error.message ? error.message.replace(/\.$/, "") : otherwise;
/* What did not work, and why, as one sentence. */
export function failed(what, error) {
  console.warn(error);
  return `${what}: ${reason(error, "the browser could not do it")}.`;
}
