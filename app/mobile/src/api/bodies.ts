import { useEffect, useState } from "react";
import AsyncStorage from "@react-native-async-storage/async-storage";
import { apiClient } from "./client";
import { cached, cacheKey } from "./cache";
import { Body, MeasureJob, SaveMyBody } from "../types/body";
import { appendFile, shrink } from "./images";
import { useAuth } from "../hooks/useAuth";

const bodyListeners = new Set<(bodies: Body[]) => void>();
let lastBodies = "";

// What a canvas would draw differently. Not `image_url`: its signature changes
// on every fetch, and polling a body build would make every mounted canvas
// download its mannequin again every 5 s.
const fingerprint = (bodies: Body[]) =>
  JSON.stringify(bodies, (key, value) => (key === "image_url" ? undefined : value));

// Pose images are immutable; URLs are presigned for 24h, so the list is
// cached and refetched with forceRefresh when an image fails to load.
export const getBodies = async (token: string, options?: { forceRefresh?: boolean }) => {
  const list = await cached(
    cacheKey("bodies"),
    async () => (await apiClient.getWithAuth<{ bodies: Body[] }>("/bodies/", token)).bodies,
    options?.forceRefresh
  );
  const print = fingerprint(list);
  if (print !== lastBodies) {
    lastBodies = print;
    bodyListeners.forEach((fn) => fn(list));
  }
  return list;
};

// Bodies for canvases; `refresh()` refetches (expired or re-seeded image)
export function useBodies(options?: { refreshOnMount?: boolean }): {
  bodies: Body[] | null;
  refresh: () => void;
} {
  const { token } = useAuth();
  const [bodies, setBodies] = useState<Body[] | null>(null);
  const refreshOnMount = !!options?.refreshOnMount;
  const load = (forceRefresh = false) => {
    if (token) getBodies(token, { forceRefresh }).then(setBodies).catch((e) => console.log("bodies", e));
  };
  useEffect(() => {
    bodyListeners.add(setBodies);
    return () => {
      bodyListeners.delete(setBodies);
    };
  }, []);
  useEffect(() => {
    if (!token) return;
    // Show cached bodies immediately, then optionally refresh fresh URLs & user body status
    load(false);
    if (refreshOnMount) load(true);
  }, [token, refreshOnMount]);
  return { bodies, refresh: () => load(true) };
}

// Plan 16a: my body from my measurements. The server builds it in ~1.5 min
// (status "building"); the result refreshes the cached list.
export async function saveMyBody(token: string, payload: SaveMyBody): Promise<Body> {
  const { body } = await apiClient.postJsonWithAuth<{ body: Body }>("/bodies/me", token, payload);
  await getBodies(token, { forceRefresh: true });
  return body;
}

// Back to the version before the last rebuild (instant: the server keeps both)
export async function restoreMyBody(token: string): Promise<Body> {
  const { body } = await apiClient.postJsonWithAuth<{ body: Body }>("/bodies/me/restore", token);
  await getBodies(token, { forceRefresh: true });
  return body;
}

export async function deleteMyBody(token: string): Promise<void> {
  await apiClient.deleteWithAuth<void>("/bodies/me", token);
  await getBodies(token, { forceRefresh: true });
}

// Plan 16a step 2: girths from a front (+ side) photo. The worker measures
// and deletes the photos; poll the job until it's done or failed.
export async function measureFromPhotos(
  token: string,
  heightCm: number,
  front: { uri: string; width?: number },
  side?: { uri: string; width?: number }
): Promise<MeasureJob> {
  const form = new FormData();
  form.append("height_cm", String(heightCm));
  await appendFile(form, "front", await shrink(front.uri, front.width));
  if (side) await appendFile(form, "side", await shrink(side.uri, side.width));
  return (await apiClient.postMultipartWithAuth<{ job: MeasureJob }>("/bodies/me/measure", token, form)).job;
}

export async function waitForMeasure(token: string, jobId: string, timeoutMs = 120_000): Promise<MeasureJob> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const { job } = await apiClient.getWithAuth<{ job: MeasureJob }>(`/bodies/me/measure/${jobId}`, token);
    if (job.status !== "queued") return job;
    if (Date.now() > deadline) throw new Error("Measuring is taking too long. Please try again.");
    await new Promise((r) => setTimeout(r, 2000));
  }
}

export const myBody = (bodies: Body[] | null) => bodies?.find((b) => b.kind === "user") ?? null;

// Device setting, not account data: which mannequin new outfits start on.
const DEFAULT_BODY_KEY = "settings:default_body";
export const DEFAULT_BODY_ID = "mannequin_male";

export async function getDefaultBodyId(): Promise<string> {
  try {
    return (await AsyncStorage.getItem(DEFAULT_BODY_KEY)) ?? DEFAULT_BODY_ID;
  } catch {
    return DEFAULT_BODY_ID;
  }
}

export function setDefaultBodyId(id: string) {
  void AsyncStorage.setItem(DEFAULT_BODY_KEY, id);
}
