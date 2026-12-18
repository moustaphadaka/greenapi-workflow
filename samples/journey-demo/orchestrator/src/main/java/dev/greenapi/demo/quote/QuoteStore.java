package dev.greenapi.demo.quote;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.stereotype.Component;

/**
 * Devis en mémoire. Le polling est déterministe : un devis devient prêt après un nombre fixe
 * de lectures de son statut (un compteur, pas une horloge).
 */
@Component
public class QuoteStore {

    /** Un devis et ses champs internes (jamais exposés). */
    public static final class Quote {
        final String id;
        final String clientId;
        String status;
        final List<Map<String, Object>> lines;
        final double total;
        final String dossierId;
        final Map<String, Object> client;
        int reads;

        Quote(String id, String clientId, String status, List<Map<String, Object>> lines, double total,
              String dossierId, Map<String, Object> client, int reads) {
            this.id = id;
            this.clientId = clientId;
            this.status = status;
            this.lines = lines;
            this.total = total;
            this.dossierId = dossierId;
            this.client = client;
            this.reads = reads;
        }

        public Map<String, Object> publicView() {
            Map<String, Object> view = new LinkedHashMap<>();
            view.put("id", id);
            view.put("clientId", clientId);
            view.put("statut", status);
            view.put("lignes", lines);
            view.put("primeTotale", total);
            view.put("devise", "EUR");
            return view;
        }
    }

    private final Map<String, Quote> quotes = new LinkedHashMap<>();
    private final int readyAfterReads;
    private int counter;

    public QuoteStore(QuoteProperties properties) {
        this.readyAfterReads = Math.max(1, properties.readyAfterReads());
        Map<String, Object> line = new LinkedHashMap<>();
        line.put("produitId", "P-AUTO");
        line.put("libelle", "Assurance automobile tous risques");
        line.put("primeAnnuelle", 612.4);
        Map<String, Object> client = new LinkedHashMap<>();
        client.put("nom", "Martin");
        client.put("prenom", "Camille");
        quotes.put("D-DEMO", new Quote("D-DEMO", "C-1001", "PRET", List.of(line), 612.4, "DOS-4242", client, readyAfterReads));
    }

    public synchronized Quote create(String clientId, List<Map<String, Object>> lines, String dossierId, Map<String, Object> client) {
        counter++;
        String id = String.format("D-%04d", counter);
        double total = Math.round(lines.stream().mapToDouble(item -> ((Number) item.get("primeAnnuelle")).doubleValue()).sum() * 100.0) / 100.0;
        Quote quote = new Quote(id, clientId, "EN_COURS", lines, total, dossierId, client, 0);
        quotes.put(id, quote);
        return quote;
    }

    public synchronized Quote find(String id) {
        return quotes.get(id);
    }

    public synchronized Map<String, Object> readStatus(String id) {
        Quote quote = quotes.get(id);
        if (quote == null) {
            return null;
        }
        quote.reads++;
        if (quote.reads >= readyAfterReads) {
            quote.status = "PRET";
        }
        Map<String, Object> status = new LinkedHashMap<>();
        status.put("id", quote.id);
        status.put("statut", quote.status);
        return status;
    }

    public synchronized List<Quote> all() {
        List<Quote> list = new ArrayList<>(quotes.values());
        list.sort(Comparator.comparing(quote -> quote.id));
        return list;
    }
}
