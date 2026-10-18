import { useEffect, useState } from "react";

/** Hash routes: #/series, #/series/<sid>, #/episode/<pid>, #/analytics, #/publish[/<sid>|/p/<pid>], #/settings */
export type Route = { page: string; params: string[] };

function parse(hash: string): Route {
  const parts = hash.replace(/^#\/?/, "").split("/").filter(Boolean).map(decodeURIComponent);
  if (!parts.length) return { page: "series", params: [] };
  if (parts.length === 1 && /^[a-z0-9]{10}$/.test(parts[0])) return { page: "episode", params: parts }; // old #<project id> links
  return { page: parts[0], params: parts.slice(1) };
}

export function navigate(path: string) {
  location.hash = path.startsWith("#") ? path : `#/${path.replace(/^\//, "")}`;
}

export const href = (path: string) => `#/${path.replace(/^\//, "")}`;

export function useRoute(): Route {
  const [route, setRoute] = useState(() => parse(location.hash));
  useEffect(() => {
    const on = () => { setRoute(parse(location.hash)); window.scrollTo(0, 0); };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return route;
}
