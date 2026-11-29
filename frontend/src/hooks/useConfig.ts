"use client";

import { useEffect, useState } from "react";
import { fetchConfig } from "@/lib/api";
import type { AppConfig } from "@/lib/types";

const NORMAL_INSTALL: AppConfig = { demo_mode: false, replay: false, scenarios: [] };

/** Asks the server once whether this is the public demo. An older server without /api/config means "normal". */
export function useConfig(): AppConfig | null {
  const [config, setConfig] = useState<AppConfig | null>(null);

  useEffect(() => {
    let alive = true;
    fetchConfig()
      .then((value) => alive && setConfig(value))
      .catch(() => alive && setConfig(NORMAL_INSTALL));
    return () => {
      alive = false;
    };
  }, []);

  return config;
}
