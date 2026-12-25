import React, { useMemo, useState } from "react";
import { Text, TextInput, View } from "react-native";

import { useTheme } from "../../hooks/useTheme";
import { createWardrobeStyles } from "../../styles/wardrobe";
import { createItemStyles } from "../../styles/item";
import { ItemCategory } from "../../types/item";
import { LayeringMeta } from "../../types/layering";
import { searchTypes } from "../../utils/types";
import { Chip } from "../ui/Chip";

type Props = {
  meta: LayeringMeta | null;
  categories: ItemCategory[];
  value: string | null;
  // `category`: the picked type's own (a search also finds types outside the chosen categories)
  onChange: (type: string | null, category?: ItemCategory) => void;
};

// Picks one of the few hundred garment types: search by any name, or tap a
// family ("Sweater") and then, if it matters, the exact kind ("Turtleneck").
export const TypePicker: React.FC<Props> = ({ meta, categories, value, onChange }) => {
  const { colors } = useTheme();
  const styles = useMemo(() => createWardrobeStyles(colors), [colors]);
  const itemStyles = useMemo(() => createItemStyles(colors), [colors]);
  const [query, setQuery] = useState("");

  if (!meta) return <Text style={itemStyles.hint}>Loading types\u2026</Text>;
  const types = meta.subcategories;
  const family = value ? types[value]?.family : undefined;
  const found = searchTypes(types, query);
  // a variant can sit in another category than its family (waistcoat: top, gilet: outerwear)
  const families = [...new Set(
    Object.values(types).filter((t) => categories.includes(t.category)).map((t) => t.family)
  )];
  const kinds = family ? Object.keys(types).filter((k) => k !== family && types[k].family === family) : [];

  const chip = (key: string, selected: boolean, next: string | null) => (
    <Chip
      key={key}
      label={types[key].label}
      selected={selected}
      onPress={() => {
        setQuery("");
        onChange(next, next ? types[next].category : undefined);
      }}
    />
  );

  return (
    <View style={itemStyles.typePicker}>
      <TextInput
        value={query}
        onChangeText={setQuery}
        style={styles.input}
        placeholder="Search types, e.g. turtleneck"
        placeholderTextColor={colors.textMuted}
        autoCapitalize="none"
        autoCorrect={false}
        accessibilityLabel="Search types"
      />
      {query.trim() ? (
        found.length ? (
          <View style={itemStyles.chipWrap}>{found.map((k) => chip(k, k === value, k))}</View>
        ) : (
          <Text style={itemStyles.hint}>No type matches \u201C{query.trim()}\u201D.</Text>
        )
      ) : (
        <>
          {categories.length === 0 && (
            <Text style={itemStyles.hint}>Search above, or pick a category to see its types.</Text>
          )}
          <View style={itemStyles.chipWrap}>
            {families.map((k) => chip(k, k === family, k === value ? null : k))}
          </View>
          {family && kinds.length > 0 && (
            <>
              <Text style={itemStyles.hint}>Kind of {types[family].label.toLowerCase()} (optional)</Text>
              <View style={itemStyles.chipWrap}>
                {/* tapping the chosen kind goes back to the plain family */}
                {kinds.map((k) => chip(k, k === value, k === value ? family : k))}
              </View>
            </>
          )}
        </>
      )}
    </View>
  );
};
