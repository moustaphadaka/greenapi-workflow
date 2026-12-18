package dev.greenapi.demo.quote;

import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.jdbc.core.namedparam.NamedParameterJdbcTemplate;
import org.springframework.stereotype.Repository;

/**
 * Libellés des produits en base (H2). En baseline, une requête par ligne de devis (N+1 SQL,
 * visible seulement si l'agent trace JDBC, PRM-09) ; avec le remède {@code batch}, une seule.
 */
@Repository
public class ProductCatalog {

    private final JdbcTemplate jdbc;
    private final NamedParameterJdbcTemplate named;

    public ProductCatalog(JdbcTemplate jdbc, NamedParameterJdbcTemplate named) {
        this.jdbc = jdbc;
        this.named = named;
    }

    public String label(String productId) {
        List<String> rows = jdbc.queryForList("SELECT libelle FROM produit WHERE id = ?", String.class, productId);
        return rows.isEmpty() ? null : rows.get(0);
    }

    public Map<String, String> labels(List<String> productIds) {
        Map<String, String> labels = new LinkedHashMap<>();
        if (productIds.isEmpty()) {
            return labels;
        }
        named.query("SELECT id, libelle FROM produit WHERE id IN (:ids)", Map.of("ids", productIds),
                row -> {
                    labels.put(row.getString("id"), row.getString("libelle"));
                });
        return labels;
    }
}
