import { useEffect } from "react";
import { AppState, Platform } from "react-native";
import * as Notifications from "expo-notifications";

import { useAuth } from "../../hooks/useAuth";
import { getBodies, myBody } from "../../api/bodies";

// Shown even with the app open (the default is to hide them in the foreground)
if (Platform.OS !== "web") {
  Notifications.setNotificationHandler({
    handleNotification: async () => ({
      shouldShowBanner: true,
      shouldShowList: true,
      shouldPlaySound: false,
      shouldSetBadge: false,
    }),
  });
}

let watching = false; // a build is running

// After "Build my body": ask to notify, and check until the build is done.
export async function startWatching() {
  watching = true;
  if (Platform.OS === "web") return;
  try {
    await Notifications.requestPermissionsAsync();
  } catch {
    // no notifications: the Profile card still shows the result
  }
}

// Plan 16: a body build takes ~1.5 min. Anywhere in the app, check on it
// while one runs and say when it's done.
// ponytail: a local notification fired by this JS when it sees the result:
// Android keeps checking in the background for a while, iOS suspends the
// app and shows it when the app wakes up. Real push from the server needs a
// development build (Expo Go has no remote push).
export const BodyBuildWatcher = () => {
  const { token } = useAuth();

  useEffect(() => {
    if (!token) return;
    let alive = true;
    const check = async () => {
      const body = myBody(await getBodies(token, { forceRefresh: true }).catch(() => null));
      if (!alive || !body) return;
      if (body.status === "building") {
        watching = true;
      } else if (watching) {
        watching = false;
        if (Platform.OS === "web") return;
        await Notifications.scheduleNotificationAsync({
          content:
            body.status === "ready"
              ? { title: "Your body is ready", body: 'Open Profile to see it, or dress an outfit on "Me".' }
              : { title: "Your body couldn't be built", body: body.error ?? "Try saving your measurements again." },
          trigger: null,
        });
      }
    };
    void check(); // a build may already be running (app restarted meanwhile)
    const timer = setInterval(() => watching && void check(), 5000);
    const sub = AppState.addEventListener("change", (s) => s === "active" && watching && void check());
    return () => {
      alive = false;
      clearInterval(timer);
      sub.remove();
    };
  }, [token]);
  return null;
};
