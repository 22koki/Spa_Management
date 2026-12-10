import { useState } from "react";

export function servicePhotoSource(value) {
  let url;
  try {
    url = new URL(value);
  } catch {
    return "";
  }
  if (url.protocol !== "https:" && url.protocol !== "http:") return "";

  if (url.hostname === "pexels.com" || url.hostname === "www.pexels.com") {
    const photo = url.pathname.match(/^\/(?:[a-z]{2}(?:-[a-z]{2})?\/)?photo\/(?:[^/]+-)?(\d+)\/?$/i);
    if (photo) {
      const id = photo[1];
      return `https://images.pexels.com/photos/${id}/pexels-photo-${id}.jpeg?auto=compress&cs=tinysrgb&w=1200`;
    }
  }
  return url.href;
}

function Photo({ source, className, fallback }) {
  const [state, setState] = useState("loading");
  if (state === "failed") return fallback;
  return <img className={className} src={source} alt="" loading="lazy"
    style={state === "loading" ? { opacity: 0 } : undefined}
    onLoad={() => setState("loaded")} onError={() => setState("failed")}/>;
}

export default function ServicePhoto({ url, className, fallback = null }) {
  const source = servicePhotoSource(url);
  return source ? <Photo key={source} source={source} className={className} fallback={fallback}/> : fallback;
}
