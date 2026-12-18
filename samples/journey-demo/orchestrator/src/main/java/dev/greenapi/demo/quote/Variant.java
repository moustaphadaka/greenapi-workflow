package dev.greenapi.demo.quote;

import java.util.Arrays;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Set;
import java.util.TreeSet;
import java.util.stream.Collectors;

/**
 * Variantes fixes (P11-T02), choisies par configuration et jamais en modifiant le code sur scène :
 * {@code baseline}, {@code optimise} (tous les remèdes) ou une liste de remèdes.
 */
public final class Variant {

    public static final List<String> REMEDIES = List.of("dedupe", "batch", "fields", "cache", "compression", "parallel");

    private final Set<String> remedies;

    private Variant(Set<String> remedies) {
        this.remedies = Set.copyOf(remedies);
    }

    public static Variant parse(String value) {
        String text = value == null ? "baseline" : value.trim().toLowerCase(Locale.ROOT);
        if (text.isEmpty() || text.equals("baseline") || text.equals("base")) {
            return new Variant(Set.of());
        }
        if (Set.of("optimise", "optimised", "optimized", "all").contains(text)) {
            return new Variant(new LinkedHashSet<>(REMEDIES));
        }
        Set<String> chosen = Arrays.stream(text.split(","))
                .map(String::trim)
                .filter(item -> !item.isEmpty())
                .collect(Collectors.toCollection(LinkedHashSet::new));
        Set<String> unknown = new TreeSet<>(chosen);
        unknown.removeAll(REMEDIES);
        if (!unknown.isEmpty()) {
            throw new IllegalArgumentException("Unknown QUOTE_VARIANT remedies: " + String.join(", ", unknown));
        }
        return new Variant(chosen);
    }

    public boolean has(String remedy) {
        return remedies.contains(remedy);
    }

    public String label() {
        return remedies.isEmpty() ? "baseline" : String.join(", ", new TreeSet<>(remedies));
    }
}
