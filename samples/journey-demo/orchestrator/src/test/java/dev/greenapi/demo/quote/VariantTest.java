package dev.greenapi.demo.quote;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.LinkedHashMap;
import java.util.Map;

import org.junit.jupiter.api.Test;

class VariantTest {

    @Test
    void baselineHasNoRemedy() {
        Variant variant = Variant.parse(null);
        assertEquals("baseline", variant.label());
        assertFalse(variant.has("batch"));
    }

    @Test
    void optimiseHasEveryRemedy() {
        Variant variant = Variant.parse("optimise");
        Variant.REMEDIES.forEach(remedy -> assertTrue(variant.has(remedy), remedy));
    }

    @Test
    void listAndUnknownRemedies() {
        Variant variant = Variant.parse(" batch , fields ");
        assertTrue(variant.has("batch"));
        assertTrue(variant.has("fields"));
        assertFalse(variant.has("cache"));
        assertThrows(IllegalArgumentException.class, () -> Variant.parse("batch,teleport"));
    }

    @Test
    void fieldsKeepTheRequestedOrder() {
        Map<String, Object> value = new LinkedHashMap<>();
        value.put("id", "D-0001");
        value.put("statut", "PRET");
        value.put("primeTotale", 1646.3);
        assertEquals(java.util.List.of("primeTotale", "id"), java.util.List.copyOf(Json.onlyFields(value, "primeTotale,id,inconnu").keySet()));
        assertEquals(value, Json.onlyFields(value, null));
    }

    @Test
    void weakEtagMatches() {
        String tag = Json.etag(Json.utf8("{}"));
        assertTrue(tag.startsWith("W/\""));
        assertTrue(Json.matches(tag, tag));
        assertTrue(Json.matches(tag.substring(2), tag));
        assertTrue(Json.matches("\"other\", " + tag, tag));
        assertFalse(Json.matches("\"other\"", tag));
    }
}
