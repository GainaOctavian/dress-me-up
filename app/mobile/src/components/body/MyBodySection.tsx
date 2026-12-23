import React, { useCallback, useEffect, useMemo, useState } from "react";
import { ActivityIndicator, Text, TextInput, TouchableOpacity, View } from "react-native";

import { useAuth } from "../../hooks/useAuth";
import { useTheme } from "../../hooks/useTheme";
import { createWardrobeStyles } from "../../styles/wardrobe";
import { deleteMyBody, getBodies, myBody, restoreMyBody, saveMyBody } from "../../api/bodies";
import { errorMessage } from "../../api/client";
import { Body, MeasurementKey } from "../../types/body";
import { confirmDestructive } from "../../utils/confirm";
import { Chip } from "../ui/Chip";
import { BodyCanvas } from "./BodyCanvas";
import { PhotoMeasure } from "./PhotoMeasure";
import { startWatching } from "./BodyBuildWatcher";

type Field = { key: MeasurementKey; label: string; required?: boolean; detailed?: boolean; hint?: string };
const FIELDS: Field[] = [
  { key: "height_cm", label: "Height (cm)", required: true },
  { key: "weight_kg", label: "Weight (kg)", required: true },
  { key: "chest_cm", label: "Chest (cm)" },
  { key: "waist_cm", label: "Waist (cm)" },
  { key: "hips_cm", label: "Hips (cm)" },
  // a tailor's measurements: each one shapes its own part of the body
  { key: "neck_cm", label: "Neck (cm)", detailed: true, hint: "round the middle of the neck" },
  { key: "shoulder_width_cm", label: "Shoulder width (cm)", detailed: true, hint: "shoulder point to shoulder point, across the back" },
  { key: "underbust_cm", label: "Underbust (cm)", detailed: true, hint: "right under the chest" },
  { key: "belly_cm", label: "Belly (cm)", detailed: true, hint: "fullest point of the belly" },
  { key: "upper_arm_cm", label: "Upper arm / biceps (cm)", detailed: true, hint: "midway, arm relaxed" },
  { key: "forearm_cm", label: "Forearm (cm)", detailed: true, hint: "fullest point, below the elbow" },
  { key: "wrist_cm", label: "Wrist (cm)", detailed: true },
  { key: "arm_length_cm", label: "Arm length (cm)", detailed: true, hint: "shoulder point to wrist, arm straight" },
  { key: "thigh_cm", label: "Thigh (cm)", detailed: true, hint: "fullest point, just below the crotch" },
  { key: "calf_cm", label: "Calf (cm)", detailed: true, hint: "fullest point" },
  { key: "inseam_cm", label: "Inseam (cm)", detailed: true, hint: "crotch to floor, barefoot" },
];
const label = (k: string) => k.replace(/_/g, " ");

// Profile card (plan 16a): my own body, built on the server from my
// measurements, then usable as "Me" wherever a mannequin is.
export const MyBodySection: React.FC<{ onChange?: () => void }> = ({ onChange }) => {
  const { token } = useAuth();
  const { colors } = useTheme();
  const styles = useMemo(() => createWardrobeStyles(colors), [colors]);
  const [body, setBody] = useState<Body | null | undefined>(undefined); // undefined = loading
  const [editing, setEditing] = useState(false);
  const [gender, setGender] = useState<"male" | "female">("female");
  const [values, setValues] = useState<Partial<Record<MeasurementKey, string>>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [photos, setPhotos] = useState(false); // the "measure from photos" panel
  const [notice, setNotice] = useState<string | null>(null);
  const [more, setMore] = useState(false); // the detailed measurements in the form
  const [showAll, setShowAll] = useState(false); // every measurement under the body

  const load = useCallback(
    async (forceRefresh = false) => {
      if (!token) return;
      try {
        setBody(myBody(await getBodies(token, { forceRefresh })));
        setError(null); // a poll that failed earlier (server restarting) is history now
      } catch {
        setError("Could not load your body model.");
        setBody((prev) => prev && { ...prev }); // new object: keeps the build polling below going
      }
    },
    [token]
  );
  useEffect(() => void load(true), [load]);

  // the server builds it in ~1.5 min: check back until it's done
  useEffect(() => {
    if (body?.status !== "building") return;
    const timer = setTimeout(() => {
      void load(true).then(onChange);
    }, 5000);
    return () => clearTimeout(timer);
  }, [body, load, onChange]);

  const startEdit = () => {
    // after a failed build, start from what was asked; else from the current body
    const from = body?.status === "failed" && body.pending ? body.pending : { gender: body?.gender, ...body?.input_cm };
    setGender((from.gender as "male" | "female") ?? "female");
    const filled = FIELDS.filter((f) => typeof from[f.key] === "number");
    setValues(
      Object.fromEntries(filled.map((f) => [f.key, String(from[f.key])])) as Partial<Record<MeasurementKey, string>>
    );
    setMore(filled.some((f) => f.detailed)); // open when some were given
    setError(null);
    setEditing(true);
  };

  const num = (k: MeasurementKey) => {
    const v = parseFloat((values[k] ?? "").replace(",", "."));
    return Number.isFinite(v) ? v : undefined;
  };
  const canSave = !busy && num("height_cm") !== undefined && num("weight_kg") !== undefined;

  const handleSave = async () => {
    if (!token || !canSave) return;
    setBusy(true);
    setError(null);
    try {
      const extra = Object.fromEntries(
        FIELDS.filter((f) => !f.required && num(f.key) !== undefined).map((f) => [f.key, num(f.key)])
      );
      setBody(await saveMyBody(token, { gender, height_cm: num("height_cm")!, weight_kg: num("weight_kg")!, ...extra }));
      setEditing(false);
      void startWatching(); // notifies when it's built, wherever the user is in the app
      onChange?.();
    } catch (e) {
      setError(errorMessage(e, "Could not save your measurements."));
    } finally {
      setBusy(false);
    }
  };

  const handleRestore = async () => {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      setBody(await restoreMyBody(token));
      onChange?.();
    } catch (e) {
      setError(errorMessage(e, "Could not restore the previous body."));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!token) return;
    const ok = await confirmDestructive(
      "Delete my body",
      "Delete your body model now? Outfits dressed on it go back to a mannequin.",
      "Delete"
    );
    if (!ok) return;
    setBusy(true);
    try {
      await deleteMyBody(token);
      setBody(null);
      onChange?.();
    } catch (e) {
      setError(errorMessage(e, "Could not delete your body model."));
    } finally {
      setBusy(false);
    }
  };

  const pose = body?.poses.neutral;

  return (
    <View style={styles.sectionCard}>
      <Text style={styles.sectionTitle}>My body</Text>
      <Text style={[styles.metaLabel, { marginBottom: 8 }]}>
        A mannequin with your proportions, made from your measurements only. Private to you.
      </Text>
      {error ? <Text style={styles.errorText}>{error}</Text> : null}
      {body === undefined && !error ? <ActivityIndicator color={colors.primarySoft} /> : null}

      {editing || body === null ? (
        <View style={styles.form}>
          <View style={styles.chipRow}>
            <Chip label="Female" selected={gender === "female"} onPress={() => setGender("female")} />
            <Chip label="Male" selected={gender === "male"} onPress={() => setGender("male")} />
          </View>
          {FIELDS.filter((f) => more || !f.detailed).map((f) => (
            <View key={f.key}>
              <Text style={styles.metaLabel}>
                {f.label}
                {f.required ? "" : " · optional"}
                {f.hint ? ` · ${f.hint}` : ""}
              </Text>
              <TextInput
                value={values[f.key] ?? ""}
                onChangeText={(t) => setValues((v) => ({ ...v, [f.key]: t }))}
                style={styles.input}
                keyboardType="decimal-pad"
                placeholderTextColor={colors.textMuted}
                accessibilityLabel={f.label}
              />
            </View>
          ))}
          <TouchableOpacity onPress={() => setMore((m) => !m)} style={styles.secondaryButton}>
            <Text style={styles.secondaryButtonText}>{more ? "Fewer measurements" : "More measurements (tailor's)"}</Text>
          </TouchableOpacity>
          <Text style={styles.memberSubtitle}>
            Height and weight are enough; every other measurement makes the shape closer. Measure with a soft tape,
            snug but not tight.
          </Text>
          <TouchableOpacity onPress={() => setPhotos((p) => !p)} style={styles.secondaryButton}>
            <Text style={styles.secondaryButtonText}>
              {photos ? "Hide photo measuring" : "Measure from photos"}
            </Text>
          </TouchableOpacity>
          {photos ? (
            <PhotoMeasure
              gender={gender}
              heightCm={num("height_cm")}
              onMeasured={(r) => {
                setValues((v) => ({
                  ...v,
                  ...Object.fromEntries(Object.entries(r).map(([k, n]) => [k, String(Math.round(n))])),
                }));
                setPhotos(false);
                setMore(true); // it fills some of the detailed ones too
                setNotice("Measured from your photos. Check the numbers (empty ones couldn't be measured), then build your body.");
              }}
            />
          ) : null}
          {notice ? <Text style={styles.memberSubtitle}>{notice}</Text> : null}
          <View style={styles.buttonRow}>
            <TouchableOpacity
              onPress={handleSave}
              disabled={!canSave}
              style={[styles.primaryButton, { flex: 1 }, !canSave && styles.buttonDisabled]}
            >
              <Text style={styles.primaryButtonText}>{busy ? "Saving…" : "Build my body"}</Text>
            </TouchableOpacity>
            {body ? (
              <TouchableOpacity onPress={() => setEditing(false)} style={[styles.secondaryButton, { flex: 1 }]}>
                <Text style={styles.secondaryButtonText}>Cancel</Text>
              </TouchableOpacity>
            ) : null}
          </View>
        </View>
      ) : body ? (
        <View>
          {body.status === "building" ? (
            <View style={{ marginBottom: 8, gap: 4 }}>
              <View style={styles.metaRow}>
                <ActivityIndicator color={colors.primarySoft} />
                <Text style={[styles.memberSubtitle, { flex: 1 }]}>Building your body… about 2 minutes.</Text>
              </View>
              <Text style={styles.memberSubtitle}>
                You can leave the app running in the background, we'll notify you when it's ready.
                {pose ? " Until then, this is your current body." : ""}
              </Text>
            </View>
          ) : null}
          {body.status === "failed" ? (
            <Text style={styles.errorText}>
              The build failed: {body.error ?? "unknown error"}.{pose ? " Your current body is unchanged." : ""} Edit
              your measurements and try again.
            </Text>
          ) : null}
          {pose ? (
            <View style={{ width: "60%", alignSelf: "center" }}>
              <BodyCanvas pose={pose} onImageError={() => void load(true)} />
            </View>
          ) : null}
          {body.status === "ready" && Object.keys(body.measurements_cm).length ? (
            <TouchableOpacity onPress={() => setShowAll((s) => !s)} accessibilityRole="button">
              <Text style={[styles.memberSubtitle, { textAlign: "center", marginTop: 8 }]}>
                {(showAll ? Object.keys(body.measurements_cm) : ["height", "chest", "waist", "hips"])
                  .filter((k) => body.measurements_cm[k])
                  .map((k) => `${label(k)} ${Math.round(body.measurements_cm[k])} cm`)
                  .join(" · ")}
                {showAll ? "  (less)" : "  · all measurements"}
              </Text>
            </TouchableOpacity>
          ) : null}
          {body.status === "ready" && body.notes?.length ? (
            <View style={{ marginTop: 8 }}>
              {body.notes.map((n) => (
                <Text key={n} style={[styles.memberSubtitle, { color: colors.danger }]}>
                  {n}
                </Text>
              ))}
            </View>
          ) : null}
          {body.previous && body.status !== "building" ? (
            <TouchableOpacity onPress={handleRestore} disabled={busy} style={[styles.secondaryButton, { marginTop: 12 }]}>
              <Text style={styles.secondaryButtonText}>
                Go back to the previous body ({Math.round(body.previous.measurements_cm.height)} cm · waist{" "}
                {Math.round(body.previous.measurements_cm.waist)} cm)
              </Text>
            </TouchableOpacity>
          ) : null}
          <View style={[styles.buttonRow, { marginTop: 12 }]}>
            <TouchableOpacity onPress={startEdit} disabled={busy} style={[styles.secondaryButton, { flex: 1 }]}>
              <Text style={styles.secondaryButtonText}>Edit measurements</Text>
            </TouchableOpacity>
            <TouchableOpacity onPress={handleDelete} disabled={busy} style={[styles.secondaryButton, { flex: 1 }]}>
              <Text style={[styles.secondaryButtonText, { color: colors.danger }]}>Delete</Text>
            </TouchableOpacity>
          </View>
        </View>
      ) : null}
    </View>
  );
};
