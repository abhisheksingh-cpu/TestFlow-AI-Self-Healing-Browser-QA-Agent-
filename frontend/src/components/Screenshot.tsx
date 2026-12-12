"use client";

import { useEffect, useState } from "react";
import { fetchScreenshot } from "@/lib/api";

export default function Screenshot({
  url,
  alt,
  className,
  link = true,
}: {
  url: string;
  alt: string;
  className: string;
  link?: boolean;
}) {
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let active = true;
    let objectUrl: string | null = null;
    setSrc(null);
    setFailed(false);
    fetchScreenshot(url)
      .then((blob) => {
        if (!active) return;
        objectUrl = URL.createObjectURL(blob);
        setSrc(objectUrl);
      })
      .catch(() => {
        if (active) setFailed(true);
      });
    return () => {
      active = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [url]);

  if (!src) {
    return (
      <div className={`${className} flex items-center justify-center bg-gray-100 text-center text-[10px] text-gray-500`}>
        {failed ? "Screenshot unavailable" : "Loading screenshot..."}
      </div>
    );
  }

  const image = <img src={src} alt={alt} className={className} />;
  return link ? <a href={src} target="_blank" rel="noreferrer">{image}</a> : image;
}
