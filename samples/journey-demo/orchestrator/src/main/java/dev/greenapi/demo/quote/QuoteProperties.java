package dev.greenapi.demo.quote;

import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

/** Réglages de la démo : variante, seuil de polling et URL des dépendances (variables d'environnement). */
@ConfigurationProperties(prefix = "quote")
public record QuoteProperties(
        @DefaultValue("baseline") String variant,
        @DefaultValue("3") int readyAfterReads,
        Dependencies dependencies) {

    public record Dependencies(String clientsUrl, String tarificationUrl, String documentsUrl) {
    }
}
