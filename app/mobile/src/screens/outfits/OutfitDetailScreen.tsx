import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  ActivityIndicator,
  RefreshControl,
  ScrollView,
  Text,
  TouchableOpacity,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import { useFocusEffect } from "@react-navigation/native";
import { NativeStackScreenProps } from "@react-navigation/native-stack";

import { useAuth } from "../../hooks/useAuth";
import { useTheme } from "../../hooks/useTheme";
import { createWardrobeStyles } from "../../styles/wardrobe";
import { deleteOutfit, getMyOutfits, getOutfit, updateOutfit } from "../../api/outfits";
import { getAllRelatedWardrobes } from "../../api/wardrobes";
import { errorMessage } from "../../api/client";
import { Outfit } from "../../types/outfit";
import { Wardrobe } from "../../types/wardrobe";
import { OutfitCanvas } from "../../components/outfit/OutfitCanvas";
import { confirmDestructive } from "../../utils/confirm";
import { Chip } from "../../components/ui/Chip";
import { OutfitsStackParamList } from "../../navigation/OutfitsNavigator";

type Props = NativeStackScreenProps<OutfitsStackParamList, "OutfitDetail">;

export const OutfitDetailScreen: React.FC<Props> = ({ route, navigation }) => {
  const { outfitId } = route.params;
  const { token, user } = useAuth();
  const { colors } = useTheme();
  const styles = useMemo(() => createWardrobeStyles(colors), [colors]);

  const [outfit, setOutfit] = useState<Outfit | null>(null);
  const [wardrobe, setWardrobe] = useState<Wardrobe | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (forceRefresh = false) => {
      if (!token) return;
      try {
        setError(null);
        // Show cached outfit immediately for instant transition, then always
        // fetch fresh from server so mannequin/pose edits & queued renders land immediately.
        if (!forceRefresh) {
          const cachedOutfit = (await getMyOutfits(token)).find((o) => o._id === outfitId);
          if (cachedOutfit) setOutfit((prev) => prev ?? cachedOutfit);
        }
        const o = await getOutfit(token, outfitId);
        setOutfit(o);
        if (o.wardrobe_id) {
          const ws = await getAllRelatedWardrobes(token);
          setWardrobe(ws.find((w) => w._id === o.wardrobe_id) ?? null);
        } else {
          setWardrobe(null);
        }
      } catch (e) {
        setError(errorMessage(e, "Could not load the outfit."));
      } finally {
        setRefreshing(false);
      }
    },
    [token, outfitId]
  );

  // re-read on focus: picks up edits made in the form
  useFocusEffect(
    useCallback(() => {
      void load();
    }, [load])
  );

  // a 3D render is on its way: check back until it lands (~15 s per render)
  useEffect(() => {
    if (!token || outfit?.render?.status !== "queued") return;
    const timer = setTimeout(() => {
      getOutfit(token, outfitId)
        .then(setOutfit)
        .catch(() => setOutfit((prev) => prev && { ...prev })); // same data, new object: try again in 4 s
    }, 4000);
    return () => clearTimeout(timer);
  }, [token, outfitId, outfit]);

  const refetchedImages = useRef(false);
  const onImageError = () => {
    if (refetchedImages.current) return;
    refetchedImages.current = true;
    void load(true);
  };

  if (!outfit) {
    return (
      <SafeAreaView style={styles.safeArea} edges={["bottom", "left", "right"]}>
        <View style={styles.loaderContainer}>
          {error ? (
            <Text style={styles.errorText}>{error}</Text>
          ) : (
            <ActivityIndicator size="large" color={colors.primarySoft} />
          )}
        </View>
      </SafeAreaView>
    );
  }

  // same rule as the backend: wardrobe editors/owners, or the owner of a
  // personal outfit
  const myRole = wardrobe && user?.id ? wardrobe.roles[user.id] : undefined;
  const canEdit = outfit.wardrobe_id
    ? myRole === "owner" || myRole === "editor"
    : outfit.owner_id === user?.id;
  const missing = outfit.items.length - Object.keys(outfit.item_refs).length;

  const isOwner = outfit.owner_id === user?.id;
  const toggleShared = async () => {
    if (!token) return;
    setBusy(true);
    setError(null);
    try {
      setOutfit(await updateOutfit(token, outfit._id, { shared: !outfit.shared }));
    } catch (e) {
      setError(errorMessage(e, "Could not change sharing. Please try again."));
    } finally {
      setBusy(false);
    }
  };

  const handleDelete = async () => {
    if (!token) return;
    const ok = await confirmDestructive(
      "Delete outfit",
      `Delete "${outfit.name}"? The items themselves are kept.`
    );
    if (!ok) return;
    setBusy(true);
    try {
      await deleteOutfit(token, outfit._id);
      navigation.goBack();
    } catch (e) {
      setError(errorMessage(e, "Could not delete the outfit. Please try again."));
      setBusy(false);
    }
  };

  return (
    <SafeAreaView style={styles.safeArea} edges={["bottom", "left", "right"]}>
      <ScrollView
        contentContainerStyle={styles.scrollContent}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => {
              setRefreshing(true);
              void load(true);
            }}
            tintColor={colors.primarySoft}
          />
        }
      >
        <View style={styles.header}>
          <Text style={styles.title}>{outfit.name}</Text>
          <Text style={styles.subtitle}>
            {outfit.wardrobe_id ? wardrobe?.name ?? "Wardrobe" : "Personal outfit"} ·{" "}
            {new Date(outfit.created_at).toLocaleDateString()}
          </Text>
        </View>

        {error ? <Text style={styles.errorText}>{error}</Text> : null}

        <TouchableOpacity
          style={styles.sectionCard}
          activeOpacity={0.85}
          disabled={!outfit.model_url}
          onPress={() =>
            outfit.model_url &&
            navigation.navigate("Outfit3D", { modelUrl: outfit.model_url, name: outfit.name })
          }
          accessibilityRole={outfit.model_url ? "button" : undefined}
          accessibilityLabel={outfit.model_url ? "View in 3D" : undefined}
        >
          <OutfitCanvas
            items={outfit.items}
            refs={outfit.item_refs}
            onImageError={onImageError}
            bodyId={outfit.body_id}
            poseId={outfit.pose_id}
            render={outfit.render}
            renderUrl={outfit.render_url}
          />
          {outfit.model_url ? (
            <Text style={[styles.memberSubtitle, { textAlign: "center", marginTop: 8 }]}>
              Tap to view in 3D
            </Text>
          ) : null}
        </TouchableOpacity>

        <View style={styles.sectionCard}>
          <Text style={styles.sectionTitle}>Items</Text>
          {outfit.items.map((oi) => {
            const ref = outfit.item_refs[oi.item_id];
            if (!ref) return null;
            return (
              <View key={oi.item_id} style={styles.memberRow}>
                <Text style={styles.memberName}>{ref.name}</Text>
                <Text style={styles.memberSubtitle}>{ref.categories.join(" · ")}</Text>
              </View>
            );
          })}
          {missing > 0 && (
            <Text style={[styles.memberSubtitle, { marginTop: 8 }]}>
              {missing} item{missing === 1 ? " was" : "s were"} deleted.
            </Text>
          )}
        </View>

        {isOwner && (
          <View style={styles.sectionCard}>
            <View style={styles.memberRow}>
              <View style={{ flex: 1 }}>
                <Text style={styles.sectionTitle}>Share with friends</Text>
                <Text style={styles.memberSubtitle}>
                  {outfit.shared ? "Shown in your friends' feed." : "Only you and the wardrobe see it."}
                </Text>
              </View>
              <Chip
                label={outfit.shared ? "SHARED" : "SHARE"}
                selected={outfit.shared}
                disabled={busy}
                onPress={toggleShared}
              />
            </View>
          </View>
        )}

        {canEdit && (
          <View style={[styles.form, { marginBottom: 10 }]}>
            <TouchableOpacity
              onPress={() => navigation.navigate("OutfitForm", { outfitId: outfit._id })}
              disabled={busy}
              style={styles.primaryButton}
            >
              <Text style={styles.primaryButtonText}>Edit outfit</Text>
            </TouchableOpacity>
            <TouchableOpacity
              onPress={handleDelete}
              disabled={busy}
              style={styles.secondaryButton}
            >
              <Text style={[styles.secondaryButtonText, { color: colors.danger }]}>
                Delete outfit
              </Text>
            </TouchableOpacity>
          </View>
        )}
      </ScrollView>
    </SafeAreaView>
  );
};
