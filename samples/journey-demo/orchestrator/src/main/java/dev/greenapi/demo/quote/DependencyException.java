package dev.greenapi.demo.quote;

/** Une dépendance a répondu en erreur ou n'a pas répondu : l'orchestrateur répond 502. */
public class DependencyException extends RuntimeException {

    public DependencyException(String message) {
        super(message);
    }

    public DependencyException(String message, Throwable cause) {
        super(message, cause);
    }
}
