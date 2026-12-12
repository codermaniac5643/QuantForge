// Hash routes: "#/papers/<id>?run=x" → {path: "papers/<id>", parts: ["papers", "<id>"], query}.
// The address holds the screen and its choices (the run picked, a filter), so a
// link or a reload brings back the same view.
import {useEffect, useState} from 'react';

export type Route = {path: string; parts: string[]; query: URLSearchParams};

function read(): Route {
  const raw = location.hash.replace(/^#\/?/, '');
  const [pathPart, queryPart = ''] = raw.split('?');
  const parts = pathPart.split('/').filter(Boolean).map(decodeURIComponent);
  return {path: parts.join('/'), parts, query: new URLSearchParams(queryPart)};
}

export function useRoute(): Route {
  const [route, setRoute] = useState(read);
  useEffect(() => {
    const onHash = () => {
      setRoute(read());
      scrollTo({top: 0});
    };
    addEventListener('hashchange', onHash);
    return () => removeEventListener('hashchange', onHash);
  }, []);
  return route;
}

export const href = (path: string, query?: Record<string, string | undefined>) => {
  const q = query ? new URLSearchParams(Object.entries(query).filter((e): e is [string, string] => Boolean(e[1]))).toString() : '';
  return `#/${path}${q ? `?${q}` : ''}`;
};

export const go = (path: string, query?: Record<string, string | undefined>) => {
  location.hash = href(path, query);
};

/** Changes the query without adding a history entry or scrolling (filters, picks). */
export const setQuery = (query: Record<string, string | undefined>) => {
  const {path} = read();
  history.replaceState(null, '', href(path, query));
  dispatchEvent(new HashChangeEvent('hashchange'));
};
