import React, { useEffect, useMemo, useState } from "react";
import { ActivityIndicator, Platform, Switch, Text, TouchableOpacity, View } from "react-native";
import { Image } from "expo-image";
import * as ImagePicker from "expo-image-picker";

import { useAuth } from "../../hooks/useAuth";
import { useTheme } from "../../hooks/useTheme";
import { createWardrobeStyles } from "../../styles/wardrobe";
import { getBodies, measureFromPhotos, waitForMeasure } from "../../api/bodies";
import { errorMessage } from "../../api/client";
import { BodyPose, MeasureJob } from "../../types/body";
import { BodyCanvas } from "./BodyCanvas";

type Photo = { uri: string; width?: number };

// Plan 16a step 2, inside "My body": consent, a pose guide, a front (+ side)
// photo -> the worker's measurements (chest, waist, hips, neck, thigh, calf,
// shoulder width, inseam), handed to the form to confirm.
export const PhotoMeasure: React.FC<{
  gender: "male" | "female";
  heightCm?: number;
  onMeasured: (result: MeasureJob["result"]) => void;
}> = ({ gender, heightCm, onMeasured }) => {
  const { token } = useAuth();
  const { colors } = useTheme();
  const styles = useMemo(() => createWardrobeStyles(colors), [colors]);
  const [agreed, setAgreed] = useState(false);
  const [front, setFront] = useState<Photo | null>(null);
  const [side, setSide] = useState<Photo | null>(null);
  const [guide, setGuide] = useState<BodyPose | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // the mannequin shows the pose to stand in
  useEffect(() => {
    if (!token) return;
    getBodies(token)
      .then((bs) => setGuide(bs.find((b) => b.id === `mannequin_${gender}`)?.poses.neutral ?? null))
      .catch(() => setGuide(null));
  }, [token, gender]);

  const pick = async (set: (p: Photo) => void, source: "camera" | "library") => {
    const perm =
      source === "camera"
        ? await ImagePicker.requestCameraPermissionsAsync()
        : await ImagePicker.requestMediaLibraryPermissionsAsync();
    if (!perm.granted) {
      setError(source === "camera" ? "Camera access is needed. Enable it in Settings." : "Photo access is needed. Enable it in Settings.");
      return;
    }
    const options: ImagePicker.ImagePickerOptions = { mediaTypes: ["images"], quality: 1 };
    const result =
      source === "camera" ? await ImagePicker.launchCameraAsync(options) : await ImagePicker.launchImageLibraryAsync(options);
    if (!result.canceled) set({ uri: result.assets[0].uri, width: result.assets[0].width });
  };

  const canMeasure = agreed && !!front && !!heightCm && !busy;
  const handleMeasure = async () => {
    if (!token || !front || !heightCm) return;
    setBusy(true);
    setError(null);
    try {
      const job = await waitForMeasure(token, (await measureFromPhotos(token, heightCm, front, side ?? undefined)).id);
      if (job.status === "failed") setError(job.error ?? "We couldn't measure these photos.");
      else onMeasured(job.result);
    } catch (e) {
      setError(errorMessage(e, "Could not measure the photos. Please try again."));
    } finally {
      setBusy(false);
    }
  };

  const photoRow = (label: string, photo: Photo | null, set: (p: Photo) => void) => (
    <View style={[styles.memberRow, { marginTop: 8 }]}>
      <View style={{ flexDirection: "row", alignItems: "center", gap: 8, flex: 1 }}>
        {photo ? (
          <Image source={{ uri: photo.uri }} style={{ width: 36, height: 48, borderRadius: 4 }} contentFit="cover" />
        ) : null}
        <Text style={styles.memberName}>{label}</Text>
      </View>
      <View style={styles.chipRow}>
        {Platform.OS !== "web" ? (
          <TouchableOpacity onPress={() => pick(set, "camera")} style={styles.chip}>
            <Text style={styles.chipText}>Camera</Text>
          </TouchableOpacity>
        ) : null}
        <TouchableOpacity onPress={() => pick(set, "library")} style={[styles.chip, styles.chipInactive]}>
          <Text style={[styles.chipText, styles.chipTextInactive]}>{photo ? "Change" : "Choose"}</Text>
        </TouchableOpacity>
      </View>
    </View>
  );

  return (
    <View style={[styles.form, { marginTop: 4 }]}>
      <Text style={styles.memberSubtitle}>
        Your photos are only used to measure your body, then deleted straight away. Nothing else
        is kept, and nobody else sees them.
      </Text>
      <View style={styles.metaRow}>
        <Text style={[styles.metaLabel, { flex: 1 }]}>I agree to have my photos measured</Text>
        <Switch value={agreed} onValueChange={setAgreed} accessibilityLabel="Agree to photo measurement" />
      </View>

      {guide ? (
        <View style={{ width: "40%", alignSelf: "center" }}>
          <BodyCanvas pose={guide} />
        </View>
      ) : null}
      <Text style={styles.memberSubtitle}>
        Front: stand straight like this, arms a little away from your body, feet hip-width apart, the whole
        body in the picture. Side (optional, more accurate): turn 90°, arms down. Fitted clothes, a plain
        wall behind you, phone at chest height.
      </Text>

      {photoRow("Front photo", front, setFront)}
      {photoRow("Side photo · optional", side, setSide)}
      {!heightCm ? <Text style={styles.memberSubtitle}>Type your height above first.</Text> : null}
      {error ? <Text style={styles.errorText}>{error}</Text> : null}

      <TouchableOpacity
        onPress={handleMeasure}
        disabled={!canMeasure}
        style={[styles.primaryButton, !canMeasure && styles.buttonDisabled]}
      >
        {busy ? (
          <ActivityIndicator color={colors.buttonTextOnPrimary} />
        ) : (
          <Text style={styles.primaryButtonText}>Measure my photos</Text>
        )}
      </TouchableOpacity>
    </View>
  );
};
