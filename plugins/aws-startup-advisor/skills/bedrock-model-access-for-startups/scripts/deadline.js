'use strict';
// A time limit for one call to AWS or to the Startup Advisor API.

/**
 * Runs fn(signal) with a deadline. When time runs out, the signal aborts (so an SDK call stops its
 * request) and the result rejects with a TimeoutError, whether or not fn has stopped.
 * @template T
 * @param {(signal: AbortSignal) => Promise<T>} fn
 * @param {number} ms
 * @param {string} what what timed out, for the error message
 * @returns {Promise<T>}
 */
async function withDeadline(fn, ms, what) {
  const controller = new AbortController();
  let timer;
  const deadline = new Promise((resolve, reject) => {
    timer = setTimeout(() => {
      controller.abort();
      reject(Object.assign(new Error(`${what} timed out`), { name: 'TimeoutError' }));
    }, ms);
  });
  try {
    return await Promise.race([fn(controller.signal), deadline]);
  } finally {
    clearTimeout(timer);
  }
}

module.exports = { withDeadline };
