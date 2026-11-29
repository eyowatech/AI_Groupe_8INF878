# Recherche dans un espace d'états

## Formulation d'un problème
Un problème de recherche se formule par un état initial, des actions, un modèle de transition (result), un test de but et un coût d'étape. Une solution est une suite d'actions qui mène de l'état initial à un état but ; elle est optimale si son coût est minimal. Dans AUSSI, le contrat `Problem` impose exactement ces méthodes : le moteur ne connaît aucun problème particulier.

## Recherche en largeur (BFS)
La recherche en largeur développe les nœuds par profondeur croissante (file FIFO). Elle est complète si le facteur de branchement est fini et optimale seulement lorsque toutes les actions ont le même coût. Sa complexité en temps et en mémoire est O(b^d), où b est le facteur de branchement et d la profondeur de la solution : la mémoire est son principal défaut.

## Recherche à coût uniforme (UCS)
La recherche à coût uniforme (algorithme de Dijkstra) développe le nœud de plus petit coût de chemin g(n). Elle est complète et optimale dès que les coûts sont strictement positifs. Elle n'utilise aucune heuristique et explore donc dans toutes les directions.

## Recherche gloutonne (Greedy best-first)
La recherche gloutonne développe le nœud qui semble le plus proche du but, selon h(n) seulement. Elle est souvent très rapide mais n'est ni optimale, ni complète en Tree-Search (elle peut boucler).

## Algorithme A*
A* développe le nœud de plus petite valeur f(n) = g(n) + h(n), c'est-à-dire le coût déjà payé plus l'estimation du coût restant. A* est optimal en Tree-Search si l'heuristique est admissible, et en Graph-Search si elle est consistante. Dans AUSSI, la réouverture des états déjà atteints quand un meilleur chemin est trouvé garde A* optimal même avec une heuristique admissible mais non consistante. À f égal, AUSSI préfère le nœud de plus petit h, plus proche du but.

## Recherche en profondeur (DFS) et A* pondéré
La recherche en profondeur (pile LIFO) utilise peu de mémoire mais n'est ni optimale ni complète dans un espace infini ou cyclique. A* pondéré utilise f = g + w·h avec w > 1 : il trouve plus vite une solution dont le coût est au plus w fois l'optimal.

## Tree-Search contre Graph-Search
Le Tree-Search ne mémorise pas les états visités : un même état peut être développé plusieurs fois et les cycles ne sont pas détectés, ce qui peut faire exploser le nombre de nœuds. Le Graph-Search garde une table des états atteints (reached) avec le meilleur coût connu, ce qui évite les répétitions au prix de mémoire supplémentaire.

## Arrêt de travail
Une recherche peut épuiser le temps ou la mémoire. AUSSI impose des limites (temps, nœuds en mémoire, nœuds développés, profondeur) et s'arrête proprement avec le statut « arrêt » au lieu de saturer la machine. Trois statuts sont possibles : succès, échec (aucune solution prouvée) et arrêt (limite atteinte, on ne sait pas).
