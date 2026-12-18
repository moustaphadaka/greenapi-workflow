# 🌿 Green API Score Dashboard

> 📦 **Application : golden**
>
> **Summit AXA 2026 — Green Architecture : moins de gras, plus d'impact !**

📅 *Dernière analyse : <timestamp>*

---

## 🔴 Green Score : **36/100** — Grade **E** 📉

### 📋 Détail par règle

| Statut | Règle | Score | Max | Endpoints | Détail |
|:------:|-------|------:|----:|:---------:|--------|
| ⚠️ | DE11 Pagination | 5 | 15 | 1/3 | Pagination on 1/3 collection endpoint(s) |
| ⚠️ | DE08 Filtrage champs | 6 | 15 | 2/5 | Field filtering on 2 endpoint(s) |
| ❌ | DE01 Compression | 0 | 15 | 0/5 | Neither gzip nor brotli detected |
| ✅ | DE02/03 Cache ETag | 15 | 15 | 1/1 | ETag + 304 supported (OpenAPI response header ETag declared) |
| ⚠️ | DE06 Delta | 2 | 10 | 1/5 | Delta endpoint(s) found: 1 |
| ❌ | 206 Range | 0 | 10 | 0/5 | Range not supported |
| ✅ | LO01 Observabilité | 5 | 5 | 1/1 | Actuator/health detected |
| ❌ | US07 Rate Limit | 0 | 5 | 0/5 | Cannot verify |
| ❌ | AR02 CBOR | 0 | 10 | 0/5 | No binary format endpoint (spec + runtime probes empty) |


---

## 🏛️ Architecture : **3/23** 🔴

> **Ces règles pèsent 23 points** — au même titre que les règles code — mais sont souvent oubliées. Elles portent sur la topologie de l'API (événements, edge/CDN, dédup, autoscaling, empreinte cloud).

<svg xmlns="http://www.w3.org/2000/svg" width="260" height="260" viewBox="0 0 260 260"><polygon points="130.0,105.0 153.8,122.3 144.7,150.2 115.3,150.2 106.2,122.3" fill="none" stroke="#e5e7eb" stroke-width="1"/><polygon points="130.0,80.0 177.6,114.5 159.4,170.5 100.6,170.5 82.4,114.5" fill="none" stroke="#e5e7eb" stroke-width="1"/><polygon points="130.0,55.0 201.3,106.8 174.1,190.7 85.9,190.7 58.7,106.8" fill="none" stroke="#e5e7eb" stroke-width="1"/><polygon points="130.0,30.0 225.1,99.1 188.8,210.9 71.2,210.9 34.9,99.1" fill="none" stroke="#e5e7eb" stroke-width="1"/><line x1="130.0" y1="130.0" x2="130.0" y2="30.0" stroke="#d1d5db" stroke-width="1"/><line x1="130.0" y1="130.0" x2="225.1" y2="99.1" stroke="#d1d5db" stroke-width="1"/><line x1="130.0" y1="130.0" x2="188.8" y2="210.9" stroke="#d1d5db" stroke-width="1"/><line x1="130.0" y1="130.0" x2="71.2" y2="210.9" stroke="#d1d5db" stroke-width="1"/><line x1="130.0" y1="130.0" x2="34.9" y2="99.1" stroke="#d1d5db" stroke-width="1"/><polygon points="130.0,130.0 130.0,130.0 188.8,210.9 130.0,130.0 130.0,130.0" fill="rgba(34,197,94,0.35)" stroke="#16a34a" stroke-width="2"/><text x="130.0" y="15.0" text-anchor="middle" font-size="11" font-family="sans-serif" fill="#374151">AR01 (0/6)</text><text x="239.4" y="94.5" text-anchor="start" font-size="11" font-family="sans-serif" fill="#374151">AR02 (0/7)</text><text x="197.6" y="223.0" text-anchor="start" font-size="11" font-family="sans-serif" fill="#374151">AR03 (3/3)</text><text x="62.4" y="223.0" text-anchor="end" font-size="11" font-family="sans-serif" fill="#374151">AR04 (0/5)</text><text x="20.6" y="94.5" text-anchor="end" font-size="11" font-family="sans-serif" fill="#374151">AR05 (0/2)</text></svg>

| Statut | Règle | Score | Max | Signaux détectés |
|:------:|-------|------:|----:|------------------|
| ❌ | **AR01** Event-Driven Architecture | 0 | 6 | — |
| ❌ | **AR02** Runtime proche du consommateur | 0 | 7 | tls_skip |
| ✅ | **AR03** Une seule API par besoin | 3 | 3 | info |
| ❌ | **AR04** Infrastructure scalable | 0 | 5 | — |
| ❌ | **AR05** Cloud footprint dashboard | 0 | 2 | — |

### 📊 Mesures par endpoint (API découverte)

| Méthode | Endpoint | Taille | Temps | HTTP |
|:-------:|----------|-------:|------:|-----:|
| GET | `/items` | 0 B | 0.000s | 0 |
| GET | `/items/{id}` | 0 B | 0.000s | 0 |
| GET | `/items/changes` | 0 B | 0.000s | 0 |
| GET | `/items/events` | 0 B | 0.000s | 0 |
| GET | `/actuator/health` | 0 B | 0.000s | 0 |

### 🔑 Métriques clés

- **Endpoints mesurés** : 5
- **Transfert total** : 0 B
- **Transfert moyen / endpoint** : 0 B
- **Temps moyen** : 0.000s
- **⚡ Énergie totale / appel** : 0.0000 Wh
- **🌍 CO₂ / appel** : 0.00000 g (France — 53 gCO₂/kWh)

### 💡 Suggestions d'amélioration

> **Score actuel : 36/123** — Score potentiel avec toutes les suggestions : **123/123** (+87 pts possibles)

🔴 Haute priorité : 9 | 🟡 Moyenne : 11 | ⚪ Basse : 4 | **Total : 24 suggestions**

#### 🗜️ DE01 — Compression Gzip (❌ Non validé — +15 pts possibles)

> The server must support Accept-Encoding: gzip. (0/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🔴 Haute | `ALL endpoints (server-level)` | Enable gzip compression on the server | +3.0 pts/endpoint (total gap: 15 pts) — typically 60-80% payload reduction |

<details><summary>🔧 Comment implémenter</summary>

```
Option 1 — Spring Boot application.yml:
  server:
    compression:
      enabled: true
      min-response-size: 1024
      mime-types: application/json,application/xml,text/html,text/plain

Option 2 — Nginx (if reverse proxy):
  gzip on;
  gzip_types application/json application/xml text/plain;
  gzip_min_length 1024;
  gzip_comp_level 6;

Both options apply to ALL endpoints automatically.
```
</details>

#### ✂️ 206 — Range / Partial Content (❌ Non validé — +10 pts possibles)

> Support the Range header for large payloads. (0/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| ⚪ Basse | `GET /items` | Support HTTP Range header for partial content (206) | +10 pts — enables resumable downloads and partial fetches |
| ⚪ Basse | `GET /items/{id}` | Support HTTP Range header for partial content (206) | +10 pts — enables resumable downloads and partial fetches |

<details><summary>🔧 Comment implémenter</summary>

```
For JSON endpoints, Range/206 is rarely useful.
Focus on the file download endpoint(s) instead.
```
</details>

#### 📦 AR02 — Format binaire (CBOR) (❌ Non validé — +10 pts possibles)

> A binary-format endpoint (CBOR, protobuf...) must exist. (0/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| ⚪ Basse | `GET /items  (add CBOR variant)` | Add a binary format alternative (CBOR or Protobuf) | +10 pts — binary formats are 30-50% smaller than JSON |
| ⚪ Basse | `GET /items/changes  (add CBOR variant)` | Add a binary format alternative (CBOR or Protobuf) | +10 pts — binary formats are 30-50% smaller than JSON |

<details><summary>🔧 Comment implémenter</summary>

```
Spring Boot + CBOR:
  1. Add dependency: com.fasterxml.jackson.dataformat:jackson-dataformat-cbor
  2. Register the converter:
     @Bean
     public HttpMessageConverter<Object> cborConverter(ObjectMapper mapper) {
       ObjectMapper cborMapper = new ObjectMapper(new CBORFactory());
       return new MappingJackson2CborHttpMessageConverter(cborMapper);
     }
  3. Clients send: Accept: application/cbor

Alternative (Protobuf):
  Add spring-boot-starter-protobuf and define .proto schemas.
  Register ProtobufHttpMessageConverter.
```
</details>

#### 📌 AR02_runtime_close (❌ Non validé — +7 pts possibles)

> Deploy the API as close as possible to consumers (CDN, edge, multi-region anycast). (0/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🟡 Moyenne | `AR02` | No cross-validated edge/CDN signal (runtime + HEAD). Place the API behind a multi-region edge/CDN (Cloudflare, CloudFront, Front Door, Fastly, Akamai…) to bring the runtime closer to consumers. | +7 pts (AR02). |
| 🟡 Moyenne | `AR02` | The OpenAPI spec declares only one server URL. Add multiple regional `servers[]` entries (e.g. eu-west, us-east) to document a multi-region deployment. | +7 pts (AR02). |
| 🟡 Moyenne | `AR02` | Enable HTTPS on the target to measure TLS latency and benefit from a modern edge/CDN. | +7 pts (AR02). |

#### 📌 AR01_event_driven (❌ Non validé — +6 pts possibles)

> Use an event-driven architecture (callbacks, webhooks, AsyncAPI, SSE, WebSocket, broker) to avoid polling. (0/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🔴 Haute | `GET /items/changes` | Remplacer le polling par un flux d'événements: exposer le même besoin via SSE (text/event-stream) ou un sujet AsyncAPI/Kafka pour pousser les changements aux abonnés. | +6 pts (AR01) — supprime un cycle de polling, réduit la bande passante et la charge serveur. |
| 🔴 Haute | `GET /items/changes` | Long-polling détecté → migrer vers WebSocket ou SSE. Le client ouvre une seule connexion et reçoit les événements push, divisant les RTT/CPU par 10 à 100×. | +6 pts (AR01) — supprime un cycle de polling, réduit la bande passante et la charge serveur. |
| 🔴 Haute | `GET /items/events` | Remplacer le polling par un flux d'événements: exposer le même besoin via SSE (text/event-stream) ou un sujet AsyncAPI/Kafka pour pousser les changements aux abonnés. | +6 pts (AR01) — supprime un cycle de polling, réduit la bande passante et la charge serveur. |
| 🟡 Moyenne | `AR01` | No EDA signal detected, but 3 opportunity(ies) to migrate to SSE/AsyncAPI/WebSocket were found (see EDA Advisor). | +6 pts (AR01). |

<details><summary>🔧 Comment implémenter</summary>

```
Condition détectée: polling-path-token
Indice: Path matches /(changes|since|events|notifications|updates|polls)/
Cible recommandée: SSE or AsyncAPI subscription
```
</details>

#### 🚦 US07 — Rate Limiting (❌ Non validé — +5 pts possibles)

> A rate-limiting mechanism must be present. (0/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🟡 Moyenne | `ALL endpoints (server-level)` | Add rate-limit response headers | +5 pts — protects the API from abuse and signals limits to clients |

<details><summary>🔧 Comment implémenter</summary>

```
Option 1 — Spring Boot filter:
  Add a HandlerInterceptor or OncePerRequestFilter that adds:
    X-RateLimit-Limit: 100
    X-RateLimit-Remaining: 97
    X-RateLimit-Reset: 1620000000

Option 2 — Use Bucket4j + Spring Boot Starter:
  <dependency>com.bucket4j:bucket4j-spring-boot-starter</dependency>
  Configure rate limits in application.yml per endpoint.

Option 3 — Nginx:
  limit_req_zone $binary_remote_addr zone=api:10m rate=10r/s;
  location /api/ { limit_req zone=api burst=20; }
  add_header X-RateLimit-Limit 100;
```
</details>

#### 📌 AR04_scalable_infra (❌ Non validé — +5 pts possibles)

> Prefer auto-scalable infrastructure (HPA, KEDA, autoscaling, serverless). (0/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🟡 Moyenne | `AR04` | AR04 will be evaluated through an IaC scan (HPA, KEDA, Terraform/Bicep autoscaling) and serverless markers in pom.xml/*.csproj/package.json — pass --source-dir <path> to enable the Phase 2 scan. | +5 pts (AR04). |

#### 📌 AR05_cloud_footprint (❌ Non validé — +2 pts possibles)

> Track the carbon footprint through the cloud provider's native dashboard. (0/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🟡 Moyenne | `AR05` | No cloud provider detected through HTTP headers. If the API is hosted on AWS/Azure/GCP/OVH, check edge header exposure or manually confirm dashboard usage with ``--cloud-footprint-confirmed``. | +2 pts (AR05). |
| 🟡 Moyenne | `AR05` | No standard telemetry detected (/actuator/metrics, /metrics, /q/metrics). Expose metrics to feed the dashboard. | +2 pts (AR05). |

#### 📄 DE11 — Pagination (⚠️ Partiel (1/3) — +10 pts possibles)

> Collection endpoints must support pagination (page/size or limit/offset). (1/3 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🔴 Haute | `GET /items/changes` | Add pagination parameters (page & size) | +5.0 pts/endpoint (total gap: 10 pts) — reduces payload size for large collections |
| 🔴 Haute | `GET /items/events` | Add pagination parameters (page & size) | +5.0 pts/endpoint (total gap: 10 pts) — reduces payload size for large collections |

<details><summary>🔧 Comment implémenter</summary>

```
Spring Boot: Change return type from List<T> to Page<T> and add @RequestParam defaultValue parameters:
  @GetMapping
  public ApiResponse<Page<T>> list(
      @RequestParam(defaultValue = "0") int page,
      @RequestParam(defaultValue = "20") int size) {
    return ApiResponse.success(repository.findAll(PageRequest.of(page, size)));
  }
OpenAPI: params 'page' and 'size' will appear automatically via springdoc.
```
</details>

#### 🔍 DE08 — Filtrage de champs (⚠️ Partiel (2/5) — +9 pts possibles)

> Support a 'fields' parameter to reduce the payload. (2/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🔴 Haute | `GET /items/changes` | Add a 'fields' query parameter for sparse fieldsets | +3.0 pts/endpoint (total gap: 9 pts) — lets clients request only needed fields, reducing payload |
| 🔴 Haute | `GET /items/events` | Add a 'fields' query parameter for sparse fieldsets | +3.0 pts/endpoint (total gap: 9 pts) — lets clients request only needed fields, reducing payload |
| 🔴 Haute | `GET /actuator/health` | Add a 'fields' query parameter for sparse fieldsets | +3.0 pts/endpoint (total gap: 9 pts) — lets clients request only needed fields, reducing payload |

<details><summary>🔧 Comment implémenter</summary>

```
Spring Boot: Add an optional @RequestParam and filter the DTO:
  @GetMapping
  public ApiResponse<?> list(
      @RequestParam(required = false) String fields) {
    // If fields != null, use Jackson @JsonFilter or a projection
    // to return only the requested fields.
  }
Alternative: Use a custom Jackson MappingJacksonValue with a
SimpleFilterProvider that keeps only the requested properties.
OpenAPI: The 'fields' param will appear automatically.
```
</details>

#### 🔄 DE06 — Delta / Changes (⚠️ Partiel (1/5) — +8 pts possibles)

> A /changes?since= endpoint or equivalent must exist. (1/5 endpoints validés)

| Priorité | Cible | Action | Impact |
|:--------:|-------|--------|--------|
| 🟡 Moyenne | `GET /items/changes  (new endpoint)` | Add a delta/changes endpoint with a 'since' parameter | +2.0 pts/endpoint (total gap: 8 pts) — clients fetch only what changed since last sync |
| 🟡 Moyenne | `GET /items/changes/changes  (new endpoint)` | Add a delta/changes endpoint with a 'since' parameter | +2.0 pts/endpoint (total gap: 8 pts) — clients fetch only what changed since last sync |
| 🟡 Moyenne | `GET /items/events/changes  (new endpoint)` | Add a delta/changes endpoint with a 'since' parameter | +2.0 pts/endpoint (total gap: 8 pts) — clients fetch only what changed since last sync |

<details><summary>🔧 Comment implémenter</summary>

```
Spring Boot: Add a new endpoint that filters by updatedAt:
  @GetMapping("/changes")
  public ApiResponse<List<T>> getChanges(
      @RequestParam @DateTimeFormat(iso = ISO.DATE_TIME) LocalDateTime since) {
    return ApiResponse.success(
        repository.findByUpdatedAtAfter(since));
  }

Prerequisite: Add an 'updatedAt' column with @UpdateTimestamp
to your entity, and a repository method findByUpdatedAtAfter().
Alternative: Add @RequestParam 'since' to existing /items.
```
</details>

---

🌿 *API Green Score — [Framework](https://github.com/API-Green-Score/APIGreenScore) | [Training](https://github.com/API-Green-Score/training-student) | 🌱 [Creedengo](https://github.com/green-code-initiative) | Summit AXA 2026*

> 📊 Pour le dashboard interactif complet, ouvrez [`dashboard/index.html`](index.html)
