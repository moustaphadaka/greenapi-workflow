# Image de démo de l'orchestrateur de devis (P11-T02) : ./build-image.sh
#
# Images de base épinglées par digest (index multi-architecture lus sur Docker
# Hub le 2026-12-18). La construction de l'image et son réseau n'ont pas encore
# été vérifiés (pas de démon de conteneurs dans l'environnement de
# développement ; résultat attendu du spike P01) : JDK et Maven restent le
# chemin documenté.
ARG MAVEN_IMAGE=maven:3.9.11-eclipse-temurin-17-noble@sha256:e4a7ace3dc0d645ed97f8d9ad0b0d3f0b14fa8d150138f27f116d7105a639b82
ARG JRE_IMAGE=eclipse-temurin:17-jre-noble@sha256:f2b15432f31be6b7390485a0a632e803b29dbe138c0fb27268f1eac220e41b1f

FROM ${MAVEN_IMAGE} AS build
WORKDIR /build
COPY pom.xml .
RUN mvn -q -B -ntp dependency:go-offline
COPY src ./src
RUN mvn -q -B -ntp -DskipTests package

FROM ${JRE_IMAGE}
WORKDIR /app
COPY --from=build /build/target/quote-orchestrator.jar /app/quote-orchestrator.jar
# Dans le conteneur, le port écoute sur toutes les interfaces ; la commande de
# lancement ne le publie que sur la boucle locale de l'hôte (NFR-008).
ENV SERVER_ADDRESS=0.0.0.0 \
    SERVER_PORT=8095 \
    JAVA_OPTS="-Xms64m -Xmx256m"
USER 10001
EXPOSE 8095
ENTRYPOINT ["sh", "-c", "exec java $JAVA_OPTS -jar /app/quote-orchestrator.jar"]
