package dev.greenapi.demo.quote;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.Map;

/** Filtrage {@code fields} (DE08) et ETag faible calculé sur le corps JSON (DE02, DE03). */
public final class Json {

    private Json() {
    }

    public static Map<String, Object> onlyFields(Map<String, Object> value, String fields) {
        if (fields == null || fields.isBlank()) {
            return value;
        }
        Map<String, Object> kept = new LinkedHashMap<>();
        for (String name : fields.split(",")) {
            String key = name.trim();
            if (!key.isEmpty() && value.containsKey(key)) {
                kept.put(key, value.get(key));
            }
        }
        return kept;
    }

    /** Un ETag faible : Tomcat peut alors compresser la réponse sans le modifier. */
    public static String etag(byte[] body) {
        try {
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(body);
            return "W/\"" + HexFormat.of().formatHex(digest).substring(0, 16) + "\"";
        } catch (NoSuchAlgorithmException error) {
            throw new IllegalStateException(error);
        }
    }

    public static boolean matches(String ifNoneMatch, String etag) {
        if (ifNoneMatch == null || ifNoneMatch.isBlank()) {
            return false;
        }
        String wanted = opaque(etag);
        for (String candidate : ifNoneMatch.split(",")) {
            String value = candidate.trim();
            if (value.equals("*") || opaque(value).equals(wanted)) {
                return true;
            }
        }
        return false;
    }

    private static String opaque(String tag) {
        return tag.startsWith("W/") ? tag.substring(2) : tag;
    }

    public static byte[] utf8(String text) {
        return text.getBytes(StandardCharsets.UTF_8);
    }
}
