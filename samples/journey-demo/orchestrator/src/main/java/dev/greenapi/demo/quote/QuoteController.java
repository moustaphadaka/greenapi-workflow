package dev.greenapi.demo.quote;

import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.CompletionException;
import java.util.concurrent.ExecutorService;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestHeader;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;
import org.springframework.web.util.UriUtils;

/**
 * API {@code /devis} : créer un devis, attendre qu'il soit prêt, lire sa synthèse.
 *
 * <p>Anti-patterns du parcours en baseline (diagramme 1 et plan de la Conférence) : client lu deux
 * fois avec la même requête, tarification appelée une fois par ligne (N+1 HTTP), une requête SQL par
 * ligne (N+1 SQL), dossier de ~200 Ko dont trois champs servent (sur-récupération), deux appels
 * indépendants en séquence, ni {@code Accept-Encoding} ni réutilisation d'{@code ETag} ; le client
 * de base interroge {@code /statut} en boucle.
 */
@RestController
public class QuoteController {

    private static final Logger LOG = LoggerFactory.getLogger(QuoteController.class);
    private static final List<String> DOCUMENT_FIELDS = List.of("statut", "niveauRisque", "bonusMalus");

    private final QuoteStore store;
    private final DependencyClient dependencies;
    private final ProductCatalog catalog;
    private final Variant variant;
    private final ObjectMapper json;
    private final ExecutorService executor;

    public QuoteController(QuoteStore store, DependencyClient dependencies, ProductCatalog catalog, Variant variant,
                           ObjectMapper json, ExecutorService dependencyExecutor) {
        this.store = store;
        this.dependencies = dependencies;
        this.catalog = catalog;
        this.variant = variant;
        this.json = json;
        this.executor = dependencyExecutor;
        LOG.info("quote orchestrator variant: {}", variant.label());
    }

    // -- journey ------------------------------------------------------------------------------
    @PostMapping("/devis")
    public ResponseEntity<byte[]> create(@RequestBody(required = false) JsonNode request) {
        if (request == null || !request.isObject()) {
            return problem(HttpStatus.BAD_REQUEST, "JSON invalide");
        }
        String clientId = request.path("clientId").asText("");
        List<String> products = new ArrayList<>();
        request.path("produits").forEach(item -> products.add(item.asText()));
        if (clientId.isEmpty() || products.isEmpty()) {
            return problem(HttpStatus.BAD_REQUEST, "clientId et produits sont obligatoires");
        }
        String clientPath = "/clients/" + segment(clientId);
        JsonNode client = dependencies.get("clients", clientPath);
        if (!variant.has("dedupe")) {
            // Anti-pattern (appel dupliqué) : l'adresse de facturation est relue avec la même requête.
            client = dependencies.get("clients", clientPath);
        }
        List<JsonNode> tariffs = new ArrayList<>();
        Map<String, String> labels = null;
        if (variant.has("batch")) {
            dependencies.post("tarification", "/tarifs/batch", Map.of("produitIds", products)).path("tarifs").forEach(tariffs::add);
            labels = catalog.labels(products);
        } else {
            // Anti-pattern (N+1) : un appel de tarification par ligne de devis.
            for (String product : products) {
                tariffs.add(dependencies.get("tarification", "/tarifs/" + segment(product)));
            }
        }
        List<Map<String, Object>> lines = new ArrayList<>();
        for (JsonNode tariff : tariffs) {
            String productId = tariff.path("produitId").asText();
            // Anti-pattern (N+1 SQL) en baseline : une requête par ligne.
            String label = labels != null ? labels.get(productId) : catalog.label(productId);
            Map<String, Object> line = new LinkedHashMap<>();
            line.put("produitId", productId);
            line.put("libelle", label != null ? label : tariff.path("libelle").asText(null));
            line.put("primeAnnuelle", tariff.path("primeAnnuelle").asDouble());
            lines.add(line);
        }
        Map<String, Object> holder = new LinkedHashMap<>();
        holder.put("nom", client.path("nom").asText(null));
        holder.put("prenom", client.path("prenom").asText(null));
        QuoteStore.Quote quote = store.create(clientId, lines, client.path("dossierId").asText(""), holder);
        return reply(HttpStatus.CREATED, quote.publicView(), false, null, null);
    }

    @GetMapping("/devis/{id}/statut")
    public ResponseEntity<byte[]> status(@PathVariable String id, @RequestParam(required = false) String fields) {
        Map<String, Object> status = store.readStatus(id);
        if (status == null) {
            return problem(HttpStatus.NOT_FOUND, "devis inconnu");
        }
        return reply(HttpStatus.OK, Json.onlyFields(status, fields), false, "no-store", null);
    }

    @GetMapping("/devis/{id}/synthese")
    public ResponseEntity<byte[]> summary(@PathVariable String id, @RequestParam(required = false) String fields,
                                          @RequestHeader(value = HttpHeaders.IF_NONE_MATCH, required = false) String ifNoneMatch) {
        QuoteStore.Quote quote = store.find(id);
        if (quote == null) {
            return problem(HttpStatus.NOT_FOUND, "devis inconnu");
        }
        String documentsPath = "/documents/" + segment(quote.dossierId);
        if (variant.has("fields")) {
            documentsPath += "?fields=" + String.join(",", DOCUMENT_FIELDS);
        }
        String preferencesPath = "/clients/" + segment(quote.clientId) + "/preferences";
        JsonNode documents;
        JsonNode preferences;
        if (variant.has("parallel")) {
            String path = documentsPath;
            CompletableFuture<JsonNode> documentsCall = CompletableFuture.supplyAsync(() -> dependencies.get("documents", path), executor);
            CompletableFuture<JsonNode> preferencesCall = CompletableFuture.supplyAsync(() -> dependencies.get("clients", preferencesPath), executor);
            try {
                documents = documentsCall.join();
                preferences = preferencesCall.join();
            } catch (CompletionException error) {
                if (error.getCause() instanceof DependencyException dependency) {
                    throw dependency;
                }
                throw error;
            }
        } else {
            // Anti-pattern (séquentiel) : deux appels indépendants l'un après l'autre.
            documents = dependencies.get("documents", documentsPath);
            preferences = dependencies.get("clients", preferencesPath);
        }
        Map<String, Object> dossier = new LinkedHashMap<>();
        // Sur-récupération : trois champs utilisés sur un dossier d'environ 200 Ko.
        for (String name : DOCUMENT_FIELDS) {
            JsonNode field = documents.get(name);
            dossier.put(name, field == null || field.isNull() ? null : json.convertValue(field, Object.class));
        }
        Map<String, Object> wanted = new LinkedHashMap<>();
        wanted.put("canal", preferences.path("canal").asText(null));
        wanted.put("langue", preferences.path("langue").asText(null));
        Map<String, Object> value = new LinkedHashMap<>();
        value.put("id", quote.id);
        value.put("client", quote.client);
        value.put("dossier", dossier);
        value.put("preferences", wanted);
        value.put("primeTotale", quote.total);
        return reply(HttpStatus.OK, Json.onlyFields(value, fields), true, null, ifNoneMatch);
    }

    @GetMapping("/devis/{id}/evenements")
    public ResponseEntity<StreamingResponseBody> events(@PathVariable String id, @RequestParam(required = false) String fields) {
        if (store.find(id) == null) {
            byte[] body = Json.utf8("{\"status\":404,\"message\":\"devis inconnu\"}");
            return ResponseEntity.status(HttpStatus.NOT_FOUND).contentType(MediaType.APPLICATION_JSON).body(out -> out.write(body));
        }
        StreamingResponseBody stream = out -> {
            while (true) {
                Map<String, Object> status = store.readStatus(id);
                String event = "event: statut\ndata: " + json.writeValueAsString(Json.onlyFields(status, fields)) + "\n\n";
                out.write(event.getBytes(StandardCharsets.UTF_8));
                out.flush();
                if ("PRET".equals(status.get("statut"))) {
                    break;
                }
            }
        };
        return ResponseEntity.ok()
                .header(HttpHeaders.CACHE_CONTROL, "no-store")
                .contentType(MediaType.TEXT_EVENT_STREAM)
                .body(stream);
    }

    // -- resources ----------------------------------------------------------------------------
    @GetMapping("/devis/{id}")
    public ResponseEntity<byte[]> one(@PathVariable String id, @RequestParam(required = false) String fields,
                                      @RequestHeader(value = HttpHeaders.IF_NONE_MATCH, required = false) String ifNoneMatch) {
        QuoteStore.Quote quote = store.find(id);
        if (quote == null) {
            return problem(HttpStatus.NOT_FOUND, "devis inconnu");
        }
        return reply(HttpStatus.OK, Json.onlyFields(quote.publicView(), fields), true, "private, max-age=30", ifNoneMatch);
    }

    @GetMapping("/devis")
    public ResponseEntity<byte[]> list(@RequestParam(required = false) String page, @RequestParam(required = false) String size,
                                       @RequestParam(required = false) String fields,
                                       @RequestHeader(value = HttpHeaders.IF_NONE_MATCH, required = false) String ifNoneMatch) {
        int pageNumber;
        int pageSize;
        try {
            pageNumber = Math.max(page == null ? 0 : Integer.parseInt(page), 0);
            pageSize = Math.min(Math.max(size == null ? 20 : Integer.parseInt(size), 1), 100);
        } catch (NumberFormatException error) {
            return problem(HttpStatus.BAD_REQUEST, "page et size doivent être des entiers");
        }
        List<QuoteStore.Quote> quotes = store.all();
        List<Map<String, Object>> items = new ArrayList<>();
        int from = Math.min(pageNumber * pageSize, quotes.size());
        int to = Math.min(from + pageSize, quotes.size());
        for (QuoteStore.Quote quote : quotes.subList(from, to)) {
            items.add(Json.onlyFields(quote.publicView(), fields));
        }
        Map<String, Object> value = new LinkedHashMap<>();
        value.put("page", pageNumber);
        value.put("size", pageSize);
        value.put("total", quotes.size());
        value.put("items", items);
        value.put("next", (long) (pageNumber + 1) * pageSize < quotes.size() ? "/devis?page=" + (pageNumber + 1) + "&size=" + pageSize : null);
        return reply(HttpStatus.OK, value, true, "private, max-age=30", ifNoneMatch);
    }

    // -- helpers ------------------------------------------------------------------------------
    @ExceptionHandler(DependencyException.class)
    public ResponseEntity<byte[]> dependencyFailed(DependencyException error) {
        return problem(HttpStatus.BAD_GATEWAY, "dépendance en échec : " + error.getMessage());
    }

    private static String segment(String value) {
        return UriUtils.encodePathSegment(value, StandardCharsets.UTF_8);
    }

    private ResponseEntity<byte[]> problem(HttpStatus status, String message) {
        Map<String, Object> value = new LinkedHashMap<>();
        value.put("status", status.value());
        value.put("message", message);
        return reply(status, value, false, null, null);
    }

    private ResponseEntity<byte[]> reply(HttpStatus status, Object value, boolean withEtag, String cacheControl, String ifNoneMatch) {
        byte[] body;
        try {
            body = json.writeValueAsBytes(value);
        } catch (JsonProcessingException error) {
            throw new IllegalStateException(error);
        }
        HttpHeaders headers = new HttpHeaders();
        headers.setContentType(MediaType.APPLICATION_JSON);
        if (withEtag) {
            String tag = Json.etag(body);
            headers.setETag(tag);
            if (Json.matches(ifNoneMatch, tag)) {
                HttpHeaders notModified = new HttpHeaders();
                notModified.setETag(tag);
                return new ResponseEntity<>(notModified, HttpStatus.NOT_MODIFIED);
            }
        }
        if (cacheControl != null) {
            headers.setCacheControl(cacheControl);
        }
        return new ResponseEntity<>(body, headers, status);
    }
}
