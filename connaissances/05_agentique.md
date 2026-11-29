# Intelligence artificielle agentique

## Agent
Un agent perçoit son environnement, raisonne et agit pour atteindre un but. Un agent conversationnel outillé reçoit une demande en langage naturel, choisit un outil, prépare ses arguments, l'exécute, observe le résultat et répond (boucle perception, raisonnement, action, observation).

## Orchestrateur
L'orchestrateur d'AUSSI sélectionne le module approprié (recherche, jeux, apprentissage, Excel, connaissances, mémoire), prépare les données, exécute le traitement et présente le résultat. Il gère les demandes ambiguës (question de clarification avec choix), les informations manquantes (slot filling sur plusieurs tours), les erreurs d'exécution (récupération automatique et explications) et les demandes en plusieurs étapes (« puis », « ensuite »).

## Architecture neurosymbolique
L'architecture neurosymbolique d'AUSSI combine une composante neuronale (un perceptron multicouche qui classe l'intention à partir de n-grammes de caractères, robuste aux fautes et aux reformulations, et un grand modèle de langage optionnel) et une composante symbolique (grammaire d'extraction des paramètres, validation par schémas et contraintes du domaine, solveurs exacts). Le neuronal propose, le symbolique vérifie et exécute : aucun appel d'outil n'est exécuté sans avoir été validé, ce qui garantit une combinaison outil + paramètres toujours cohérente. Quand les deux composantes sont en désaccord ou peu confiantes, AUSSI pose une question plutôt que de deviner.

## RAG (Retrieval-Augmented Generation)
La génération augmentée par la recherche répond à une question à partir de documents retrouvés plutôt que de la seule mémoire d'un modèle. AUSSI découpe sa base de connaissances en passages, les indexe avec BM25 et cite ses sources ; la réponse est extraite des passages (ou rédigée par un LLM à partir de ceux-ci, s'il est disponible). Cela limite les hallucinations et rend chaque réponse vérifiable.

## Garde-fous
Les garde-fous d'AUSSI : liste blanche d'outils, validation des arguments, bac à sable pour les fichiers, limites de temps et de mémoire, confirmation humaine pour les actions irréversibles (effacer la mémoire), journal d'audit de chaque décision et métriques de fonctionnement.
