package dev.greenapi.demo.quote;

import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;
import org.springframework.boot.context.properties.ConfigurationPropertiesScan;
import org.springframework.context.annotation.Bean;

/**
 * Orchestrateur du parcours devis de la démo greenapi (P11-T01).
 *
 * <p>Chaque endpoint, pris isolément, applique les bonnes pratiques (gzip, ETag,
 * filtrage {@code fields}, pagination) ; le parcours, lui, cache des anti-patterns
 * qui ne se voient qu'à l'échelle du parcours. Données synthétiques uniquement ;
 * aucune ligne de code de traçage.
 */
@SpringBootApplication
@ConfigurationPropertiesScan
public class QuoteOrchestratorApplication {

    public static void main(String[] args) {
        SpringApplication.run(QuoteOrchestratorApplication.class, args);
    }

    @Bean
    Variant variant(QuoteProperties properties) {
        return Variant.parse(properties.variant());
    }

    @Bean(destroyMethod = "shutdown")
    ExecutorService dependencyExecutor() {
        return Executors.newFixedThreadPool(4);
    }
}
