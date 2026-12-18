package dev.greenapi.demo.quote;

import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.io.UncheckedIOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.time.Duration;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.zip.GZIPInputStream;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.NullNode;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

/**
 * Appels sortants en HTTP simple. Le contexte de trace (traceparent, baggage) est propagé par
 * l'agent OpenTelemetry Java, pas par ce code. En baseline : ni {@code Accept-Encoding}, ni
 * réutilisation d'{@code ETag} ; les remèdes {@code compression} et {@code cache} les ajoutent.
 */
@Component
public class DependencyClient {

    private record Cached(String etag, JsonNode value) {
    }

    private final RestClient rest;
    private final Variant variant;
    private final ObjectMapper json;
    private final Map<String, String> baseUrls;
    private final Map<String, Cached> cache = new ConcurrentHashMap<>();

    public DependencyClient(RestClient.Builder builder, QuoteProperties properties, Variant variant, ObjectMapper json) {
        HttpClient http = HttpClient.newBuilder()
                .version(HttpClient.Version.HTTP_1_1)
                .connectTimeout(Duration.ofSeconds(5))
                .build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(http);
        factory.setReadTimeout(Duration.ofSeconds(30));
        this.rest = builder.requestFactory(factory).build();
        this.variant = variant;
        this.json = json;
        QuoteProperties.Dependencies urls = properties.dependencies();
        this.baseUrls = Map.of(
                "clients", trim(urls == null ? null : urls.clientsUrl()),
                "tarification", trim(urls == null ? null : urls.tarificationUrl()),
                "documents", trim(urls == null ? null : urls.documentsUrl()));
    }

    private static String trim(String url) {
        if (url == null) {
            return "";
        }
        String value = url.trim();
        return value.endsWith("/") ? value.substring(0, value.length() - 1) : value;
    }

    public JsonNode get(String service, String path) {
        return call(service, HttpMethod.GET, path, null);
    }

    public JsonNode post(String service, String path, Object body) {
        return call(service, HttpMethod.POST, path, body);
    }

    private JsonNode call(String service, HttpMethod method, String path, Object body) {
        String base = baseUrls.getOrDefault(service, "");
        if (base.isEmpty()) {
            throw new DependencyException("l'URL de la dépendance " + service + " n'est pas configurée");
        }
        String url = base + path;
        boolean cacheable = variant.has("cache") && HttpMethod.GET.equals(method);
        Cached cached = cacheable ? cache.get(url) : null;
        try {
            RestClient.RequestBodySpec spec = rest.method(method)
                    .uri(URI.create(url))
                    .accept(MediaType.APPLICATION_JSON)
                    .headers(headers -> {
                        if (variant.has("compression")) {
                            headers.set(HttpHeaders.ACCEPT_ENCODING, "gzip");
                        }
                        if (cached != null) {
                            headers.setIfNoneMatch(cached.etag());
                        }
                    });
            if (body != null) {
                spec = spec.contentType(MediaType.APPLICATION_JSON).body(body);
            }
            return spec.exchange((request, response) -> {
                int status = response.getStatusCode().value();
                if (status == 304 && cached != null) {
                    return cached.value();
                }
                byte[] raw = response.getBody().readAllBytes();
                if (status >= 400) {
                    throw new DependencyException(service + " a répondu " + status);
                }
                if ("gzip".equalsIgnoreCase(response.getHeaders().getFirst(HttpHeaders.CONTENT_ENCODING))) {
                    raw = gunzip(raw);
                }
                JsonNode value = raw.length == 0 ? NullNode.getInstance() : json.readTree(raw);
                String etag = response.getHeaders().getETag();
                if (cacheable && etag != null) {
                    cache.put(url, new Cached(etag, value));
                }
                return value;
            });
        } catch (RestClientException | UncheckedIOException error) {
            throw new DependencyException(service + " injoignable : " + error.getMessage(), error);
        }
    }

    private static byte[] gunzip(byte[] raw) throws IOException {
        try (GZIPInputStream input = new GZIPInputStream(new ByteArrayInputStream(raw))) {
            return input.readAllBytes();
        }
    }
}
