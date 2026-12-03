# SmartHealth 2026

Application locale de télémédecine pour la soutenance du projet d’architectures modernes. Elle propose trois espaces en français avec des dossiers fictifs : praticien, patient et exploitation. Le [rapport PDF](SmartHealth.pdf) et sa [source modifiable](SmartHealth.html) accompagnent le code.

For the defense in English, see the [architecture report](english/SmartHealth-Report.pdf), [general presentation on the requirements and architecture (PDF)](english/SmartHealth-General-Presentation.pdf), [demo PowerPoint with speaker notes](english/SmartHealth-Presentation.pptx) and [rehearsal script for all four presenters](english/SmartHealth-Rehearsal-Script.pdf).

## Lancer l’application

Avec Python 3.10 ou ultérieur, depuis la racine du dépôt :

```sh
python app.py
```

Ouvrir **[SmartHealth sur ce PC](http://127.0.0.1:8765)**, choisir un profil et cliquer sur **Accéder à mon espace**. Le lancement standard utilise exclusivement la bibliothèque Python standard et les API du navigateur. La première exécution crée les dossiers synthétiques. Les consultations, les messages et les relevés persistent dans `.local/smarthealth.sqlite3`, exclu de Git. Le serveur démarre aussi le travailleur d’imagerie. `Ctrl+C` arrête les deux processus.

Pour une répétition indépendante, utiliser un autre fichier et un autre port :

```sh
python app.py --port 8766 --db .local/repetition.sqlite3
```

## Parcours de soutenance

1. **Exploitation** → **Simuler une panne**. Le canal de notification devient indisponible.
2. Changer de profil, choisir **Praticien / Dr Lina Mansour** et ouvrir une consultation de **Nour Ben Salem**. Saisir un compte rendu fictif puis cliquer sur **Valider la consultation**. Il est aussi possible de créer une nouvelle consultation pour répéter le scénario.
3. Choisir **Patient / Nour Ben Salem**, puis **Mon dossier**. Le compte rendu apparaît dans l’historique après la projection de l’événement, même pendant la panne SMS.
4. Revenir à **Exploitation** et cliquer sur **Rétablir et relancer**. Actualiser après une seconde. L’abonné de notification acquitte son message et le dossier patient indique la réception locale.
5. Dans le dossier du praticien, **Télémesures** permet de simuler un relevé. **Assistant** restitue des extraits sourcés du dossier autorisé. **Imagerie** traite une image fictive ou une miniature issue d’un PNG/JPEG.
6. Pour partager un document, ouvrir une première fois **Documents** avec le profil patient puis avec le profil de son praticien. Saisir un texte fictif et cliquer sur **Chiffrer et partager**. Le destinataire peut le relire depuis son profil, dans le navigateur où il a enregistré sa clé.

## Du rapport au code

| Besoin ou choix | Implémentation et point d’entrée |
| --- | --- |
| Monolithe modulaire, ports et adaptateurs | `smarthealth/consultations.py` sépare la règle de validation du port de persistance et de l’adaptateur SQLite. `app.py` traduit les requêtes HTTP en cas d’usage. |
| Cohérence de la validation | Comparaison de la version, contrôle du praticien affecté et transaction atomique sur la consultation et l’outbox. Une deuxième validation reçoit HTTP 409. |
| Architecture événementielle et CQRS | `smarthealth/events.py` relaie l’outbox à deux abonnés persistants. L’historique utilise une table de lecture dénormalisée avec index et pagination. Chaque abonné acquitte son traitement dans sa propre ligne de livraison. Les notifications en panne sont reprises avec délai croissant puis placées en échec après six tentatives. |
| Capteurs | `smarthealth/records.py` associe chaque capteur à un patient côté serveur. La clé unique capteur/séquence déduplique une retransmission. Une séquence réutilisée avec un contenu différent produit un conflit. |
| Assistance et MCP | `smarthealth/assistant.py` lance un client MCP qui communique en JSON-RPC sur stdio avec `smarthealth/mcp_records.py`. Le serveur vérifie la session et la relation de soins puis expose un outil en lecture seule limité au dossier délégué. Le moteur local classe les extraits par mots-clés et joint une règle versionnée. Le mode par défaut affiche les passages cités. |
| Imagerie | `smarthealth/imaging.py` s’exécute dans un processus enfant indépendant. Il consomme une file durable et calcule les statistiques de luminosité d’une miniature 32 × 32. Le navigateur réduit l’image avant l’envoi. |
| Confidentialité | Sessions temporaires par cookie HttpOnly, contrôle d’origine des écritures, périmètre patient/praticien vérifié à chaque accès métier. `web/vault.js` chiffre les documents en AES-GCM et enveloppe la clé pour les deux destinataires en RSA-OAEP. Les clés privées non exportables restent dans IndexedDB. `smarthealth/vault.py` ne stocke que les enveloppes et leurs métadonnées. |
| Exploitation | Temps de réponse p95 des 200 dernières requêtes, traces techniques, audit des refus et état des abonnés. Le contenu clinique ne figure pas dans le journal des requêtes. L’identifiant de trace se propage jusqu’aux abonnés de validation. |

### Envoyer un relevé depuis un capteur de démonstration

```powershell
$mesure = @{ seq = "essai-001"; kind = "pulse"; value = 74; measured = "2026-12-02T09:30:00+01:00" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8765/api/device/measure" -ContentType "application/json" -Headers @{ "X-Device" = "sensor-p01"; "X-Device-Key" = "demo-sensor-p01" } -Body $mesure
```

Les grandeurs acceptées sont `pulse` en bpm et `glucose` en g/L. Un second envoi identique renvoie `created: false`. Les clés de capteur d’exemple et le sélecteur d’identité sont propres à la démonstration.

### Génération locale facultative

Avec Ollama lancé sur ce PC et un modèle déjà installé, donner son nom exact au serveur avant le démarrage. En PowerShell :

```powershell
$env:SMARTHEALTH_OLLAMA_MODEL = "nom-du-modele-installe"
python app.py
```

La génération utilise `127.0.0.1:11434`, reçoit uniquement la question et les extraits sélectionnés, puis restitue un brouillon à relire. Le mode sans modèle utilise les extraits directement et fonctionne hors ligne. [API locale Ollama](https://docs.ollama.com/api/generate) · [Protocole des outils MCP](https://modelcontextprotocol.io/specification/2025-06-18/server/tools)

### Export de traces facultatif

L’écran Exploitation fonctionne dès le premier démarrage. Pour envoyer aussi les traces à un collecteur OpenTelemetry local écoutant en OTLP/HTTP sur `127.0.0.1:4318` :

```powershell
python -m pip install -r requirements-otel.txt
$env:SMARTHEALTH_OTEL = "1"
python app.py
```

Les spans de livraison des abonnés reprennent le contexte de la validation. Les métriques et l’audit de l’interface restent dans la base locale. [Exporteurs OpenTelemetry Python](https://opentelemetry.io/docs/languages/python/exporters/)

## Vérifier le projet

```sh
python -m unittest discover -s tests -v
```

Les tests travaillent dans une base temporaire. Ils couvrent notamment la double validation concurrente, la panne et le rejeu, les droits du praticien après réaffectation, la déduplication du capteur, la synthèse MCP, l’imagerie et l’API HTTP.

La recette navigateur est disponible dans `tests/browser.cjs`. Elle démarre sa propre instance sur un port libre et exerce les trois profils, notamment la lecture du compte rendu et le partage chiffré. Elle utilise Node.js et Playwright. Exemple PowerShell :

```powershell
npm install --prefix .local/browser-tools playwright
$env:NODE_PATH = (Resolve-Path .local/browser-tools/node_modules).Path
$env:SMARTHEALTH_BROWSER = "C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
node tests/browser.cjs
```

## Périmètre de la version locale

Les profils de démonstration sont librement sélectionnables sur la machine. Le SMS est une notification locale persistante. Le bus et les projections reposent sur SQLite. Le chiffrement de bout en bout concerne les documents partagés. Les consultations et les relevés restent dans la base locale. Conserver le stockage du navigateur utilisé pour créer les clés des documents. Le traitement d’imagerie fournit des mesures descriptives et l’assistant documentaire sert à la relecture.

Le MFA, le déploiement HDS, le dimensionnement GPU et les objectifs à un million d’utilisateurs appartiennent à l’architecture cible du rapport. Cette version est destinée aux données synthétiques de soutenance.
