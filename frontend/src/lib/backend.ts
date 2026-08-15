/**
 * Backend origin for the server-side proxy routes.
 *
 * Only import this from route handlers. `API_INTERNAL_URL` is not a
 * `NEXT_PUBLIC_` variable, so it is undefined in client bundles and the value
 * would silently differ there.
 *
 * The proxies run inside the Next.js server, so they can reach the API over a
 * private network alias (`http://api:8000` under Docker Compose) even though the
 * browser has to use a publicly reachable address. Falling back to the public
 * URL keeps single-machine setups working with no extra configuration.
 */
export const BACKEND =
  process.env.API_INTERNAL_URL ||
  process.env.NEXT_PUBLIC_API_URL ||
  "http://localhost:8000";
